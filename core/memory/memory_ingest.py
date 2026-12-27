# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Memory Ingest - Journal and summary ingestion helpers.
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0
"""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from utils.enhanced_logger import error, info, warning
from utils.file_operations import safe_read_json

from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH
from core.memory.character_memory_identity import CharacterOwners, party_character_names

DEFAULT_BACKFILL_MAX_ROWS = 1000


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _build_entry_checksum(entry: Dict[str, Any], source_type: str) -> str:
    """Build deterministic checksum for one source entry."""
    checksum_payload = {
        "source_type": source_type,
        "entry_ts": str(entry.get("entry_ts", "")),
        "title": str(entry.get("title", "")),
        "content": str(entry.get("content", "")),
        "source_ref": str(entry.get("source_ref", "")),
    }
    encoded = json.dumps(checksum_payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _resolve_entry_timestamp(entry: Dict[str, Any]) -> str:
    """Resolve entry timestamp with precedence: entry_ts > timestamp > source_ts > now."""
    for key in ("entry_ts", "timestamp", "source_ts", "created_at"):
        value = entry.get(key)
        if value and str(value).strip():
            return str(value).strip()
    return _utc_now_iso()


def ingest_journal_entry(
    entry: Dict[str, Any],
    db_path: str = DEFAULT_MEMORY_DB_PATH,
    conn: Optional[sqlite3.Connection] = None,
    *,
    recorded_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Idempotently insert one journal entry by (source_type, checksum).
    
    Args:
        entry: The journal entry to ingest
        db_path: Database path (used only if conn is None)
        conn: Optional shared connection for batch operations
        recorded_at: Import time for historical sources with an explicit entry_ts
            (empty if the source occurrence time is unknown).
    """
    source_type = str(entry.get("source_type", "journal")).strip() or "journal"
    content = str(entry.get("content", "")).strip()
    if not content:
        return {
            "status": "error",
            "message": "Journal entry content is required",
        }

    checksum = str(entry.get("checksum", "")).strip() or _build_entry_checksum(entry, source_type)
    payload = {
        "entry_ts": entry["entry_ts"] if recorded_at is not None else _resolve_entry_timestamp(entry),
        "title": str(entry.get("title", "")).strip() or None,
        "content": content,
        "source_type": source_type,
        "source_ref": str(entry.get("source_ref", "")).strip() or None,
        "checksum": checksum,
        "metadata_json": entry.get("metadata_json") if isinstance(entry.get("metadata_json"), str) else json.dumps(entry.get("metadata", {})),
        "created_at": recorded_at if recorded_at is not None else _resolve_entry_timestamp(entry),
    }

    should_close_conn = conn is None
    try:
        if conn is None:
            conn = _connect(db_path)
        
        # Use transaction context for standalone connections
        if should_close_conn:
            with conn:
                cursor = conn.execute(
                    """
                    INSERT INTO journal_entries (
                        entry_ts, title, content, source_type, source_ref,
                        checksum, metadata_json, created_at
                    ) VALUES (
                        :entry_ts, :title, :content, :source_type, :source_ref,
                        :checksum, :metadata_json, :created_at
                    )
                    ON CONFLICT(source_type, checksum) DO NOTHING
                    """,
                    payload,
                )

                row = conn.execute(
                    """
                    SELECT entry_id
                    FROM journal_entries
                    WHERE source_type = :source_type
                      AND checksum = :checksum
                    """,
                    {"source_type": source_type, "checksum": checksum},
                ).fetchone()

                entry_id = int(row[0]) if row else 0
                return {
                    "status": "success",
                    "entry_id": entry_id,
                    "checksum": checksum,
                    "source_type": source_type,
                }
        else:
            # Shared connection: caller controls transaction
            cursor = conn.execute(
                """
                INSERT INTO journal_entries (
                    entry_ts, title, content, source_type, source_ref,
                    checksum, metadata_json, created_at
                ) VALUES (
                    :entry_ts, :title, :content, :source_type, :source_ref,
                    :checksum, :metadata_json, :created_at
                )
                ON CONFLICT(source_type, checksum) DO NOTHING
                """,
                payload,
            )

            row = conn.execute(
                """
                SELECT entry_id
                FROM journal_entries
                WHERE source_type = :source_type
                  AND checksum = :checksum
                """,
                {"source_type": source_type, "checksum": checksum},
            ).fetchone()

            entry_id = int(row[0]) if row else 0
            return {
                "status": "success",
                "entry_id": entry_id,
                "checksum": checksum,
                "source_type": source_type,
            }
    except Exception as ingest_error:
        error(
            f"MEMORY_INGEST: Failed to ingest journal entry: {ingest_error}",
            exception=ingest_error,
            category="memory_ingest",
        )
        return {
            "status": "error",
            "message": str(ingest_error),
            "checksum": checksum,
            "source_type": source_type,
        }
    finally:
        if should_close_conn and conn is not None:
            conn.close()


def _journal_rows(source_data: Any) -> List[Any]:
    if isinstance(source_data, dict):
        source_data = source_data.get("journal_entries") or source_data.get("entries") or []
    return source_data if isinstance(source_data, list) else []


def _to_journal_entries(source_data: Any) -> List[Dict[str, Any]]:
    """Normalize journal file into a list of entry dictionaries."""
    return [entry for entry in _journal_rows(source_data) if isinstance(entry, dict)]


def ingest_journal_entries_batch(
    entries: List[Dict[str, Any]],
    db_path: str = DEFAULT_MEMORY_DB_PATH,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """Ingest multiple journal entries using shared connection with batched transactions.
    
    Args:
        entries: List of journal entries to ingest
        db_path: Database path
        batch_size: Number of entries per transaction batch
    
    Returns:
        Dict with status, counts, and error details
    """
    if not entries:
        return {
            "status": "success",
            "total": 0,
            "ingested": 0,
            "skipped": 0,
            "errors": 0,
        }

    conn: Optional[sqlite3.Connection] = None
    try:
        conn = _connect(db_path)
        ingested = 0
        skipped = 0
        errors = 0
        error_items: List[Dict[str, Any]] = []

        for i in range(0, len(entries), batch_size):
            batch = entries[i:i + batch_size]
            try:
                with conn:
                    for idx, entry in enumerate(batch):
                        result = _ingest_journal_entry_internal(
                            entry, db_path=db_path, conn=conn
                        )
                        if result.get("status") == "success":
                            # rowcount == 1 means new insert, 0 means conflict/duplicate
                            if result.get("inserted", False):
                                ingested += 1
                            else:
                                skipped += 1
                        else:
                            errors += 1
                            error_items.append({
                                "batch_index": i + idx,
                                "message": result.get("message", "unknown"),
                            })
            except Exception as batch_error:
                error(
                    f"MEMORY_INGEST: Batch {i//batch_size} failed: {batch_error}",
                    exception=batch_error,
                    category="memory_ingest",
                )
                errors += len(batch)
                for idx in range(len(batch)):
                    error_items.append({
                        "batch_index": i + idx,
                        "message": f"batch failure: {batch_error}",
                    })

        return {
            "status": "success" if errors == 0 else "partial",
            "total": len(entries),
            "ingested": ingested,
            "skipped": skipped,
            "errors": errors,
            "error_items": error_items[:10],
        }
    except Exception as conn_error:
        error(
            f"MEMORY_INGEST: Batch ingest failed: {conn_error}",
            exception=conn_error,
            category="memory_ingest",
        )
        return {
            "status": "error",
            "message": str(conn_error),
            "total": len(entries),
            "ingested": 0,
            "skipped": 0,
            "errors": len(entries),
        }
    finally:
        if conn is not None:
            conn.close()


def _ingest_journal_entry_internal(
    entry: Dict[str, Any],
    db_path: str = DEFAULT_MEMORY_DB_PATH,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """Internal variant that tracks whether row was actually inserted vs duplicate.
    
    Returns result with 'inserted' boolean to distinguish new rows from conflicts.
    """
    source_type = str(entry.get("source_type", "journal")).strip() or "journal"
    content = str(entry.get("content", "")).strip()
    if not content:
        return {
            "status": "error",
            "message": "Journal entry content is required",
        }

    checksum = str(entry.get("checksum", "")).strip() or _build_entry_checksum(entry, source_type)
    payload = {
        "entry_ts": _resolve_entry_timestamp(entry),
        "title": str(entry.get("title", "")).strip() or None,
        "content": content,
        "source_type": source_type,
        "source_ref": str(entry.get("source_ref", "")).strip() or None,
        "checksum": checksum,
        "metadata_json": entry.get("metadata_json") if isinstance(entry.get("metadata_json"), str) else json.dumps(entry.get("metadata", {})),
        "created_at": _resolve_entry_timestamp(entry),
    }

    try:
        cursor = conn.execute(
            """
            INSERT INTO journal_entries (
                entry_ts, title, content, source_type, source_ref,
                checksum, metadata_json, created_at
            ) VALUES (
                :entry_ts, :title, :content, :source_type, :source_ref,
                :checksum, :metadata_json, :created_at
            )
            ON CONFLICT(source_type, checksum) DO NOTHING
            """,
            payload,
        )

        # rowcount == 1 means new insert, 0 means conflict/duplicate
        was_inserted = cursor.rowcount == 1

        row = conn.execute(
            """
            SELECT entry_id
            FROM journal_entries
            WHERE source_type = :source_type
              AND checksum = :checksum
            """,
            {"source_type": source_type, "checksum": checksum},
        ).fetchone()

        entry_id = int(row[0]) if row else 0
        return {
            "status": "success",
            "entry_id": entry_id,
            "checksum": checksum,
            "source_type": source_type,
            "inserted": was_inserted,
        }
    except Exception as ingest_error:
        return {
            "status": "error",
            "message": str(ingest_error),
            "checksum": checksum,
            "source_type": source_type,
        }


def ingest_journal_file(
    journal_path: str = "journal.json",
    db_path: str = DEFAULT_MEMORY_DB_PATH,
    min_link_confidence: float = 0.8,
) -> Dict[str, Any]:
    """Ingest full journal file with malformed entry tolerance.

    Deferred-link behavior:
    - If entry-level `entity_link_confidence` is below threshold, store entry but
      mark metadata for deferred linking.
    """
    source_data = safe_read_json(journal_path)
    entries = _to_journal_entries(source_data)

    if not entries:
        warning(f"MEMORY_INGEST: No journal entries found in {journal_path}", category="memory_ingest")
        return {
            "status": "success",
            "journal_path": journal_path,
            "total": 0,
            "ingested": 0,
            "errors": 0,
            "deferred_linking": 0,
        }

    ingested = 0
    errors = 0
    deferred_linking = 0
    error_items: List[Dict[str, Any]] = []

    for index, raw_entry in enumerate(entries):
        try:
            metadata = raw_entry.get("metadata", {}) if isinstance(raw_entry.get("metadata"), dict) else {}
            link_confidence = float(raw_entry.get("entity_link_confidence", metadata.get("entity_link_confidence", 1.0)))

            entry_payload = {
                "entry_ts": raw_entry.get("entry_ts") or raw_entry.get("timestamp") or _utc_now_iso(),
                "title": raw_entry.get("title") or raw_entry.get("location") or "Journal Entry",
                "content": raw_entry.get("content") or raw_entry.get("entry") or raw_entry.get("summary") or "",
                "source_type": "journal",
                "source_ref": f"{journal_path}:{index}",
                "metadata": metadata,
            }

            if link_confidence < min_link_confidence:
                deferred_linking += 1
                entry_payload["metadata"] = {
                    **metadata,
                    "deferred_linking": True,
                    "entity_link_confidence": link_confidence,
                }

            result = ingest_journal_entry(entry_payload, db_path=db_path)
            if result.get("status") == "success":
                ingested += 1
            else:
                errors += 1
                error_items.append({"index": index, "message": result.get("message", "unknown")})
        except Exception as entry_error:
            errors += 1
            error_items.append({"index": index, "message": str(entry_error)})
            error(
                f"MEMORY_INGEST: Malformed journal entry at index {index}: {entry_error}",
                exception=entry_error,
                category="memory_ingest",
            )
            continue

    info(
        f"MEMORY_INGEST: journal import complete total={len(entries)} ingested={ingested} errors={errors}",
        category="memory_ingest",
    )

    return {
        "status": "success",
        "journal_path": journal_path,
        "total": len(entries),
        "ingested": ingested,
        "errors": errors,
        "deferred_linking": deferred_linking,
        "error_items": error_items,
    }


def _extract_party_entities(
    conn: sqlite3.Connection, owners: CharacterOwners, roster: Dict[str, str],
) -> Dict[str, Dict[str, str]]:
    """Resolve roster labels to scoped sheet identities for this backfill."""
    entity_map: Dict[str, Dict[str, str]] = {}
    for name, role in roster.items():
        entity_id = owners.resolve(conn, name, create=True)
        if entity_id:
            entity_map.setdefault(entity_id, {"display_name": name, "role": role})
    return entity_map


def _upsert_entity(conn: sqlite3.Connection, entity_id: str, display_name: str, role: str) -> None:
    """Update the label and active role of a resolved entity."""
    now_ts = _utc_now_iso()
    conn.execute(
        "UPDATE entities SET display_name=?, updated_at=? WHERE entity_id=?",
        (display_name, now_ts, entity_id),
    )

    conn.execute(
        """
        INSERT OR IGNORE INTO entity_aliases (entity_id, alias_name, alias_type, source, created_at)
        VALUES (?, ?, 'name', 'backfill', ?)
        """,
        (entity_id, display_name, now_ts),
    )

    conn.execute(
        """
        UPDATE entity_roles
        SET end_ts = ?
        WHERE entity_id = ? AND end_ts IS NULL AND role != ?
        """,
        (now_ts, entity_id, role),
    )

    active_role = conn.execute(
        "SELECT role_id FROM entity_roles WHERE entity_id = ? AND role = ? AND end_ts IS NULL",
        (entity_id, role),
    ).fetchone()
    if not active_role:
        conn.execute(
            """
            INSERT INTO entity_roles (entity_id, role, start_ts, end_ts, source, reason)
            VALUES (?, ?, ?, NULL, 'backfill', 'current party state')
            """,
            (entity_id, role, now_ts),
        )


def _create_event_for_entry(
    conn: sqlite3.Connection,
    entry_id: int,
    entry_ts: str,
    source_type: str,
    summary: str,
    source_ref: str,
    checksum: str,
    linked_entities: List[str],
    active_entity_ids: List[str],
) -> Optional[str]:
    """Create a new event; replay cannot re-attribute an existing event."""
    event_fingerprint = f"{source_type}:{source_ref}:{checksum}"
    event_id = "evt_" + hashlib.sha256(event_fingerprint.encode("utf-8")).hexdigest()[:24]

    if source_type == "journal":
        event_type = "milestone"
        persistence_class = "campaign_major"
        decay_profile = "slow"
        importance = 70
        modality_tags = ["episodic", "plot_state"]
    elif source_type == "combat_history":
        event_type = "combat"
        persistence_class = "procedural"
        decay_profile = "medium"
        importance = 55
        modality_tags = ["episodic", "procedural"]
    else:
        event_type = "dialogue"
        persistence_class = "ambient"
        decay_profile = "fast"
        importance = 40
        modality_tags = ["episodic", "social"]

    priority_active_pc = 1 if any(entity_id in active_entity_ids for entity_id in linked_entities) else 0

    result = conn.execute(
        """
        INSERT INTO memory_events (
            event_id, entry_id, event_ts, event_type, summary, detail_json,
            importance, persistence_class, decay_profile, modality_tags_json,
            reinforcement_count, last_reinforced_ts, priority_active_pc,
            pinned, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, 0, ?)
        ON CONFLICT(event_id) DO NOTHING
        """,
        (
            event_id,
            entry_id,
            entry_ts,
            event_type,
            summary,
            json.dumps({"source_ref": source_ref, "source_type": source_type}),
            importance,
            persistence_class,
            decay_profile,
            json.dumps(modality_tags),
            priority_active_pc,
            _utc_now_iso(),
        ),
    )

    return event_id if result.rowcount == 1 else None


def _link_event_entities(
    conn: sqlite3.Connection,
    event_id: str,
    linked_entities: List[str],
) -> int:
    """Retain legacy mention links, never a witness link inferred from text or roster."""
    for entity_id in linked_entities:
        conn.execute(
            """
            INSERT OR IGNORE INTO memory_links (event_id, entity_id, link_role, link_salience, metadata_json)
            VALUES (?, ?, 'actor', 0.7, ?)
            """,
            (event_id, entity_id, json.dumps({"backfill": True, "inferred": True})),
        )
    return len(linked_entities)


def _backfill_source_rows(payload: Any, source_type: str) -> List[Any]:
    if source_type == "journal":
        return _journal_rows(payload)
    if isinstance(payload, dict):
        payload = payload.get("conversation_history")
    return payload if isinstance(payload, list) else []


def _historical_timestamp(raw: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    """Keep the original evidence; only use explicitly zoned, agreeing source times."""
    candidates = {key: raw[key] for key in ("entry_ts", "timestamp", "source_ts") if raw.get(key) is not None}
    if not candidates:
        return "", {"reason": "missing_source_time"}
    try:
        values = [value.strip() for value in candidates.values() if isinstance(value, str)]
        times = [datetime.fromisoformat(value.replace("Z", "+00:00")) for value in values]
        if len(times) == len(candidates) and all(t.tzinfo is not None for t in times) and len(set(times)) == 1:
            return values[0], {}
    except (ValueError, OverflowError):
        pass
    return "", {"reason": "ambiguous_source_time", "candidates": candidates}


def _historical_entry(
    raw: Any, source_type: str, source_ref: str, include_system: bool,
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ValueError("Expected a source row object")
    role = raw.get("role", "")
    if source_type != "journal" and not isinstance(role, str):
        raise ValueError("Expected a string role")
    if source_type != "journal" and role.strip().lower() == "system" and not include_system:
        return None
    content = raw.get("content")
    if source_type == "journal":
        content = content or raw.get("entry") or raw.get("summary")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Expected nonempty string content")

    entry_ts, time_issue = _historical_timestamp(raw)
    metadata = raw.get("metadata", {})
    metadata = dict(metadata) if isinstance(metadata, dict) else {"source_metadata": metadata}
    if source_type == "journal":
        title = raw.get("title") or raw.get("location") or "Journal Entry"
    else:
        role = role.strip().lower()
        title = f"{source_type}:{role}"
        content = content.strip()
        metadata["role"] = role
    if not isinstance(title, str):
        raise ValueError("Expected a string title")
    title.encode("utf-8")
    content.encode("utf-8")
    return {
        "entry_ts": entry_ts, "title": title, "content": content,
        "source_type": source_type, "source_ref": source_ref, "metadata": metadata,
        "time_issue": time_issue,
    }


def _backfill_legacy_mentions(
    entry: Dict[str, Any], roster: Dict[str, str], resolved_names: set[str],
) -> tuple[list[str], Dict[str, Any]]:
    mentions = [
        name for name in roster
        if re.search(r"\b" + re.escape(name.strip()) + r"\b", entry["content"], re.IGNORECASE)
    ]
    issue: Dict[str, Any] = {}
    unresolved = [name for name in mentions if name not in resolved_names]
    if unresolved or not mentions:
        issue.update(identity=unresolved, identity_reason="no_unique_legacy_attribution")
    if entry["time_issue"]:
        issue["time"] = entry["time_issue"]
    return [name for name in mentions if name in resolved_names], issue


def _backfill_rows(
    selected_paths: list[tuple[str, str]], db_path: str, include_system: bool, preview: bool,
) -> tuple[str, list[tuple[str, str, List[Any]]]]:
    # Bind offsets to the exact selected snapshot. A rewritten history must be
    # restarted from the beginning, where source/checksum deduplication still applies.
    scope = [str(Path(db_path).resolve()), include_system, preview, selected_paths]
    digest = hashlib.sha256(json.dumps(scope).encode("utf-8"))
    sources = []
    for source_type, source_path in selected_paths:
        try:
            data = Path(source_path).read_bytes()
        except FileNotFoundError:
            digest.update(b"missing")
            sources.append((source_type, source_path, []))
            continue
        try:
            payload = json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Invalid JSON source: {source_path}") from exc
        digest.update(hashlib.sha256(data).digest())
        sources.append((source_type, source_path, _backfill_source_rows(payload, source_type)))
    return digest.hexdigest(), sources


def _backfill_page(
    sources: list[tuple[str, str, List[Any]]], start: int, stop: int,
) -> Iterator[tuple[str, str, Any]]:
    for source_type, source_path, rows in sources:
        length = len(rows)
        for index in range(max(start, 0), min(stop, length)):
            yield source_type, f"{source_path}:{index}", rows[index]
        start -= length
        stop -= length
        if stop <= 0:
            return


def _report_backfill_row_error(
    result: Dict[str, Any], source_type: str, source_ref: str, exc: Exception,
) -> None:
    result["source_errors"][source_type] += 1
    result["error_items"].append({"source_ref": source_ref, "message": str(exc)})


def _already_imported(conn: sqlite3.Connection, entry: Dict[str, Any]) -> bool:
    """Detect a row an earlier import stored under a different entry_ts (checksum)."""
    row = conn.execute(
        """
        SELECT 1
        FROM journal_entries
        WHERE source_type = :source_type
          AND source_ref = :source_ref
          AND content = :content
        LIMIT 1
        """,
        {
            "source_type": entry["source_type"],
            "source_ref": entry["source_ref"],
            "content": entry["content"].strip(),
        },
    ).fetchone()
    return row is not None


def _store_historical_entry(
    conn: sqlite3.Connection, entry: Dict[str, Any], linked_ids: List[str], active_ids: List[str],
) -> tuple[int, int]:
    if _already_imported(conn, entry):
        return 0, 0
    ingested = ingest_journal_entry(entry, conn=conn, recorded_at=_utc_now_iso())
    if ingested["status"] != "success" or not ingested.get("entry_id"):
        raise sqlite3.DatabaseError(ingested.get("message", "Missing ingested entry"))
    event_id = _create_event_for_entry(
        conn, entry_id=ingested["entry_id"], entry_ts=entry["entry_ts"], source_type=entry["source_type"],
        summary=entry["content"], source_ref=entry["source_ref"], checksum=ingested["checksum"],
        linked_entities=linked_ids, active_entity_ids=active_ids,
    )
    if event_id is None:
        return 0, 0
    return 1, _link_event_entities(conn, event_id, linked_ids)


def _run_backfill_batch(
    conn: Optional[sqlite3.Connection],
    rows: list[tuple[str, str, Any]],
    result: Dict[str, Any],
    roster: Dict[str, str],
    resolved_names: set[str],
    entity_ids: Dict[str, str],
    active_ids: List[str],
    include_system: bool,
) -> None:
    ingested: Counter[str] = Counter()
    events = links = 0
    with (conn if conn is not None else nullcontext()):
        for source_type, source_ref, raw in rows:
            result["rows_examined"] += 1
            try:
                entry = _historical_entry(raw, source_type, source_ref, include_system)
            except ValueError as exc:
                _report_backfill_row_error(result, source_type, source_ref, exc)
                continue
            if entry is None:
                continue
            names, unresolved = _backfill_legacy_mentions(entry, roster, resolved_names)
            if unresolved:
                result["unresolved_items"].append({"source_ref": source_ref, **unresolved})
                entry["metadata"]["backfill_unresolved"] = unresolved
            result["proposed_entries"] += 1
            if conn is None:
                continue
            try:
                new_events, new_links = _store_historical_entry(
                    conn, entry, list(dict.fromkeys(entity_ids[name] for name in names)), active_ids,
                )
            except sqlite3.Error as exc:
                _report_backfill_row_error(result, source_type, source_ref, exc)
                raise
            ingested[source_type] += 1
            events += new_events
            links += new_links
    for source_type, count in ingested.items():
        result["sources_ingested"][source_type] += count
    result["events_created"] += events
    result["links_created"] += links


def _run_backfill_page(
    conn: Optional[sqlite3.Connection],
    rows: Iterator[tuple[str, str, Any]],
    result: Dict[str, Any],
    snapshot: str,
    start: int,
    stop: int,
    batch_size: int,
    include_system: bool,
) -> None:
    # TABLETOP MODE: Preserve legacy owner linking on writes only.
    tracker = safe_read_json("party_tracker.json") if Path("party_tracker.json").is_file() else None
    roster = dict(party_character_names(tracker)) if isinstance(tracker, dict) else {}
    owners = CharacterOwners()
    entity_ids: Dict[str, str] = {}
    active_ids: List[str] = []
    if conn is not None:
        with conn:
            result["identity_linking"] = owners.link_legacy_rows(conn)
            entity_map = _extract_party_entities(conn, owners, roster)
            for entity_id, details in entity_map.items():
                _upsert_entity(conn, entity_id, details["display_name"], details["role"])
            active_ids = [entity_id for entity_id, details in entity_map.items() if details["role"] == "player"]
            entity_ids = {details["display_name"]: entity_id for entity_id, details in entity_map.items()}
        result["entity_count"] = len(entity_map)
    resolved_names = (
        set(entity_ids) if conn is not None
        else {name for name in roster if owners.resolve_named_reference(name) is not None}
    )
    for index in range(start, stop, batch_size):
        batch = list(islice(rows, batch_size))
        _run_backfill_batch(conn, batch, result, roster, resolved_names, entity_ids, active_ids, include_system)
        result["next_cursor"] = f"{snapshot}:{index + len(batch)}"


def backfill_memory_db_from_histories(
    db_path: str = DEFAULT_MEMORY_DB_PATH,
    journal_path: str = "journal.json",
    conversation_path: str = "modules/conversation_history/conversation_history.json",
    combat_history_path: str = "modules/conversation_history/combat_conversation_history.json",
    include_system_messages: bool = False,
    sources: Optional[List[str]] = None,
    batch_size: int = 50,
    *,
    preview: bool = False,
    max_rows: int = DEFAULT_BACKFILL_MAX_ROWS,
    cursor: Optional[str] = None,
) -> Dict[str, Any]:
    """Process at most max_rows raw rows from the selected JSON snapshot.

    Pass next_cursor with the same DB, source paths, selection and system policy.
    If a process stops, replay from the last returned cursor (or from the start).
    Malformed rows are reported and passed over; failed batches remain retryable.
    Preview examines source work only and never opens the database.
    """
    from core.memory.memory_db import init_memory_db

    result: Dict[str, Any] = {"status": "error", "db_path": db_path}
    if type(batch_size) is not int or type(max_rows) is not int or min(batch_size, max_rows) < 1:
        return {**result, "message": "batch_size and max_rows must be positive integers"}
    if sources:
        selected_sources = {str(item).strip().lower() for item in sources if str(item).strip()}
    else:
        selected_sources = {"journal", "conversation", "combat"}

    definitions = [
        ("journal", "journal", journal_path),
        ("conversation", "conversation_history", conversation_path),
        ("combat", "combat_history", combat_history_path),
    ]
    selected_paths = [(kind, str(path)) for label, kind, path in definitions if label in selected_sources]
    try:
        snapshot, snapshot_rows = _backfill_rows(selected_paths, db_path, include_system_messages, preview)
        total = sum(len(rows) for _, _, rows in snapshot_rows)
        start = 0
        if cursor is not None:
            fingerprint, _, offset = cursor.partition(":") if isinstance(cursor, str) else ("", "", "")
            if fingerprint != snapshot or not offset.isascii() or not offset.isdecimal():
                raise ValueError("Cursor does not match this backfill source snapshot")
            start = int(offset)
            if start > total:
                raise ValueError("Cursor is outside this backfill source snapshot")
    except (OSError, ValueError) as exc:
        return {**result, "message": str(exc)}

    stop = min(start + max_rows, total)
    result.update(
        preview=preview, include_system_messages=include_system_messages,
        selected_sources=sorted(selected_sources),
        sources_ingested={kind: 0 for _, kind, _ in definitions},
        source_errors={kind: 0 for _, kind, _ in definitions},
        rows_examined=0, proposed_entries=0, events_created=0, links_created=0,
        error_items=[], unresolved_items=[], complete=False, next_cursor=f"{snapshot}:{start}",
    )
    try:
        if not preview and not init_memory_db(db_path):
            return {**result, "message": "Memory DB init failed"}
        with (nullcontext() if preview else closing(_connect(db_path))) as conn:
            _run_backfill_page(
                conn, _backfill_page(snapshot_rows, start, stop), result, snapshot,
                start, stop, batch_size, include_system_messages,
            )
    except (OSError, ValueError, sqlite3.Error) as exc:
        return {**result, "message": str(exc)}
    result["status"] = "success"
    result["complete"] = stop == total
    if result["complete"]:
        result["next_cursor"] = None
    return result


def sync_memory_from_histories(db_path: str = DEFAULT_MEMORY_DB_PATH) -> Dict[str, Any]:
    """Best-effort drain of the runtime history snapshot into memory."""
    try:
        from core.memory.memory_db import init_memory_db

        if not init_memory_db(db_path):
            raise RuntimeError("Memory DB init failed")
        cursor = None
        seen_cursors: set[str] = set()
        while True:
            result = backfill_memory_db_from_histories(
                db_path=db_path,
                sources=["journal", "conversation", "combat"],
                include_system_messages=False,
                batch_size=100,
                cursor=cursor,
            )
            if result["status"] != "success":
                warning(f"MEMORY_SYNC: History backfill degraded: {result.get('message')}", category="memory_db")
                return result
            if result["complete"]:
                return result
            cursor = result["next_cursor"]
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise ValueError("History backfill did not advance to a new cursor")
            seen_cursors.add(cursor)
    except Exception as sync_error:
        warning(f"MEMORY_SYNC: History sync failed: {sync_error}", category="memory_db")
        return {"status": "error", "message": str(sync_error)}
