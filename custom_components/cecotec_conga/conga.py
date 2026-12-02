from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import threading
import time
from typing import Any

_LOGGER = logging.getLogger(__name__)

METHOD_GET_STATUS = "get_status"
METHOD_SET_MODE = "set_mode"
METHOD_SET_PREFERENCE = "set_preference"
METHOD_SELECT_MAP_PLAN = "selectMapPlan"
METHOD_SET_ROOM_CLEAN = "setRoomClean"
METHOD_SET_ORDER_6090 = "setOrder6090"

MODE_AUTO = 0
MODE_EDGE = 1
MODE_MOPPING = 2
MODE_BACK_CHARGE = 3
MODE_SPIRAL = 5
MODE_AREA = 6
MODE_EXPLORE = 7
MODE_RANDOM = 8
MODE_TWICE = 10
MODE_POINT = 101

VALUE_STOP = 0
VALUE_START = 1
VALUE_PAUSE = 2
VALUE_IDLE = 4

PREFERENCE_POWER = 1
PREFERENCE_WATER = 2

FAULT_ROBOT_GLOBAL_GO_HOME = 2102
FAULT_ROBOT_CHARGING = 2103
FAULT_ROBOT_USER_GO_HOME = 2104
FAULT_ROBOT_CHARGE_FINISH = 2105
# Notices the app shows as plain messages (scheduled clean starting,
# relocating, self check...). They are not faults: the state comes from the
# work mode and charging fields instead.
INFO_FAULT_CODES = {2100, 2101, 2106, 2107, 2108, 2109, 2110, 531}

TRANSIENT_START_ERROR_SECONDS = 30
LIVE_STATUS_MAX_AGE_SECONDS = 120


class CongaError(RuntimeError):
    """Base error raised by the 3irobotix client."""


@dataclass
class Device:
    robot_id: int
    sn: str
    name: str
    raw: dict[str, Any]

    def as_ha_device(self) -> dict[str, Any]:
        return {
            "robot_id": self.robot_id,
            "sn": self.sn or str(self.robot_id),
            "note_name": self.name or self.sn or f"Conga {self.robot_id}",
            "raw": self.raw,
        }


class Conga:
    """Robot state and commands of a Cecotec Conga 4690 (3irobotix protocol).

    The transport is provided by a subclass (the local cloud server in
    local/client.py): it implements list_vacuums, update_shadows,
    is_available, _transmit and _device_for_sn.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._devices: list[Device] = []
        self._shadow: dict[str, Any] = {}
        self._last_shadow_update = 0.0
        self._last_live_status = 0.0
        self._last_live_raw: dict[str, Any] = {}
        self._optimistic_mode: str | None = None
        self._optimistic_mode_until = 0.0
        self._plans: dict[str, dict[str, Any]] = {}

    def list_vacuums(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def update_shadows(self, sn: str) -> dict[str, Any]:
        raise NotImplementedError

    def is_available(self) -> bool:
        raise NotImplementedError

    def _transmit(self, content: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def list_plans(self) -> list[str]:
        self._refresh_known_plans()
        return list(self._plans)

    def get_status(self) -> dict[str, Any]:
        return self._shadow

    def _has_recent_live_status(self) -> bool:
        return time.time() - self._last_live_status < LIVE_STATUS_MAX_AGE_SECONDS

    def start(self, sn: str, fan_speed: int = 1) -> None:
        self.set_fan_speed(sn, fan_speed)
        self._set_mode(sn, MODE_AUTO, VALUE_START)

    def pause(self, sn: str) -> None:
        self._set_mode(sn, MODE_AUTO, VALUE_PAUSE)

    def stop(self, sn: str) -> None:
        self._set_mode(sn, MODE_AUTO, VALUE_STOP)

    def home(self, sn: str) -> None:
        self._set_mode(sn, MODE_BACK_CHARGE, VALUE_START)

    def set_fan_speed(self, sn: str, level: int) -> None:
        self._set_preference(sn, PREFERENCE_POWER, level)

    def set_water_level(self, sn: str, level: int) -> None:
        self._set_preference(sn, PREFERENCE_WATER, level)

    def start_plan(self, sn: str, plan_name: str) -> None:
        self._refresh_known_plans()
        plan = self._plans.get(plan_name)
        if plan is None:
            raise CongaError(f"Unknown Conga plan: {plan_name}")

        device = self._device_for_sn(sn)
        self._transmit(
            {
                "clientType": "ROBOT",
                "data": {
                    "control": METHOD_SELECT_MAP_PLAN,
                    "mapid": _to_int(plan.get("mapid") or self._shadow.get("mapHeadId")),
                    "planid": _to_int(plan.get("planid"), default=1),
                    "type": _to_int(plan.get("type"), default=0),
                },
                "targets": [device.robot_id],
            }
        )
        self._set_mode(sn, MODE_AUTO, VALUE_START)

    def close(self) -> None:
        """Release the transport (nothing to do in the base class)."""

    def _set_mode(self, sn: str, mode_type: int, value: int) -> None:
        device = self._device_for_sn(sn)
        self._transmit(
            {
                "clientType": "ROBOT",
                "targets": [device.robot_id],
                "data": _device_ctrl_data(METHOD_SET_MODE, mode_type, value),
            }
        )
        if value == VALUE_START:
            self._optimistic_mode = "backcharge" if mode_type == MODE_BACK_CHARGE else "sweep"
            self._optimistic_mode_until = time.time() + TRANSIENT_START_ERROR_SECONDS
        else:
            self._optimistic_mode = None
            self._optimistic_mode_until = 0.0
        self._last_shadow_update = 0.0

    def _set_preference(self, sn: str, preference: int, value: int) -> None:
        device = self._device_for_sn(sn)
        self._transmit(
            {
                "clientType": "ROBOT",
                "targets": [device.robot_id],
                "data": _device_ctrl_data(METHOD_SET_PREFERENCE, preference, value),
            }
        )
        if preference == PREFERENCE_POWER:
            self._shadow["cleanPerference"] = value
        elif preference == PREFERENCE_WATER:
            self._shadow["waterlevel"] = value
        self._last_shadow_update = 0.0

    def _merge_with_last_status(self, status: dict[str, Any]) -> dict[str, Any]:
        """Overlay a pushed, possibly partial status on the last polled one.

        Pushed updates may omit fields such as chargeStatus or faultCode.
        Replacing the whole status with them made a docked robot flap between
        "charge" and "idle" every few seconds. The next poll (every few seconds)
        replaces the base again, so a field the robot stopped sending cannot
        linger.
        """
        merged = {**self._last_live_raw, **status}
        self._last_live_raw = merged
        return merged

    def _device_for_sn(self, sn: str) -> Device:
        if not self._devices:
            self.list_vacuums()
        for device in self._devices:
            if device.sn == sn or str(device.robot_id) == str(sn):
                return device
        raise CongaError(f"Unknown Conga device: {sn}")

    def _normalize_status(self, status: dict[str, Any], device: Device) -> dict[str, Any]:
        raw_stats = _maybe_json(device.raw.get("stats"))
        if not status and isinstance(raw_stats, dict):
            status = raw_stats.get("data") or raw_stats

        raw_battery = _to_int(status.get("battary") or status.get("battery"))
        battery = _normalize_battery(raw_battery)
        mode = _to_int(status.get("workMode"), default=_to_int(status.get("mode"), default=-1))
        clean_type = _to_int(status.get("type"), default=-1)
        charge_status = _to_int(status.get("chargeStatus"), default=0)
        fault = _to_int(status.get("faultCode") or status.get("fault"), default=0)

        normalized_mode = _status_name(mode, clean_type, charge_status, fault, raw_battery)
        if normalized_mode == "error" and time.time() < self._optimistic_mode_until:
            normalized_mode = self._optimistic_mode or normalized_mode

        return {
            "connected": _to_int(device.raw.get("status"), default=1) != 0,
            "robot_id": device.robot_id,
            "sn": device.sn,
            "name": device.name,
            "elec": battery,
            "battery": battery,
            "mode": normalized_mode,
            "workMode": mode,
            "type": clean_type,
            "chargeStatus": charge_status,
            "faultCode": fault,
            "cleanPerference": _to_int(status.get("cleanPerference") or status.get("pref")),
            "waterlevel": _to_int(status.get("waterlevel") or status.get("water")),
            "cleanTime": _to_int(status.get("cleanTime") or status.get("time")),
            "cleanSize": _normalize_area(status.get("cleanSize") or status.get("area")),
            "cleanArea": _normalize_area(status.get("cleanSize") or status.get("area")),
            "allArea": _normalize_area(status.get("cleanSize") or status.get("area")),
            "allTime": _to_int(status.get("cleanTime") or status.get("time")),
            "currentMapName": status.get("current_map_name") or status.get("mapName") or "",
            "houseName": status.get("house_name") or status.get("houseName") or "",
            "mapHeadId": _to_int(status.get("map_head_id") or status.get("mapHeadId")),
            "mapCount": _to_int(status.get("map_count") or status.get("mapCount")),
            "cleaningRoomId": _to_int(status.get("cleaning_roomId") or status.get("cleaningRoomId")),
            "raw": status,
        }

    def _refresh_known_plans(self) -> None:
        """Populate 4690 plan metadata from the active map status."""
        map_id = _to_int(self._shadow.get("mapHeadId"))
        if not map_id:
            return

        self._plans.setdefault(
            "Limpieza completa",
            {
                "mapid": map_id,
                "planid": 1,
                "type": 0,
            },
        )
        self._plans["Limpieza completa"]["mapid"] = map_id


def _device_ctrl_data(control: str, first: int, second: int) -> dict[str, Any]:
    data = {
        "control": control,
        "result": -1,
        "type": -1,
        "value": -1,
        "ctrltype": -1,
        "is_open": -1,
        "begin_time": 1,
        "end_time": 1,
        "voiceMode": -1,
        "volume": -1,
        "isSave": -1,
    }
    if control == METHOD_SET_MODE:
        data["type"] = first
        data["value"] = second
    elif control in (METHOD_SET_PREFERENCE, "get_preference"):
        data["ctrltype"] = first
        data["value"] = second
    return data


def _maybe_json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except Exception:
        return value


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _normalize_battery(value: Any) -> int:
    battery = _to_int(value)
    if battery > 100:
        battery -= 100
    return max(0, min(battery, 100))


def _normalize_area(value: Any) -> float:
    # Conga 4690 reports cleanSize as centi-square-meters: 528 means 5.28 m2.
    area = _to_int(value)
    return round(area / 100, 2)


def _status_name(
    work_mode: int,
    clean_type: int,
    charge_status: int,
    fault: int,
    raw_battery: int = 0,
) -> str:
    if fault == FAULT_ROBOT_CHARGING:
        return "charge"
    if fault == FAULT_ROBOT_CHARGE_FINISH:
        return "fullcharge"
    if fault in (FAULT_ROBOT_GLOBAL_GO_HOME, FAULT_ROBOT_USER_GO_HOME):
        return "backcharge"
    if fault and fault not in INFO_FAULT_CODES:
        return "error"
    if clean_type == MODE_BACK_CHARGE or charge_status == 1:
        return "backcharge"
    if charge_status in (2, 3):
        return "charge"
    # The robot adds 100 to the battery level while it sits on the charger.
    # Docked, it alternates pushes with and without the charging fields; this
    # keeps the ones without them from flipping the state to idle.
    if raw_battery > 100 and work_mode not in (VALUE_START, VALUE_PAUSE):
        return "fullcharge" if raw_battery >= 200 else "charge"
    if work_mode == VALUE_START:
        return "sweep"
    if work_mode == VALUE_PAUSE:
        return "pause"
    if work_mode in (VALUE_STOP, VALUE_IDLE, -1):
        return "idle"
    return "unknown"
