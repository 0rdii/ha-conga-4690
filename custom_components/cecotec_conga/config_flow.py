"""Config flow for Cecotec Conga."""
import logging

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.network import async_get_source_ip

from .conga import Conga
from .const import (
    CONF_DEVICES,
    CONF_HOST,
    CONF_IDENTITY,
    CONF_MODE,
    CONF_PASSWORD,
    CONF_SERVER_IP,
    CONF_SSH_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    MODE_CLOUD,
    MODE_LOCAL,
    STEP_LOCAL,
    STEP_LOGIN,
)

_LOGGER = logging.getLogger(__name__)


class CecotecCongaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Cecotec Conga config flow."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Choose between the Cecotec cloud and local mode."""
        return self.async_show_menu(step_id="user", menu_options=[STEP_LOGIN, STEP_LOCAL])

    async def async_step_login(self, user_input=None):
        """Cloud mode: the Cecotec account of the official app."""
        errors = {}

        if user_input is not None:
            try:
                c = Conga(user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
                try:
                    vacuums = await self.hass.async_add_executor_job(c.list_vacuums)
                finally:
                    c.close()

                return self.async_create_entry(
                    title="Cecotec Conga",
                    data={
                        CONF_MODE: MODE_CLOUD,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_DEVICES: vacuums,
                    },
                )

            except Exception as exc:
                _LOGGER.exception("Unable to configure Conga 4690: %s", exc)
                errors["base"] = "auth_error"

        return self.async_show_form(
            step_id=STEP_LOGIN,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_local(self, user_input=None):
        """Local mode: Home Assistant replaces the Cecotec cloud (robot reached by SSH)."""
        errors = {}
        if user_input is not None:
            identity, error = await self._async_validate_local(user_input)
            if error:
                errors["base"] = error
            else:
                sn = str(identity.get("sn") or identity.get("did"))
                await self.async_set_unique_id(sn)
                self._abort_if_unique_id_configured()
                device = {"robot_id": identity.get("did"), "sn": sn, "note_name": "Conga", "raw": {}}
                return self.async_create_entry(
                    title="Cecotec Conga (local)",
                    data={
                        CONF_MODE: MODE_LOCAL,
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_SSH_PASSWORD: user_input.get(CONF_SSH_PASSWORD, ""),
                        CONF_SERVER_IP: user_input[CONF_SERVER_IP],
                        CONF_IDENTITY: identity,
                        CONF_DEVICES: [device],
                    },
                )

        return self.async_show_form(
            step_id=STEP_LOCAL,
            data_schema=await self._local_schema(user_input),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        """Move an existing entry between cloud and local mode, keeping its entities."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            if user_input[CONF_MODE] == MODE_CLOUD:
                if entry.data.get(CONF_MODE) == MODE_LOCAL:
                    from .local import async_restore_cloud

                    await async_restore_cloud(self.hass, entry)
                if not entry.data.get(CONF_USERNAME):
                    errors["base"] = "cloud_credentials_missing"
                else:
                    return self.async_update_reload_and_abort(
                        entry, data={**entry.data, CONF_MODE: MODE_CLOUD}
                    )
            else:
                identity, error = await self._async_validate_local(user_input)
                known_sn = str((entry.data.get(CONF_DEVICES) or [{}])[0].get("sn") or "")
                if not error and known_sn and identity.get("sn") and str(identity["sn"]) != known_sn:
                    # Another robot answered at that IP: never redirect the wrong one.
                    _LOGGER.warning("Robot at %s has serial %s, expected %s", user_input[CONF_HOST], identity["sn"], known_sn)
                    error = "wrong_robot"
                if error:
                    errors["base"] = error
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        data={
                            **entry.data,
                            CONF_MODE: MODE_LOCAL,
                            CONF_HOST: user_input[CONF_HOST],
                            CONF_SSH_PASSWORD: user_input.get(CONF_SSH_PASSWORD, ""),
                            CONF_SERVER_IP: user_input[CONF_SERVER_IP],
                            CONF_IDENTITY: identity,
                        },
                    )

        defaults = {**entry.data, **(user_input or {})}
        schema = vol.Schema(
            {
                vol.Required(CONF_MODE, default=defaults.get(CONF_MODE, MODE_CLOUD)): vol.In(
                    {MODE_CLOUD: "Cecotec cloud", MODE_LOCAL: "Local (Home Assistant)"}
                ),
                **(await self._local_schema(defaults)).schema,
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    async def _local_schema(self, defaults=None):
        defaults = defaults or {}
        server_ip = defaults.get(CONF_SERVER_IP)
        if not server_ip:
            try:
                server_ip = await async_get_source_ip(self.hass)
            except Exception:  # noqa: BLE001
                server_ip = ""
        return vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
                vol.Optional(CONF_SSH_PASSWORD, default=defaults.get(CONF_SSH_PASSWORD, "")): str,
                vol.Required(CONF_SERVER_IP, default=server_ip or ""): str,
            }
        )

    async def _async_validate_local(self, user_input):
        from .local import async_read_robot_identity
        from .local.robot_ssh import RobotSSHError

        try:
            identity = await async_read_robot_identity(
                self.hass, user_input[CONF_HOST], user_input.get(CONF_SSH_PASSWORD) or None
            )
        except RobotSSHError as exc:
            _LOGGER.warning("Conga SSH check failed: %s", exc)
            return None, "ssh_error"
        if not identity.get("did"):
            return None, "no_identity"
        return identity, None
