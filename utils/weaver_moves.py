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
from core.memory.narrator_continuity import known_dead_names, word_exclusions
from utils.enhanced_logger import debug
from utils.file_operations import safe_read_json, safe_write_json
from utils.module_path_manager import ModulePathManager
from utils.person_names import person_name, same_person, traveling_names, words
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


def _area(module: str, area_id: str) -> tuple[str, dict[str, Any], dict[str, dict]]:
    path = ModulePathManager(module).get_area_path(area_id)
    area = safe_read_json(path)
    return path, area, {room["locationId"]: room for room in area["locations"]}


def area_rooms(module: str, area_id: str) -> dict[str, dict]:
    return _area(module, area_id)[2]


def _people(room: dict[str, Any]) -> list[str]:
    return sorted(name for npc in room.get("npcs", []) if (name := person_name(npc)))


def _blocking_hooks(path: str, room: dict[str, Any], *, all_authored: bool = False) -> list[str]:
    live = room.get("plotHooks") or []
    backup = os.path.splitext(path)[0] + "_BU.json"
    try:
        os.stat(backup)
    except FileNotFoundError:
        return list(live)
    authored = safe_read_json(backup)
    if not isinstance(authored, dict) or not isinstance(authored.get("locations"), list):
        raise ValueError("Unreadable authored area")
    original = next((r for r in authored["locations"] if r["locationId"] == room["locationId"]), None)
    if all_authored and original is not None:
        return original.get("plotHooks") or []
    return list(live) if original is None else [h for h in live if h in (original.get("plotHooks") or [])]


def offer(
    module: str, area_id: str, source: str, tracker: dict[str, Any],
) -> tuple[dict[str, str], dict[str, list[str]], list[str]]:
    """Return destinations, roster snapshots and eligible source names."""
    try:
        path, _, rooms = _area(module, area_id)
        hooks = _blocking_hooks(path, rooms[source])
        eligible = sorted(name for npc in rooms[source].get("npcs", [])
                          if isinstance(npc, dict) and (name := person_name(npc))
                          and _may_leave(npc, rooms[source], rooms, module, tracker, hooks))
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
               module: str, tracker: dict[str, Any], hooks: list[str]) -> bool:
    name = person_name(person)
    others = [m for role in ("partyMembers", "partyNPCs") for m in tracker.get(role) or []]
    others += [m for other in area_rooms.values() for m in other.get("monsters") or []]
    others += [m for other in area_rooms.values() if other is not room
               for m in other.get("npcs") or []]
    # An unreadable follower store raises here: it must not read as "no followers".
    if os.path.exists(FOLLOWER_STORE_PATH):
        others += [r.get("display_name") or r.get("name") or r.get("entity_id")
                   for r in safe_read_json(FOLLOWER_STORE_PATH)["followers"]]
    others += word_exclusions(tracker)[1] + list(extract_hidden_npcs_from_location(room))
    if (any(same_person(name, m.get("name") if isinstance(m, dict) else m) for m in others)
            or _UNFIT.search(json.dumps(person)) or person.get("_tabletop_hidden_identity")
            or str(person.get("disposition") or "").lower() == "hostile"):
        return False
    # Authored hooks and unfinished plot points or side quests still hold people.
    text = hooks + _unfinished_plot_text(module)
    return not (set(words(name)) - TITLES) & set(words(" ".join(map(str, text))))


def _unfinished_plot_text(module: str) -> list:
    text = []
    for point in safe_read_json(ModulePathManager(module).get_plot_path())["plotPoints"]:
        for quest in [point] + list(point.get("sideQuests") or []):
            if quest.get("status") != "completed":
                text += [quest.get(k) for k in ("title", "description", "impact", "plotImpact")]
    return text


def aim_people(departed: dict, tracker: dict, visit: str, carry: set[str]) -> tuple[list[str], set[str]]:
    """Mentioned candidates and eligible carry-over names, with no word-subset matching."""
    try:
        path, _, rooms = _area(departed["module"], departed["area"])
        npcs = [npc for room in rooms.values() for npc in room.get("npcs") or []]
        monsters = [person_name(m) for room in rooms.values() for m in room.get("monsters") or []]
        names = {person_name(n).casefold() for n in npcs} | {m.casefold() for m in monsters}
        if not (names - {""}):
            return [], set()
        pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names - {""}, key=len, reverse=True))) + r")(?!\w)")
        mentioned = {m.group() for m in pattern.finditer(visit.casefold())}
        if not (mentioned or carry) or (travelers := traveling_names(tracker)) is None:
            return [], set()
        authored = _unfinished_plot_text(departed["module"])
        authored += [h for room in rooms.values() for h in _blocking_hooks(path, room, all_authored=True)]
        blocked = {m.group() for m in pattern.finditer("\n".join(map(str, authored)).casefold())}
        blocked.update(n.casefold() for n in monsters + travelers + known_dead_names())
        blocked.update(person_name(n).casefold() for n in tracker.get("partyMembers") or [])
        for room in rooms.values():
            hidden = extract_hidden_npcs_from_location(room)
            blocked.update(person_name(n).casefold() for n in room.get("npcs") or []
                           if any(same_person(person_name(n), h) for h in hidden)
                           or isinstance(n, dict) and (n.get("_tabletop_hidden_identity")
                               or str(n.get("disposition", "")).casefold() == "hostile" or _UNFIT.search(json.dumps(n))))
        eligible = {name for n in npcs if (name := person_name(n)).isprintable()
                    and len(name) <= 80 and name.casefold() not in blocked}
        return sorted(n for n in eligible if n.casefold() in mentioned), eligible & carry
    except (KeyError, TypeError, AttributeError, OSError, ValueError, sqlite3.Error) as exc:
        debug(f"WORLD_WEAVER: aim evidence unavailable ({type(exc).__name__})", category="world_weaver")
        return [], set()


def move(module: str, area_id: str, source: str, target: str, who: str,
         before: dict[str, list[str]], tracker: dict[str, Any]) -> Optional[str]:
    """Move one whole record in one atomic write; return the name, or None."""
    path, area, rooms = _area(module, area_id)
    if any(_people(rooms[i]) != before[i] for i in (source, target)):
        return None
    wanted = [w for w in words(who) if w != "the"]
    matches = [npc for npc in rooms[source].get("npcs", [])
               if wanted and isinstance(npc, dict) and (name := person_name(npc))
               and set(wanted) <= set(words(name)) and words(name)[-1] in wanted]
    if len(matches) != 1 or not _may_leave(matches[0], rooms[source], rooms, module, tracker,
                                          _blocking_hooks(path, rooms[source])):
        return None
    person = matches[0]
    if any(same_person(person_name(person), other) for other in before[target]):
        return None
    rooms[source]["npcs"].remove(person)
    rooms[target].setdefault("npcs", []).append(person)
    return person_name(person) if safe_write_json(path, area) else None


def is_at(module: str, area_id: str, room_id: str, name: str) -> bool:
    return name in _people(_area(module, area_id)[2].get(room_id) or {})
