# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Validate and deliver typed speech from an already durable gameplay response."""

import json
import re
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Callable, NamedTuple

from core.memory.character_memory_identity import CharacterOwners, party_character_names
from core.memory.committed_events import (
    ACCEPTED_UTTERANCE_KINDS, CREDIT_VERBS, PLAYER_CONTRIBUTION_KINDS, CommittedEventResult,
    record_committed_event,
)
from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH
from core.memory.narrator_continuity import scene_place
from utils.campaign_identity import get_campaign_instance_id
from utils.encoding_utils import safe_json_load, sanitize_text
from utils.enhanced_logger import warning


_MAX_MOMENTS = 3
_QUOTES = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"")
_PLAYER_PREFIX = re.compile(r"\A\[([^\]\r\n]+)\]:")
_SPECIAL_ACTIONS = {"createNewModule", "levelUp"}


class UtteranceSource(NamedTuple):
    """Immutable identity and ordering of the accepted transcript entry."""

    source_key: str
    campaign_scope: str
    source_ts: str
    source_order: int
    session_id: str | None = None
    journal_position: int | None = None


class StoryMomentTurn(NamedTuple):
    """Inputs captured before gameplay actions can change the roster or scope."""

    player_input: str
    tracker: dict
    scope: str
    journal_position: int | None = None


class StoryMomentResult(NamedTuple):
    """Per-entry outcomes (including rejection) and aggregate reason counts."""

    deliveries: tuple[CommittedEventResult, ...]
    drops: dict[str, int]


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _next_journal_position() -> int | None:
    """1-based journal.json entry that will cover this turn; None if unreadable."""
    if not Path("journal.json").exists():
        return 1
    journal = safe_json_load("journal.json")
    entries = journal.get("entries") if isinstance(journal, dict) else None
    if not isinstance(entries, list):
        return None
    return sum(isinstance(entry, dict) for entry in entries) + 1


def capture_story_moment_turn(
    response: dict, player_input: str | None, tracker: dict,
) -> StoryMomentTurn | None:
    """Capture evidence only for a candidate ordinary turn."""
    if player_input is None or not response.get("story_moments"):
        return None
    try:
        if any(action.get("action") in _SPECIAL_ACTIONS for action in response.get("actions", [])):
            return None
        scope = get_campaign_instance_id()
        if scope:
            return StoryMomentTurn(player_input, deepcopy(tracker), scope, _next_journal_position())
    except Exception as exc:
        warning(f"STORY_MOMENTS: Turn evidence unavailable ({type(exc).__name__})", category="memory_db")
    return None


def save_accepted_story_moment_turn(
    save_history: Callable[[list], bool], history: list, entry: dict,
    response: dict, turn: StoryMomentTurn | None,
) -> None:
    """Save once, projecting speech only after the source entry is durable."""
    if not save_history(history) or turn is None:
        return
    try:
        # Match the canonical writer's sanitization without rewriting the entry.
        # Frame the scope and content separately so the key can be reproduced.
        persisted_content = sanitize_text(entry["content"])
        source_key = sha256(json.dumps([turn.scope, persisted_content]).encode("utf-8")).hexdigest()
        position = next(i for i in range(len(history) - 1, -1, -1) if history[i] is entry)
        source = UtteranceSource(
            source_key, turn.scope, datetime.now(timezone.utc).isoformat(), position,
            journal_position=turn.journal_position,
        )
        deliver_story_moments(response, turn.player_input, turn.tracker, source)
    except Exception as exc:
        warning(f"STORY_MOMENTS: Post-save delivery failed ({type(exc).__name__})", category="memory_db")


def _normalized_words(text: str) -> str:
    return " ".join(text.translate(_QUOTES).casefold().split())


def _contains_words(text: object, words: str) -> bool:
    if not isinstance(text, str):
        return False
    needle = _normalized_words(words)
    if len(needle) >= 2 and needle[0] == needle[-1] and needle[0] in "'\"":
        needle = needle[1:-1].strip()
    return bool(needle and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", _normalized_words(text)))


def _player_words(player_input: object, speaker_id: str, owners: CharacterOwners) -> str:
    match = _PLAYER_PREFIX.match(player_input) if isinstance(player_input, str) else None
    if match is not None:
        author = owners.resolve_named_reference(match[1])
        if author is not None and author[0] == speaker_id:
            return match.string[match.end():]
    return ""


def _resolve_names(
    names: list[str], owners: CharacterOwners, present: dict[str, str] | None = None,
) -> tuple[tuple[str, ...], list[str]]:
    resolved, unresolved = set(), []
    for name in names:
        owner = owners.resolve_named_reference(name)
        if owner is not None and (present is None or owner[0] in present):
            resolved.add(owner[0])
        else:
            unresolved.append(name)
    return tuple(sorted(resolved)), unresolved


def _deliver_moment(
    entry: object, index: int, narration: object, player_input: object,
    owners: CharacterOwners, roster: dict[str, str], source: UtteranceSource, db_path: str,
    place: dict[str, str] | None,
) -> CommittedEventResult:
    if not isinstance(entry, dict):
        return CommittedEventResult("rejected", reason="malformed_entry")
    kind, speaker, words = entry.get("kind"), entry.get("speaker"), entry.get("words")
    about, hearers = entry.get("about", []), entry.get("hearers", [])
    if not (
        _nonblank(kind) and _nonblank(speaker) and _nonblank(words)
        and all(isinstance(names, list) and all(map(_nonblank, names)) for names in (about, hearers))
    ):
        return CommittedEventResult("rejected", reason="malformed_entry")
    if kind not in ACCEPTED_UTTERANCE_KINDS:
        return CommittedEventResult("rejected", reason="unknown_kind")
    owner = owners.resolve_named_reference(speaker)
    if owner is None:
        return CommittedEventResult("unresolved", reason="unresolved_speaker")
    speaker_id, sheet_role = owner
    is_player = sheet_role == "player" or roster.get(speaker_id) == "player"
    if kind in PLAYER_CONTRIBUTION_KINDS and not is_player:
        return CommittedEventResult("rejected", reason="speaker_not_player")
    if is_player:
        if not _contains_words(_player_words(player_input, speaker_id, owners), words):
            return CommittedEventResult("rejected", reason="words_not_in_player_input")
    elif sheet_role != "npc" and roster.get(speaker_id) != "npc_companion":
        return CommittedEventResult("unresolved", reason="unresolved_speaker_role")
    elif not _contains_words(narration, words):
        return CommittedEventResult("rejected", reason="words_not_in_narration")

    subjects, unresolved_about = _resolve_names(about, owners)
    witnesses, unresolved_hearers = _resolve_names(hearers, owners, roster)
    return record_committed_event(
        db_path, source_kind="accepted_utterance", source_key=f"accepted_utterance:{source.source_key}:{index}",
        campaign_scope=source.campaign_scope, source_ts=source.source_ts,
        source_order=source.source_order, session_id=source.session_id, event_kind=kind,
        verification_class="accepted_speech", summary=f"{speaker.strip()} {ACCEPTED_UTTERANCE_KINDS[kind]}.",
        payload={
            "kind": kind, "speaker": speaker, "words": words, "about": about, "hearers": hearers,
            "unresolved_about": unresolved_about, "unresolved_hearers": unresolved_hearers,
            **({"place": place} if place else {}),
        },
        subjects=subjects, actors=(speaker_id,), witnesses=witnesses,
        attribution="individual" if witnesses and not unresolved_hearers else "unresolved",
        journal_position=source.journal_position if kind in CREDIT_VERBS else None,
    )


def _deliver_batch(
    response: object, player_input: object, tracker: object, source: UtteranceSource | None,
    db_path: str, drops: Counter[str], deliveries: list[CommittedEventResult],
) -> None:
    if not isinstance(response, dict):
        drops["malformed_response"] += 1
        return
    if "story_moments" not in response:
        return
    moments = response["story_moments"]
    if not isinstance(moments, list):
        drops["malformed_story_moments"] += 1
        return
    if not moments:
        return
    if (
        not isinstance(source, UtteranceSource)
        or not all(map(_nonblank, (source.source_key, source.campaign_scope, source.source_ts)))
    ):
        drops["invalid_source"] += len(moments)
        return
    if not isinstance(tracker, dict) or any(
        not isinstance(tracker.get(key, []), list) for key in ("partyMembers", "partyNPCs")
    ):
        drops["malformed_roster"] += len(moments)
        return
    owners = CharacterOwners()
    if owners.scope != source.campaign_scope:
        drops["wrong_campaign_scope"] += len(moments)
        return
    roster = {}
    # If a tracker lists a character in both roles, do not weaken PC authority.
    for name, role in party_character_names(tracker):
        owner = owners.resolve_named_reference(name)
        if owner is not None:
            roster.setdefault(owner[0], role)
    if len(moments) > _MAX_MOMENTS:
        drops["limit"] += len(moments) - _MAX_MOMENTS
    place = scene_place(tracker)
    for index, entry in enumerate(moments[:_MAX_MOMENTS]):
        result = _deliver_moment(entry, index, response.get("narration"), player_input,
                                 owners, roster, source, db_path, place)
        if result.status not in ("recorded", "duplicate"):
            drops[result.reason or result.status] += 1
        deliveries.append(result)


# TABLETOP MODE: Invoke only at the source owner's confirmed transcript-write boundary.
def deliver_story_moments(
    parsed_response: object, player_input: object, party_tracker: object, source: UtteranceSource | None,
    *, db_path: str = DEFAULT_MEMORY_DB_PATH,
) -> StoryMomentResult:
    """Project accepted speech without mutating transcript, roster, or character sheets.

    Pass the original tagged input, the turn's roster (not a later roster), and
    durable source metadata. Do not call for proposals, generic assistant
    messages, or failed writes. Current history alone is not replay evidence:
    it lacks an accepted-source identity and the turn-time owner/roster facts.
    """
    drops: Counter[str] = Counter()
    deliveries: list[CommittedEventResult] = []
    try:
        _deliver_batch(parsed_response, player_input, party_tracker, source, db_path, drops, deliveries)
    except Exception as exc:
        # Memory delivery must not turn a durable gameplay commit into a retry.
        drops["delivery_error"] += 1
        warning(f"STORY_MOMENTS: Delivery interrupted ({type(exc).__name__})", category="memory_db")
    if drops:
        warning(f"STORY_MOMENTS: Drop counts {dict(drops)}", category="memory_db")
    return StoryMomentResult(tuple(deliveries), dict(drops))
