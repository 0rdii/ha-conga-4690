"""Map of the robot (local mode only)."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .utils import build_device_info

MAP_CHECK_INTERVAL = timedelta(seconds=5)
MAP_REQUEST_INTERVAL = timedelta(minutes=5)


async def async_setup_entry(hass: HomeAssistant, config_entry, async_add_entities):
    conga_data = hass.data[DOMAIN][config_entry.entry_id]
    client = conga_data["controller"]
    if not hasattr(client, "get_map_png"):
        return
    async_add_entities(
        CongaMapImage(hass, client, device["sn"], device.get("note_name") or "Conga")
        for device in conga_data["devices"]
    )


class CongaMapImage(ImageEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "map"
    _attr_content_type = "image/png"

    def __init__(self, hass, client, sn: str, name: str) -> None:
        super().__init__(hass)
        self._client = client
        self._attr_unique_id = f"{sn}_map"
        self._attr_device_info = build_device_info(name, sn)
        self._seen_version = -1
        self._last_request: datetime | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_interval(self.hass, self._async_check, MAP_CHECK_INTERVAL))

    @property
    def available(self) -> bool:
        return self._client.map_version > 0

    @property
    def extra_state_attributes(self):
        return dict(self._client.map_attrs)

    async def _async_check(self, _now=None) -> None:
        version = self._client.map_version
        if version != self._seen_version:
            self._seen_version = version
            # Render now so the attributes (calibration, rooms, zones) follow the map.
            await self.hass.async_add_executor_job(self._client.get_map_png)
            self._attr_image_last_updated = dt_util.utcnow()
            self.async_write_ha_state()
        now = dt_util.utcnow()
        # The robot sends the map while cleaning; ask for it from time to time
        # so it is there after a restart even if the robot stays docked.
        if self._last_request is None or now - self._last_request > MAP_REQUEST_INTERVAL:
            self._last_request = now
            await self.hass.async_add_executor_job(self._client.request_map)

    async def async_image(self) -> bytes | None:
        return await self.hass.async_add_executor_job(self._client.get_map_png)
