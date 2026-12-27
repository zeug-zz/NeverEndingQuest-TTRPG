# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Combat Summary History - Historical Combat Record Helpers
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

This software is free for non-commercial and educational use.
Commercial competing use is prohibited for 2 years from release.
See LICENSE file for full terms.
"""

from utils.encoding_utils import safe_json_load
from utils.player_lines import append_player_block, fight_lines

COMBAT_HISTORY_PATH = "modules/conversation_history/combat_conversation_history.json"
HISTORICAL_COMBAT_PREFIX = "[COMBAT CONCLUDED - HISTORICAL RECORD]"
HISTORICAL_COMBAT_SUFFIX = (
    "[END OF COMBAT RECORD - Please continue the narrative after this combat]"
)
# TABLETOP MODE: The closing story must not replay the fight just played.
HISTORICAL_COMBAT_REWARD_GUARD = (
    "IMPORTANT: All XP, treasure, currency, items, and other rewards mentioned "
    "above have already been distributed by the combat system. Do NOT award them again. "
    "The players have just played this fight, so in a few sentences tell only "
    "what it leaves behind; do not retell the fight. Show the party doing the "
    "players' last stated action (for example, stepping away), without inventing "
    "a destination or changing state; Python decides place and state."
)


def historical_combat_summary(message_text: str) -> str:
    """Return the summary held inside a historical combat record message."""
    body = str(message_text or "").partition(HISTORICAL_COMBAT_PREFIX)[2]
    return body.partition(HISTORICAL_COMBAT_SUFFIX)[0].strip()


def _typed_in_fight(summary_text: str) -> list:
    """Player lines from the combat history that produced this summary."""
    history = safe_json_load(COMBAT_HISTORY_PATH)
    messages = [item for item in history if isinstance(item, dict)] if isinstance(history, list) else []
    marker = "Combat Summary:"
    # TABLETOP MODE: Only the matching fight; the file keeps the last one around.
    matches = any(
        str(item.get("content", "")).startswith(marker)
        and str(item["content"])[len(marker):].strip() in summary_text
        for item in messages
        if item.get("role") == "assistant"
    )
    return [line for item in messages for line in fight_lines(item)] if matches else []


# TABLETOP MODE: The closing story must not stand up someone who is down.
def _party_down_fact(summary_text: str) -> str:
    """Restate the party entries of the sheet-made aftermath line, if any."""
    _, found, aftermath = summary_text.rpartition("Aftermath (final;")
    before_dead, _, dead = aftermath.split("\n", 1)[0].partition(" Party dead: ")
    down = before_dead.partition(" Party down: ")[2].rstrip(".")
    dead = dead.rstrip(".")
    down = "; ".join(filter(None, (down, f"dead: {dead}" if dead else "")))
    if not (found and down):
        return ""
    return (
        "Fact from the character sheets as this fight ends, which you must not "
        f"contradict: down now are {down}. None of those named stands, wakes, "
        "speaks or acts."
    )


def build_historical_combat_summary_message(summary_text: str) -> str:
    """Wrap a combat summary in a historical-only no-replay guard."""
    normalized_summary = str(summary_text or "").strip()
    if not normalized_summary:
        normalized_summary = "Combat concluded."
    normalized_summary = append_player_block(
        normalized_summary, _typed_in_fight(normalized_summary)
    )

    message = (
        f"{HISTORICAL_COMBAT_PREFIX}\n"
        f"{normalized_summary}\n"
        f"{HISTORICAL_COMBAT_SUFFIX}\n\n"
        f"{HISTORICAL_COMBAT_REWARD_GUARD}"
    )
    # TABLETOP MODE: Said last, after the request to show the party acting.
    return "\n\n".join(filter(None, (message, _party_down_fact(normalized_summary))))
