import logging

import voluptuous as vol

from .conga import Conga, CongaError
from .const import (
    CONF_DEVICES,
    CONF_MODE,
    CONF_USERNAME,
    CONF_PASSWORD,
    DOMAIN,
    MODE_LOCAL,
)
from .dustbin import DustBinMeter

from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["vacuum", "select", "button", "sensor", "binary_sensor", "number"]

SERVICE_CREATE_ROOM_PLAN = "create_room_plan"

ATTR_ENABLED = "enabled"
ATTR_FAN_SPEED = "fan_speed"
ATTR_NAME = "name"
ATTR_ROOM = "room"
ATTR_SN = "sn"
ATTR_TIME = "time"
ATTR_TWICE_CLEAN = "twice_clean"
ATTR_WATER_LEVEL = "water_level"
ATTR_WEEKDAYS = "weekdays"

CREATE_ROOM_PLAN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ROOM): cv.string,
        vol.Required(ATTR_TIME): cv.string,
        vol.Optional(ATTR_NAME, default=""): cv.string,
        vol.Optional(ATTR_WEEKDAYS, default=127): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=127)
        ),
        vol.Optional(ATTR_ENABLED, default=True): cv.boolean,
        vol.Optional(ATTR_FAN_SPEED, default=3): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=3)
        ),
        vol.Optional(ATTR_WATER_LEVEL, default=10): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=10)
        ),
        vol.Optional(ATTR_TWICE_CLEAN, default=False): cv.boolean,
        vol.Optional(ATTR_SN): cv.string,
    }
)


async def async_setup_entry(hass, entry):
    """Set up Cecotec Conga sensors based on a config entry."""
    _LOGGER.info("Setting up Cecotec Conga integration")
    hass.data.setdefault(DOMAIN, {})

    is_local = entry.data.get(CONF_MODE) == MODE_LOCAL
    platforms = PLATFORMS + (["image"] if is_local else [])

    if is_local:
        # Local mode: Home Assistant replaces the Cecotec cloud; the robot
        # connects here by itself, so setup never waits for it.
        from .local import async_create_local_client, async_start_schedules

        conga_client = await async_create_local_client(hass, entry)
        devices = entry.data.get(CONF_DEVICES) or conga_client.list_vacuums()
        plans = conga_client.list_plans()
        schedules = await async_start_schedules(hass, entry, conga_client)
    else:
        schedules = None
        conga_client = Conga(entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
        devices = entry.data["devices"]
        try:
            if not devices:
                devices = await hass.async_add_executor_job(conga_client.list_vacuums)
            if devices:
                await hass.async_add_executor_job(conga_client.update_shadows, devices[0]["sn"])
            plans = await hass.async_add_executor_job(conga_client.list_plans)
        except CongaError as exc:
            # The cloud is down or slow: let Home Assistant retry the setup later
            # instead of leaving the integration failed until a manual reload.
            await hass.async_add_executor_job(conga_client.close)
            raise ConfigEntryNotReady(f"Cecotec cloud not reachable: {exc}") from exc

    await _async_migrate_unique_ids(hass, entry, devices)
    dustbin_meter = await DustBinMeter.async_create(hass, entry.entry_id)

    if schedules is not None:
        sn0 = devices[0]["sn"] if devices else None
        conga_client.bin_full = lambda: bool(sn0) and dustbin_meter.is_full_recommended(sn0)
        conga_client.empty_point = schedules.empty_point

    hass.data[DOMAIN][entry.entry_id] = {
        "controller": conga_client,
        "devices": devices,
        "dustbin_meter": dustbin_meter,
        "plans": plans,
        "schedules": schedules,
        "lastTimeSync": 0,
        "lastFirmwareCheck": 0,
        "latestFirmwareVersion": False,
        "entities": [],
        "name": "test",
    }

    async def async_create_room_plan(call):
        conga_data = hass.data[DOMAIN][entry.entry_id]
        controller = conga_data["controller"]
        entry_devices = conga_data["devices"]
        sn = call.data.get(ATTR_SN) or entry_devices[0]["sn"]
        day_time = _parse_day_time(call.data[ATTR_TIME])

        order_id = await hass.async_add_executor_job(
            controller.create_room_plan,
            sn,
            call.data[ATTR_ROOM],
            call.data[ATTR_NAME],
            day_time,
            call.data[ATTR_WEEKDAYS],
            call.data[ATTR_ENABLED],
            call.data[ATTR_FAN_SPEED],
            call.data[ATTR_WATER_LEVEL],
            call.data[ATTR_TWICE_CLEAN],
        )
        _LOGGER.info("Created Cecotec Conga room plan %s", order_id)

    if not hass.services.has_service(DOMAIN, SERVICE_CREATE_ROOM_PLAN):
        hass.services.async_register(
            DOMAIN,
            SERVICE_CREATE_ROOM_PLAN,
            async_create_room_plan,
            schema=CREATE_ROOM_PLAN_SCHEMA,
        )

    if schedules is not None:
        _async_register_local_services(hass)

    hass.data[DOMAIN][entry.entry_id]["platforms"] = platforms
    await hass.config_entries.async_forward_entry_setups(entry, platforms)
    return True


async def async_unload_entry(hass, entry):
    """Unload a Cecotec Conga config entry."""
    platforms = hass.data[DOMAIN].get(entry.entry_id, {}).get("platforms", PLATFORMS)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, platforms)
    if unload_ok:
        conga_data = hass.data[DOMAIN].pop(entry.entry_id, {})
        if conga_data.get("schedules") is not None:
            conga_data["schedules"].stop()
        controller = conga_data.get("controller")
        if controller is not None:
            await hass.async_add_executor_job(controller.close)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_CREATE_ROOM_PLAN)
        if not any(d.get("schedules") for d in hass.data[DOMAIN].values()):
            for service in LOCAL_SERVICES:
                hass.services.async_remove(DOMAIN, service)
    return unload_ok


async def async_remove_entry(hass, entry):
    """Give the robot back to the Cecotec cloud when a local entry is deleted."""
    if entry.data.get(CONF_MODE) == MODE_LOCAL:
        from .local import async_restore_cloud

        await async_restore_cloud(hass, entry)


async def _async_migrate_unique_ids(hass, entry, devices):
    """Move unique IDs from "<robot name>_<key>" to "<serial>_<key>".

    Older versions keyed most entities on the robot name, so renaming the robot
    in the Cecotec app created new entities and broke automations. Updating the
    registry in place keeps the existing entity IDs and their history.
    """
    prefixes = [
        (f"{device['note_name']}_", f"{device['sn']}_")
        for device in devices
        if device.get("note_name") and device.get("sn")
    ]

    @callback
    def _migrate(entity_entry):
        for old_prefix, new_prefix in prefixes:
            unique_id = entity_entry.unique_id
            if unique_id.startswith(old_prefix) and not unique_id.startswith(new_prefix):
                return {"new_unique_id": new_prefix + unique_id[len(old_prefix):]}
        return None

    # Must finish before the platforms add entities with the new IDs.
    await er.async_migrate_entries(hass, entry.entry_id, _migrate)


def _parse_day_time(value):
    parts = str(value).split(":")
    if len(parts) < 2:
        raise vol.Invalid("time must use HH:MM format")

    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise vol.Invalid("time must use HH:MM format") from exc

    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise vol.Invalid("time must use HH:MM format")
    return hour * 60 + minute


# ---------------------------------------------------------------- local mode
SERVICE_SET_SCHEDULES = "set_schedules"
SERVICE_CLEAN_ROOMS = "clean_rooms"
SERVICE_SET_CLEANING_OPTIONS = "set_cleaning_options"
SERVICE_SET_ZONES = "set_zones"
SERVICE_UPDATE_ROOM = "update_room"
SERVICE_MERGE_ROOMS = "merge_rooms"
SERVICE_SPLIT_ROOM = "split_room"
SERVICE_DELETE_ROOM = "delete_room"
SERVICE_DELETE_MAP = "delete_map"
SERVICE_START_MAPPING = "start_mapping"
LOCAL_SERVICES = (
    SERVICE_SET_SCHEDULES,
    SERVICE_CLEAN_ROOMS,
    SERVICE_SET_CLEANING_OPTIONS,
    SERVICE_SET_ZONES,
    SERVICE_UPDATE_ROOM,
    SERVICE_MERGE_ROOMS,
    SERVICE_SPLIT_ROOM,
    SERVICE_DELETE_ROOM,
    SERVICE_DELETE_MAP,
    SERVICE_START_MAPPING,
)
_POINT = vol.All(vol.ExactSequence([vol.Coerce(float), vol.Coerce(float)]))
SET_ZONES_SCHEMA = vol.Schema(
    {
        vol.Required("zones"): [
            vol.Schema(
                {
                    vol.Required("kind"): vol.In(["nogo", "nomop"]),
                    vol.Optional("name", default=""): cv.string,
                    vol.Required("points_m"): vol.All([_POINT], vol.Length(min=2, max=4)),
                },
                extra=vol.REMOVE_EXTRA,
            )
        ]
    }
)
UPDATE_ROOM_SCHEMA = vol.Schema(
    {
        vol.Required("room"): vol.Coerce(int),
        vol.Optional("name"): vol.All(cv.string, vol.Length(min=1, max=20)),
        vol.Optional("material"): vol.All(vol.Coerce(int), vol.Range(min=1, max=4)),
    }
)
MERGE_ROOMS_SCHEMA = vol.Schema({vol.Required("rooms"): vol.All([vol.Coerce(int)], vol.Length(min=2))})
SPLIT_ROOM_SCHEMA = vol.Schema(
    {
        vol.Required("room"): vol.Coerce(int),
        vol.Required("start"): _POINT,
        vol.Required("end"): _POINT,
        vol.Optional("name"): vol.All(cv.string, vol.Length(min=1, max=20)),
    }
)
DELETE_ROOM_SCHEMA = vol.Schema({vol.Required("room"): vol.Coerce(int), vol.Required("into"): vol.Coerce(int)})
EMPTY_SCHEMA = vol.Schema({})

_TIME = vol.Match(r"^\d{1,2}:\d{2}(:\d{2})?$")
SET_SCHEDULES_SCHEMA = vol.Schema(
    {
        vol.Required("plans"): [
            vol.Schema(
                {
                    vol.Optional("id"): cv.string,
                    vol.Optional("orderid"): vol.Coerce(int),
                    vol.Required("name"): cv.string,
                    vol.Optional("enable", default=True): cv.boolean,
                    vol.Required("time"): _TIME,
                    vol.Optional("days", default=[]): [cv.string],
                    vol.Optional("rooms", default=[]): [vol.Any(int, cv.string)],
                    vol.Optional("fan", default=2): vol.All(vol.Coerce(int), vol.Range(min=0, max=3)),
                    vol.Optional("water", default=10): vol.All(vol.Coerce(int), vol.Range(min=10, max=13)),
                    vol.Optional("twice", default=False): cv.boolean,
                },
                extra=vol.REMOVE_EXTRA,
            )
        ],
    }
)
CLEAN_ROOMS_SCHEMA = vol.Schema(
    {
        vol.Required("rooms"): [vol.Any(int, cv.string)],
        vol.Optional("twice", default=False): cv.boolean,
    }
)
SET_CLEANING_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional("twice"): cv.boolean,
        vol.Optional("carpet_turbo"): cv.boolean,
        vol.Optional("quiet"): cv.boolean,
        vol.Optional("quiet_start"): _TIME,
        vol.Optional("quiet_end"): _TIME,
    }
)


def _local_managers(hass):
    return [d["schedules"] for d in hass.data.get(DOMAIN, {}).values() if isinstance(d, dict) and d.get("schedules")]


def _async_register_local_services(hass):
    if hass.services.has_service(DOMAIN, SERVICE_SET_SCHEDULES):
        return

    async def async_set_schedules(call):
        for manager in _local_managers(hass):
            await manager.async_set_plans(call.data["plans"])

    async def async_clean_rooms(call):
        for manager in _local_managers(hass):
            names = {v.lower(): k for k, v in manager.client.room_names().items()}
            ids = []
            for room in call.data["rooms"]:
                if isinstance(room, int) or str(room).isdigit():
                    ids.append(int(room))
                elif str(room).lower() in names:
                    ids.append(names[str(room).lower()])
            await hass.async_add_executor_job(manager.client.clean_rooms, ids, call.data["twice"])

    async def async_set_cleaning_options(call):
        for manager in _local_managers(hass):
            await manager.async_set_options(**call.data)

    hass.services.async_register(DOMAIN, SERVICE_SET_SCHEDULES, async_set_schedules, schema=SET_SCHEDULES_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CLEAN_ROOMS, async_clean_rooms, schema=CLEAN_ROOMS_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_SET_CLEANING_OPTIONS, async_set_cleaning_options, schema=SET_CLEANING_OPTIONS_SCHEMA
    )

    async def async_set_zones(call):
        for manager in _local_managers(hass):
            await manager.async_set_zones(call.data["zones"])

    async def async_update_room(call):
        change = {k: call.data[k] for k in ("name", "material") if k in call.data}
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.update_rooms, {call.data["room"]: change})

    async def async_merge_rooms(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.merge_rooms, call.data["rooms"])

    async def async_split_room(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(
                manager.client.split_room, call.data["room"], call.data["start"], call.data["end"], call.data.get("name")
            )

    async def async_delete_room(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.delete_room, call.data["room"], call.data["into"])

    async def async_delete_map(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.delete_map)

    async def async_start_mapping(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.start_mapping)

    hass.services.async_register(DOMAIN, SERVICE_SET_ZONES, async_set_zones, schema=SET_ZONES_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_UPDATE_ROOM, async_update_room, schema=UPDATE_ROOM_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_MERGE_ROOMS, async_merge_rooms, schema=MERGE_ROOMS_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_SPLIT_ROOM, async_split_room, schema=SPLIT_ROOM_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_DELETE_ROOM, async_delete_room, schema=DELETE_ROOM_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_DELETE_MAP, async_delete_map, schema=EMPTY_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_START_MAPPING, async_start_mapping, schema=EMPTY_SCHEMA)

    # TEMPORARY: read-only look at the robot firmware, fixed commands only.
    probes = {
        "exe": "ls -l /proc/$(pidof RobotApp)/exe; ls -la /usr/bin | grep -i robot; which strings grep",
        "nav": "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{3,}' $p | grep -n -i -E 'navigation|navi|PointX|pointx|target|goto|go_to|guide|dest' | head -150",
        "lit": "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{1,}' $p > /tmp/rs.txt; for n in $(grep -n -x -E 'set_navigation|set_mult_navigation|set_mode|set_virwall' /tmp/rs.txt | cut -d: -f1); do echo \"== $n\"; sed -n \"$((n-25)),$((n+25))p\" /tmp/rs.txt | grep -v '^_Z'; done; echo KEYS; grep -n -x -E 'x|y|phi|X|Y|posX|PosX|pointX|PointX|map_head_id|mapHeadId|ctrl_value|ctrlValue|ctrltype|angle|target|targetX|navigation_type|navType|clean_type' /tmp/rs.txt | head -60; rm -f /tmp/rs.txt",
        "reg": "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{1,}' $p > /tmp/rs.txt; grep -n -i -E 'navig|Navigation' /tmp/rs.txt | grep -v ':_Z' | head -40; echo REGION; sed -n '701500,702330p' /tmp/rs.txt | grep -v '^_Z' | grep -n -i -B12 -A12 -E 'navig' | head -200; rm -f /tmp/rs.txt",
        "ctx": "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{2,}' $p > /tmp/rs.txt; n=$(grep -n -m1 'set_navigation' /tmp/rs.txt | cut -d: -f1); sed -n \"$((n-60)),$((n+60))p\" /tmp/rs.txt; rm -f /tmp/rs.txt",
    }

    probes["logs"] = "ls -la /tmp /var/log /mnt/UDISK 2>/dev/null | grep -i -E 'log|txt' | head -30; for f in $(find /tmp /var/log /mnt/UDISK -maxdepth 3 -type f \\( -name '*.log' -o -name '*log*' \\) 2>/dev/null | head -30); do c=$(grep -a -c -E '{re}' $f 2>/dev/null); [ \"$c\" != 0 ] && echo \"## $f $c\" && grep -a -E '{re}' $f | tail -15; done"
    probes["range"] = "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{1,}' $p | sed -n '{a},{b}p' | grep -v '^_Z'"
    probes["find"] = "p=$(readlink /proc/$(pidof RobotApp)/exe); grep -a -o -E '[[:print:]]{1,}' $p | grep -n -E '{re}' | grep -v ':_Z' | head -80"

    async def async_go_to_point(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.go_to_point, call.data["x"], call.data["y"])

    async def async_set_empty_point(call):
        for manager in _local_managers(hass):
            point = [call.data["x"], call.data["y"]] if "x" in call.data else None
            await manager.async_set_empty_point(point)

    async def async_go_to_empty_point(call):
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client.go_to_empty_point)

    _XY = vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)})
    hass.services.async_register(DOMAIN, "go_to_point", async_go_to_point, schema=_XY)
    hass.services.async_register(
        DOMAIN, "set_empty_point", async_set_empty_point,
        schema=vol.Schema({vol.Inclusive("x", "xy"): vol.Coerce(float), vol.Inclusive("y", "xy"): vol.Coerce(float)}),
    )
    hass.services.async_register(DOMAIN, "go_to_empty_point", async_go_to_empty_point, schema=EMPTY_SCHEMA)

    async def async_debug_raw(call):
        import json as _json
        for manager in _local_managers(hass):
            await hass.async_add_executor_job(manager.client._send, _json.loads(call.data["json"]))

    hass.services.async_register(DOMAIN, "debug_raw", async_debug_raw, schema=vol.Schema({vol.Required("json"): cv.string}))

    async def async_debug_probe(call):
        from .local.robot_ssh import RobotSSH
        from .const import CONF_HOST, CONF_SSH_PASSWORD
        for entry in hass.config_entries.async_entries(DOMAIN):
            if CONF_HOST not in entry.data:
                continue
            import re as _re
            a, b, rx = int(call.data.get("a", 0)), int(call.data.get("b", 0)), str(call.data.get("re", "x"))
            if not _re.fullmatch(r"[A-Za-z0-9_|.^$ -]{1,80}", rx):
                rx = "x"
            cmd = probes[call.data["which"]].replace("{a}", str(a)).replace("{b}", str(b)).replace("{re}", rx)
            out = await hass.async_add_executor_job(RobotSSH(entry.data[CONF_HOST], entry.data.get(CONF_SSH_PASSWORD)).probe, cmd)
            _LOGGER.warning("PROBE %s:\n%s", call.data["which"], out[:20000])

    hass.services.async_register(DOMAIN, "debug_probe", async_debug_probe, schema=vol.Schema({vol.Required("which"): cv.string, vol.Optional("a"): int, vol.Optional("b"): int, vol.Optional("re"): cv.string}))
