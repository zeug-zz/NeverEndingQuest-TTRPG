# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Redacted canonical host snapshots for N4."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .ledger import ControlError, RunLedger
from .types import HostControlServices

# TABLETOP MODE: Snapshot construction is read-only and hashes canonical owners.


def _read_booked_active_encounter(
    services: HostControlServices,
    party: Mapping[str, Any],
    encounter_id: object,
) -> Mapping[str, Any]:
    """Read an active encounter beneath the guarded booked runtime root."""
    if (
        not isinstance(encounter_id, str)
        or not encounter_id.isascii()
        or not encounter_id
        or len(encounter_id) > 128
        or not encounter_id[0].isalnum()
        or any(
            not (character.isalnum() or character in "_-")
            for character in encounter_id
        )
    ):
        raise ControlError("unavailable")

    active_module = party.get("module")
    if not isinstance(active_module, str) or not active_module:
        raise ControlError("unavailable")
    module_slug = active_module.replace(" ", "_")

    try:
        from utils.file_operations import safe_read_json
        from utils.module_path_manager import ModulePathManager
        from utils.repo_paths import resolve_repository_path, validate_module_slug

        validated_module = validate_module_slug(module_slug)
        if validated_module is None:
            raise ControlError("unavailable")
        module_root = resolve_repository_path(
            f"modules/{validated_module}",
            root=services.runtime_root,
            allow_missing=False,
        )
        if not module_root.is_dir():
            raise ControlError("unavailable")

        # ModulePathManager is the canonical encounter-path API. The active
        # module comes from pc_manager's canonical party tracker, while the
        # returned relative path is resolved against this booked copy's root.
        path_manager = ModulePathManager(validated_module)
        encounter_path = resolve_repository_path(
            path_manager.get_encounter_path_from_id(encounter_id),
            root=services.runtime_root,
            allow_missing=False,
        )
        encounter = safe_read_json(str(encounter_path))
    except ControlError:
        raise
    except Exception:
        raise ControlError("unavailable") from None

    if not isinstance(encounter, Mapping):
        raise ControlError("unavailable")
    return encounter


def _canonical_bytes(value: object) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    except (TypeError, ValueError, OverflowError, RecursionError, UnicodeEncodeError):
        raise ControlError("internal") from None


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _counter(value: object, fallback: int = 0) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return fallback
    return value


def build_snapshot(
    services: HostControlServices,
    ledger: RunLedger,
    *,
    run_id: str,
    instance_id: str,
) -> dict[str, Any]:
    """Read canonical owners and expose only bounded hashes/counters."""
    try:
        party = services.get_party_tracker()
        if not isinstance(party, Mapping):
            raise ControlError("internal")
        active_name, active_revision = services.read_active_pc_state()
        if (
            not isinstance(active_name, str)
            or not active_name
            or not isinstance(active_revision, int)
            or isinstance(active_revision, bool)
            or active_revision < 0
        ):
            raise ControlError("internal")
        members = party.get("partyMembers")
        if (
            not isinstance(members, list)
            or not members
            or any(not isinstance(name, str) or not name for name in members)
            or len(set(members)) != len(members)
            or active_name not in members
        ):
            raise ControlError("internal")

        bulk_states = services.get_party_character_states(party)
        if not isinstance(bulk_states, Mapping):
            raise ControlError("internal")
        character_hashes: dict[str, str] = {}
        character_states: dict[str, Mapping[str, Any]] = {}
        for ordinal, character_name in enumerate(members, start=1):
            state = services.get_character_state(character_name)
            bulk_state = bulk_states.get(character_name)
            if (
                not isinstance(state, Mapping)
                or not isinstance(bulk_state, Mapping)
                or _sha256(state) != _sha256(bulk_state)
            ):
                raise ControlError("internal")
            opaque_key = f"character_{ordinal:03d}"
            character_hashes[opaque_key] = _sha256(state)
            character_states[character_name] = state

        active_state = character_states.get(active_name)
        if not isinstance(active_state, Mapping):
            raise ControlError("internal")

        encounter_hashes: dict[str, str] = {}
        encounter_revision = 0
        encounter_id = party.get("active_combat_encounter", "")
        if encounter_id:
            encounter = _read_booked_active_encounter(
                services, party, encounter_id
            )
            encounter_hashes["encounter_001"] = _sha256(encounter)
            encounter_revision = _counter(
                encounter.get("revision", encounter.get("encounter_revision", 0))
            )

        receipts = ledger.snapshot_receipts()
        processing = services.busy_probe()
        if not isinstance(processing, bool):
            raise ControlError("internal")
        if processing:
            processing_state = "processing"
        else:
            try:
                pending = services.runtime_queue.qsize()
            except Exception:
                raise ControlError("internal") from None
            if not isinstance(pending, int) or isinstance(pending, bool) or pending < 0:
                raise ControlError("internal")
            processing_state = "busy" if pending else "idle"

        snapshot = {
            "party_sha256": _sha256(party),
            "character_sha256s": character_hashes,
            "encounter_sha256s": encounter_hashes,
            "receipts": receipts,
            "revisions": {
                "active_character_revision": active_revision,
                "party_revision": _counter(party.get("party_revision", 0)),
                "encounter_revision": encounter_revision,
            },
            "instance_id": instance_id,
            "session_epoch_hash": hashlib.sha256(
                f"{run_id}\n{instance_id}".encode("ascii")
            ).hexdigest(),
            "active_character_hash": _sha256(active_state),
            "processing_state": processing_state,
            "event_order_hash": _sha256(receipts),
            "mutation_count": ledger.mutation_count,
            "roster_count": len(members),
        }
        if len(_canonical_bytes(snapshot)) > 64 * 1024:
            raise ControlError("internal")
        return snapshot
    except ControlError:
        raise
    except Exception:
        raise ControlError("internal") from None
