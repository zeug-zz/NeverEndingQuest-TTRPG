# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import re
from typing import Optional

from utils.pc_manager import get_character_state, get_party_tracker, update_character_state
from utils.player_lines import party_name


def pronoun_line(sheet: dict, *, npc: bool = False) -> str:
    value = sheet.get("pronouns")
    if isinstance(value, str) and value.strip():
        return f"PRONOUNS: {value.strip()}"
    is_npc = npc or any(str(sheet.get(key) or "").strip().lower() == "npc" for key in ("character_type", "character_role"))
    return 'PRONOUNS: not given; as the story has called them so far, otherwise the name or "they"' if is_npc else 'PRONOUNS: not given; use the name or "they", never guess'

def party_pronouns() -> str:
    tracker = get_party_tracker() or {}
    npc_names = {entry.get("name") if isinstance(entry, dict) else entry for entry in tracker.get("partyNPCs", [])}
    names = tracker.get("partyMembers", []) + [entry.get("name") if isinstance(entry, dict) else entry for entry in tracker.get("partyNPCs", [])]
    return "\n".join(f"{name}: {pronoun_line(get_character_state(name) or {}, npc=name in npc_names)}" for name in names if name)

def handle_pronouns(raw_input: str) -> Optional[str]:  # TABLETOP MODE: Store stated pronouns only.
    text = raw_input.strip()
    tag = re.match(r"^\[([^\]\n]*)\]:\s*", text)
    match = re.fullmatch(r"/pronouns(?:\s+(.*))?|my pronouns are(?:\s+(.*?))?[.!]?", text[tag.end():] if tag else text, re.I)
    if not match: return None
    value = (match.group(1) or match.group(2) or "").strip()
    if not value or len(value) > 40 or any(not (char.isalpha() or char in " /',-") for char in value): return "Usage: /pronouns <value> (1-40 letters; spaces, /, apostrophes, commas, and hyphens only)."
    members = (tracker := get_party_tracker() or {}).get("partyMembers", [])
    actor = party_name(tag.group(1) if tag else tracker.get("active_character") or (members[0] if len(members) == 1 else ""), members)
    if not (sheet := get_character_state(actor) if actor in members else None):
        return "Select a party character to set pronouns."
    return f"Noted: {sheet.get('name', actor)} is {value}." if update_character_state(actor, {"pronouns": value}) else f"Could not save pronouns for {actor}."
