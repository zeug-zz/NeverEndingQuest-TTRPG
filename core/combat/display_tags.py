# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Display-only cleanup for combat mechanics markers.

The [ALREADY_APPLIED] marker tells the Narrator and validators that a mechanic
is committed. It stays in stored history and log lines. Only text that is shown
to a player passes through strip_already_applied_for_display().

Stored ids such as "Giant Rat_2" are read by players as "Giant Rat 2".
"""

import re

_ALREADY_APPLIED = re.compile(r"\[ALREADY_APPLIED\][ \t]*")
_NUMBERED_NAME = re.compile(r"\b([A-Z][A-Za-z'-]*)_(\d+)\b")


def strip_already_applied_for_display(text: str) -> str:
    """Return the text with the marker and the spaces after it removed."""
    if "[ALREADY_APPLIED]" not in text:
        return text
    return _ALREADY_APPLIED.sub("", text)


def display_combatant_names(text: str) -> str:
    """Return the text with numbered combatant ids shown with a space."""
    return _NUMBERED_NAME.sub(r"\1 \2", text)


def with_told_narration(log_message: str, narration: str) -> str:
    """Return the history record of a result whose words the table has read."""
    # TABLETOP MODE: Without this the model narrates the result a second time.
    if not narration:
        return log_message
    told = " ".join(narration.removeprefix("Dungeon Master: ").split())
    return f"{log_message} [Already told to the players: {told}]"
