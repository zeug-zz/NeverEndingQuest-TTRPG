# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Local delivery of already verified, durable gameplay evidence."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, NamedTuple
from uuid import uuid4

from core.memory.character_memory_identity import CharacterOwners
from utils.campaign_identity import get_campaign_instance_id
from utils.character_state_hygiene import is_mechanically_dead
from utils.enhanced_logger import warning


# TABLETOP MODE: What a player character adds to the story, beside sworn oaths.
PLAYER_CONTRIBUTION_KINDS = {"introduction": "introduced something", "decision": "made a decision"}
ACCEPTED_UTTERANCE_KINDS = {"oath": "spoke an oath", **PLAYER_CONTRIBUTION_KINDS}
# TABLETOP MODE: Spoken kinds the Diary and story credit, with the verb each credit uses.
CREDIT_VERBS = {"oath": "swore", "introduction": "introduced", "decision": "decided"}


class CommittedEventResult(NamedTuple):
    status: Literal["recorded", "duplicate", "conflict", "unresolved", "rejected", "not_delivered"]
    event_id: str | None = None
    reason: str | None = None


class _UnresolvedEvent(ValueError):
    """Abort the entire projection if a required reference cannot be resolved."""


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _utc_timestamp(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Source time must be a string")
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Source time must include an offset")
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _valid_life_effect(payload: dict[str, Any], event_kind: str) -> bool:
    before, after = payload.get("before"), payload.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    if not all("status" in facts and "failures" in facts for facts in (before, after)):
        return False
    was_dead, now_dead = (
        is_mechanically_dead({"status": facts["status"], "deathSaveFailures": facts["failures"]})
        for facts in (before, after)
    )
    return was_dead != now_dead and event_kind == ("died" if now_dead else "resurrected")


def _valid_source(fields: dict[str, Any], payload: dict[str, Any], links: dict[str, tuple[str, ...]]) -> bool:
    kind = fields["source_kind"]
    if kind == "life_transition":
        return (
            fields["verification_class"] == "canonical_commit"
            and len(links["subject"]) == 1
            and fields["source_key"] == payload.get("transition_id")
            and type(payload.get("seq")) is int
            and fields["source_order"] == payload.get("seq")
            and fields["source_ts"] == _utc_timestamp(payload.get("timestamp"))
            and fields["event_kind"] == payload.get("transition")
            and _valid_life_effect(payload, fields["event_kind"])
        )
    if kind == "accepted_utterance":
        return (
            fields["verification_class"] == "accepted_speech"
            and fields["event_kind"] in ACCEPTED_UTTERANCE_KINDS
            and len(links["actor"]) == 1
            and _nonempty(payload.get("words"))
        )
    return False


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _existing_delivery(
    conn: sqlite3.Connection, fields: dict[str, Any],
) -> CommittedEventResult | None:
    prior = conn.execute(
        "SELECT event_id, campaign_scope, payload_hash FROM committed_events WHERE source_key = ?",
        (fields["source_key"],),
    ).fetchone()
    if prior is None:
        return None
    event_id, scope, payload_hash = prior
    if scope != fields["campaign_scope"]:
        return CommittedEventResult("unresolved", reason="wrong_campaign_scope")
    if payload_hash == fields["payload_hash"]:
        return CommittedEventResult("duplicate", event_id)
    conn.execute(
        """
        INSERT INTO committed_event_conflicts (source_key, incoming_payload_hash, recorded_at)
        VALUES (:source_key, :payload_hash, :recorded_at)
        ON CONFLICT(source_key, incoming_payload_hash) DO NOTHING
        """,
        fields,
    )
    return CommittedEventResult("conflict", event_id, "different_payload_hash")


def _project_event(
    conn: sqlite3.Connection, fields: dict[str, Any], links: dict[str, tuple[str, ...]],
) -> None:
    for ref in ("supersedes_event_id", "caused_by_event_id"):
        if fields[ref] is not None and conn.execute(
            "SELECT 1 FROM committed_events WHERE event_id = ? AND campaign_scope = ?",
            (fields[ref], fields["campaign_scope"]),
        ).fetchone() is None:
            raise _UnresolvedEvent(ref)

    # A player's offer is not a milestone: rank it where it cannot displace one.
    offer = fields["event_kind"] in PLAYER_CONTRIBUTION_KINDS
    rank = {"importance": 0 if offer else 50,
            "persistence_class": "ambient" if offer else "campaign_major"}

    owners = CharacterOwners()
    link_rows = []
    for role, opaque_ids in links.items():
        for opaque_id in opaque_ids:
            entity_id = owners.resolve_opaque(conn, fields["campaign_scope"], opaque_id)
            if entity_id is None:
                raise _UnresolvedEvent(f"unresolved_{role}")
            link_rows.append((fields["event_id"], entity_id, role))

    conn.execute(
        """
        INSERT INTO memory_events (event_id, event_ts, event_type, summary, detail_json,
                                   importance, persistence_class, created_at)
        VALUES (:event_id, :source_ts, :event_kind, :summary, :detail_json,
                :importance, :persistence_class, :recorded_at)
        """,
        {**fields, **rank},
    )
    conn.executemany("INSERT INTO memory_links (event_id, entity_id, link_role) VALUES (?, ?, ?)", link_rows)
    conn.execute(
        """
        INSERT INTO committed_events (
            event_id, content_version, campaign_scope, source_kind, source_key,
            payload_hash, verification_class, source_ts, source_order, recorded_at,
            session_id, world_time, attribution, supersedes_event_id, caused_by_event_id
        ) VALUES (
            :event_id, :content_version, :campaign_scope, :source_kind, :source_key,
            :payload_hash, :verification_class, :source_ts, :source_order, :recorded_at,
            :session_id, :world_time, :attribution, :supersedes_event_id, :caused_by_event_id
        )
        """,
        fields,
    )


# TABLETOP MODE: The source owner establishes durable success before calling this API.
def record_committed_event(
    db_path: str,
    *,
    source_kind: str,
    source_key: str,
    campaign_scope: str,
    source_ts: str,
    source_order: int,
    event_kind: str,
    verification_class: str,
    payload: dict[str, Any],
    summary: str,
    subjects: tuple[str, ...],
    actors: tuple[str, ...] = (),
    participants: tuple[str, ...] = (),
    witnesses: tuple[str, ...] = (),
    recipients: tuple[str, ...] = (),
    attribution: str = "unresolved",
    content_version: int = 1,
    session_id: str | None = None,
    world_time: str | None = None,
    supersedes_event_id: str | None = None,
    caused_by_event_id: str | None = None,
    journal_position: int | None = None,
) -> CommittedEventResult:
    """Project verified evidence into an initialized memory DB without changing gameplay.

    Pass canonical campaign character IDs, not names or memory row IDs. For life
    transitions, payload is the persisted transition record; for oaths it includes
    exact "words", actors holds the speaker, subjects holds any resolved about
    references, and witnesses holds actual hearers. The caller must verify the
    durable commit or accepted transcript; a verification class is not proof.

    The hash covers canonical JSON of the immutable source payload, metadata, and
    attribution, excluding delivery-owned ID, recording time, and journal_position
    (the 1-based journal.json entry that will cover the turn, for Diary rebuilds).
    """
    fields = {
        "source_kind": source_kind, "source_key": source_key, "campaign_scope": campaign_scope,
        "source_ts": source_ts, "source_order": source_order, "event_kind": event_kind,
        "verification_class": verification_class, "summary": summary, "attribution": attribution,
        "content_version": content_version, "session_id": session_id, "world_time": world_time,
        "supersedes_event_id": supersedes_event_id, "caused_by_event_id": caused_by_event_id,
    }
    links = {"subject": subjects, "actor": actors, "participant": participants,
             "witness": witnesses, "recipient": recipients}
    if not _nonempty(campaign_scope):
        return CommittedEventResult("unresolved", reason="missing_campaign_scope")
    if (source_kind != "accepted_utterance" and not subjects) or any(
        not isinstance(ids, tuple) or not all(_nonempty(value) for value in ids)
        for ids in links.values()
    ):
        return CommittedEventResult("unresolved", reason="missing_or_invalid_character_reference")
    if attribution == "individual" and not (witnesses or recipients):
        return CommittedEventResult("unresolved", reason="missing_individual_attribution")
    if (
        not all(_nonempty(value) for value in (source_kind, source_key, source_ts, event_kind, summary))
        or any(value is not None and not _nonempty(value)
               for value in (session_id, world_time, supersedes_event_id, caused_by_event_id))
        or type(source_order) is not int or not 0 <= source_order <= 2**63 - 1
        or type(content_version) is not int or not 1 <= content_version <= 2**63 - 1
        or attribution not in ("individual", "group", "unresolved") or not isinstance(payload, dict)
    ):
        return CommittedEventResult("rejected", reason="invalid_envelope")
    try:
        if get_campaign_instance_id() != campaign_scope:
            return CommittedEventResult("unresolved", reason="wrong_campaign_scope")
    except (OSError, ValueError):
        return CommittedEventResult("unresolved", reason="unavailable_campaign_scope")

    links = {role: tuple(sorted(set(ids))) for role, ids in links.items()}
    try:
        fields["source_ts"] = _utc_timestamp(source_ts)
        if not _valid_source(fields, payload, links):
            return CommittedEventResult("rejected", reason="invalid_or_unverified_source")
        fields["payload_hash"] = hashlib.sha256(
            _canonical_json({"fields": fields, "links": links, "payload": payload}).encode("utf-8")
        ).hexdigest()
        fields["detail_json"] = _canonical_json(
            payload if journal_position is None else {**payload, "journal_position": journal_position}
        )
    except (TypeError, ValueError, OverflowError, RecursionError):
        return CommittedEventResult("rejected", reason="invalid_source_payload")

    try:
        db_uri = Path(db_path).absolute().as_uri() + "?mode=rw"
        # Delivery runs after a gameplay write. Life transitions stay non-blocking
        # because a missed death can be recovered from the sheet; a spoken oath
        # cannot be recovered, so it gets a short busy wait before falling back.
        busy_timeout = 1.0 if source_kind == "accepted_utterance" else 0.0
        with closing(sqlite3.connect(db_uri, uri=True, timeout=busy_timeout)) as conn, conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")
            fields["recorded_at"] = _utc_timestamp(datetime.now(timezone.utc).isoformat())
            existing = _existing_delivery(conn, fields)
            if existing is not None:
                return existing
            event_id = f"committed:{uuid4()}"
            fields["event_id"] = event_id
            _project_event(conn, fields, links)
        return CommittedEventResult("recorded", event_id)
    except _UnresolvedEvent as unresolved:
        return CommittedEventResult("unresolved", reason=str(unresolved))
    except (sqlite3.Error, OSError, ValueError) as storage_error:
        warning(f"COMMITTED_EVENT: Not delivered ({type(storage_error).__name__})", category="memory_db")
        return CommittedEventResult("not_delivered", reason="storage_unavailable")
