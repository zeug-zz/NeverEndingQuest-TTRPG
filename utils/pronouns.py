# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import re
from typing import Optional

from utils.pc_manager import get_character_state, get_party_tracker, update_character_state
from utils.player_lines import party_name


# TABLETOP MODE: Share sheet-pronoun validation between commands and forms.
def normalize_pronouns(value: str) -> str:
    if not isinstance(value, str): raise TypeError("Pronouns must be text.")
    value = value.strip()
    if len(value) > 40 or any(not (char.isalpha() or char in " /',-") for char in value):
        raise ValueError("Pronouns must be 1-40 letters; spaces, /, apostrophes, commas, and hyphens only.")
    return value


# TABLETOP MODE: Share only stated player pronouns with outbound prompts.
def pronoun_sentence(tracker: Optional[dict] = None) -> str:
    if tracker is None:
        tracker = get_party_tracker()
    members = tracker.get("partyMembers", []) if isinstance(tracker, dict) else []
    if not isinstance(members, list):
        return ""

    parts = []
    for member in members:
        if not isinstance(member, str) or not member.strip():
            continue
        sheet = get_character_state(member)
        if not isinstance(sheet, dict):
            continue
        value = sheet.get("pronouns")
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        name = sheet.get("name")
        name = name.strip() if isinstance(name, str) and name.strip() else member.strip()
        first_word = re.split(r"[/, ]", value, maxsplit=1)[0].lower()
        if first_word == "they":
            caution = ", never he or she"
        elif first_word in ("he", "she"):
            caution = ""
        else:
            caution = ", never he, she or they"
        parts.append(f"{name} is {value}{caution}")
    return f"{'; '.join(parts)}, whatever older text says." if parts else ""

def handle_pronouns(raw_input: str) -> Optional[str]:  # TABLETOP MODE: Store stated pronouns only.
    text = raw_input.strip()
    tag = re.match(r"^\[([^\]\n]*)\]:\s*", text)
    command_text = text[tag.end():] if tag else text
    match = re.fullmatch(r"/pronouns(?:\s+(.*))?|my pronouns are(?:\s+(.*?))?[.!]?", command_text, re.I)
    if not match: return None
    raw_value = match.group(1) if match.group(1) is not None else match.group(2)
    if raw_value is None and not command_text.lower().startswith("/pronouns"):
        return "Usage: /pronouns <value> (1-40 letters; spaces, /, apostrophes, commas, and hyphens only)."
    try: value = normalize_pronouns(raw_value or "")
    except (TypeError, ValueError): return "Usage: /pronouns <value> (1-40 letters; spaces, /, apostrophes, commas, and hyphens only)."
    members = (tracker := get_party_tracker() or {}).get("partyMembers", [])
    actor = party_name(tag.group(1) if tag else tracker.get("active_character") or (members[0] if len(members) == 1 else ""), members)
    if not (sheet := get_character_state(actor) if actor in members else None):
        return "Select a party character to set pronouns."
    if not value:
        return f"Cleared pronouns for {sheet.get('name', actor)}." if update_character_state(actor, {"pronouns": ""}) else f"Could not save pronouns for {actor}."
    return f"Noted: {sheet.get('name', actor)} is {value}." if update_character_state(actor, {"pronouns": value}) else f"Could not save pronouns for {actor}."
