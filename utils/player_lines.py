# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
TABLETOP MODE: What the players typed, taken out of stored history messages.

The journal, diary and story writers follow the players' own words, so slash
commands, dice reports and system text are left out here, in one place.
"""

import re
from typing import Any, Dict, List, Tuple

PLAYER_LINES_HEADER = "What the players typed:"

_SPEAKER = re.compile(r"^\[([^\]\n]+)\]:\s*")
_DICE_WORDS = re.compile(
    r"\b(?:i|rolled|roll|got|a|an|the|and|for|to|hit|nat|natural|damage|total|initiative|d\d+|\d+d\d+)\b",
    re.IGNORECASE,
)


def player_line(content: str) -> str:
    """Return the line a player typed in one user message, or an empty string."""
    text = str(content or "")
    if "--- PLAYER ACTION ---" in text:
        # Combat turn prompt: the typed input, then a blank line and instructions.
        text = text.split("--- PLAYER ACTION ---", 1)[1].strip().split("\n\n", 1)[0]
    elif "Player:" in text:
        text = text.split("Player:", 1)[1].split("\n\nNow, continue the combat flow", 1)[0]
    else:
        return ""
    text = " ".join(text.split("\n[Inventory Context:", 1)[0].split())
    words = _SPEAKER.sub("", text)
    if words.startswith(("/", "[SYSTEM]", "Dungeon Master Note")) or words == "Enemies turn.":
        return ""
    # Nothing but numbers and dice words is a dice report, not something to retell.
    report = re.search(r"\d", words) and not re.search(r"[A-Za-z]", _DICE_WORDS.sub("", words))
    if not words or report:
        return ""
    return text


def is_tagged(line: str) -> bool:
    """True when the line names the character who typed it."""
    return bool(_SPEAKER.match(line))


def attributed(line: str) -> str:
    """Render '[Name]: words' as 'Name: words'."""
    return _SPEAKER.sub(r"\1: ", line)


def split_player_block(text: str) -> Tuple[str, List[str]]:
    """Split prose from the verbatim player block appended to it."""
    prose, _, block = str(text or "").partition(PLAYER_LINES_HEADER)
    lines = []
    for line in block.strip().split("\n"):
        if not line.startswith("- "):
            break
        lines.append(line[2:])
    return prose.strip(), lines


def append_player_block(text: str, lines: List[str]) -> str:
    """Append players' lines, verbatim and in order, under a fixed header."""
    if not lines:
        return text
    return "\n".join([f"{text}\n\n{PLAYER_LINES_HEADER}", *(f"- {line}" for line in lines)])


def fight_lines(message: Dict[str, Any]) -> List[str]:
    """The attributed player line one combat history message carries, if any."""
    line = player_line(message.get("content", "")) if message.get("role") == "user" else ""
    # Untagged combat input is the system's own opening instruction.
    return [attributed(line)] if is_tagged(line) else []
