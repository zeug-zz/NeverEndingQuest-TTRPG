# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Deliver committed life edges from live campaign sheets, without replaying them."""

from pathlib import Path

from core.memory.committed_events import record_committed_event
from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH
from utils.campaign_identity import get_campaign_instance_id
from utils.character_state_hygiene import LIFE_TRANSITIONS_FIELD, LIFE_TRANSITIONS_RETAIN_RECENT
from utils.enhanced_logger import warning
from utils.file_operations import safe_read_json
from utils.pc_manager import prune_delivered_life_transitions


def _deliver_sheet(path: Path, scope: str, db_path: str) -> bool:
    """Return false on storage failure so the pass stops without repeated DB attempts."""
    if ".backup" in path.name or ".bak" in path.name or path.is_symlink() or not path.is_file():
        return True
    sheet = safe_read_json(path)
    if not isinstance(sheet, dict) or LIFE_TRANSITIONS_FIELD not in sheet:
        return True
    history = sheet[LIFE_TRANSITIONS_FIELD]
    character_id = sheet.get("character_id")
    if not isinstance(history, list) or not isinstance(character_id, str) or not character_id.strip():
        warning(f"LIFE_TRANSITION: Unresolved source on {path.name}", category="memory_db")
        return True

    delivered = set()
    retained = set()
    for index, record in enumerate(history):
        if not isinstance(record, dict):
            warning(f"LIFE_TRANSITION: Malformed record on {path.name}", category="memory_db")
            continue
        key, timestamp, order = record.get("transition_id"), record.get("timestamp"), record.get("seq")
        kind = record.get("transition")
        if (
            not isinstance(key, str) or not isinstance(timestamp, str)
            or type(order) is not int or not isinstance(kind, str)
        ):
            warning(f"LIFE_TRANSITION: Malformed record on {path.name}", category="memory_db")
            if isinstance(key, str):
                retained.add(key)
            continue
        # Use the committed label, not today's sheet name, so retries hash identically.
        name = record.get("character_name")
        label = name if isinstance(name, str) and name.strip() else "The character"
        summary = f"{label} {'died' if kind == 'died' else 'was returned to life'}."
        result = record_committed_event(
            db_path, source_kind="life_transition", source_key=key,
            campaign_scope=scope, source_ts=timestamp, source_order=order,
            event_kind=kind, verification_class="canonical_commit", payload=record,
            summary=summary, subjects=(character_id,),
        )
        if result.status == "not_delivered":
            return False
        if result.status in ("recorded", "duplicate"):
            if index < len(history) - LIFE_TRANSITIONS_RETAIN_RECENT:
                delivered.add(key)
        else:
            retained.add(key)
            warning(
                f"LIFE_TRANSITION: {result.status} on {path.name} ({result.reason})",
                category="memory_db",
            )
    prunable = frozenset(delivered - retained)
    if prunable and not prune_delivered_life_transitions(str(path), prunable):
        warning(f"LIFE_TRANSITION: Prune deferred on {path.name}", category="memory_db")
    return True


def deliver_life_transitions(
    db_path: str = DEFAULT_MEMORY_DB_PATH, *, sheet_path: Path | None = None,
) -> None:
    """Scan the committed sheet after a write, or all live sheets at startup."""
    scope = get_campaign_instance_id()
    if not scope:
        warning("LIFE_TRANSITION: Delivery deferred without a campaign identity", category="memory_db")
        return
    characters = Path.cwd() / "characters"
    if sheet_path is None:
        sheets = sorted(characters.glob("*.json"))
    elif sheet_path.absolute().parent == characters and sheet_path.suffix == ".json":
        sheets = [sheet_path]
    else:
        return
    for path in sheets:
        if not _deliver_sheet(path, scope, db_path):
            break
