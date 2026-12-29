# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: who may walk to another room of the same area, and the walk.

Deliberately blunt: any doubt means the person stays where they are.
"""

import json
import os
import re
import sqlite3
from typing import Any, Optional

from core.ai.build_npc_context import extract_hidden_npcs_from_location
from core.memory.narrator_continuity import word_exclusions
from utils.enhanced_logger import debug
from utils.file_operations import safe_read_json, safe_write_json
from utils.module_path_manager import ModulePathManager
from utils.scene_follower_state import FOLLOWER_STORE_PATH

_MAX_ROOMS = 12
# Words of a name that are a trade, rank or epithet, not the person. An unlisted
# one only makes its bearer stay.
TITLES = frozenset(
    "the of a an and old young sir lady lord master ranger scout messenger quartermaster "
    "dock worker merchant apprentice trader caravan guard captain sergeant spirit "
    "touched thorn hermit dryad bandit wounded corrupted withered elder".split()
)
_UNFIT = re.compile(r"\b(dead|deceased|slain|corpse|dying|captive|captured|prisoner|imprisoned|hidden|hiding)\b", re.I)


def words(text: Any) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _same(one: Any, other: Any) -> bool:
    """True when either name's words are all in the other's."""
    first, second = set(words(one)), set(words(other))
    return bool(first and second) and (first <= second or second <= first)


def _area(module: str, area_id: str) -> tuple[str, dict[str, Any], dict[str, dict]]:
    path = ModulePathManager(module).get_area_path(area_id)
    area = safe_read_json(path)
    return path, area, {room["locationId"]: room for room in area["locations"]}


def area_rooms(module: str, area_id: str) -> dict[str, dict]:
    return _area(module, area_id)[2]


def _people(room: dict[str, Any]) -> list[str]:
    return sorted(str(npc["name"]) for npc in room.get("npcs", []))


def offer(
    module: str, area_id: str, source: str, tracker: dict[str, Any],
) -> tuple[dict[str, str], dict[str, list[str]], list[str]]:
    """Return destinations, roster snapshots and eligible source names."""
    try:
        rooms = _area(module, area_id)[2]
        eligible = sorted(npc["name"] for npc in rooms[source].get("npcs", [])
                          if _may_leave(npc, rooms[source], rooms, module, tracker))
        if not eligible:
            return {}, {}, []
        near = rooms[source].get("connectivity") or []
        ids = sorted((i for i in rooms if i != source and rooms[i].get("name")),
                     key=lambda i: i not in near)[:_MAX_ROOMS]
        return ({i: str(rooms[i]["name"]) for i in ids},
                {i: _people(rooms[i]) for i in ids + [source]}, eligible)
    except (KeyError, TypeError, AttributeError, OSError, ValueError, sqlite3.Error) as exc:
        debug(f"WORLD_WEAVER: move offer unavailable ({type(exc).__name__})", category="world_weaver")
        return {}, {}, []


def _may_leave(person: dict[str, Any], room: dict[str, Any], area_rooms: dict[str, dict],
               module: str, tracker: dict[str, Any]) -> bool:
    name = person["name"]
    others = [m for role in ("partyMembers", "partyNPCs") for m in tracker.get(role) or []]
    others += [m for other in area_rooms.values() for m in other.get("monsters") or []]
    # An unreadable follower store raises here: it must not read as "no followers".
    if os.path.exists(FOLLOWER_STORE_PATH):
        others += [r.get("display_name") or r.get("name") or r.get("entity_id")
                   for r in safe_read_json(FOLLOWER_STORE_PATH)["followers"]]
    others += word_exclusions(tracker)[1] + list(extract_hidden_npcs_from_location(room))
    if (any(_same(name, m.get("name") if isinstance(m, dict) else m) for m in others)
            or _UNFIT.search(json.dumps(person)) or person.get("_tabletop_hidden_identity")
            or str(person.get("disposition") or "").lower() == "hostile"):
        return False
    # Named in the room's hooks or in any unfinished plot point or side quest.
    text = list(room.get("plotHooks") or [])
    for point in safe_read_json(ModulePathManager(module).get_plot_path())["plotPoints"]:
        for quest in [point] + list(point.get("sideQuests") or []):
            if quest.get("status") != "completed":
                text += [quest.get(k) for k in ("title", "description", "impact", "plotImpact")]
    return not (set(words(name)) - TITLES) & set(words(" ".join(map(str, text))))


def move(module: str, area_id: str, source: str, target: str, who: str,
         before: dict[str, list[str]], tracker: dict[str, Any]) -> Optional[str]:
    """Move one whole record in one atomic write; return the name, or None."""
    path, area, rooms = _area(module, area_id)
    if any(_people(rooms[i]) != before[i] for i in (source, target)):
        return None
    wanted = [w for w in words(who) if w != "the"]
    matches = [npc for npc in rooms[source].get("npcs", [])
               if wanted and set(wanted) <= set(words(npc["name"])) and words(npc["name"])[-1] in wanted]
    if len(matches) != 1 or not _may_leave(matches[0], rooms[source], rooms, module, tracker):
        return None
    person = matches[0]
    if any(_same(person["name"], other) for other in before[target]):
        return None
    rooms[source]["npcs"].remove(person)
    rooms[target].setdefault("npcs", []).append(person)
    return person["name"] if safe_write_json(path, area) else None


def is_at(module: str, area_id: str, room_id: str, name: str) -> bool:
    return name in _people(_area(module, area_id)[2].get(room_id) or {})
