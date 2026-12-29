# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
TABLETOP MODE: What the players typed, taken out of stored history messages.

The journal, diary and story writers follow the players' own words, so slash
commands, dice reports and system text are left out here, in one place.
"""

import os
import re
from typing import Any, Dict, List, Tuple

from utils.character_identity import normalize_character_name
from utils.encoding_utils import safe_json_load

PLAYER_LINES_HEADER = "What the players typed:"

_SPEAKER = re.compile(r"^\[([^\]\n]+)\]:\s*")
_DICE_WORDS = re.compile(
    r"\b(?:i|rolled|roll|got|a|an|the|and|for|to|hit|nat|natural|damage|total|initiative|d\d+|\d+d\d+)\b",
    re.IGNORECASE,
)


def speaker_name(name: str) -> str:
    """The sheet's spelling of a party name, when it still identifies the same file."""
    identity = normalize_character_name(str(name))
    path = f"characters/{identity}.json"
    sheet = safe_json_load(path) if os.path.exists(path) else None
    shown = str((sheet or {}).get("name") or "")
    return shown if normalize_character_name(shown) == identity else name


def party_name(name: str, members: List[str]) -> str:
    """The party tracker's spelling of a tagged speaker, else the name as typed."""
    identity = normalize_character_name(name)
    return next((m for m in members if normalize_character_name(m) == identity), name)


def is_dm_note(content: str) -> bool:
    """Recognize either narrator note envelope."""
    return content.startswith(("Dungeon Master Note:", "--- WORLD STATE ---"))


def player_line(content: str, *, typed_record: bool = False) -> str:
    """Return the line a player typed in one user message, or an empty string."""
    text = str(content or "")
    if is_dm_note(text) or text.startswith(("Player:", "--- CURRENT COMBAT STATE ---")):
        delimiter = " Player:" if is_dm_note(text) else "Player:"
        text = text.partition(delimiter)[2].split("\n\nNow, continue the combat flow", 1)[0]
    elif text.startswith(("[SYSTEM]", "System:", "Error Note:", "Location transition:", "Module transition:")):
        return ""
    elif "--- PLAYER ACTION ---" in text:
        # Combat turn prompt: the typed input, then a blank line and instructions.
        text = text.split("--- PLAYER ACTION ---", 1)[1].strip().split("\n\n", 1)[0]
    elif not typed_record:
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
    """Lines one combat history message carries: kept ones, then its own."""
    lines = list(message.get("player_lines") or [])
    line = player_line(message.get("content", "")) if message.get("role") == "user" else ""
    # Untagged combat input is the system's own opening instruction.
    if is_tagged(line):
        lines.append(attributed(line))
    return lines


def keep_typed_lines(before: List[Dict[str, Any]], after: List[Dict[str, Any]]) -> None:
    """Carry lines from compressed-away combat messages onto the new summary.

    The key is private: conversation_history_for_prompt() never sends it.
    """
    lost = [line for message in before if message not in after for line in fight_lines(message)]
    target = next((message for message in after if message not in before), None)
    if lost and target is not None:
        target["player_lines"] = lost
