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
        server.on_status = self._on_status
        server.on_map = self._on_map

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

    # -------------------------------------------------------------- map
    def _on_map(self, decoded: dict[str, Any]) -> None:
        self._map = decoded
        self._map_version += 1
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
            png, _attrs = render_png(decoded, view=MAP_VIEW, live=True)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Map render failed: %s", exc)
            return self._png[1] if self._png else None
        self._png = (version, png)
        return png
