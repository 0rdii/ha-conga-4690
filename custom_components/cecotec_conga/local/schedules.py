"""Cleaning schedules kept in Home Assistant and copied into the robot.

Home Assistant is the master copy (it is what the tablet edits), and the robot
keeps a replica (setOrder6090) so it still cleans on time when Home Assistant
is down. Home Assistant never starts a scheduled clean itself, so a schedule
never runs twice.

A plan is a plain dict:

    {"id": "manana", "name": "Mañana", "enable": True, "time": "10:30",
     "days": ["lun", "mie", "vie"], "rooms": [10, 12],   # empty = whole house
     "fan": 2, "water": 10, "twice": False, "orderid": 1700001234}

fan is 0..3 (Off, Eco, Normal, Turbo) and water 10..13 (Off, Low, Medium,
High), the values the 4690 uses for its preferences.
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Any

DAYS = ("dom", "lun", "mar", "mie", "jue", "vie", "sab")  # bit 0 = Sunday, as the robot
DAY_BITS = {day: 1 << index for index, day in enumerate(DAYS)}
MAX_PLANS = 10


def weekday_mask(days) -> int:
    mask = 0
    for day in days or []:
        key = str(day).strip().lower()[:3].replace("á", "a").replace("é", "e")
        mask |= DAY_BITS.get(key, 0)
    return mask


def days_from_mask(mask: int) -> list[str]:
    return [day for day, bit in DAY_BITS.items() if int(mask or 0) & bit]


def _minutes(hhmm: str) -> int:
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*", str(hhmm or ""))
    if not match:
        raise ValueError(f"Invalid time: {hhmm!r}")
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        raise ValueError(f"Invalid time: {hhmm!r}")
    return hours * 60 + minutes


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return slug or f"plan_{int(time.time())}"


def order_id_for(plan: dict[str, Any]) -> int:
    """Stable robot id per plan, so editing a plan replaces it instead of adding one."""
    if plan.get("orderid"):
        return int(plan["orderid"])
    digest = int(hashlib.md5(str(plan.get("id") or plan.get("name")).encode()).hexdigest()[:8], 16)
    return 1700000000 + digest % 89999999


def normalize_plan(plan: dict[str, Any], room_names: dict[int, str]) -> dict[str, Any]:
    """Validate a plan coming from the dashboard and fill the defaults."""
    name = str(plan.get("name") or "Horario").strip()[:30]
    rooms: list[int] = []
    by_name = {v.lower(): k for k, v in room_names.items()}
    for room in plan.get("rooms") or []:
        if isinstance(room, int) or str(room).isdigit():
            rooms.append(int(room))
        elif str(room).lower() in by_name:
            rooms.append(by_name[str(room).lower()])
    normalized = {
        "id": str(plan.get("id") or _slug(name)),
        "name": name,
        "enable": bool(plan.get("enable", True)),
        "time": "%02d:%02d" % divmod(_minutes(plan.get("time", "10:00")), 60),
        "days": days_from_mask(weekday_mask(plan.get("days"))),
        # The order of the list is the cleaning order.
        "rooms": list(dict.fromkeys(rooms)),
        "fan": max(0, min(int(plan.get("fan", 2)), 3)),
        "water": max(10, min(int(plan.get("water", 10)), 13)),
        "twice": bool(plan.get("twice", False)),
    }
    normalized["orderid"] = order_id_for({**plan, **normalized} if plan.get("orderid") else normalized)
    return normalized


def to_order(
    plan: dict[str, Any], map_id: int, room_names: dict[int, str], virwalls: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """setOrder6090 in the shape the 4690 already accepts from this integration.

    A scheduled clean does not use the walls and zones of the map: it only
    keeps out of the ones stored in the schedule itself, so they go in
    virwallList (same items as set_virwall).
    """
    rooms = plan["rooms"] or sorted(room_names)
    room_per = [
        {
            "room_id": room_id,
            "room_name": room_names.get(room_id, ""),
            "cleanmode": 0,
            "sweep_mode": 0,
            "windpower": plan["fan"],
            "waterlevel": plan["water"],
            "twiceclean": 1 if plan["twice"] else 0,
            "carpet": 0,
            "room_material": 0,
            "room_type": 0,
            "isDone": False,
            "isExist": True,
            "isExpland": False,
        }
        for room_id in rooms
    ]
    return {
        "control": "setOrder6090",
        "order": {
            "enable": 1 if plan["enable"] else 0,
            "repeat": 1,
            "orderid": int(plan["orderid"]),
            "order_name": plan["name"],
            "weekday": weekday_mask(plan["days"]) or 127,
            "day_time": _minutes(plan["time"]),
            "mapid": int(map_id),
            "roomPer": room_per,
            "virwallList": list(virwalls or []),
            "arealist": [],
        },
    }


def from_order(order: dict[str, Any], room_count: int) -> dict[str, Any]:
    """A schedule saved in the robot (for example by the Cecotec app) as a plan."""
    minutes = int(order.get("day_time") or 0)
    room_per = order.get("roomPer") or []
    rooms = list(dict.fromkeys(int(r["room_id"]) for r in room_per if r.get("room_id") is not None))
    first = room_per[0] if room_per else {}
    name = order.get("order_name") or f"Horario {order.get('orderid')}"
    return {
        "id": _slug(name) + f"_{order.get('orderid')}",
        "name": name,
        "enable": bool(order.get("enable", 1)),
        "time": "%02d:%02d" % divmod(minutes % 1440, 60),
        "days": days_from_mask(order.get("weekday") or 0),
        # A plan with every room in the default order is shown as "whole house";
        # with a custom order the list is kept so the order is not lost.
        "rooms": [] if room_count and len(rooms) >= room_count and rooms == sorted(rooms) else rooms,
        "fan": int(first.get("windpower", 2) or 0),
        "water": int(first.get("waterlevel", 10) or 10),
        "twice": bool(first.get("twiceclean")),
        "orderid": int(order.get("orderid") or 0),
    }


def signature(order: dict[str, Any]) -> tuple:
    """What matters when comparing the robot copy with Home Assistant."""
    room_per = order.get("roomPer") or []
    first = room_per[0] if room_per else {}
    return (
        int(order.get("orderid") or 0),
        int(order.get("enable", 1) or 0),
        int(order.get("weekday") or 0),
        int(order.get("day_time") or 0),
        tuple(int(r.get("room_id") or 0) for r in room_per),
        int(first.get("windpower", 0) or 0),
        int(first.get("waterlevel", 10) or 10),
        int(first.get("twiceclean", 0) or 0),
    )
