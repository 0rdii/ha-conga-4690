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
from typing import Any, Callable

from ..conga import (
    METHOD_GET_STATUS,
    Conga,
    CongaError,
    Device,
    _device_ctrl_data,
)
from .mapdecode import CLEANED_OFFSET
from .mapimage import render_png
from .server import LocalCloudServer

_LOGGER = logging.getLogger(__name__)

ZONES_MIN_GAP = 5.0  # seconds between two set_virwall
ZONES_SETTLE = 8.0  # map frames older than this after a change are ignored (they lag)
ZONES_MAX_TRIES = 3
MAPPING_SAVE_WINDOW = 4 * 3600  # a new map reported this long after "map again" is kept
NEW_ROOM_WINDOW = 120
FAULT_GO_HOME = 2102  # finished, heading to the base
FAULT_CHARGING = 2103
FAULT_CHARGE_DONE = 2105
PARK_WINDOW = 15 * 60  # seconds a trip to a point may take
UNDOCK_DELAY = 8
WAIT_MAX_SECONDS = 3 * 3600  # waiting at the emptying point at most this long
WAIT_MIN_BATTERY = 20
ARRIVE_RADIUS = 0.3  # metres from the point that count as arrived
TRIP_POLL_SECONDS = 2
NAV_WORK_MODE = 7  # or until the battery drops to this (%)  # seconds from "start" until the robot is off the base
# The robot only keeps out of areas: a two-point "wall" is stored but has no
# area, so it is ignored while cleaning. A wall is sent as a thin no-go strip.
WALL_HALF_WIDTH = 0.05  # metres each side of the line (10 cm strip = two map cells)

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
        # What we asked the robot to store, until a map frame confirms it.
        self._zones_wanted: list[dict[str, Any]] | None = None
        self._zones_tries = 0
        self._zones_last_sent = 0.0
        self._zones_lock = threading.RLock()
        self._pending_room_name: dict[str, Any] | None = None
        self._mapping_started = 0.0
        self._mapping_replace = 0
        self._last_save_sent = 0.0
        # Going to a point and staying there (the robot heads home on arrival).
        self.empty_point: list[float] | None = None
        self.bin_full: Callable[[], bool] = lambda: False
        # Extra conditions for the automatic trip (someone home, notice hours...).
        self.trip_allowed: Callable[[], bool] = lambda: True
        self._parked_since = 0.0
        self._park: dict[str, Any] | None = None
        self.parked = False
        self._last_fault = 0
        self._bin_trip_done = False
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
        try:
            self._watch_trip(data)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Error following the trip to the emptying point")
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
            if self._park and self._park.get("sent"):
                return {**self._shadow, "mode": "goto"}
            if self.parked:
                self._check_wait(self._shadow)
            if self.parked:
                return {**self._shadow, "mode": "waiting"}
            return self._shadow

    def is_available(self) -> bool:
        return self._server.robot_connected and bool(self._shadow)

    # ------------------------------------------------- robot replies
    def _on_connect(self) -> None:
        self.robot_orders = None
        for listener in list(self.connect_listeners):
            listener()

    def _on_ack(self, data: dict[str, Any]) -> None:
        if data.get("control") == "noticeSaveMap":
            self._on_new_map_notice(data)
            return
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
        self._zones_from_frame(zones)
        self._name_new_room(decoded)
        self._check_arrival(decoded.get("robot_world"))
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
        neighbors = self._room_neighbors(decoded)
        # What a dashboard needs to turn taps on the image into robot metres.
        self._map_attrs = {
            "calibration_points": attrs.get("calibration_points"),
            "width": attrs.get("width"),
            "height": attrs.get("height"),
            "rooms": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "named": bool(r.get("named")),
                    "material": r.get("material"),
                    "type": r.get("type"),
                    "neighbors": neighbors.get(r["id"], []),
                }
                for r in self._real_rooms(decoded)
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
        if len(points) == 2:
            points = self._wall_strip(points[0], points[1])
        name = zone.get("name") or self._zone_names.get(self._zone_key(points), "")
        wall = kind == "nogo" and (str(name).lower().startswith("pared") or self._is_strip(points))
        return {"kind": kind, "type": 301 if kind == "nomop" else 200, "name": name, "points_m": points, "wall": wall}

    @staticmethod
    def _wall_strip(p: list[float], q: list[float]) -> list[list[float]]:
        """Thin rectangle around the segment p-q (also a little past its ends)."""
        import math

        dx, dy = q[0] - p[0], q[1] - p[1]
        length = math.hypot(dx, dy) or 1e-6
        ux, uy = dx / length, dy / length
        nx, ny = -uy * WALL_HALF_WIDTH, ux * WALL_HALF_WIDTH
        a = (p[0] - ux * WALL_HALF_WIDTH, p[1] - uy * WALL_HALF_WIDTH)
        b = (q[0] + ux * WALL_HALF_WIDTH, q[1] + uy * WALL_HALF_WIDTH)
        corners = [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]
        return [[round(x, 3), round(y, 3)] for x, y in corners]

    @staticmethod
    def _is_strip(points: list[list[float]]) -> bool:
        import math

        if len(points) != 4:
            return False
        sides = [math.dist(points[i], points[(i + 1) % 4]) for i in range(4)]
        short, long_ = min(sides), max(sides)
        return short <= 0.2 and long_ >= 3 * short

    # ------------------------------------------------- zones and rooms
    def _send(self, control: dict[str, Any]) -> None:
        if not self._server.send(control):
            raise CongaError("The robot is not connected to the local cloud")

    def set_zones(self, zones: list[dict[str, Any]]) -> None:
        """Replace every virtual wall and no-go / no-mop zone (set_virwall).

        The robot answers OK to every set_virwall but drops one that comes
        too soon after the previous, so the list is checked against the next
        map frames and sent again when it did not stick.
        """
        if not self._server.robot_connected:
            raise CongaError("The robot is not connected to the local cloud")
        # The robot does not keep the names: remember them here.
        wanted = [self._zone_out(z) for z in zones]
        for zone, out in zip(zones, wanted):
            if zone.get("name"):
                self._zone_names[self._zone_key(out["points_m"])] = str(zone["name"])
        with self._zones_lock:
            self._zones_wanted = wanted
            self._zones_tries = 0
            self._zones = [dict(z) for z in wanted]
            self._zones_map_id = self.map_id()
        self._push_zones()

    def _push_zones(self) -> None:
        with self._zones_lock:
            wanted = self._zones_wanted
            if wanted is None:
                return
            wait = self._zones_last_sent + ZONES_MIN_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._zones_tries += 1
            items = [
                {
                    "PointList": [{"PointX": str(x), "PointY": str(y)} for x, y in zone["points_m"]],
                    "Type": zone["type"],
                    "name": zone["name"],
                    "Count": len(zone["points_m"]),
                    "ID": index + 1,
                    "area_type": 2,
                }
                for index, zone in enumerate(wanted)
            ]
            self._send(
                {
                    "control": "set_virwall",
                    "VirwallCount": len(items),
                    "clean_plan_id": 0,
                    "virwallList": items,
                    "map_head_id": self.map_id(),
                    "area_type": 2,
                }
            )
            self._zones_last_sent = time.monotonic()
            self._zones_hold_until = self._zones_last_sent + ZONES_SETTLE
        # Read the map back once the robot has had time to store the list.
        timer = threading.Timer(ZONES_SETTLE + 0.5, self._server.request_map)
        timer.daemon = True
        timer.start()

    def _zones_from_frame(self, zones: list[dict[str, Any]]) -> None:
        resend = False
        with self._zones_lock:
            map_id = self.map_id()
            if map_id != self._zones_map_id:
                # Another map: start from what the robot has there.
                self._zones_wanted = None
                self._zones = zones
                self._zones_map_id = map_id
                return
            if time.monotonic() < self._zones_hold_until:
                return  # frame asked for before the last change
            wanted = self._zones_wanted
            if wanted is None:
                # Some frames come without the walls: an empty list there
                # does not mean they were deleted.
                if zones or self._zones is None:
                    self._zones = zones
                return
            if not zones and wanted:
                return  # frame without walls: wait for a full one
            if self._zones_sig(zones) == self._zones_sig(wanted):
                self._zones_wanted = None
                self._zones = zones
                return
            if self._zones_tries >= ZONES_MAX_TRIES:
                _LOGGER.warning("The robot did not keep the walls and zones after %s tries", self._zones_tries)
                self._zones_wanted = None
                self._zones = zones
                return
            _LOGGER.debug("Robot has %s walls/zones, %s wanted; sending them again", len(zones), len(wanted))
            resend = True
        if resend:
            timer = threading.Timer(0, self._resend_zones)
            timer.daemon = True
            timer.start()

    def _resend_zones(self) -> None:
        try:
            self._push_zones()
        except CongaError as exc:
            _LOGGER.debug("Could not send the walls again: %s", exc)

    @classmethod
    def _zones_sig(cls, zones: list[dict[str, Any]]) -> list[str]:
        return sorted(f"{z['type']}|{cls._zone_key(z['points_m'])}" for z in zones)

    def update_rooms(self, changes: dict[int, dict[str, Any]]) -> None:
        """Rename rooms or change their floor type (setPlanData6090 takes the full list)."""
        info = []
        for room in self._real_rooms(self._map or {}):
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

    def split_room(self, room_id: int, start: list[float], end: list[float], name: str | None = None) -> None:
        if name:
            self._pending_room_name = {
                "before": {int(r["id"]) for r in self._real_rooms(self._map or {})},
                "name": str(name),
                "until": time.monotonic() + NEW_ROOM_WINDOW,
            }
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

    def delete_room(self, room_id: int, into_id: int) -> None:
        """The robot has no "delete room": its floor joins a neighbouring room."""
        self.merge_rooms([int(into_id), int(room_id)])

    def delete_map(self) -> None:
        """Delete the robot's current map (selectMapPlan type 2)."""
        map_id = self.map_id()
        if not map_id:
            raise CongaError("The robot has no map to delete")
        self._send({"control": "selectMapPlan", "mapid": map_id, "planid": 0, "type": 2})
        with self._zones_lock:
            self._zones = []
            self._zones_wanted = None
        self._server.request_map()

    def start_mapping(self) -> None:
        """Explore the house and build a new map (set_mode type 7).

        When the robot finishes it asks whether to keep the new map
        (noticeSaveMap); because this run was asked for, it is kept and
        replaces the current one.
        """
        self._mapping_replace = self.map_id()
        self._mapping_started = time.monotonic()
        self._send({"control": "set_mode", "mapid": 0, "type": 7, "value": 1})

    def _on_new_map_notice(self, data: dict[str, Any]) -> None:
        now = time.monotonic()
        if not self._mapping_started or now - self._mapping_started > MAPPING_SAVE_WINDOW:
            # A temporary map after the robot got lost: leave it to the robot.
            _LOGGER.debug("Robot reports an unsaved map (%s); not asked for, ignored", data.get("mapType"))
            return
        if now - self._last_save_sent < 20:
            return  # the robot repeats the notice every few seconds
        self._last_save_sent = now
        _LOGGER.info("Saving the new map the robot just built")
        self._server.send({"control": "setSaveMap", "replaceMapId": int(self._mapping_replace or 0), "isSave": 1})
        self._mapping_started = 0.0
        self._server.request_map()

    # ------------------------------------------------------------ rooms
    @staticmethod
    def _real_rooms(decoded: dict[str, Any]) -> list[dict[str, Any]]:
        """Rooms of the map, also new ones without a name yet (not the cleaned-area segments)."""
        return [r for r in decoded.get("rooms") or [] if r.get("named") or int(r["id"]) < CLEANED_OFFSET]

    @staticmethod
    def _room_neighbors(decoded: dict[str, Any]) -> dict[int, list[int]]:
        """Rooms that touch each other (merge needs neighbours), from the room grid."""
        try:
            import base64

            cells = base64.b64decode(decoded.get("cells_b64") or "")
            w, h = int(decoded["bbox"][2]), int(decoded["bbox"][3])
        except Exception:  # noqa: BLE001
            return {}
        if len(cells) < w * h:
            return {}

        def room(v: int) -> int:
            if v in (0, 1, 255):
                return 0
            return v - CLEANED_OFFSET if v >= CLEANED_OFFSET and v - CLEANED_OFFSET > 0 else v

        pairs: set[tuple[int, int]] = set()
        reach = 3  # cells: a thin door frame or wall line between two rooms
        for y in range(0, h):
            row = y * w
            for x in range(0, w):
                a = room(cells[row + x])
                if not a:
                    continue
                for dx, dy in ((reach, 0), (0, reach), (1, 0), (0, 1)):
                    nx, ny = x + dx, y + dy
                    if nx >= w or ny >= h:
                        continue
                    b = room(cells[ny * w + nx])
                    if b and b != a:
                        pairs.add((min(a, b), max(a, b)))
        result: dict[int, list[int]] = {}
        for a, b in pairs:
            result.setdefault(a, []).append(b)
            result.setdefault(b, []).append(a)
        return {k: sorted(v) for k, v in result.items()}

    def _name_new_room(self, decoded: dict[str, Any]) -> None:
        pending = self._pending_room_name
        if not pending:
            return
        if time.monotonic() > pending["until"]:
            self._pending_room_name = None
            return
        new = sorted(int(r["id"]) for r in self._real_rooms(decoded) if int(r["id"]) not in pending["before"])
        if not new:
            return
        self._pending_room_name = None
        timer = threading.Timer(1, self._rename_quietly, args=(new[0], pending["name"]))
        timer.daemon = True
        timer.start()

    def _rename_quietly(self, room_id: int, name: str) -> None:
        try:
            self.update_rooms({room_id: {"name": name}})
        except CongaError as exc:
            _LOGGER.debug("Could not name the new room: %s", exc)

    def go_to_point(self, x: float, y: float, as_text: bool = False, ctrl_value: int = 1) -> None:
        """Send the robot to a point of the map (set_navigation)."""
        px: Any = f"{float(x):.3f}" if as_text else round(float(x), 3)
        py: Any = f"{float(y):.3f}" if as_text else round(float(y), 3)
        self._send({"control": "set_navigation", "mapid": self.map_id(), "ctrl_value": int(ctrl_value), "point_x": px, "point_y": py})

    # ------------------------------------------------- going to a point
    def go_to_point(self, x: float, y: float) -> None:
        """Send the robot to a point of the map and keep it there.

        The robot refuses set_navigation while charging, so it first leaves the
        base (start) and gets the point a few seconds later. When it arrives it
        starts heading home (fault 2102): that is cancelled, so it waits there.
        """
        if not self._server.robot_connected:
            raise CongaError("The robot is not connected to the local cloud")
        self._park = {"x": float(x), "y": float(y), "until": time.monotonic() + PARK_WINDOW, "sent": 0.0}
        self.parked = False
        if self._last_fault in (FAULT_CHARGING, FAULT_CHARGE_DONE):
            self._send({"control": "set_mode", "mapid": 0, "type": 0, "value": 1})
            timer = threading.Timer(UNDOCK_DELAY, self._send_navigation)
            timer.daemon = True
            timer.start()
        else:
            self._send_navigation()

    def go_to_empty_point(self) -> None:
        if not self.empty_point:
            raise CongaError("No emptying point set")
        self.go_to_point(*self.empty_point)

    def release(self) -> None:
        """Back to the base after waiting at a point."""
        self._park = None
        if self.parked:
            self.parked = False
            self._send({"control": "set_mode", "mapid": 0, "type": 3, "value": 1})

    def _send_navigation(self) -> None:
        park = self._park
        if not park:
            return
        park["sent"] = time.monotonic()
        threading.Thread(target=self._follow_trip, args=(park,), daemon=True).start()
        self._send(
            {
                "control": "set_navigation",
                "mapid": self.map_id(),
                "ctrl_value": 1,
                "point_x": round(park["x"], 3),
                "point_y": round(park["y"], 3),
            }
        )

    def _watch_trip(self, data: dict[str, Any]) -> None:
        raw = data.get("faultCode", data.get("fault"))
        if raw is None:
            return
        try:
            fault = int(raw)
        except (TypeError, ValueError):
            return
        now = time.monotonic()
        park = self._park
        # Arrived: in navigation mode (7) the robot starts cleaning a square
        # around the point, and cleanTime / cleanSize begin to count. Stop it.
        if park and park.get("sent") and now - park["sent"] > 3 and _int(data.get("workMode")) == NAV_WORK_MODE:
            if _int(data.get("cleanTime")) > 0 or _int(data.get("cleanSize")) > 0:
                _LOGGER.info("Robot at the point (it started its cleaning square): stopping it there")
                self._park = None
                self.parked = True
                self._parked_since = now
                self._last_fault = fault
                self._server.send({"control": "set_mode", "mapid": 0, "type": 4, "value": 2})
                return
        previous, self._last_fault = self._last_fault, fault
        if fault == previous:
            return
        park = self._park
        if park and now > park["until"]:
            self._park = park = None
        if fault == FAULT_GO_HOME:
            if park and park["sent"] and now - park["sent"] > 2:
                # Arrived (or gave up): stay here instead of going home.
                _LOGGER.info("Robot reached the point; waiting there")
                self._park = None
                self.parked = True
                self._parked_since = now
                self._server.send({"control": "set_mode", "mapid": 0, "type": 3, "value": 0})
                return
            if not park and not self._bin_trip_done and self.empty_point and self.bin_full() and self.trip_allowed():
                # Cleaning finished with a full dust bin: go to the emptying point.
                _LOGGER.info("Dust bin full: going to the emptying point instead of the base")
                self._bin_trip_done = True
                self.go_to_point(*self.empty_point)
                return
        if fault in (FAULT_CHARGING, FAULT_CHARGE_DONE):
            self.parked = False
            self._bin_trip_done = False

    def _check_wait(self, shadow: dict[str, Any]) -> None:
        """Do not let the robot run flat waiting: back to the base after a while or on low battery."""
        battery = int(shadow.get("battery") or 0)
        waited = time.monotonic() - self._parked_since
        if (battery and battery <= WAIT_MIN_BATTERY) or waited > WAIT_MAX_SECONDS:
            _LOGGER.info("Stopped waiting at the emptying point (battery %s%%, %d min): back to the base", battery, waited // 60)
            self.parked = False
            self._send({"control": "set_mode", "mapid": 0, "type": 3, "value": 1})

    def _follow_trip(self, park: dict[str, Any]) -> None:
        """Ask for the map often during the trip, to see where the robot is."""
        while self._park is park and time.monotonic() < park["until"]:
            time.sleep(TRIP_POLL_SECONDS)
            if self._park is park and self._server.robot_connected:
                self._server.request_map()

    def _check_arrival(self, pos: dict[str, Any] | None) -> None:
        """On arrival the robot cleans a square around the point (spot mode);
        stop it as soon as it is there, so it just waits."""
        park = self._park
        if park and park.get("sent"):
            _LOGGER.debug("Trip: robot at %s, target (%.2f, %.2f)", pos, park["x"], park["y"])
        if not park or not park.get("sent") or not pos or pos.get("x") is None:
            return
        if time.monotonic() - park["sent"] < 3:
            return
        dist = ((float(pos["x"]) - park["x"]) ** 2 + (float(pos["y"]) - park["y"]) ** 2) ** 0.5
        if dist > ARRIVE_RADIUS:
            return
        _LOGGER.info("Robot at the point (%.2f m away): stopping it there", dist)
        self._park = None
        self.parked = True
        self._parked_since = time.monotonic()
        self._server.send({"control": "set_mode", "mapid": 0, "type": 4, "value": 2})


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
