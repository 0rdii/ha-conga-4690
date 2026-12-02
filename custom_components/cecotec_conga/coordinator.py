"""One place that keeps the robot state fresh for every entity."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .conga import Conga

_LOGGER = logging.getLogger(__name__)

# Status is pushed by the robot as it changes; this is only a safety net.
UPDATE_INTERVAL = timedelta(seconds=30)


class CongaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Feeds the entities from the robot's state held in memory.

    The robot reports its status to Home Assistant's local cloud server; every
    report triggers an update here, so entities do not poll on their own.
    """

    def __init__(self, hass: HomeAssistant, client: Conga, sn: str) -> None:
        super().__init__(hass, _LOGGER, name="Cecotec Conga", update_interval=UPDATE_INTERVAL)
        self.client = client
        self.sn = sn

    async def _async_update_data(self) -> dict[str, Any]:
        return await self.hass.async_add_executor_job(self.client.update_shadows, self.sn)

    @callback
    def async_status_pushed(self) -> None:
        """Called (in the event loop) when the robot reports a new status."""
        self.async_set_updated_data(self.client.get_status())
