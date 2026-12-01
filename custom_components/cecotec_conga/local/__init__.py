"""Local mode: the robot talks to Home Assistant instead of the Cecotec cloud."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady

from ..const import (
    CONF_DEVICES,
    CONF_HOST,
    CONF_IDENTITY,
    CONF_SERVER_IP,
    CONF_SSH_PASSWORD,
)
from .certs import ensure_certificate
from .client import CongaLocal
from .robot_ssh import RobotSSH, RobotSSHError
from .server import LocalCloudServer

_LOGGER = logging.getLogger(__name__)


async def async_create_local_client(hass: HomeAssistant, entry: ConfigEntry) -> CongaLocal:
    cert_path, key_path = await hass.async_add_executor_job(
        ensure_certificate, hass.config.path(".storage", "cecotec_conga")
    )

    @callback
    def _save_identity(identity: dict[str, Any]) -> None:
        if entry.data.get(CONF_IDENTITY) != identity:
            hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_IDENTITY: identity})

    server = LocalCloudServer(
        cert_path,
        key_path,
        dict(entry.data.get(CONF_IDENTITY) or {}),
        on_identity=lambda ident: hass.add_job(_save_identity, ident),
    )
    try:
        await hass.async_add_executor_job(server.start)
    except OSError as exc:
        raise ConfigEntryNotReady(
            f"Cannot open the local Cecotec cloud ports (8001, 8002, 8006, 9090): {exc}"
        ) from exc

    devices = entry.data.get(CONF_DEVICES) or []
    first = devices[0] if devices else {}
    client = CongaLocal(server, name=first.get("note_name") or "Conga", sn=first.get("sn"))
    hass.async_create_background_task(
        _async_point_robot(hass, entry), name="cecotec_conga point robot to local cloud"
    )
    return client


async def _async_point_robot(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Make sure the robot's /etc/hosts sends it to this Home Assistant."""
    ssh = RobotSSH(entry.data[CONF_HOST], entry.data.get(CONF_SSH_PASSWORD))
    server_ip = entry.data[CONF_SERVER_IP]
    try:
        current = await hass.async_add_executor_job(ssh.local_cloud_target)
        if current != server_ip:
            _LOGGER.info("Redirecting the Conga at %s to the local cloud on %s", entry.data[CONF_HOST], server_ip)
            await hass.async_add_executor_job(ssh.enable_local_cloud, server_ip)
    except RobotSSHError as exc:
        _LOGGER.warning("Could not check the robot redirect over SSH: %s", exc)


async def async_restore_cloud(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the redirect so the robot goes back to the Cecotec cloud."""
    ssh = RobotSSH(entry.data[CONF_HOST], entry.data.get(CONF_SSH_PASSWORD))
    try:
        await hass.async_add_executor_job(ssh.disable_local_cloud)
        _LOGGER.info("The Conga at %s uses the Cecotec cloud again", entry.data[CONF_HOST])
    except RobotSSHError as exc:
        _LOGGER.warning("Could not restore the Cecotec cloud on the robot: %s", exc)


async def async_read_robot_identity(hass: HomeAssistant, host: str, password: str | None) -> dict[str, Any]:
    return await hass.async_add_executor_job(RobotSSH(host, password).read_identity)


async def async_start_schedules(hass: HomeAssistant, entry: ConfigEntry, client: CongaLocal):
    from .manager import ScheduleManager

    manager = ScheduleManager(hass, entry.entry_id, client)
    await manager.async_start()
    return manager
