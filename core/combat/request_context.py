# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

# TABLETOP MODE:
"""Outbound-only context for combat requests: never persisted, never written."""

from typing import Any, Dict, List

from utils.character_identity import normalize_character_name
from utils.encoding_utils import safe_json_load
from utils.enhanced_logger import warning
from utils.module_path_manager import ModulePathManager
from utils.pronouns import pronoun_sentence

PEOPLE_INSTRUCTIONS = """=== PEOPLE IN THIS FIGHT ===
People fight for their own aims. When it suits the person and the fight they may talk, bargain, flee or yield; mindless creatures do not.
One who yields or escapes is out of the fight: use status "defeated". They are not dead, and the players decide what happens to them. In PC_PHASE, words alone change no state; record it in ENEMY_PHASE or as the result of the active PC's own action.
The players' offer is an opening, never a guaranteed success. Checks stay with Python: never decide a roll yourself."""


def _sheet(name: str, party_tracker_data: Dict[str, Any]) -> Dict[str, Any]:
    module = str(party_tracker_data.get("module") or "").replace(" ", "_")
    path = ModulePathManager(module).get_character_path(normalize_character_name(name))
    data = safe_json_load(path)
    return data if isinstance(data, dict) else {}


def _status_line(name: str, sheet: Dict[str, Any]) -> str:
    conditions = list(sheet.get("condition_affected") or [])
    condition = sheet.get("condition") or "none"
    if condition != "none" and condition not in conditions:
        conditions.insert(0, condition)
    return (
        f"{name}: HP {sheet.get('hitPoints', '?')}/{sheet.get('maxHitPoints', '?')}, "
        f"AC {sheet.get('armorClass', '?')}, {sheet.get('status', 'alive')}, "
        f"conditions: {', '.join(conditions) or 'none'}"
    )


def _active_sheet_lines(name: str, sheet: Dict[str, Any]) -> List[str]:
    # Imported here: loading core.ai at combat import time changes startup order.
    from core.ai.character_sheet_compressor import format_flatlist

    spellcasting = sheet.get("spellcasting") or {}
    slots = [
        f"L{level}:{data.get('current', 0)}/{data.get('max', 0)}"
        for level in range(1, 10)
        if (data := (spellcasting.get("spellSlots") or {}).get(f"level{level}"))
        and data.get("max", 0) > 0
    ]
    ammunition = [
        f"{item.get('name')} x{item.get('quantity', 0)}"
        for item in sheet.get("ammunition") or []
    ]
    return [
        _status_line(name, sheet),
        f"Spell Slots: {' '.join(slots) or 'none'}",
        f"Ammunition: {', '.join(ammunition) or 'none'}",
        format_flatlist(sheet),
    ]


def build_active_pc_block(
    encounter_data: Dict[str, Any], active_pc: str, party_tracker_data: Dict[str, Any],
) -> str:
    """Render the active PC's own sheet and only the basics of the other PCs."""
    if not active_pc:
        return ""
    lines = [f"=== ACTIVE PC SHEET: {active_pc} ==="]
    others = []
    names = [
        creature.get("name") for creature in encounter_data.get("creatures", [])
        if creature.get("type") == "player" and creature.get("name")
    ]
    for name in names or [active_pc]:
        try:
            sheet = _sheet(name, party_tracker_data)
            if not sheet:
                raise ValueError("no readable character file")
            if normalize_character_name(name) == normalize_character_name(active_pc):
                lines.extend(_active_sheet_lines(name, sheet))
            else:
                others.append(_status_line(name, sheet))
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            warning(f"COMBAT_CONTEXT: Sheet unavailable for {name}: {type(exc).__name__}",
                    category="combat_events")
            others.append(f"{name}: sheet unavailable")
    if others:
        lines.append("--- OTHER PCs (not acting) ---")
        lines.extend(others)
    return "\n".join(lines)


def with_combat_context(
    messages: List[Dict[str, Any]],
    *,
    encounter_data: Dict[str, Any],
    party_tracker_data: Dict[str, Any],
    multi_pc_manager: Any,
) -> List[Dict[str, Any]]:
    """Return a copy with combat context after the leading system messages."""
    sentence = pronoun_sentence(party_tracker_data)
    if not multi_pc_manager:
        # TABLETOP MODE: Keep the stated pronouns even without a combat manager.
        return _append_pronoun_sentence(messages, sentence)
    # Imported here: narrator memory pulls the AI SDK, which startup must not load.
    from core.memory.narrator_continuity import build_people_heard_block

    active_pc = (getattr(multi_pc_manager, "current_pc_name", None)
                 or party_tracker_data.get("active_character"))
    heard = build_people_heard_block(party_tracker_data)
    blocks = [
        build_active_pc_block(encounter_data, active_pc, party_tracker_data),
        "\n\n".join(filter(None, (heard, PEOPLE_INSTRUCTIONS))),
    ]
    index = next((i for i, m in enumerate(messages) if m.get("role") != "system"), len(messages))
    added = [{"role": "system", "content": block} for block in blocks if block]
    return _append_pronoun_sentence(messages[:index] + added + messages[index:], sentence)


def _append_pronoun_sentence(
    messages: List[Dict[str, Any]], sentence: str,
) -> List[Dict[str, Any]]:
    # TABLETOP MODE: Keep this sentence in the request, not the saved turn.
    if not sentence:
        return messages
    index = next(
        (i for i in reversed(range(len(messages))) if messages[i].get("role") == "user"),
        -1,
    )
    if index < 0 or not isinstance(messages[index].get("content"), str):
        return messages
    updated = list(messages)
    updated[index] = {
        **messages[index],
        "content": messages[index]["content"] + "\n" + sentence,
    }
    return updated
