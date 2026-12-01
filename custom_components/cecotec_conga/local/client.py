"""Conga client for local mode.

It keeps the public interface of the cloud client (`conga.Conga`), so the
entities do not need to know which mode is in use: only the transport changes.
Commands go straight to the robot through the local cloud server instead of
through the Cecotec servers.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..conga import (
    METHOD_GET_STATUS,
    Conga,
    CongaError,
    Device,
    _device_ctrl_data,
)
from .mapimage import render_png
from .server import LocalCloudServer

_LOGGER = logging.getLogger(__name__)

STATUS_POLL_SECONDS = 10
# The robot map comes mirrored compared to the house: flip it horizontally.
MAP_VIEW = {"rot": 0, "flip": 1}


class CongaLocal(Conga):
    def __init__(self, server: LocalCloudServer, name: str = "Conga", sn: str | None = None) -> None:
        super().__init__("", "")
        self._server = server
        self._name = name
        # Keep the serial the entities were created with (also when an entry
        # moves from cloud to local), so entity IDs and history stay the same.
        self._fixed_sn = sn
        self._status_lock = threading.Lock()
        self._last_poll = 0.0
        self._map: dict[str, Any] | None = None
        self._map_version = 0
        self._png: tuple[int, bytes] | None = None
        self._map_attrs: dict[str, Any] = {}
        # Walls and zones as last confirmed by the robot (or just sent to it).
        # Some map frames come without them, so an empty list in one frame
        # does not mean they were deleted.
        self._zones: list[dict[str, Any]] | None = None
        self._zones_map_id: int | None = None
        self._zone_names: dict[str, str] = {}
        self._zones_hold_until = 0.0
        server.on_status = self._on_status
        server.on_map = self._on_map
        server.on_ack = self._on_ack
        self.robot_orders: list[dict[str, Any]] | None = None  # None = not read yet
        self.orders_listeners: list = []
        self.connect_listeners: list = []
        server.on_connect = self._on_connect

    # --------------------------------------------------------- identity
    @property
    def server(self) -> LocalCloudServer:
        return self._server

    def _device(self) -> Device:
        ident = self._server.identity
        did = int(ident.get("did") or 0)
        sn = str(self._fixed_sn or ident.get("sn") or did)
        raw = {"status": 1 if self._server.robot_connected else 0, "sn": sn}
        return Device(robot_id=did, sn=sn, name=self._name, raw=raw)

    def list_vacuums(self) -> list[dict[str, Any]]:
        device = self._device()
        self._devices = [device]
        return [device.as_ha_device()]

    def _device_for_sn(self, sn: str) -> Device:
        return self._device()

    def _device_for_robot_id(self, robot_id: int) -> Device | None:
        return self._device()

    # -------------------------------------------------------- transport
    def _ensure_logged_in(self) -> None:
        return

    def _transmit(self, content: dict[str, Any]) -> dict[str, Any]:
        data = content.get("data") or {}
        if not self._server.send(data):
            raise CongaError("The robot is not connected to the local cloud")
        return {}

    def close(self) -> None:
        self._server.stop()

    # ----------------------------------------------------------- status
    def _on_status(self, data: dict[str, Any]) -> None:
        with self._status_lock:
            merged = self._merge_with_last_status(data)
            self._last_live_status = time.time()
            self._shadow = self._normalize_status(merged, self._device())
            self._last_shadow_update = time.time()

    def update_shadows(self, sn: str) -> dict[str, Any]:
        now = time.time()
        if self._server.robot_connected and now - self._last_poll > STATUS_POLL_SECONDS:
            self._last_poll = now
            self._server.send(_device_ctrl_data(METHOD_GET_STATUS, -1, -1))
        with self._status_lock:
            if not self._shadow:
                self._shadow = self._normalize_status({}, self._device())
            # Connection follows the local socket, not a cloud snapshot.
            self._shadow["connected"] = self._server.robot_connected
            self._refresh_known_plans()
            return self._shadow

    def is_available(self) -> bool:
        return self._server.robot_connected and bool(self._shadow)

    # ------------------------------------------------- robot replies
    def _on_connect(self) -> None:
        self.robot_orders = None
        for listener in list(self.connect_listeners):
            listener()

    def _on_ack(self, data: dict[str, Any]) -> None:
        if data.get("control") == "getOrder6090":
            orders = data.get("orders")
            if isinstance(orders, list):
                self.robot_orders = orders
                for listener in list(self.orders_listeners):
                    listener(orders)

    # ------------------------------------------- schedules and options
    def query_orders(self) -> None:
        userid = int(self._server.identity.get("userid") or self._server.identity.get("did") or 0)
        self._server.send({"control": "getOrder6090", "userid": userid})

    def write_order(self, order: dict[str, Any]) -> bool:
        return self._server.send(order)

    def delete_order(self, order_id: int) -> bool:
        return self._server.send({"control": "deleteOrder6090", "orderid": int(order_id)})

    def map_id(self) -> int:
        return int(
            self._server.identity.get("map_head_id")
            or (self._map or {}).get("map_head_id")
            or self._shadow.get("mapHeadId")
            or 0
        )

    def room_names(self) -> dict[int, str]:
        return {
            int(room["id"]): str(room["name"])
            for room in (self._map or {}).get("rooms") or []
            if room.get("named") and isinstance(room.get("id"), int)
        }

    def clean_rooms(self, room_ids: list[int], twice: bool = False) -> None:
        if not room_ids:
            raise CongaError("No rooms selected")
        if not self._server.send(
            {"control": "setRoomClean", "ctrlValue": 1, "roomsID": [int(r) for r in room_ids], "clean_type": 1 if twice else 0}
        ):
            raise CongaError("The robot is not connected to the local cloud")
        self._last_shadow_update = 0.0

    def set_option(self, ctrltype: int, value: int) -> None:
        """set_preference: 3 = clean twice, 5 = carpet turbo."""
        if not self._server.send({"control": "set_preference", "ctrltype": int(ctrltype), "value": int(value)}):
            raise CongaError("The robot is not connected to the local cloud")

    def set_quiet(self, enabled: bool, begin_min: int, end_min: int) -> None:
        if not self._server.send(
            {
                "control": "set_quiet",
                "quiet_count": 1,
                "quiet_list": [
                    {"quietID": 0, "is_open": 1 if enabled else 0, "begin_time": int(begin_min), "end_time": int(end_min)}
                ],
            }
        ):
            raise CongaError("The robot is not connected to the local cloud")

    # -------------------------------------------------------------- map
    def _on_map(self, decoded: dict[str, Any]) -> None:
        self._map = decoded
        self._map_version += 1
        zones = [
            self._zone_out(z)
            for z in decoded.get("stored_zones") or []
            if z.get("kind") in ("nogo", "nomop") and z.get("points_m")
        ]
        map_id = self.map_id()
        if time.monotonic() < self._zones_hold_until and map_id == self._zones_map_id:
            # A frame requested before the last change can still be on its way.
            return
        if zones or self._zones is None or map_id != self._zones_map_id:
            self._zones = zones
            self._zones_map_id = map_id
        # Room names and ids come from the robot's own map in local mode.
        rooms = {
            str(room["name"]): int(room["id"])
            for room in decoded.get("rooms") or []
            if room.get("named") and isinstance(room.get("id"), int)
        }
        if rooms:
            self._rooms = rooms

    @property
    def map_version(self) -> int:
        return self._map_version

    def request_map(self) -> None:
        self._server.request_map()

    def map_rooms(self) -> list[dict[str, Any]]:
        return list((self._map or {}).get("rooms") or [])

    def get_map_png(self) -> bytes | None:
        """PNG of the last map with the robot position; cached per map frame."""
        decoded = self._map
        if decoded is None:
            return None
        version = self._map_version
        if self._png is not None and self._png[0] == version:
            return self._png[1]
        try:
            png, attrs = render_png(decoded, view=MAP_VIEW, live=True)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Map render failed: %s", exc)
            return self._png[1] if self._png else None
        self._png = (version, png)
        # What a dashboard needs to turn taps on the image into robot metres.
        self._map_attrs = {
            "calibration_points": attrs.get("calibration_points"),
            "width": attrs.get("width"),
            "height": attrs.get("height"),
            "rooms": [
                {"id": r["id"], "name": r["name"], "material": r.get("material"), "type": r.get("type")}
                for r in decoded.get("rooms") or []
                if r.get("named")
            ],
        }
        return png

    @property
    def map_attrs(self) -> dict[str, Any]:
        if not self._map_attrs:
            return {}
        return {**self._map_attrs, "zones": list(self._zones or [])}

    @staticmethod
    def _zone_key(points: list) -> str:
        return ";".join(f"{float(x):.2f},{float(y):.2f}" for x, y in points)

    def _zone_out(self, zone: dict[str, Any]) -> dict[str, Any]:
        points = [[round(float(x), 3), round(float(y), 3)] for x, y in zone["points_m"]]
        kind = "nomop" if zone.get("kind") == "nomop" else "nogo"
        name = zone.get("name") or self._zone_names.get(self._zone_key(points), "")
        return {"kind": kind, "type": 301 if kind == "nomop" else 200, "name": name, "points_m": points}

    # ------------------------------------------------- zones and rooms
    def _send(self, control: dict[str, Any]) -> None:
        if not self._server.send(control):
            raise CongaError("The robot is not connected to the local cloud")

    def set_zones(self, zones: list[dict[str, Any]]) -> None:
        """Replace every virtual wall and no-go / no-mop zone (set_virwall)."""
        items = []
        for index, zone in enumerate(zones):
            points = [(round(float(x), 3), round(float(y), 3)) for x, y in zone["points_m"]]
            items.append(
                {
                    "PointList": [{"PointX": str(x), "PointY": str(y)} for x, y in points],
                    "Type": 301 if zone.get("kind") == "nomop" else 200,
                    "name": str(zone.get("name") or ""),
                    "Count": len(points),
                    "ID": index + 1,
                    "area_type": 2,
                }
            )
        command = {
            "control": "set_virwall",
            "VirwallCount": len(items),
            "clean_plan_id": 0,
            "virwallList": items,
            "map_head_id": self.map_id(),
            "area_type": 2,
        }
        self._send(command)
        if not items:
            # The 4690 answers OK to an empty list but often keeps the old
            # walls; a second identical command does clear them.
            time.sleep(2)
            self._send(command)
        # The robot does not keep the names: remember them here.
        for zone in zones:
            if zone.get("name"):
                self._zone_names[self._zone_key(zone["points_m"])] = str(zone["name"])
        self._zones = [self._zone_out(z) for z in zones]
        self._zones_map_id = self.map_id()
        self._zones_hold_until = time.monotonic() + 4
        self._server.request_map()
        # Ask again once the hold is over, so the list shown is the robot's own.
        timer = threading.Timer(5, self._server.request_map)
        timer.daemon = True
        timer.start()

    def update_rooms(self, changes: dict[int, dict[str, Any]]) -> None:
        """Rename rooms or change their floor type (setPlanData6090 takes the full list)."""
        info = []
        for room in (self._map or {}).get("rooms") or []:
            if not room.get("named"):
                continue
            change = changes.get(int(room["id"]), {})
            info.append(
                {
                    "roomID": int(room["id"]),
                    "roomName": str(change.get("name") or room["name"]),
                    "roomTypeId": int(room.get("type") or 0),
                    "roomMaterialId": int(change.get("material") or room.get("material") or 1),
                    "cleanStatus": 0,
                }
            )
        if not info:
            raise CongaError("The map is not loaded yet")
        self._send({"control": "setPlanData6090", "mapid": self.map_id(), "mapName": (self._map or {}).get("name") or "Interior", "roomInfo": info})
        self._server.request_map()

    def merge_rooms(self, room_ids: list[int]) -> None:
        self._send({"control": "mergeRoom", "mapId": self.map_id(), "roomsId": [int(r) for r in room_ids]})
        self._server.request_map()

    def split_room(self, room_id: int, start: list[float], end: list[float]) -> None:
        self._send(
            {
                "control": "splitRoom",
                "mapId": self.map_id(),
                "roomId": int(room_id),
                "startX": float(start[0]),
                "startY": float(start[1]),
                "endX": float(end[0]),
                "endY": float(end[1]),
            }
        )
        self._server.request_map()
