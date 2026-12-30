# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Narrator history ordering and outbound composition, not state ownership."""

import os
import re
from functools import partial
from typing import Any

from core.managers import world_weaver
from core.memory.narrator_continuity import (
    STORY_MOMENT_INSTRUCTION, build_continuity_block, build_people_heard_block, build_scene_cues,
)
from utils.encoding_utils import safe_json_load
from utils.enhanced_logger import debug, warning
from utils.location_context_hygiene import (
    derived_context_matches_scene,
    is_derived_location_context_message,
)
from utils.pronouns import pronoun_sentence

Message = dict[str, Any]
Messages = list[Message]
Boundary = tuple[int, int]  # Message index and appended character count.
Boundaries = dict[str, Boundary]

_FALLBACK_CANONICAL_START = "You are the Dungeon Master for the world's most popular roleplaying game, 5th Edition."
_PAST_RECORD_HEADER = "=== PAST RECORD (already happened, oldest first; not the present scene) ==="
_IN_ROOM_MARKER = "[SUMMARY OF EVENTS AT THIS LOCATION]"
_CHRONICLE_PLACE = re.compile(r"^=== LOCATION CHRONICLE: (.*?) ===.*$", re.MULTILINE)
# Headings and provenance that would present a stored summary as present truth.
_SUMMARY_WRAPPER = re.compile(
    r"^(?:\[SUMMARY OF EVENTS AT THIS LOCATION\]"
    r"|=== LOCATION (?:SUMMARY|CHRONICLE).*"
    r"|\[LOCATION_PROVENANCE [^\]]*\]"
    r"|\[IMPORTANT: This is the canonical record[^\]]*\]"
    r"|\[AI-Generated Chronicle Summary\]"
    r"|The following is a summary of your party's activities at the current location"
    r" \(.*\) up to this point:)$\n?",
    re.MULTILINE,
)
# The roster-layout Dungeon Master note; main.py already trims the other layout.
_ROSTER_NOTE_START = "--- WORLD STATE ---"
_NOTE_DATE = re.compile(r"Current date and time: ([^.\n]+)")
FAILED_ACTION_NOTE_PREFIX = "[SYSTEM] Actions not applied: "  # TABLETOP MODE:
# TABLETOP MODE: Exact starts of the failure notices our code stores as
# "[SYSTEM] ..." system messages. Anything not listed here is kept.
_FAILURE_NOTICE_STARTS = tuple(f"[SYSTEM] {text}" for text in (
    "I could not process that turn right now.",
    "No characters available for rest.",
    "Resurrection failed: ",
    "party_npc_",
    "party NPC recruitment failed.",
    "party NPC update failed",
    "scene_follower_",
    "scene follower update failed",
    "scene_entity_helpless_resolution_failed: ",
    "scene_entity_missing_combat_proxy: ",
    "non_combat_valid_scene_entity: ",
    "Scene-entity combat preflight failed: ",
    "Combat is already active.",
    "Combat could not start because another combat session is already active.",
    "Combat encounter creation failed",
    "Combat builder subprocess failed: ",
    "Unexpected error during encounter creation: ",
    "Encounter created with zero enemies.",
    "Path Validation: ",
    "Module Transition Required: ",
    "Location transition failed.",
    "Atomic tracked transfer failed.",
    "Atomic transfer ",
    "Character data not found.",
    "System error during level up.",
    "Character update failed",
    "Character update exception for ",
    "Could not safely apply ",
    "Could not apply the structured character update exactly as written",
    "Unknown error in ",
))
# TABLETOP MODE: Bounds, in characters, for finished-beat outcome lines.
_OUTCOME_LINE_CHARS = 160
_OUTCOME_TOTAL_CHARS = 960


def compose_narrator_prompt(
    supplied_history: Messages,
    party_tracker_data: dict[str, Any],
    validation_retry_count: int,
    transient_correction: str | None,
    *, road_note: str = "",
) -> tuple[Messages, Boundaries]:
    """Assemble outgoing messages and keep diagnostics boundaries out of band."""
    messages = supplied_history
    if road_note:  # TABLETOP MODE: Substitute the road for today's authored room.
        messages = [m for m in messages if not (
            m.get("role") == "system" and m.get("content", "").startswith("Current Location:")
        )]
    boundaries: Boundaries = {}
    steps = (
        ("hygiene", partial(_apply_hygiene, party_tracker_data=party_tracker_data)),
        ("singularity", _apply_singularity),
        ("story_moment_instruction", partial(_insert_system_block, text=STORY_MOMENT_INSTRUCTION)),
        ("committed_continuity", partial(
            _insert_continuity, party_tracker_data=party_tracker_data,
        )),
        ("people_heard", partial(_insert_people_heard, party_tracker_data=party_tracker_data)),
        ("milestones", partial(
            _append_milestones, party_tracker_data=party_tracker_data,
            validation_retry_count=validation_retry_count,
        )),
        ("world_threads", partial(
            _insert_world_threads, party_tracker_data=party_tracker_data,
        )),
        ("pronouns", partial(
            _append_pronoun_sentence, party_tracker_data=party_tracker_data,
        )),
        ("retry_correction", partial(
            _append_retry_correction, transient_correction=transient_correction,
        )),
    )
    for name, step in steps:
        if road_note and name in {"committed_continuity", "people_heard", "world_threads"}:
            continue
        messages, boundary = step(messages)
        if boundary is not None:
            boundaries[name] = boundary
    if road_note:
        messages, _ = _insert_system_block(messages, text="Current Location:\n" + road_note)
    return messages, boundaries


def _append_pronoun_sentence(
    messages: Messages, *, party_tracker_data: dict[str, Any],
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Add this only to the outbound copy of the latest player turn.
    sentence = pronoun_sentence(party_tracker_data)
    if not sentence:
        return messages, None
    index = next(
        (i for i in reversed(range(len(messages))) if messages[i].get("role") == "user"),
        -1,
    )
    if index < 0 or not isinstance(messages[index].get("content"), str):
        return messages, None
    suffix = "\n" + sentence
    messages = list(messages)
    messages[index] = {
        **messages[index],
        "content": messages[index]["content"] + suffix,
    }
    return messages, (index, len(suffix))


def _apply_hygiene(
    messages_to_send: Messages, party_tracker_data: dict[str, Any]
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Narrator payload hygiene pass.
    # This pass is outbound-only and does not mutate canonical conversation history.
    current_module_name = str(
        (party_tracker_data or {}).get("module", "") or ""
    ).replace(" ", "_")
    current_location_id = str(
        (
            ((party_tracker_data or {}).get("worldConditions", {}) or {}).get(
                "currentLocationId", ""
            )
            or ""
        )
    )
    return _sanitize_narrator_payload(
        messages_to_send, current_module_name, current_location_id
    ), None


def _apply_singularity(
    messages_to_send: Messages,
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Prompt singularity guard.
    # Ensure exactly one canonical main system prompt in outbound payload,
    # removing legacy prompt variants and duplicate canonical copies.
    try:
        with open(
            "prompts/system_prompt_compressed.txt", "r", encoding="utf-8"
        ) as prompt_file:
            canonical_prompt_text = prompt_file.read()
        messages_to_send = dedupe_main_system_prompt_messages(
            messages_to_send, canonical_prompt_text
        )
        if canonical_prompt_text.strip():
            return messages_to_send, (0, 0)
    except Exception as e:
        warning(
            f"PROMPT_GUARD: Failed to apply main prompt singularity dedupe; continuing fail-open: {e}",
            category="conversation_management",
        )
    return messages_to_send, None


def _insert_system_block(messages: Messages, *, text: str) -> tuple[Messages, Boundary | None]:
    if not text:
        return messages, None
    index = next((i for i, msg in enumerate(messages) if msg.get("role") != "system"), len(messages))
    return messages[:index] + [{"role": "system", "content": text}] + messages[index:], (index, 0)


def _insert_continuity(
    messages: Messages, *, party_tracker_data: dict[str, Any],
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Local committed context is separate from the exchange and retry note.
    cues = build_scene_cues(messages, party_tracker_data)
    return _insert_system_block(messages, text=build_continuity_block(cues=cues))


def _insert_people_heard(
    messages: Messages, *, party_tracker_data: dict[str, Any],
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Current people's reported hearing is outbound-only context.
    return _insert_system_block(messages, text=build_people_heard_block(party_tracker_data))


def _append_milestones(
    messages_to_send: Messages, *, party_tracker_data: dict[str, Any],
    validation_retry_count: int,
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Campaign milestone injection (after singularity guard)
    if validation_retry_count != 0:
        return messages_to_send, None
    try:
        party_entity_ids = _resolve_party_entity_ids(party_tracker_data)
        if not party_entity_ids:
            return messages_to_send, None
        from core.memory.memory_retrieval import build_campaign_milestones

        milestones_block = build_campaign_milestones(party_entity_ids)
        if not milestones_block:
            return messages_to_send, None
        for i, msg in enumerate(messages_to_send):
            if msg.get("role") == "system" and "@DUNGEON_MASTER" in msg.get("content", ""):
                suffix = "\n\n" + milestones_block
                messages_to_send[i]["content"] += suffix
                return messages_to_send, (i, len(suffix))
    except Exception as e:
        warning(
            f"MILESTONE_INJECT: Failed to build milestones: {e}",
            category="narrator_memory",
        )
    return messages_to_send, None


def _insert_world_threads(
    messages_to_send: Messages, *, party_tracker_data: dict[str, Any],
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Narrator-only threads for a place the party left. Placed
    # before the latest player turn so the cached prompt prefix is unchanged.
    block = world_weaver.outbound_block(party_tracker_data)
    if not block:
        return messages_to_send, None
    index = next(
        (i for i in reversed(range(len(messages_to_send)))
         if messages_to_send[i].get("role") == "user"),
        len(messages_to_send),
    )
    messages_to_send = list(messages_to_send)
    messages_to_send.insert(index, {"role": "system", "content": block})
    return messages_to_send, (index, 0)


def _append_retry_correction(
    messages_to_send: Messages, *, transient_correction: str | None,
) -> tuple[Messages, Boundary | None]:
    # TABLETOP MODE: Step 3.2 - Inject transient correction note without polluting conversation history
    # This correction is passed to the AI for this request only, not persisted
    if transient_correction:
        messages_to_send = messages_to_send + [
            {"role": "user", "content": transient_correction}
        ]
        debug(
            f"RETRY: Injected transient correction note (not persisted)",
            category="ai_validation",
        )
        return messages_to_send, (len(messages_to_send) - 1, 0)
    return messages_to_send, None


def narrator_named_block_bytes(
    messages: Messages, boundaries: Boundaries, sizes: list[int]
) -> list[tuple[str, int]]:
    """Partition final content bytes; use append boundaries rather than text guesses."""
    canonical_index, _ = boundaries.get("singularity", (-1, 0))
    milestone_index, milestone_chars = boundaries.get("milestones", (-1, 0))
    retry_index, _ = boundaries.get("retry_correction", (-1, 0))
    standalone = {index: name for name, (index, chars) in boundaries.items() if not chars}
    current_user = next(
        (i for i in reversed(range(len(messages)))
         if i != retry_index and messages[i].get("role") == "user"),
        -1,
    )
    counts: dict[str, int] = {}
    for i, (message, size) in enumerate(zip(messages, sizes)):
        if i == current_user:
            name = "dm_note_and_player_input"
        elif i == canonical_index:
            name = "canonical_system_prompt"
        elif i in standalone:
            name = standalone[i]
        else:
            name = _supplied_block_name(message)
        if i == milestone_index:
            suffix_bytes = len(message["content"][-milestone_chars:].encode("utf-8"))
            counts[name] = counts.get(name, 0) + size - suffix_bytes
            counts["milestones"] = suffix_bytes
        else:
            counts[name] = counts.get(name, 0) + size
    counts["full_world_atlas"] = 0
    counts.setdefault("derived_location_history", 0)
    return list(counts.items())


def _supplied_block_name(message: Message) -> str:
    if message.get("role") != "system":
        return "retained_turns"
    content = message["content"]
    if content.startswith(_PAST_RECORD_HEADER):
        return "derived_location_history"
    if content.startswith(_FALLBACK_CANONICAL_START[:50]):
        return "canonical_system_prompt"
    for prefix, name in (
        ("=== COMPANION MEMORIES (Compressed) ===", "companion_memory"),
        ("WORLD STATE CONTEXT:", "world_state"),
        ("=== CAMPAIGN CONTEXT ===", "campaign_chronicles"),
        ("=== ADVENTURE PLOT STATUS (NARRATOR COMPACT) ===", "plot_status"),
        ("Current Location:", "current_location"),
        ("Here's the updated character data for", "character_sheets"),
        ("Here's the NPC data for", "npc_sheets"),
    ):
        if content.startswith(prefix):
            return name
    return "supplied_system_context"


def _is_historical_location_context_message(message: Message) -> bool:
    """Return True for derived assistant location-memory blocks."""
    return is_derived_location_context_message(message)


def _is_full_module_world_atlas_message(message: Message) -> bool:
    """Return True for full module atlas system packets."""
    if not isinstance(message, dict):
        return False
    if message.get("role") != "system":
        return False

    content = str(message.get("content", ""))
    return "=== COMPLETE MODULE WORLD ATLAS ===" in content


def _past_record_entry(message: Message, module_name: str, location_id: str) -> str:
    """One stored summary or chronicle, labelled by when it happened."""
    content = str(message.get("content", ""))
    label = "Earlier in the story"
    if _IN_ROOM_MARKER in content and derived_context_matches_scene(
        message, module_name, location_id
    ):
        label = "This same place, earlier in the current visit"
    body = _SUMMARY_WRAPPER.sub("", _CHRONICLE_PLACE.sub(r"\1:", content))
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return f"--- {label} ---\n{body}"


def _build_past_record(entries: list[str]) -> Message:
    """Stored history order is oldest first, so entries need no sorting."""
    return {"role": "system", "content": "\n\n".join([_PAST_RECORD_HEADER, *entries])}


def _trim_older_roster_notes(messages: Messages) -> Messages:
    """Keep only the players' words in every Dungeon Master note but the latest."""
    noted = [
        i for i, message in enumerate(messages)
        if message.get("role") == "user"
        and str(message.get("content", "")).startswith(_ROSTER_NOTE_START)
        and " Player: " in message["content"]
    ]
    trimmed = list(messages)
    for i in noted[:-1]:
        note, words = trimmed[i]["content"].split(" Player: ", 1)
        date = _NOTE_DATE.search(note)
        if date:
            content = f"Dungeon Master Note: {date.group(0)}. Player: {words}"
            trimmed[i] = {**trimmed[i], "content": content}
    return trimmed


def _drop_stale_failure_notices(messages: Messages) -> Messages:
    """Forget failures from before the latest player turn; stored history keeps them."""
    latest = next(
        (i for i in reversed(range(len(messages)))
         if messages[i].get("role") == "user"
         and "Player:" in str(messages[i].get("content", ""))),
        0,
    )
    return [
        message for i, message in enumerate(messages)
        if i >= latest
        or message.get("role") != "system"
        or not str(message.get("content", "")).startswith(_FAILURE_NOTICE_STARTS)
    ]


def _finished_outcome_lines(beats: list[list[str]]) -> list[str]:
    """One capped line per finished beat; the last listed win the total cap."""
    kept: list[str] = []
    used = 0
    for title, impact in reversed(beats):
        line = f"  - {title}: {impact}" if impact else f"  - {title}"
        if len(line) > _OUTCOME_LINE_CHARS:
            line = line[:_OUTCOME_LINE_CHARS - 3].rstrip() + "..."
        used += len(line) + 1
        if used > _OUTCOME_TOTAL_CHARS:
            break
        kept.append(line)
    return kept[::-1]


def _compact_plot_status_for_narrator(plot_content: str) -> str:
    """Compact completed plot prose while preserving active/upcoming pressure."""
    if (
        not isinstance(plot_content, str)
        or "=== ADVENTURE PLOT STATUS ===" not in plot_content
    ):
        return plot_content

    lines = plot_content.splitlines()
    adventure_line = ""
    main_goal_line = ""

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("ADVENTURE:") and not adventure_line:
            adventure_line = stripped
        elif stripped.startswith("MAIN GOAL:") and not main_goal_line:
            main_goal_line = stripped

    active_lines = []
    upcoming_lines = []
    finished = []  # [title, impact] in plot order.
    current_bucket = None
    in_finished = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("[COMPLETED]:"):
            title = stripped.removeprefix("[COMPLETED]:").rsplit(" (", 1)[0].strip()
            finished.append([title, ""])
            current_bucket = None
            in_finished = True
            continue
        if in_finished and line.startswith("  - Impact:"):
            finished[-1][1] = " ".join(line.removeprefix("  - Impact:").split())
            continue
        if stripped == "UPCOMING OBJECTIVES:" or (stripped.startswith("[") and "]:" in stripped):
            in_finished = False
        if stripped.startswith("[ACTIVE]:"):
            current_bucket = active_lines
            current_bucket.append(line)
            continue
        # TABLETOP MODE: match the formatter's header; later beats are not a route.
        if stripped == "UPCOMING OBJECTIVES:":
            current_bucket = upcoming_lines
            current_bucket.append("[UPCOMING]: Possible later beats, not a route:")
            continue
        if stripped.startswith("[") and "]:" in stripped:
            current_bucket = None
            continue

        if current_bucket is not None:
            current_bucket.append(line)

    compact_lines = ["=== ADVENTURE PLOT STATUS (NARRATOR COMPACT) ===", ""]
    if adventure_line:
        compact_lines.append(adventure_line)
    if main_goal_line:
        compact_lines.append(main_goal_line)

    compact_lines.append("")
    compact_lines.append("STORY PRESSURE:")
    compact_lines.append(
        "Hooks are offers: never raise a declined or passed-by hook again; "
        "follow what the players chose."
    )
    compact_lines.append(
        f"[COMPLETED]: {len(finished)} prior plot beat(s) recorded. Details omitted for live narration."
    )
    compact_lines.extend(_finished_outcome_lines(finished))

    if active_lines:
        compact_lines.extend(active_lines)
    else:
        compact_lines.append("[ACTIVE]: No active plot beats listed.")

    if upcoming_lines:
        compact_lines.extend(upcoming_lines)
    else:
        compact_lines.append("[UPCOMING]: No upcoming plot beats listed.")

    return "\n".join(compact_lines)


def _sanitize_narrator_payload(
    messages_to_send: Messages, current_module_name: str = "", current_location_id: str = "",
) -> Messages:
    """Sanitize outbound narrator payload without mutating canonical history."""
    sanitized_messages = []
    past_entries = []

    for message in _drop_stale_failure_notices(
        [item for item in messages_to_send if isinstance(item, dict)]
    ):
        # TABLETOP MODE: stored summaries reach the Narrator as one past record,
        # never as assistant turns that could read as the present scene.
        if _is_historical_location_context_message(message):
            past_entries.append(
                _past_record_entry(message, current_module_name, current_location_id)
            )
            continue
        if _is_full_module_world_atlas_message(message):
            continue

        sanitized_message = dict(message)
        if "active_pc" in sanitized_message:
            del sanitized_message["active_pc"]

        content = sanitized_message.get("content", "")
        if (
            sanitized_message.get("role") == "system"
            and isinstance(content, str)
            and "=== ADVENTURE PLOT STATUS ===" in content
        ):
            sanitized_message["content"] = _compact_plot_status_for_narrator(content)

        sanitized_messages.append(sanitized_message)

    sanitized_messages = _trim_older_roster_notes(sanitized_messages)
    if past_entries:
        index = next(
            (i for i, msg in enumerate(sanitized_messages) if msg.get("role") != "system"),
            len(sanitized_messages),
        )
        sanitized_messages.insert(index, _build_past_record(past_entries))
    return sanitized_messages


def _resolve_party_entity_ids(party_tracker_data: dict[str, Any] | None) -> list[str]:
    """Resolve party members and NPCs to normalized entity IDs for memory queries."""
    try:
        from updates.update_character_info import normalize_character_name

        entity_ids = set()

        # Extract PCs from partyMembers
        for member in party_tracker_data.get("partyMembers", []):
            if isinstance(member, str):
                normalized = normalize_character_name(member)
                if normalized:
                    entity_ids.add(normalized)

        # Extract NPCs from partyNPCs (handles both string and dict forms)
        for npc in party_tracker_data.get("partyNPCs", []):
            if isinstance(npc, str):
                normalized = normalize_character_name(npc)
                if normalized:
                    entity_ids.add(normalized)
            elif isinstance(npc, dict):
                name = npc.get("name", "")
                if name:
                    normalized = normalize_character_name(name)
                    if normalized:
                        entity_ids.add(normalized)

        return list(entity_ids)
    except Exception:
        return []


def take_primary_system_prompt(
    conversation_history: Messages, main_system_prompt_text: str
) -> Message | None:
    """Remove and return the first matching system prompt for history rebuild."""
    main_prompt_start = main_system_prompt_text[:50]
    primary_system_prompt = None
    for msg in conversation_history:
        if msg["role"] == "system" and msg["content"].startswith(main_prompt_start):
            primary_system_prompt = msg
            break

    if primary_system_prompt:
        conversation_history.remove(primary_system_prompt)
    return primary_system_prompt


def ensure_main_system_prompt(
    conversation_history: Messages, main_system_prompt_text: str
) -> Messages:
    """Ensure the main system prompt is first in the conversation history."""
    return dedupe_main_system_prompt_messages(
        conversation_history, main_system_prompt_text
    )


def dedupe_main_system_prompt_messages(
    conversation_history: Messages, main_system_prompt_text: str
) -> Messages:
    """Deduplicate legacy/canonical main prompts and keep one canonical copy first."""
    legacy_prompt_identifiers = [
        "These are Ashiralis's Sowhains' game rules",
        "## Section 1: Core Foundation",
        "You are a world-class 5th edition Dungeon Master",
    ]

    canonical_prompt_start = ""
    if isinstance(main_system_prompt_text, str) and main_system_prompt_text.strip():
        canonical_prompt_start = main_system_prompt_text[:50]

    deduped_history = []
    preserved_main_prompt = None

    for msg in conversation_history:
        if not isinstance(msg, dict):
            continue

        if msg.get("role") != "system":
            deduped_history.append(msg)
            continue

        content = msg.get("content", "")
        if not isinstance(content, str):
            deduped_history.append(msg)
            continue

        is_canonical_prompt = False
        if canonical_prompt_start and content.startswith(canonical_prompt_start):
            is_canonical_prompt = True
        elif content.startswith(_FALLBACK_CANONICAL_START[:50]):
            is_canonical_prompt = True

        is_legacy_prompt = any(
            content.startswith(prefix) for prefix in legacy_prompt_identifiers
        )

        if is_canonical_prompt:
            if preserved_main_prompt is None:
                preserved_main_prompt = content
            continue

        if is_legacy_prompt:
            debug(
                f"Removing legacy main system prompt starting with: {content[:50]}...",
                category="conversation_management",
            )
            continue

        deduped_history.append(msg)

    if isinstance(main_system_prompt_text, str) and main_system_prompt_text.strip():
        canonical_prompt = main_system_prompt_text
    elif preserved_main_prompt is not None:
        canonical_prompt = preserved_main_prompt
    else:
        return deduped_history

    return [{"role": "system", "content": canonical_prompt}] + deduped_history


def order_conversation_messages(
    conversation_history: Messages, main_system_prompt_text: str
) -> Messages:
    """Put system context first, but keep turn-bound action notes in place."""
    main_prompt = None
    other_system_prompts = []
    non_system_messages = []

    for msg in conversation_history:
        if msg["role"] == "system" and not msg["content"].startswith(FAILED_ACTION_NOTE_PREFIX):
            if msg["content"].startswith(main_system_prompt_text[:50]):
                main_prompt = msg
            else:
                other_system_prompts.append(msg)
        else:
            non_system_messages.append(msg)

    # Reconstruct with proper order
    ordered_history = []
    if main_prompt:
        ordered_history.append(main_prompt)
    ordered_history.extend(other_system_prompts)
    ordered_history.extend(non_system_messages)

    return ordered_history


def inject_campaign_summaries(
    new_history: Messages, current_module: str | None = None
) -> None:
    """Inject prior campaign chronicles as separate system messages."""
    try:
        summaries_dir = "modules/campaign_summaries"
        if os.path.exists(summaries_dir):
            summary_files = [f for f in os.listdir(summaries_dir) if '_summary_' in f and f.endswith('.json')]

            # Load all summaries with their completion dates for proper chronological sorting
            summaries_with_dates = []
            for summary_file in summary_files:
                try:
                    summary_path = os.path.join(summaries_dir, summary_file)
                    summary_data = safe_json_load(summary_path)
                    if summary_data and "completionDate" in summary_data:
                        summaries_with_dates.append((summary_data["completionDate"], summary_file, summary_data))
                except Exception as e:
                    debug(f"WARNING: Could not load completion date from {summary_file}", exception=e, category="campaign_context")

            # Sort by completion date (chronological order)
            summaries_with_dates.sort(key=lambda x: x[0])

            if summaries_with_dates:
                for completion_date, summary_file, summary_data in summaries_with_dates:
                    try:
                        if summary_data and "summary" in summary_data:
                            module_name = summary_data.get("moduleName", "Unknown Module")
                            sequence = summary_data.get("sequenceNumber", 1)

                            # Skip the current module's summaries
                            # Normalize module names for comparison (handle underscore vs space differences)
                            normalized_module_name = module_name.replace('_', ' ')
                            normalized_current = current_module.replace('_', ' ') if current_module else None

                            if normalized_current and normalized_module_name == normalized_current:
                                debug(f"INFO: Skipping summary for current module {module_name}", category="campaign_context")
                                continue

                            # Create the full content for this single chronicle
                            chronicle_content = (
                                f"=== CAMPAIGN CONTEXT ===\n\n"
                                f"--- {module_name} (Chronicle {sequence:03d}) ---\n"
                                f"{summary_data['summary']}"
                            )

                            # Append it as a new, separate system message
                            new_history.append({"role": "system", "content": chronicle_content})

                            debug(f"SUCCESS: Injected chronicle for {module_name} (completed {completion_date}) as a separate system message", category="campaign_context")
                    except Exception as e:
                        debug(f"FAILURE: Could not inject summary {summary_file}", exception=e, category="campaign_context")
            else:
                debug(f"INFO: No campaign summary files found in {summaries_dir}", category="campaign_context")
    except Exception as e:
        debug(f"FAILURE: Error injecting campaign summaries", exception=e, category="campaign_context")
