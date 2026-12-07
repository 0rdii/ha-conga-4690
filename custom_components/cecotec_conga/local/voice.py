"""Voice for the robot's spoken messages.

The 4690 firmware only ships English and Mandarin voices and plays nothing when
the robot is set to another language. A small bridge script on the robot
(voice_bridge.sh) plays the matching recording in the chosen voice: the user's
own recordings (/mnt/UDISK/audio/custom, same file names as the firmware's),
English, Mandarin, a beep, or nothing.
"""
from __future__ import annotations

from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..const import CONF_HOST, CONF_SSH_PASSWORD
from .robot_ssh import RobotSSH

VOICE_MODES = ("custom", "english", "mandarin", "beep", "off")
_HERE = Path(__file__).parent


def _read(name: str) -> str:
    return (_HERE / name).read_text(encoding="utf-8")


async def async_apply_voice(hass: HomeAssistant, entry: ConfigEntry, mode: str) -> None:
    if mode not in VOICE_MODES:
        raise ValueError(f"Unknown voice mode: {mode}")
    bridge = await hass.async_add_executor_job(_read, "voice_bridge.sh")
    init = await hass.async_add_executor_job(_read, "voice_init.sh")
    ssh = RobotSSH(entry.data[CONF_HOST], entry.data.get(CONF_SSH_PASSWORD))
    await hass.async_add_executor_job(ssh.apply_voice, mode, bridge, init)
