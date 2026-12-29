# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
import re
from pathlib import Path

from utils import scene_follower_state
from utils.file_operations import safe_read_json


def words(text: object) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def same_person(one: object, other: object) -> bool:
    first, second = set(words(one)), set(words(other))
    return bool(first and second) and (first <= second or second <= first)


def person_name(entry: object) -> str:
    name = entry.get("name") if isinstance(entry, dict) else entry
    return name.strip() if isinstance(name, str) else ""


def traveling_names(tracker: dict | None) -> list[str] | None:
    path = Path(scene_follower_state.FOLLOWER_STORE_PATH)
    try:
        rows = safe_read_json(str(path))["followers"] if path.exists() or path.is_symlink() else []
        if tracker is None or not isinstance(rows, list):
            return None
        return [person_name(n) for n in (tracker.get("partyNPCs") or [])] + [
            name for r in rows for key in ("source_npc_name", "display_name", "name", "entity_id")
            if isinstance(name := r.get(key), str)]
    except (AttributeError, KeyError, OSError, TypeError):
        return None


def block_traveling_additions(
    room: dict, rewritten: dict, travelers: list[str] | None, area_rooms: list[dict],
) -> None:
    if isinstance(rewritten.get("npcs"), list):
        existing = {person_name(n) for n in (room.get("npcs") or [])}
        blocked = None if travelers is None else travelers + [
            person_name(n) for other in area_rooms if other is not room
            for n in (other.get("npcs") or [])
        ]
        rewritten["npcs"] = [n for n in rewritten["npcs"] if (name := person_name(n)) in existing
                             or (blocked is not None and not any(same_person(name, b) for b in blocked))]
