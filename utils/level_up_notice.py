# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Format one-time player notices for characters ready to level up."""

from typing import Callable, Optional


def due_level_up_lines(
    party_tracker: dict,
    load_sheet: Callable[[str], Optional[dict]],
    announced: set,
) -> list[str]:
    """Return level-up notices for due PCs that have not already been announced."""
    world_conditions = party_tracker.get("worldConditions", {})
    if isinstance(world_conditions, dict) and world_conditions.get(
        "activeCombatEncounter"
    ):
        return []

    party_members = party_tracker.get("partyMembers", [])
    if not isinstance(party_members, list):
        return []

    lines = []
    for name in party_members:
        if not isinstance(name, str) or not name:
            continue

        sheet = load_sheet(name)
        if not isinstance(sheet, dict):
            continue

        level = sheet.get("level", 1)
        xp = sheet.get("experience_points", 0)
        need = sheet.get("exp_required_for_next_level")
        values = (level, xp, need)
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in values
        ):
            continue
        if level >= 20 or need <= 0 or xp < need:
            continue

        key = (name.lower(), level)
        if key in announced:
            continue
        announced.add(key)

        shown = sheet.get("name") or name
        command = "/levelup" if len(party_members) == 1 else f"/levelup {shown}"
        lines.append(f"{shown} can reach level {level + 1}. Type {command}.")

    return lines
