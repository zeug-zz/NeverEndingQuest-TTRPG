# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# ============================================================================
# CUMULATIVE_SUMMARY.PY - AI CONTEXT OPTIMIZATION LAYER
# ============================================================================
#
# ARCHITECTURE ROLE: AI Integration Layer - Long-Term Memory Management
#
# This module implements intelligent conversation compression and long-term
# memory management for extended 5th edition sessions. It solves the AI context
# limitation problem while preserving module continuity.
#
# KEY RESPONSIBILITIES:
# - Compress lengthy conversation histories into coherent summaries
# - Preserve critical game state information across context reductions
# - Generate adventure logs for long-term module memory
# - Optimize AI context for better performance and token management
# - Maintain narrative continuity during session transitions
#
# COMPRESSION STRATEGY:
# - Event-based summarization preserving key decisions and outcomes
# - Character development tracking across sessions
# - Important NPC interaction preservation
# - Combat outcome summarization with consequences
# - Plot progression highlights and future hooks
#
# MEMORY OPTIMIZATION:
# - Rolling window approach for recent events
# - Hierarchical summarization for older sessions
# - Key moment extraction and preservation
# - State snapshot creation for quick context rebuilding
#
# ARCHITECTURAL INTEGRATION:
# - Used by conversation_utils.py for context management
# - Integrates with main.py for session continuity
# - Supports dm_wrapper.py with optimized context
# - Coordinates with party_tracker.json for state preservation
#
# AI INTEGRATION:
# - Specialized summarization model for narrative compression
# - Intelligent event prioritization and selection
# - Context-aware summary generation
# - Multi-session continuity maintenance
#
# This module ensures our AI can maintain coherent long-term modules
# while respecting token limitations and performance requirements.
# ============================================================================

import functools
from concurrent.futures import Future
import json
import hashlib
import re
import os
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# Import OpenAI usage tracking (safe - won't break if fails)
try:
    from utils.openai_usage_tracker import track_response

    USAGE_TRACKING_AVAILABLE = True
except:
    USAGE_TRACKING_AVAILABLE = False

    def track_response(r):
        pass


from utils.module_path_manager import ModulePathManager
from utils.file_operations import safe_write_json, safe_read_json
from utils.encoding_utils import sanitize_text, safe_json_load, safe_json_dump
from core.managers import after_move  # TABLETOP MODE
from core.managers.status_manager import (
    status_generating_summary,
    status_updating_journal,
    status_compressing_history,
)
from utils.enhanced_logger import debug, info, warning, error, set_script_name
from utils.location_context_hygiene import inject_location_provenance
from utils.llm_router import llm
from utils.llm_runtime import make_legacy_receipt_observer
# TABLETOP MODE: The journal follows what the players typed.
from utils.combat_summary_history import (
    HISTORICAL_COMBAT_PREFIX,
    historical_combat_summary,
)
from utils.player_lines import (
    append_player_block,
    attributed,
    player_line,
    split_player_block,
)
from utils.pronouns import pronoun_sentence

# Set script name for logging
set_script_name("cumulative_summary")


CHECKPOINT_KIND_TRANSITION = "transition"
CHECKPOINT_KIND_LONG_REST = "long_rest"


def _normalize_checkpoint_token(value: Any) -> str:
    """Return a normalized token suitable for checkpoint identity keys."""
    text = str(value or "").strip().lower()
    if not text:
        return "unknown"
    return re.sub(r"[^a-z0-9_\-]+", "_", text)


def _build_world_time_marker(world_conditions: Dict[str, Any]) -> str:
    """Build a deterministic world-time marker from party tracker state."""
    year = str(world_conditions.get("year", "na"))
    month = _normalize_checkpoint_token(world_conditions.get("month", "na"))
    day = str(world_conditions.get("day", "na"))
    clock = _normalize_checkpoint_token(world_conditions.get("time", "na"))
    return f"{year}-{month}-{day}-{clock}"


def _extract_checkpoint_key(entry: Dict[str, Any]) -> str:
    """Extract checkpoint key from a journal entry, if present."""
    if not isinstance(entry, dict):
        return ""

    checkpoint = entry.get("checkpoint", {})
    if isinstance(checkpoint, dict):
        return str(checkpoint.get("key", "")).strip()

    # Backward-compatible fallback if future migrations flatten this field.
    return str(entry.get("checkpoint_key", "")).strip()


def journal_checkpoint_exists(
    journal_data: Dict[str, Any], checkpoint_key: str
) -> bool:
    """Return True if journal already contains the checkpoint key."""
    if not checkpoint_key:
        return False

    entries = journal_data.get("entries", []) if isinstance(journal_data, dict) else []
    if not isinstance(entries, list):
        return False

    for entry in entries:
        if _extract_checkpoint_key(entry) == checkpoint_key:
            return True
    return False


def _build_checkpoint_metadata(
    checkpoint_kind: str,
    checkpoint_key: str,
    party_tracker_data: Dict[str, Any],
    source_location: str = "",
    source_location_id: str = "",
) -> Dict[str, Any]:
    """Build additive checkpoint metadata stored alongside journal entries."""
    world_conditions = (
        party_tracker_data.get("worldConditions", {})
        if isinstance(party_tracker_data, dict)
        else {}
    )
    source_world_time = _build_world_time_marker(world_conditions)
    module_slug = _normalize_checkpoint_token(
        party_tracker_data.get("module", "unknown")
    )

    return {
        "kind": checkpoint_kind,
        "key": checkpoint_key,
        "module": module_slug,
        "source_location": str(source_location or "").strip(),
        "source_location_id": str(source_location_id or "").strip(),
        "source_world_time": source_world_time,
    }


def build_transition_checkpoint_metadata(
    transition_content: str,
    party_tracker_data: Dict[str, Any],
    source_location: str = "",
    source_location_id: str = "",
) -> Dict[str, Any]:
    """Build deterministic metadata for transition-generated journal checkpoints."""
    canonical_transition = re.sub(
        r"\s+", " ", str(transition_content or "").strip()
    ).lower()
    key_payload = "|".join(
        [
            CHECKPOINT_KIND_TRANSITION,
            canonical_transition,
            _normalize_checkpoint_token(source_location),
            _normalize_checkpoint_token(source_location_id),
        ]
    )
    checkpoint_hash = hashlib.sha1(key_payload.encode("utf-8")).hexdigest()[:20]
    checkpoint_key = f"{CHECKPOINT_KIND_TRANSITION}:{checkpoint_hash}"
    return _build_checkpoint_metadata(
        CHECKPOINT_KIND_TRANSITION,
        checkpoint_key,
        party_tracker_data,
        source_location=source_location,
        source_location_id=source_location_id,
    )


def build_long_rest_checkpoint_metadata(
    party_tracker_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Build deterministic metadata for long-rest-generated journal checkpoints."""
    world_conditions = (
        party_tracker_data.get("worldConditions", {})
        if isinstance(party_tracker_data, dict)
        else {}
    )
    module_slug = _normalize_checkpoint_token(
        party_tracker_data.get("module", "unknown")
    )
    source_location = str(world_conditions.get("currentLocation", "")).strip()
    source_location_id = str(world_conditions.get("currentLocationId", "")).strip()
    source_world_time = _build_world_time_marker(world_conditions)
    checkpoint_key = (
        f"{CHECKPOINT_KIND_LONG_REST}:{module_slug}:"
        f"{_normalize_checkpoint_token(source_location_id)}:{source_world_time}"
    )
    return _build_checkpoint_metadata(
        CHECKPOINT_KIND_LONG_REST,
        checkpoint_key,
        party_tracker_data,
        source_location=source_location,
        source_location_id=source_location_id,
    )


def _is_rest_intent_user_message(content: str) -> bool:
    """Best-effort filter for low-signal user rest-intent messages."""
    lowered = str(content or "").strip().lower()
    if not lowered:
        return False

    rest_signals = (
        "long rest",
        "take a rest",
        "take rest",
        "we rest",
        "/rest",
    )
    return any(signal in lowered for signal in rest_signals)


def _collect_long_rest_candidate_messages(
    conversation_history_data: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Collect meaningful candidate messages for long-rest journal checkpointing."""
    if not isinstance(conversation_history_data, list) or not conversation_history_data:
        return []

    boundary_index = -1
    for i in range(len(conversation_history_data) - 1, -1, -1):
        msg = conversation_history_data[i]
        content = str(msg.get("content", ""))
        role = msg.get("role")
        if role == "user" and "Location transition:" in content:
            boundary_index = i
            break
        if role == "assistant" and "=== LOCATION SUMMARY ===" in content:
            boundary_index = i
            break

    candidates: List[Dict[str, Any]] = []
    for i in range(boundary_index + 1, len(conversation_history_data)):
        msg = conversation_history_data[i]
        role = msg.get("role")
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            continue
        if role == "user":
            # TABLETOP MODE: A DM note carrying typed words is the player's turn.
            typed = player_line(content)
            if content.startswith("Dungeon Master Note:") and not typed:
                continue
            if content.startswith(
                (
                    "Location transition:",
                    "Module transition:",
                    "Error Note:",
                )
            ):
                continue
            if _is_rest_intent_user_message(typed or content):
                continue
        if role == "assistant" and content.startswith("[SYSTEM]"):
            continue
        candidates.append(msg)

    return candidates


def _diary_page_system(location_name: str) -> str:
    """System message for the one diary-page call (TABLETOP MODE)."""
    return f"""You write one page of the players' diary: what happened during this one visit to {location_name}, from arriving to leaving. The players read it and may publish it.

Tell it warmly, as a good storyteller retells an evening to the people who were there: past tense, third person, three to six short paragraphs, no headings or lists. Bring the visit to life with the sights, sounds and moments the record describes. Give each character who did something their moment, keep the jokes and banter, and set the players' own words into the story, quoted exactly. A quiet visit gets a shorter page.

Tell only what the record says:
- A "Player:" line is what a player typed for their character. What a character tried or asked happened only as far as the Dungeon Master's reply shows. A joke, boast, insult or claim stays that character's words; never state it as fact. Keep the players' best lines, quoted exactly.
- Use "he" or "she" only where the record uses it for that person; otherwise use the name.
- Add no place, home, past, family or relationship, motive, feeling or object that the record does not give. A described feature, warning or possibility is not something that happened.
- Where the record disagrees with itself, take the latest statement.
- End where the record ends. If the party sets off for somewhere else, say they set off, not that they arrived.
- Keep what matters later: what was learned, promised, bought, paid, given or found, and who joined or left. No dice, hit points or rules words.

The FACTS come from the game and outrank anything in the record."""


def _party_entries(entries: Any) -> List[Tuple[str, str]]:
    """(name, role) pairs from tracker entries; strings or dicts, blanks dropped."""
    if not isinstance(entries, list):
        return []
    pairs: List[Tuple[str, str]] = []
    for entry in entries:
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            role = str(entry.get("role") or "").strip()
        else:
            name, role = str(entry or "").strip(), ""
        if name:
            pairs.append((name, role))
    return pairs


def _character_sheet(module: str, name: str) -> Optional[Dict[str, Any]]:
    """The character's sheet, or None when the module is unknown or the sheet is unreadable."""
    if not module:
        return None
    sheet = safe_read_json(ModulePathManager(module).get_character_path(name))
    return sheet if isinstance(sheet, dict) else None


def _is_dead(sheet: Optional[Dict[str, Any]]) -> bool:
    """True when the sheet's status is 'dead' (case-insensitive)."""
    return str((sheet or {}).get("status") or "").strip().lower() == "dead"


def _diary_fact_lines(
    location_name: str, party_tracker_data: Any, *,
    messages: Optional[List[Dict[str, Any]]] = None, recovered: bool = False,
) -> List[str]:
    """TABLETOP MODE: The game's facts for the diary page; unknown parts are left out."""
    from utils.authoritative_state_packet import unique_companions  # TABLETOP MODE: imported on use; loading it early splits the path finder module

    tracker = party_tracker_data if isinstance(party_tracker_data, dict) else {}
    module = str(tracker.get("module") or "").strip()
    players: List[str] = []
    companions: List[str] = []
    dead: List[str] = []
    for name, _role in _party_entries(tracker.get("partyMembers")):
        sheet = _character_sheet(module, name)
        # The sheet's own name gives the capitalisation; the tracker string is the fallback.
        display = str((sheet or {}).get("name") or "").strip() or name
        players.append(display)
        if _is_dead(sheet):
            dead.append(display)
    for name, role in _party_entries(unique_companions(tracker.get("partyNPCs"))):
        companions.append(f"{name} ({role})" if role else name)
        if _is_dead(_character_sheet(module, name)):
            dead.append(name)

    lines = [f"Place of this visit: {location_name}"]
    if players:
        lines.append("Player characters: " + ", ".join(players))
    # TABLETOP MODE: Recover these from this visit only, never today's encounter.
    from core.combat.fight_blows import FIGHT_BLOWS_HEADING

    for message in messages or []:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, str) or not content.startswith(HISTORICAL_COMBAT_PREFIX):
            continue
        summary, _ = split_player_block(historical_combat_summary(content))
        block = summary.partition("\n" + FIGHT_BLOWS_HEADING + "\n")[2]
        lines.extend(line[2:] for line in block.splitlines() if line.startswith("- "))
    # TABLETOP MODE: a recovered page is older than today's companions and deaths, so it keeps only the visit's facts.
    if recovered:
        return lines
    if companions:
        lines.append("Companions (not players): " + ", ".join(companions))
    if dead:
        lines.append("Dead: " + ", ".join(dead))
    return lines


def _write_diary_page(
    location_name: str,
    messages: List[Dict[str, Any]],
    party_tracker_data: Optional[Dict[str, Any]],
    *,
    recovered: bool = False,
) -> Optional[str]:
    """TABLETOP MODE: One diary page, written from the record and the game's facts in one call."""
    status_generating_summary()
    debug_print(f"Writing diary page for {location_name}")
    facts = "\n".join(
        _diary_fact_lines(location_name, party_tracker_data, messages=messages, recovered=recovered)
    )
    page_content = f"FACTS\n{facts}\n\nRECORD\n{_scene_transcript(location_name, messages)}"
    # TABLETOP MODE: Pronouns are outbound context, not part of the saved record.
    sentence = pronoun_sentence(party_tracker_data)
    if sentence:
        page_content += "\n" + sentence
    page_messages = [
        {"role": "system", "content": _diary_page_system(location_name)},
        {"role": "user", "content": page_content},
    ]
    try:
        observer = make_legacy_receipt_observer(
            legacy_context={"function": "_write_diary_page", "purpose": "journal_summary"},
            g10_source_id="core/ai/cumulative_summary.py:cumulative_summary",
            track_usage=USAGE_TRACKING_AVAILABLE,
        )
        page = llm.call(
            task="adventure_summary",
            messages=page_messages,
            json_output=False,
            observer=observer,
        )
        page = sanitize_text(page.strip())
        debug_print(f"Diary page written for {location_name}")
        return page
    except Exception as e:
        debug_print(f"ERROR: Failed to write diary page for {location_name}: {str(e)}")
        return None


def generate_enhanced_summary_from_messages(
    location_name: str,
    location_messages: List[Dict[str, Any]],
    party_tracker_data: Optional[Dict[str, Any]] = None,
    *,
    recovered: bool = False,
) -> Optional[str]:
    """Journal entry for one visit: the diary page, then the players' own lines."""
    if not location_messages:
        return None

    page = _write_diary_page(
        location_name, location_messages, party_tracker_data, recovered=recovered
    )
    if not page:
        return None

    # TABLETOP MODE: The players' own words follow the page verbatim, so no model drops them.
    return append_player_block(page, _typed_lines(location_messages))


def _typed_lines(messages: List[Dict[str, Any]]) -> List[str]:
    """Attributed player lines in order, including those inside combat records."""
    lines: List[str] = []
    for message in messages:
        content = str(message.get("content", ""))
        if message.get("role") != "user":
            continue
        if content.startswith(HISTORICAL_COMBAT_PREFIX):
            lines.extend(split_player_block(historical_combat_summary(content))[1])
        elif player_line(content):
            lines.append(attributed(player_line(content)))
    return lines


def debug_print(text, log_to_file=True):
    """Print debug message and optionally log to file"""
    debug(f"PROCESSING: {text}", category="cumulative_summary")
    if log_to_file and not after_move.in_job():  # TABLETOP MODE: no shared debug dump from a job.
        try:
            with open("modules/logs/cumulative_summary_debug.log", "a") as log_file:
                log_file.write(
                    f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - {text}\n"
                )
        except Exception as e:
            error(
                f"FAILURE: Could not write to debug log file: {str(e)}",
                category="file_operations",
            )


def load_json_file(file_path):
    """Load a JSON file with error handling and encoding sanitization"""
    try:
        return safe_json_load(file_path)
    except FileNotFoundError:
        debug_print(f"File not found: {file_path}")
        return None
    except json.JSONDecodeError as e:
        debug_print(f"Invalid JSON in {file_path}: {str(e)}")
        return None
    except Exception as e:
        debug_print(f"Error loading {file_path}: {str(e)}")
        return None


def save_json_file(file_path, data):
    """Save data to a JSON file with error handling and encoding sanitization"""
    try:
        safe_json_dump(data, file_path)
        return True
    except Exception as e:
        debug_print(f"Error saving {file_path}: {str(e)}")
        return False


def extract_location_from_conversation(conversation_history):
    """Extract the current location from recent conversation messages"""
    for msg in reversed(conversation_history):
        if msg.get("role") == "user" and "Current location:" in msg.get("content", ""):
            # Extract location from DM note
            content = msg["content"]
            loc_match = content.find("Current location:")
            if loc_match != -1:
                loc_text = content[loc_match:].split(".")[0]
                # Extract location name (before the ID in parentheses)
                if "(" in loc_text:
                    location_name = (
                        loc_text.split("(")[0].replace("Current location:", "").strip()
                    )
                    # Handle encoding issues - normalize the location name
                    # Replace common problematic characters
                    location_name = location_name.replace("\u2019", "'")
                    location_name = location_name.replace("\u2018", "'")
                    location_name = location_name.replace("\u201c", '"')
                    location_name = location_name.replace("\u201d", '"')
                    location_name = location_name.replace("\u2014", "-")
                    location_name = location_name.replace("\u2013", "-")
                    location_name = location_name.replace("\u00e2\u20ac\u2122", "'")
                    location_name = location_name.replace("\u00e2\u20ac\u2122", "'")
                    location_name = location_name.replace("\u00e2\u20ac\u201d", "-")
                    location_name = location_name.replace("\u00e2\u20ac\u02dc", "'")
                    location_name = location_name.replace("\u00e2\u20ac\u0153", '"')
                    location_name = location_name.replace("\u00e2\u20ac", '"')
                    return location_name
    return "Unknown Location"


def extract_location_id_from_conversation(conversation_history):
    """Extract the current location ID (e.g., R01, R02) from recent conversation messages"""
    import re

    for msg in reversed(conversation_history):
        if msg.get("role") == "user" and "Current location:" in msg.get("content", ""):
            # Extract location ID from DM note
            content = msg["content"]
            # Look for pattern like (R01) or (R02) etc.
            id_match = re.search(r"\(([A-Z]\d+)\)", content)
            if id_match:
                return id_match.group(1)  # Return just the ID without parentheses
    return None


def get_session_start_index(conversation_history):
    """Find where the current play session starts in conversation history"""
    # Look for the first user message after the system prompts
    for i, msg in enumerate(conversation_history):
        if msg.get("role") == "user" and not msg.get("content", "").startswith(
            "Adventure History Context:"
        ):
            # This is likely the first actual player input of the session
            return i
    return 0


def build_location_summaries_from_conversation(conversation_history):
    """
    Build location summaries from the current conversation history only.
    This creates summaries for each location visited during the current play session.
    """
    debug_print("Building location summaries from current conversation")

    session_start = get_session_start_index(conversation_history)
    debug_print(f"Session starts at index {session_start}")

    # Track location changes and collect messages for each location
    location_segments = []
    current_location = None
    current_segment = []

    for i in range(session_start, len(conversation_history)):
        msg = conversation_history[i]

        # Check for location changes in user messages (DM notes)
        if msg.get("role") == "user" and "Current location:" in msg.get("content", ""):
            new_location = extract_location_from_conversation([msg])

            if (
                current_location
                and current_location != new_location
                and current_segment
            ):
                # Save the previous location's messages
                location_segments.append(
                    {"location": current_location, "messages": current_segment.copy()}
                )
                current_segment = []

            current_location = new_location

        # Add message to current segment (skip system messages and adventure history)
        if msg.get("role") != "system" and not (
            msg.get("role") == "user"
            and msg.get("content", "").startswith("Adventure History Context:")
        ):
            current_segment.append(msg)

        # Also check for location transitions in assistant messages
        if msg.get("role") == "assistant" and "transitionLocation" in msg.get(
            "content", ""
        ):
            # This is a transition message, should trigger a segment save
            if current_location and current_segment and len(current_segment) > 2:
                # Make sure we haven't already saved this segment
                if (
                    not location_segments
                    or location_segments[-1].get("location") != current_location
                ):
                    location_segments.append(
                        {
                            "location": current_location,
                            "messages": current_segment.copy(),
                        }
                    )
                    debug_print(
                        f"Saved segment for {current_location} due to transition"
                    )

    # Save the final location segment
    if current_location and current_segment:
        location_segments.append(
            {"location": current_location, "messages": current_segment}
        )

    debug_print(f"Found {len(location_segments)} location segments in current session")

    # Generate summaries for each location
    summaries = []
    for segment in location_segments:
        if len(segment["messages"]) > 2:  # Only summarize if there's meaningful content
            summary = generate_location_summary(
                segment["location"], segment["messages"]
            )
            if summary:
                summaries.append({"location": segment["location"], "summary": summary})

    return summaries


def _scene_transcript(location_name: str, messages: List[Dict[str, Any]]) -> str:
    """The visit's record as the chronicler and the diary page read it."""
    dialogue = f"Events in {location_name}:\n\n"
    for message in messages:
        role = message.get("role")
        content = message.get("content", "")

        if role == "assistant":
            # Extract narration from JSON if present
            if content.strip().startswith("{"):
                try:
                    parsed = json.loads(content)
                    narration = parsed.get("narration", content)
                    dialogue += f"Dungeon Master: {narration}\n\n"
                except:
                    dialogue += f"Dungeon Master: {content}\n\n"
            else:
                dialogue += f"Dungeon Master: {content}\n\n"
        elif role == "user":
            # TABLETOP MODE: A fight reaches the journal as its combat record.
            if content.startswith(HISTORICAL_COMBAT_PREFIX):
                summary, lines = split_player_block(historical_combat_summary(content))
                dialogue += f"Combat record: {summary}\n\n"
                dialogue += "".join(f"Player: {line}\n\n" for line in lines)
            # Extract player content from DM notes
            elif player_line(content):
                dialogue += f"Player: {player_line(content)}\n\n"
    return dialogue


def generate_location_summary(
    location_name, messages, party_tracker_data=None, *, recovered: bool = False
):
    """Generate a summary for what happened in a specific location"""
    status_generating_summary()
    debug_print(f"Generating summary for {location_name}")

    # Extract conversation content
    dialogue = _scene_transcript(location_name, messages)

    # TABLETOP MODE: the notes read the game's facts first; they outrank the record.
    facts = "\n".join(
        _diary_fact_lines(location_name, party_tracker_data, messages=messages, recovered=recovered)
    )
    memory_content = f"FACTS\n{facts}\n\nRECORD\n{dialogue}"
    # TABLETOP MODE: Pronouns are outbound context, not part of the saved record.
    sentence = pronoun_sentence(party_tracker_data)
    if sentence:
        memory_content += "\n" + sentence
    # Create summary prompt
    messages = [
        {
            "role": "system",
            "content": f"""You write the Narrator's memory of one visit to {location_name}. The record below will be deleted: these notes are all the Narrator will know of this visit, hours later. Write short plain notes, not prose.

Use these headings, with "- " lines under each, and leave out a heading that has nothing:
Happened: what the party did, in order, and how the visit ended.
People: who was met, what they said and what they want.
Promises and debts: promises, debts, agreements, threats and lies, and who made them.
Given and taken: things and money given, bought, paid, found, offered or refused, with amounts.
Learned: facts, directions, warnings and clues, and who said them.
Left undone: open questions, unanswered offers, things seen but not examined.
Players' words: lines and made-up names others will remember, quoted exactly, with the speaker.

Rules:
- Only what the record says. A "Player:" line is what a player typed; what was tried or asked happened only as far as the Dungeon Master's reply shows. A joke, boast or claim stays that character's words.
- Use "he" or "she" only where the record does; otherwise use the name.
- A described feature, warning or possibility is not something that happened.
- Where the record disagrees with itself, take the latest statement. End where the record ends.
- Keep every name, price and number, and who did what to whom, including small acts: a gift, a threat, a boast, a gesture, a remark about someone.
- Spell every name as the FACTS spell it, with the same capitals.
- Where a price or amount changed, the last one is the price.
- Say each thing once, in as few words as it takes. A quiet visit gets a few lines; never more than 380 words.
The FACTS come from the game and outrank anything in the record.""",
        },
        {"role": "user", "content": memory_content},
    ]

    try:
        observer = make_legacy_receipt_observer(
            legacy_context={"function": "generate_location_summary", "purpose": "location_summary"},
            g10_source_id="core/ai/cumulative_summary.py:cumulative_summary",
            track_usage=USAGE_TRACKING_AVAILABLE,
        )
        summary = llm.call(
            task="adventure_summary",
            messages=messages,
            json_output=False,
            observer=observer,
        ).strip()
        # Sanitize AI response to prevent encoding issues
        summary = sanitize_text(summary)
        debug_print(f"Summary generated for {location_name}")
        return summary
    except Exception as e:
        debug_print(f"ERROR: Failed to generate summary for {location_name}: {str(e)}")
        return None


def get_cumulative_adventure_summary():
    """
    Build a cumulative adventure summary from the current play session only.
    Returns a formatted string containing summaries of locations visited this session.
    """
    debug_print("Building cumulative adventure summary for current session")

    # Load current conversation history
    conversation_history = safe_read_json(
        "modules/conversation_history/conversation_history.json"
    )
    if not conversation_history:
        debug_print("No conversation history found")
        return ""

    # Get summaries for this session
    location_summaries = build_location_summaries_from_conversation(
        conversation_history
    )

    if not location_summaries:
        debug_print("No location summaries generated for current session")
        return ""

    # Build the cumulative summary
    summary_parts = []
    summary_parts.append("=== CURRENT SESSION SUMMARY ===\n")
    summary_parts.append("Summary of locations visited during this play session:\n")

    for loc_summary in location_summaries:
        summary_parts.append(f"\n{loc_summary['location']}:")
        summary_parts.append("-" * len(loc_summary["location"] + ":"))
        summary_parts.append(loc_summary["summary"])
        summary_parts.append("")  # Blank line between entries

    cumulative_summary = "\n".join(summary_parts)
    debug_print(f"Built cumulative summary with {len(cumulative_summary)} characters")

    return cumulative_summary


def clean_old_summaries_from_conversation(conversation_history):
    """
    Remove old-style summary messages and error notes from conversation history.
    """
    debug_print("Cleaning old-style summaries from conversation history")
    cleaned_history = []
    removed_count = 0

    for msg in conversation_history:
        # Skip old-style summary messages, adventure history messages, and error notes
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if (
                content.startswith("Summary of previous interactions:")
                or content.startswith("Adventure History Context:")
                or content.startswith("Error Note:")
            ):
                removed_count += 1
                continue
        cleaned_history.append(msg)

    if removed_count > 0:
        debug_print(f"Removed {removed_count} old summary messages and error notes")

    return cleaned_history


def _segment_to_compress(conversation_history):
    """The cleaned history, the bounds of the visit just ended and its messages."""
    conversation_history = clean_old_summaries_from_conversation(conversation_history)

    # Find the most recent location transition message
    transition_index = None
    for i in range(len(conversation_history) - 1, -1, -1):
        msg = conversation_history[i]
        if msg.get("role") == "user" and "Location transition:" in msg.get(
            "content", ""
        ):
            transition_index = i
            debug_print(f"Found transition at index {i}: {msg.get('content', '')}")
            break

    if transition_index is None:
        debug_print("No location transition found in conversation history")
        return conversation_history, None, None, []

    # Find the previous marker (transition, adventure history, or last system message)
    previous_marker_index = None

    # Look backwards from the transition
    for i in range(transition_index - 1, -1, -1):
        msg = conversation_history[i]

        # Stop at previous transition
        if msg.get("role") == "user" and "Location transition:" in msg.get(
            "content", ""
        ):
            previous_marker_index = i
            debug_print(f"Found previous transition at index {i}")
            break

        # Stop at assistant summary (from previous compression)
        if msg.get("role") == "assistant" and "=== LOCATION SUMMARY ===" in msg.get(
            "content", ""
        ):
            previous_marker_index = i
            debug_print(f"Found previous summary at index {i}")
            break

    # If no previous marker found, find the last system message
    if previous_marker_index is None:
        for i in range(transition_index - 1, -1, -1):
            if conversation_history[i].get("role") == "system":
                previous_marker_index = i
                debug_print(f"Using last system message at index {i} as start marker")

    # If still nothing, start from beginning
    if previous_marker_index is None:
        previous_marker_index = -1

    debug_print(
        f"Collecting messages from index {previous_marker_index + 1} to {transition_index - 1}"
    )

    # Collect messages to summarize (between markers, excluding the markers themselves)
    messages_to_summarize = []
    for i in range(previous_marker_index + 1, transition_index):
        msg = conversation_history[i]
        # Include all messages except system messages and error notes
        if msg.get("role") == "system":
            continue
        if msg.get("role") == "user" and msg.get("content", "").startswith(
            "Error Note:"
        ):
            continue
        messages_to_summarize.append(msg)

    debug_print(f"Found {len(messages_to_summarize)} messages to summarize")

    return conversation_history, transition_index, previous_marker_index, messages_to_summarize


def prefetch_transition_summaries(
    conversation_history: list[dict], party_tracker_data: dict, leaving_location_name: str,
) -> dict[str, Future]:
    """TABLETOP MODE: start independent journal and history summaries side by side."""
    ready = {
        "journal": after_move.submit(functools.partial(
            generate_enhanced_adventure_summary,
            conversation_history, party_tracker_data, leaving_location_name,
        ))
    }
    messages = _segment_to_compress(conversation_history)[3]
    if messages:
        ready["history"] = after_move.submit(
            # TABLETOP MODE: the notes carry the game's facts from the same tracker.
            functools.partial(
                generate_location_summary, leaving_location_name, messages,
                party_tracker_data=party_tracker_data,
            )
        )
    return ready


def compress_conversation_history_on_transition(
    conversation_history, leaving_location_name, ready_summary=None, *,
    party_tracker_data: dict | None = None,
):
    """
    Compress conversation history when transitioning out of a location.
    Creates a summary of the location being left and removes those messages.
    Uses location transition messages as markers.
    Returns the compressed conversation history.
    """
    status_compressing_history()
    debug_print(
        f"Compressing conversation history when leaving {leaving_location_name}"
    )
    debug_print(f"Total messages in history: {len(conversation_history)}")

    conversation_history, transition_index, previous_marker_index, messages_to_summarize = (
        _segment_to_compress(conversation_history)
    )
    if transition_index is None:
        return conversation_history

    # Generate summary if we have messages to summarize
    if len(messages_to_summarize) > 0:
        summary = (
            ready_summary.result()
            if ready_summary is not None
            else generate_location_summary(
                leaving_location_name, messages_to_summarize, party_tracker_data
            )
        )

        if summary:
            # Build the new conversation history
            new_history = []

            # 1. Keep everything up to and including the previous marker
            for i in range(0, previous_marker_index + 1):
                new_history.append(conversation_history[i])

            # 2. Insert the summary as an assistant message
            summary_content = f"=== LOCATION SUMMARY ===\n\n{leaving_location_name}:\n{'-' * len(leaving_location_name + ':')}\n{summary}"
            location_id_match = re.search(r"\(([A-Z]+\d+)\)", leaving_location_name)
            location_id = location_id_match.group(1) if location_id_match else "unknown"
            # TABLETOP MODE: later moves must not change a queued visit's provenance.
            party_tracker = (
                party_tracker_data if party_tracker_data is not None
                else safe_json_load("party_tracker.json") or {}
            )
            world_conditions = (
                party_tracker.get("worldConditions", {})
                if isinstance(party_tracker, dict)
                else {}
            )
            summary_message = {
                "role": "assistant",
                "content": inject_location_provenance(
                    summary_content,
                    str(party_tracker.get("module", "") or "").replace(" ", "_"),
                    str(world_conditions.get("currentAreaId", "") or "unknown"),
                    location_id,
                    "location_summary",
                ),
            }
            new_history.append(summary_message)

            # 3. Add everything from the transition onwards (including the transition itself)
            for i in range(transition_index, len(conversation_history)):
                new_history.append(conversation_history[i])

            debug_print(
                f"Compressed history from {len(conversation_history)} to {len(new_history)} messages"
            )
            debug_print(
                f"Removed {len(messages_to_summarize)} messages from {leaving_location_name}"
            )

            return new_history
        else:
            debug_print("Failed to generate summary")
            return conversation_history
    else:
        debug_print(f"No messages to summarize for {leaving_location_name}")
        return conversation_history


def generate_enhanced_adventure_summary(
    conversation_history_data,
    party_tracker_data,
    leaving_location_name,
    *,
    recovered: bool = False,
):
    """
    Generate an enhanced adventure summary when leaving a location.
    This is called by the transition handler to create journal entries.
    """
    debug_print(f"Generating enhanced adventure summary for {leaving_location_name}")

    # Find the most recent location transition message
    transition_index = None
    for i in range(len(conversation_history_data) - 1, -1, -1):
        msg = conversation_history_data[i]
        if msg.get("role") == "user" and "Location transition:" in msg.get(
            "content", ""
        ):
            transition_index = i
            debug_print(
                f"Found most recent transition at index {i}: {msg.get('content', '')}"
            )
            break

    if transition_index is None:
        debug_print("No location transition found in conversation history")
        return None

    # Find the previous boundary (either another transition or the last system message)
    previous_boundary_index = None

    # Look backwards from the current transition
    for i in range(transition_index - 1, -1, -1):
        msg = conversation_history_data[i]

        # Stop at previous transition
        if msg.get("role") == "user" and "Location transition:" in msg.get(
            "content", ""
        ):
            previous_boundary_index = i
            debug_print(f"Found previous transition at index {i}")
            break

        # Stop at location summary (from previous compression)
        if msg.get("role") == "assistant" and "=== LOCATION SUMMARY ===" in msg.get(
            "content", ""
        ):
            previous_boundary_index = i
            debug_print(f"Found previous location summary at index {i}")
            break

    # If no previous transition found, find the last system message
    if previous_boundary_index is None:
        for i in range(transition_index - 1, -1, -1):
            if conversation_history_data[i].get("role") == "system":
                previous_boundary_index = i
                debug_print(f"Using last system message at index {i} as boundary")

        # If still nothing, start from beginning
        if previous_boundary_index is None:
            previous_boundary_index = -1
            debug_print("Starting from beginning of conversation")

    # Collect messages between boundaries (excluding the boundaries themselves)
    location_messages = []
    for i in range(previous_boundary_index + 1, transition_index):
        msg = conversation_history_data[i]
        # Include all messages except system messages
        if msg.get("role") != "system":
            location_messages.append(msg)

    debug_print(f"Collected {len(location_messages)} messages for location summary")

    if not location_messages:
        debug_print(f"No messages found for location {leaving_location_name}")
        return None

    return generate_enhanced_summary_from_messages(
        leaving_location_name,
        location_messages,
        party_tracker_data,
        recovered=recovered,
    )


def update_journal_with_summary(
    adventure_summary,
    party_tracker_data,
    location_name,
    checkpoint_metadata=None,
    *,
    staged: bool = False,
):
    """
    Update the journal with the new adventure summary.
    This adds to the journal but doesn't affect conversation history.
    """
    if after_move.in_job():  # TABLETOP MODE: the pause/barrier caller owns the journal.
        raise RuntimeError("After-move workers cannot write the journal")
    if not staged:  # TABLETOP MODE: apply must not interrupt the ready prompt.
        status_updating_journal()
    debug_print(f"Updating journal with summary for {location_name}")

    journal_data = safe_read_json("journal.json")
    if not isinstance(journal_data, dict):
        journal_data = {"entries": []}
    entries = journal_data.get("entries", [])
    if not isinstance(entries, list):
        entries = []
    journal_data["entries"] = entries

    checkpoint_key = ""
    if isinstance(checkpoint_metadata, dict):
        checkpoint_key = str(checkpoint_metadata.get("key", "")).strip()
    # TABLETOP MODE: a transition key has no time, so only the last entry marks a
    # retry; a later repeat of the same trip is journaled.
    compared = journal_data
    if checkpoint_key and checkpoint_metadata.get("kind") == CHECKPOINT_KIND_TRANSITION:
        compared = {"entries": entries[-1:]}
    if checkpoint_key and journal_checkpoint_exists(compared, checkpoint_key):
        debug_print(
            f"Skipping duplicate journal checkpoint write for key '{checkpoint_key}'"
        )
        return False

    world_conditions = party_tracker_data.get("worldConditions", {})
    new_entry = {
        "date": f"{world_conditions.get('year', 'N/A')} {world_conditions.get('month', 'N/A')} {world_conditions.get('day', 'N/A')}",
        "time": world_conditions.get("time", "N/A"),
        "location": location_name,
        "summary": adventure_summary,
    }

    if isinstance(checkpoint_metadata, dict):
        new_entry["checkpoint"] = checkpoint_metadata

    entries.append(new_entry)

    if safe_write_json("journal.json", journal_data):
        debug_print("Journal updated successfully")

        # Process memories for companion NPCs
        try:
            from core.memories.companion_memory import (
                CompanionMemoryManager,
                build_companion_memory_participants,
            )

            memory_manager = CompanionMemoryManager()

            party_npcs, party_members = build_companion_memory_participants(
                party_tracker_data
            )

            # Process the journal entry for memories
            if party_npcs:
                memories_created = memory_manager.process_journal_entry(
                    new_entry,
                    party_npcs,
                    party_members=party_members,
                )

                if memories_created:
                    debug_print(
                        f"Created memories for: {', '.join(memories_created.keys())}"
                    )

                    # Auto-compress the memories for AI consumption
                    try:
                        import subprocess

                        result = subprocess.run(
                            [sys.executable, "scripts/memory_management/compress_memories.py"],
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                        if result.returncode == 0:
                            debug_print("Compressed memories for AI consumption")
                    except Exception as compress_error:
                        debug_print(
                            f"Memory compression failed (non-fatal): {compress_error}"
                        )
        except Exception as e:
            # Don't let memory system errors break journal updates
            debug_print(f"Memory processing error (non-fatal): {e}")

        return True
    else:
        debug_print("Failed to update journal")
        if staged:
            raise OSError("Could not write journal checkpoint")
        return False


def maybe_create_long_rest_journal_checkpoint(
    conversation_history_data,
    party_tracker_data,
):
    """Attempt long-rest journal checkpoint creation (caller remains fail-open)."""
    world_conditions = (
        party_tracker_data.get("worldConditions", {})
        if isinstance(party_tracker_data, dict)
        else {}
    )
    location_name = str(
        world_conditions.get("currentLocation")
        or world_conditions.get("currentLocationId")
        or "Unknown Location"
    ).strip()

    checkpoint_metadata = build_long_rest_checkpoint_metadata(party_tracker_data)
    checkpoint_key = str(checkpoint_metadata.get("key", "")).strip()

    journal_data = safe_read_json("journal.json")
    if not isinstance(journal_data, dict):
        journal_data = {"entries": []}

    if checkpoint_key and journal_checkpoint_exists(journal_data, checkpoint_key):
        debug_print(
            f"Long-rest checkpoint '{checkpoint_key}' already journaled; skipping duplicate"
        )
        return {
            "status": "duplicate",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
        }

    candidate_messages = _collect_long_rest_candidate_messages(
        conversation_history_data
    )
    if not candidate_messages:
        debug_print("Long-rest journal no-op: no meaningful unjournaled delta")
        return {
            "status": "no_delta",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
            "message_count": 0,
        }

    meaningful_user_turns = sum(
        1 for msg in candidate_messages if msg.get("role") == "user"
    )
    meaningful_assistant_turns = sum(
        1 for msg in candidate_messages if msg.get("role") == "assistant"
    )
    if meaningful_user_turns == 0 or meaningful_assistant_turns == 0:
        debug_print(
            "Long-rest journal no-op: insufficient turn delta after duplicate/noise filtering"
        )
        return {
            "status": "no_delta",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
            "message_count": len(candidate_messages),
        }

    enhanced_summary = generate_enhanced_summary_from_messages(
        location_name,
        candidate_messages,
        party_tracker_data,
    )
    if not enhanced_summary:
        debug_print("Long-rest journal degraded: summary generation unavailable")
        return {
            "status": "degraded",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
            "message_count": len(candidate_messages),
        }

    write_success = update_journal_with_summary(
        enhanced_summary,
        party_tracker_data,
        location_name,
        checkpoint_metadata=checkpoint_metadata,
    )
    if write_success:
        return {
            "status": "written",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
            "message_count": len(candidate_messages),
        }

    latest_journal = safe_read_json("journal.json")
    if isinstance(latest_journal, dict) and journal_checkpoint_exists(
        latest_journal, checkpoint_key
    ):
        return {
            "status": "duplicate",
            "checkpoint_key": checkpoint_key,
            "location": location_name,
            "message_count": len(candidate_messages),
        }

    return {
        "status": "degraded",
        "checkpoint_key": checkpoint_key,
        "location": location_name,
        "message_count": len(candidate_messages),
    }


def _visit_history(conversation_history: list, info: dict) -> list:
    """TABLETOP MODE: system messages, one departed visit and its departure."""
    return [
        *(
            msg for msg in conversation_history[: info["prev_boundary"] + 1]
            if msg.get("role") == "system"
        ),
        *info["messages"],
        # The visit ends at its departure, as the live path's snapshot does.
        {"role": "user", "content": info["departure_message"]},
    ]


def check_and_compact_missing_summaries(conversation_history, party_tracker_data):
    """
    Scan conversation history for location transitions without summaries and generate them.
    This function prevents double-compacting by checking for existing summaries.
    Returns the updated conversation history.
    """
    debug_print("Checking for missing location summaries")

    if not conversation_history or len(conversation_history) < 2:
        return conversation_history

    # First, find all location transitions
    transitions = []
    for i, msg in enumerate(conversation_history):
        if msg.get("role") == "user" and "Location transition:" in msg.get(
            "content", ""
        ):
            transitions.append(i)

    debug_print(f"Found {len(transitions)} total transitions")

    # Track locations that need summaries
    missing_summaries = []
    already_summarized_count = 0

    # Check each transition
    for i, trans_idx in enumerate(transitions):
        msg = conversation_history[trans_idx]

        # Check if next message is already a location summary
        is_already_summarized = False
        if trans_idx + 1 < len(conversation_history):
            next_msg = conversation_history[trans_idx + 1]
            if next_msg.get(
                "role"
            ) == "assistant" and "=== LOCATION SUMMARY ===" in next_msg.get(
                "content", ""
            ):
                already_summarized_count += 1
                is_already_summarized = True

        if not is_already_summarized:
            # This transition needs a summary
            # The content to summarize is AFTER this transition (the location we're arriving at)
            # We need to find where we LEAVE this location (the next transition FROM this location)

            # Extract the destination location from this transition
            try:
                import re

                transition_content = msg.get("content", "")

                # Try new format with IDs first
                id_pattern = (
                    r"Location transition: (.+?) \(([A-Z]\d+)\) to (.+?) \(([A-Z]\d+)\)"
                )
                id_match = re.match(id_pattern, transition_content)

                if id_match:
                    arriving_location_name = id_match.group(3).strip()
                    arriving_location_id = id_match.group(4)
                else:
                    # Fall back to old format
                    parts = transition_content.split(" to ")
                    if len(parts) == 2:
                        arriving_location_name = parts[1].strip()
                        arriving_location_id = None
                    else:
                        debug_print(f"Could not parse transition at index {trans_idx}")
                        continue

                # Find the next transition FROM this location
                next_boundary = None
                for j in range(i + 1, len(transitions)):
                    next_trans_idx = transitions[j]
                    next_trans_msg = conversation_history[next_trans_idx]
                    next_trans_content = next_trans_msg.get("content", "")

                    # Check if this transition is FROM our arriving location
                    if arriving_location_id:
                        # Use ID if available
                        if (
                            f" {arriving_location_name} ({arriving_location_id}) to"
                            in next_trans_content
                        ):
                            next_boundary = next_trans_idx
                            break
                    else:
                        # Use name only
                        if next_trans_content.startswith(
                            f"Location transition: {arriving_location_name} to"
                        ):
                            next_boundary = next_trans_idx
                            break

                # If no next transition found, this is the current active location - don't compact it
                if next_boundary is None:
                    debug_print(
                        f"No departure transition found for {arriving_location_name} - this is the current active location, skipping"
                    )
                    continue

                debug_print(
                    f"Location {arriving_location_name}: content from {trans_idx} to {next_boundary}"
                )

                # Double-check: Make sure there's no summary between trans_idx and next_boundary
                has_summary_between = False
                for j in range(trans_idx + 1, next_boundary):
                    check_msg = conversation_history[j]
                    if check_msg.get(
                        "role"
                    ) == "assistant" and "=== LOCATION SUMMARY ===" in check_msg.get(
                        "content", ""
                    ):
                        debug_print(
                            f"Found existing summary between boundaries at index {j}, skipping"
                        )
                        has_summary_between = True
                        break

                if has_summary_between:
                    continue

                # Collect messages between boundaries
                messages_to_summarize = []
                for j in range(trans_idx + 1, next_boundary):
                    if conversation_history[j].get("role") != "system":
                        messages_to_summarize.append(conversation_history[j])

                if messages_to_summarize:
                    debug_print(
                        f"Found {len(messages_to_summarize)} messages to summarize for {arriving_location_name}"
                    )
                    missing_summaries.append(
                        {
                            "transition_index": trans_idx,
                            "location_name": arriving_location_name,
                            "messages": messages_to_summarize,
                            "prev_boundary": trans_idx,  # The transition itself is the boundary
                            # TABLETOP MODE: the departure ends the visit, as the live path does.
                            "departure_message": str(
                                conversation_history[next_boundary].get("content", "")
                            ),
                        }
                    )
                else:
                    debug_print(
                        f"No messages to summarize for {arriving_location_name}"
                    )

            except Exception as e:
                debug_print(
                    f"Error processing transition at index {trans_idx}: {str(e)}"
                )

    # If no missing summaries found, return original history
    if not missing_summaries:
        debug_print("No missing summaries found")
        return conversation_history

    debug_print(
        f"Found {len(missing_summaries)} location transitions missing summaries"
    )

    # TABLETOP MODE: the calls read nothing of each other; written in order below.
    pending = [
        after_move.submit(functools.partial(
            generate_location_summary, info["location_name"], info["messages"],
            party_tracker_data=party_tracker_data,  # TABLETOP MODE: facts for the notes
            # TABLETOP MODE: recovered notes exclude today's companions and deaths.
            recovered=True,
        ))
        for info in reversed(missing_summaries)
    ]
    # TABLETOP MODE: journal calls share the same side-by-side model budget.
    pending_journal = [
        after_move.submit(functools.partial(
            generate_enhanced_adventure_summary,
            _visit_history(conversation_history, info),
            party_tracker_data,
            info["location_name"],
            # TABLETOP MODE: a recovered visit must not read today's companions or deaths.
            recovered=True,
        ))
        for info in reversed(missing_summaries)
    ]

    # TABLETOP MODE: the reverse splice meets the newest visit first; journal entries are written oldest first below.
    journal_writes = []

    # Process missing summaries in reverse order to maintain indices
    for summary_info, ready_summary, ready_journal in zip(
        reversed(missing_summaries), pending, pending_journal
    ):
        try:
            location_name = summary_info["location_name"]
            transition_index = summary_info["transition_index"]

            debug_print(f"Generating summary for {location_name}")

            # Generate the summary
            summary = ready_summary.result()

            if summary:
                # Find where this location content ends (the next transition FROM this location)
                location_end_boundary = None
                for j in range(transition_index + 1, len(conversation_history)):
                    check_msg = conversation_history[j]
                    if check_msg.get(
                        "role"
                    ) == "user" and "Location transition:" in check_msg.get(
                        "content", ""
                    ):
                        # Check if this transition is FROM our current location
                        trans_content = check_msg.get("content", "")
                        if (
                            f"{location_name} (" in trans_content
                            or trans_content.startswith(
                                f"Location transition: {location_name} to"
                            )
                        ):
                            location_end_boundary = j
                            break

                # If no end boundary found, this location goes to the end
                if location_end_boundary is None:
                    location_end_boundary = len(conversation_history)

                # Create new conversation history with summary
                new_history = []

                # Keep everything up to and including the transition
                for j in range(0, transition_index + 1):
                    new_history.append(conversation_history[j])

                # Insert the summary (replacing the content between transition and next boundary)
                summary_content = f"=== LOCATION SUMMARY ===\n\n{location_name}:\n{'-' * len(location_name + ':')}\n{summary}"
                location_id_match = re.search(r"\(([A-Z]+\d+)\)", location_name)
                location_id = (
                    location_id_match.group(1) if location_id_match else "unknown"
                )
                party_tracker = safe_json_load("party_tracker.json") or {}
                world_conditions = (
                    party_tracker.get("worldConditions", {})
                    if isinstance(party_tracker, dict)
                    else {}
                )
                summary_message = {
                    "role": "assistant",
                    "content": inject_location_provenance(
                        summary_content,
                        str(party_tracker.get("module", "") or "").replace(" ", "_"),
                        str(world_conditions.get("currentAreaId", "") or "unknown"),
                        location_id,
                        "location_summary",
                    ),
                }
                new_history.append(summary_message)

                # Add everything from the location end boundary onwards
                for j in range(location_end_boundary, len(conversation_history)):
                    new_history.append(conversation_history[j])

                # Update conversation history for next iteration
                conversation_history = new_history

                debug_print(f"Successfully added summary for {location_name}")

                # Also update journal
                try:
                    enhanced_summary = ready_journal.result()
                    if enhanced_summary:
                        checkpoint_metadata = build_transition_checkpoint_metadata(
                            # TABLETOP MODE: departure, not arrival
                            summary_info["departure_message"],
                            party_tracker_data,
                            source_location=location_name,
                            source_location_id=location_id,
                        )
                        journal_writes.append(
                            (enhanced_summary, checkpoint_metadata, location_name)
                        )
                except Exception as e:
                    debug_print(f"Failed to build journal entry: {str(e)}")

            else:
                debug_print(f"Failed to generate summary for {location_name}")

        except Exception as e:
            debug_print(f"Error processing missing summary: {str(e)}")
            import traceback

            traceback.print_exc()

    # TABLETOP MODE: oldest visit first, as the journal reads.
    for enhanced_summary, checkpoint_metadata, location_name in reversed(journal_writes):
        try:
            update_journal_with_summary(
                enhanced_summary,
                party_tracker_data,
                location_name,
                checkpoint_metadata=checkpoint_metadata,
            )
        except Exception as e:
            debug_print(f"Failed to update journal: {str(e)}")

    # Consolidated summary of location compression scan
    debug_print(
        f"Location compression scan complete: {len(transitions)} transitions checked, {already_summarized_count} already summarized, {len(missing_summaries)} new summaries added"
    )
    return conversation_history
