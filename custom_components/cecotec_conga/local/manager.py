"""Keeps the schedules and cleaning options in Home Assistant and the robot in step."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from datetime import timedelta

from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .client import CongaLocal
from .schedules import MAX_PLANS, from_order, normalize_plan, signature, to_order

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
SIGNAL_SCHEDULES = "cecotec_conga_schedules_{}"
# After a change the robot is asked again to confirm what it saved.
VERIFY_DELAY = 8
# Wait after a connection: the robot answers getOrder6090 once it is idle.
CONNECT_DELAY = 20
ZONES_RESTORE_DELAY = 30
MAX_PUSH_ATTEMPTS = 3

DEFAULT_OPTIONS = {
    "twice": False,
    "carpet_turbo": False,
    "quiet": False,
    "quiet_start": "22:00",
    "quiet_end": "08:00",
}


def _minutes(hhmm: str) -> int:
    hours, minutes = str(hhmm).split(":")[:2]
    return int(hours) * 60 + int(minutes)


class ScheduleManager:
    def __init__(self, hass: HomeAssistant, entry_id: str, client: CongaLocal) -> None:
        self.hass = hass
        self.client = client
        self.signal = SIGNAL_SCHEDULES.format(entry_id)
        self.entry_id = entry_id
        self._store = Store(hass, STORE_VERSION, f"cecotec_conga.{entry_id}.schedules")
        self._data: dict[str, Any] = {"initialized": False, "plans": [], "options": dict(DEFAULT_OPTIONS)}
        self.synced: bool | None = None  # None = robot copy not read yet
        self._push_attempts = 0
        self._unsubs: list = []

    # ---------------------------------------------------------- state
    @property
    def plans(self) -> list[dict[str, Any]]:
        return list(self._data["plans"])

    @property
    def options(self) -> dict[str, Any]:
        return {**DEFAULT_OPTIONS, **(self._data.get("options") or {})}

    def rooms(self) -> list[dict[str, Any]]:
        return [{"id": rid, "name": name} for rid, name in sorted(self.client.room_names().items())]

    # ------------------------------------------------------ lifecycle
    async def async_start(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self._data.update(stored)
        self.client.orders_listeners.append(lambda orders: self.hass.add_job(self._async_on_orders, orders))
        self.client.connect_listeners.append(lambda: self.hass.add_job(self._async_on_connect))
        if self.client.server.robot_connected:
            self._async_on_connect()
        # If a change could not be confirmed (robot busy cleaning), check again later.
        self._unsubs.append(async_track_time_interval(self.hass, self._async_recheck, timedelta(minutes=30)))

    async def _async_recheck(self, _now=None) -> None:
        await self._async_restore_zones()
        if self.client.server.robot_connected and self.synced is not True:
            self._push_attempts = 0
            await self.hass.async_add_executor_job(self.client.query_orders)

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        self.client.orders_listeners.clear()
        self.client.connect_listeners.clear()

    @callback
    def _async_on_connect(self) -> None:
        self._push_attempts = 0
        self.synced = None
        self._notify()
        self._unsubs.append(async_call_later(self.hass, CONNECT_DELAY, self._async_after_connect))

    async def _async_after_connect(self, _now=None) -> None:
        # Give the map a moment to arrive, then put back the walls and zones.
        self._unsubs.append(async_call_later(self.hass, ZONES_RESTORE_DELAY, self._async_restore_zones))
        await self.hass.async_add_executor_job(self._send_options)
        await self.hass.async_add_executor_job(self.client.query_orders)

    # ------------------------------------------------ emptying point
    @property
    def empty_point(self) -> list[float] | None:
        point = self._data.get("empty_point")
        return list(point) if point else None

    @property
    def empty_point_conditions(self) -> list[str]:
        return list(self._data.get("empty_point_only_when") or [])

    def trip_allowed(self) -> bool:
        """Every entity in only_when must be on (someone home, notice hours...)."""
        for entity_id in self.empty_point_conditions:
            state = self.hass.states.get(entity_id)
            if state is None or state.state not in ("on", "home"):
                return False
        return True

    @property
    def spot_half(self) -> float:
        from .client import SPOT_HALF_SIDE

        value = self._data.get("spot_half")
        return float(SPOT_HALF_SIDE if value is None else value)

    @property
    def spot_dy(self) -> float:
        from .client import SPOT_DY

        value = self._data.get("spot_dy")
        return float(SPOT_DY if value is None else value)

    async def async_set_empty_point(
        self,
        point: list[float] | None,
        only_when: list[str] | None = None,
        square_half: float | None = None,
        offset_y: float | None = None,
    ) -> None:
        self._data["empty_point"] = [round(float(point[0]), 3), round(float(point[1]), 3)] if point else None
        if only_when is not None:
            self._data["empty_point_only_when"] = list(only_when)
        if square_half is not None:
            self._data["spot_half"] = round(float(square_half), 2)
        if offset_y is not None:
            self._data["spot_dy"] = round(float(offset_y), 2)
        self.client.empty_point = self._data["empty_point"]
        self.client.spot_half = self.spot_half
        self.client.spot_dy = self.spot_dy
        await self._store.async_save(self._data)
        self._notify()

    # ------------------------------------------------ walls and zones
    @property
    def voice_mode(self) -> str | None:
        """Voice chosen for the robot's spoken messages (see local/voice.py)."""
        return self._data.get("voice_mode")

    async def async_set_voice(self, mode: str) -> None:
        from .voice import async_apply_voice

        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        await async_apply_voice(self.hass, entry, mode)
        self._data["voice_mode"] = mode
        await self._store.async_save(self._data)
        self._notify()

    async def async_set_zones(self, zones: list[dict[str, Any]]) -> None:
        """Send walls and zones to the robot and keep a copy to restore them."""
        await self.hass.async_add_executor_job(self.client.set_zones, zones)
        self._data["zones"] = {
            "map_id": self.client.map_id(),
            "list": [
                {"kind": z["kind"], "name": z.get("name", ""), "points_m": [list(p) for p in z["points_m"]]}
                for z in zones
            ],
        }
        await self._store.async_save(self._data)

    async def _async_restore_zones(self, _now=None) -> None:
        """The robot sometimes loses its walls and zones (after reconnecting):
        send the saved copy again. Sending the same list is harmless."""
        if not self.client.server.robot_connected:
            return
        saved = self._data.get("zones")
        map_id = self.client.map_id()
        if not saved:
            # First run: adopt what the robot has, if it shows any.
            current = self.client.map_attrs.get("zones") or []
            if current and map_id:
                self._data["zones"] = {
                    "map_id": map_id,
                    "list": [{"kind": z["kind"], "name": z.get("name", ""), "points_m": z["points_m"]} for z in current],
                }
                await self._store.async_save(self._data)
            return
        if not saved.get("list") or saved.get("map_id") != map_id:
            return  # nothing to restore, or another map now
        try:
            await self.hass.async_add_executor_job(self.client.set_zones, saved["list"])
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Could not restore the walls and zones: %s", exc)

    # ----------------------------------------------------- robot copy
    async def _async_on_orders(self, orders: list[dict[str, Any]]) -> None:
        if not self._data.get("initialized"):
            # First time: adopt what the robot already has (e.g. plans made with the app).
            room_count = len(self.client.room_names())
            self._data["plans"] = [from_order(order, room_count) for order in orders][:MAX_PLANS]
            self._data["initialized"] = True
            await self._store.async_save(self._data)
            _LOGGER.info("Imported %s schedules saved in the robot", len(self._data["plans"]))
            self.synced = True
            self._notify()
            return

        desired = self._desired_orders()
        robot = {signature(order) for order in orders}
        wanted = {signature(order["order"]) for order in desired}
        self.synced = robot == wanted
        walls_sig = sorted(str(w["PointList"]) for w in (desired[0]["order"]["virwallList"] if desired else []))
        if self.synced and desired and self._data.get("orders_walls") != walls_sig:
            # Same schedules, but the walls and zones changed (or were never
            # sent with them): write the schedules again so they carry them.
            self._data["orders_walls"] = walls_sig
            await self._store.async_save(self._data)
            await self.hass.async_add_executor_job(self._push, desired, [])
            return
        self._notify()
        if self.synced:
            self._push_attempts = 0
            return
        if self._push_attempts >= MAX_PUSH_ATTEMPTS:
            _LOGGER.warning("The robot did not keep the schedules after %s attempts", MAX_PUSH_ATTEMPTS)
            return
        self._push_attempts += 1
        keep = {int(order["order"]["orderid"]) for order in desired}
        stale = [int(order.get("orderid") or 0) for order in orders if int(order.get("orderid") or 0) not in keep]
        await self.hass.async_add_executor_job(self._push, desired, stale)

    def _desired_orders(self) -> list[dict[str, Any]]:
        names = self.client.room_names()
        map_id = self.client.map_id()
        walls = self.client.zone_items()
        return [to_order(plan, map_id, names, walls) for plan in self._data["plans"]]

    def _push(self, desired: list[dict[str, Any]], stale: list[int]) -> None:
        for order_id in stale:
            self.client.delete_order(order_id)
        for order in desired:
            self.client.write_order(order)
        _LOGGER.debug("Wrote %s schedules to the robot, removed %s", len(desired), len(stale))
        self.hass.add_job(self._schedule_verify)

    @callback
    def _schedule_verify(self) -> None:
        self._unsubs.append(async_call_later(self.hass, VERIFY_DELAY, self._async_verify))

    async def _async_verify(self, _now=None) -> None:
        await self.hass.async_add_executor_job(self.client.query_orders)

    # -------------------------------------------------------- changes
    async def async_set_plans(self, plans: list[dict[str, Any]]) -> None:
        names = self.client.room_names()
        normalized = [normalize_plan(plan, names) for plan in plans][:MAX_PLANS]
        ids = [plan["orderid"] for plan in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("Two schedules have the same id")
        self._data["plans"] = normalized
        self._data["initialized"] = True
        await self._store.async_save(self._data)
        self.synced = False
        self._push_attempts = 0
        self._notify()
        if self.client.server.robot_connected:
            # Ask what the robot has first, so removed plans are deleted there too.
            await self.hass.async_add_executor_job(self.client.query_orders)

    async def async_set_options(self, **changes: Any) -> None:
        options = self.options
        options.update({k: v for k, v in changes.items() if v is not None})
        self._data["options"] = options
        # Only options the user set here are pushed to the robot; until then the
        # robot keeps whatever it already had.
        self._data["options_set"] = True
        await self._store.async_save(self._data)
        self._notify()
        if self.client.server.robot_connected:
            await self.hass.async_add_executor_job(self._send_options)

    def _send_options(self) -> None:
        if not self.client.server.robot_connected or not self._data.get("options_set"):
            return
        options = self.options
        self.client.set_option(3, 1 if options["twice"] else 0)
        self.client.set_option(5, 1 if options["carpet_turbo"] else 0)
        self.client.set_quiet(bool(options["quiet"]), _minutes(options["quiet_start"]), _minutes(options["quiet_end"]))

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, self.signal)
