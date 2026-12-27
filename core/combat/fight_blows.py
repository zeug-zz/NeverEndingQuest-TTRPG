# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""HP crossings that the game can carry from the encounter into its story."""

from typing import Any

from core.combat.display_tags import display_combatant_names


FIGHT_BLOWS_HEADING = "Fight facts (from the game):"


def fight_blow_lines(encounter: dict[str, Any]) -> list[str]:
    """Read the encounter's distinct factual lines in first-observed order."""
    facts = encounter.get("fightBlows")
    return [line for line in facts if isinstance(line, str)] if isinstance(facts, list) else []


def fight_blow_line(
    actor: str | None,
    target: str,
    kind: str,
    hp_before: Any,
    hp_after: Any,
) -> str:
    """Describe a crossing of zero HP, leaving unknown attribution out."""
    if type(hp_before) is not int or type(hp_after) is not int or not target:
        return ""
    target = display_combatant_names(" ".join(target.split()))
    actor = display_combatant_names(" ".join(actor.split())) if actor else None
    if hp_before > 0 >= hp_after:
        if kind == "enemy":
            return f"{actor} felled {target}." if actor else ""
        return f"{actor} brought {target} down." if actor else f"{target} went down."
    if hp_before <= 0 < hp_after and kind != "enemy":
        if actor and actor.casefold() != target.casefold():
            return f"{actor} got {target} back on their feet."
        return f"{target} was back on their feet."
    return ""


def add_fight_blow(encounter: dict[str, Any], line: str) -> bool:
    """Add a distinct fact to the encounter projection."""
    lines = fight_blow_lines(encounter)
    if not line or line in lines:
        return False
    encounter["fightBlows"] = [*lines, line]
    return True


def record_fight_blow(
    encounter: dict[str, Any], actor: str | None, target: str, kind: str,
    hp_before: Any, hp_after: Any,
) -> None:
    """Record a known HP transition on the snapshot that will be persisted."""
    add_fight_blow(encounter, fight_blow_line(actor, target, kind, hp_before, hp_after))


def fight_blows_block(lines: list[str]) -> str:
    """Format the authoritative block carried by the historical fight record."""
    return "\n".join([FIGHT_BLOWS_HEADING, *("- " + line for line in lines)]) if lines else ""
