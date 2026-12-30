# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""
NeverEndingQuest Scene Follower State
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

Persistent movement state for scene-entity followers that travel with
the party. Manages the data/runtime/scene_followers.json file.
"""

import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from utils.file_operations import safe_read_json, safe_write_json
from utils.enhanced_logger import debug, info, warning, error


FOLLOWER_STORE_PATH = "data/runtime/scene_followers.json"

_FOLLOWER_SCHEMA_KEYS = {"entity_id", "current_location", "since_turn"}
_FOLLOWER_OPTIONAL_STRING_KEYS = {
    "display_name",
    "entity_type",
    "monster_type",
    "disposition",
    "source_module",
    "current_module",
    "source_npc_name",
    "source_entity_slug",
    "character_file_ref",
    "recruited_from_location_id",
    "lifecycle_state",
}
_FOLLOWER_OPTIONAL_BOOL_KEYS = {"visible_in_strip"}
_FOLLOWER_VISIBLE_STATES = {
    "following",
    "present",
    "held",
    "parleying",
}
_FOLLOWER_HIDDEN_STATES = {
    "hidden",
    "released",
    "escaped",
    "dead",
    "joined_party",
    "combat_started",
}
_FOLLOWER_PRESENT_LIFECYCLE_STATES = {
    "present",
    "following",
    "held",
    "captive",
    "restrained",
    "parleying",
    "guarded_guide",
    "escorted",
}
_FOLLOWER_DISPOSITION_VALUES = (
    _FOLLOWER_VISIBLE_STATES
    | _FOLLOWER_HIDDEN_STATES
    | _FOLLOWER_PRESENT_LIFECYCLE_STATES
    | {
        "hostile",
        "neutral",
        "friendly",
        "guarded_guide",
        "captive",
        "restrained",
        "companion",
        "escorted",
    }
)
_FOLLOWER_TRAVEL_DISPOSITIONS = {
    "guarded_guide",
    "following",
    "captive",
    "held",
    "parleying",
    "companion",
    "escorted",
    "restrained",
}


def _follower_path() -> str:
    return FOLLOWER_STORE_PATH


def _default_store() -> Dict[str, Any]:
    return {"followers": []}


def normalize_scene_follower_entity_id(entity_id: Any) -> str:
    """Normalize follower identity into a stable slug."""
    try:
        from updates.update_character_info import normalize_character_name

        return normalize_character_name(str(entity_id or ""))
    except Exception:
        return str(entity_id or "").strip().lower().replace(" ", "_")


def normalize_scene_follower_display_name(value: Any, fallback: Any = None) -> str:
    """Normalize follower display text while preserving authored casing when available."""
    display_name = str(value or "").strip()
    if display_name:
        return display_name
    fallback_text = str(fallback or "").strip()
    if fallback_text:
        return fallback_text.replace("_", " ").strip().title()
    return ""


def normalize_scene_follower_entity_type(value: Any) -> str:
    return str(value or "").strip().lower()


def normalize_scene_follower_disposition(value: Any) -> str:
    normalized = str(value or "").strip().lower().replace(" ", "_")
    return normalized


def normalize_scene_follower_visibility(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "visible", "show", "on"}:
            return True
        if normalized in {"0", "false", "no", "hidden", "hide", "off"}:
            return False
    return bool(value)


def normalize_scene_follower_source_identity(record: Dict[str, Any]) -> Dict[str, str]:
    """Return normalized source identity fields for a follower record."""
    source_module = str(record.get("source_module", "") or "").strip()
    source_npc_name = normalize_scene_follower_display_name(
        record.get("source_npc_name"),
        record.get("display_name") or record.get("entity_id"),
    )
    source_entity_slug = normalize_scene_follower_entity_id(
        record.get("source_entity_slug") or source_npc_name or record.get("entity_id")
    )
    character_file_ref = str(record.get("character_file_ref", "") or "").strip()
    recruited_from_location_id = str(
        record.get("recruited_from_location_id", "") or ""
    ).strip().upper()

    normalized = {}
    if source_module:
        normalized["source_module"] = source_module
    if source_npc_name:
        normalized["source_npc_name"] = source_npc_name
    if source_entity_slug:
        normalized["source_entity_slug"] = source_entity_slug
    if character_file_ref:
        normalized["character_file_ref"] = character_file_ref
    if recruited_from_location_id:
        normalized["recruited_from_location_id"] = recruited_from_location_id
    return normalized


def normalize_scene_follower_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a follower record without requiring optional metadata."""
    if not isinstance(record, dict):
        return {}

    normalized = dict(record)
    entity_id = normalize_scene_follower_entity_id(
        record.get("entity_id") or record.get("entity") or record.get("name")
    )
    if entity_id:
        normalized["entity_id"] = entity_id

    current_location = str(record.get("current_location", "") or "").strip().upper()
    if current_location:
        normalized["current_location"] = current_location

    since_turn = record.get("since_turn", 1)
    normalized["since_turn"] = since_turn if since_turn is not None else 1

    display_name = normalize_scene_follower_display_name(
        record.get("display_name") or record.get("name"),
        entity_id,
    )
    if display_name:
        normalized["display_name"] = display_name

    entity_type = normalize_scene_follower_entity_type(record.get("entity_type"))
    if entity_type:
        normalized["entity_type"] = entity_type

    monster_type = normalize_scene_follower_display_name(record.get("monster_type"))
    if monster_type:
        normalized["monster_type"] = monster_type

    disposition = normalize_scene_follower_disposition(record.get("disposition"))
    if disposition:
        normalized["disposition"] = disposition

    lifecycle_state = normalize_scene_follower_disposition(
        record.get("lifecycle_state") or record.get("state")
    )
    if lifecycle_state:
        normalized["lifecycle_state"] = lifecycle_state

    if "visible_in_strip" in record:
        normalized["visible_in_strip"] = normalize_scene_follower_visibility(
            record.get("visible_in_strip")
        )

    normalized.update(normalize_scene_follower_source_identity(record))
    return normalized


def follower_identity_keys(record: Dict[str, Any]) -> List[str]:
    """Return canonical keys that identify a follower across scenes and source metadata."""
    if not isinstance(record, dict):
        return []

    keys = []
    for value in (
        record.get("entity_id"),
        record.get("display_name"),
        record.get("name"),
        record.get("monster_type"),
        record.get("source_npc_name"),
        record.get("source_entity_slug"),
        record.get("character_file_ref"),
    ):
        normalized = normalize_scene_follower_entity_id(value)
        if normalized and normalized not in keys:
            keys.append(normalized)
    return keys


def _classify_follower_scene_state(record: Dict[str, Any]) -> Tuple[bool, bool]:
    """Return scene presence and strip visibility without recursive predicates."""
    if not isinstance(record, dict):
        return False, False

    lifecycle_state = normalize_scene_follower_disposition(
        record.get("lifecycle_state") or record.get("state")
    )
    disposition = normalize_scene_follower_disposition(record.get("disposition"))
    if (
        lifecycle_state in _FOLLOWER_HIDDEN_STATES
        or disposition in _FOLLOWER_HIDDEN_STATES
    ):
        return False, False

    explicit_visibility = record.get("visible_in_strip")
    if explicit_visibility is not None:
        strip_visibility = normalize_scene_follower_visibility(explicit_visibility)
    elif disposition in _FOLLOWER_VISIBLE_STATES:
        strip_visibility = True
    elif disposition in {"hostile", "guarded_guide", "neutral", "friendly", "held"}:
        strip_visibility = True
    else:
        strip_visibility = bool(
            record.get("monster_type") or record.get("entity_type") == "monster"
        )

    scene_present = (
        lifecycle_state in _FOLLOWER_PRESENT_LIFECYCLE_STATES
        or disposition in _FOLLOWER_TRAVEL_DISPOSITIONS
    )
    if not scene_present and explicit_visibility is not None:
        # TABLETOP MODE: Explicit strip presence is authoritative unless cleanup won above.
        scene_present = strip_visibility
    if not scene_present and strip_visibility and disposition in {
        "friendly",
        "neutral",
        "hostile",
        "guarded_guide",
    }:
        scene_present = True

    return scene_present, scene_present and strip_visibility


def follower_visible_in_strip(record: Dict[str, Any]) -> bool:
    """Return True when a follower should be surfaced in the non-combat strip."""
    return _classify_follower_scene_state(record)[1]


def follower_is_cleanup_state(record: Dict[str, Any]) -> bool:
    """Return True when the follower should be removed from strip visibility."""
    if not isinstance(record, dict):
        return False
    lifecycle_state = normalize_scene_follower_disposition(
        record.get("lifecycle_state") or record.get("state")
    )
    return lifecycle_state in _FOLLOWER_HIDDEN_STATES


def follower_is_scene_present(record: Dict[str, Any]) -> bool:
    """Return True when a follower counts as physically present in scene truth.

    Captives, restrained guides, held prisoners, escorted entities, and
    guarded guides continue to travel and appear in DM Note when their
    record says they are visible with the party at the current location.
    """
    # TABLETOP MODE: Keep this classification field-based so presence and
    # strip visibility cannot call one another recursively.
    return _classify_follower_scene_state(record)[0]


def load_followers() -> Dict[str, Any]:
    try:
        path = _follower_path()
        if not os.path.isfile(path):
            return _default_store()
        data = safe_read_json(path)
        if not isinstance(data, dict):
            warning(f"scene_followers.json is not a dict, resetting", category="scene_followers")
            return _default_store()
        return data
    except Exception as e:
        warning(f"Failed to load scene_followers.json: {e}", category="scene_followers")
        return _default_store()


def save_followers(store: Dict[str, Any]) -> bool:
    try:
        if not isinstance(store, dict):
            return False
        # TABLETOP MODE: safe_write_json cannot create the folder for its lock file,
        # and a write it did not complete must read as False, not as saved.
        path = _follower_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return bool(safe_write_json(path, store))
    except Exception as e:
        error(f"Failed to save scene_followers.json: {e}", exception=e, category="scene_followers")
        return False


def _module_key(value: Any) -> str:
    return str(value or "").strip().replace(" ", "_").casefold()


def _follower_module(record: Dict[str, Any]) -> str:
    # Source identity remains the origin for authored NPCs and assets.
    return _module_key(record.get("current_module") or record.get("source_module"))


def get_follower_records(
    store: Dict[str, Any], *, module_name: str = "",
) -> List[Dict[str, Any]]:
    """Read followers, optionally excluding ones known to be in another module."""
    raw = store.get("followers")
    if not isinstance(raw, list):
        return []
    module = _module_key(module_name)
    if module:
        return [rec for rec in raw if isinstance(rec, dict) and _follower_module(rec) in {"", module}]
    return raw


def find_follower(
    store: Dict[str, Any], entity_id: str
) -> Optional[Dict[str, Any]]:
    entity_key = str(entity_id or "").strip().lower()
    if not entity_key:
        return None
    for rec in get_follower_records(store):
        if str(rec.get("entity_id", "") or "").strip().lower() == entity_key:
            return rec
    return None


def follower_at_location(
    store: Dict[str, Any], entity_id: str, location_id: str
) -> bool:
    rec = find_follower(store, entity_id)
    if rec is None:
        return False
    current = str(rec.get("current_location", "") or "").strip().upper()
    target = str(location_id or "").strip().upper()
    return bool(current) and current == target


def create_follower_record(
    store: Dict[str, Any],
    entity_id: str,
    current_location: str,
    since_turn: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    entity_key = str(entity_id or "").strip().lower()
    if not entity_key:
        return None
    existing = find_follower(store, entity_key)
    if existing is not None:
        return existing
    record = {
        "entity_id": entity_key,
        "current_location": str(current_location or "").strip().upper(),
        "since_turn": since_turn or 1,
    }
    followers = get_follower_records(store)
    followers.append(record)
    store["followers"] = followers
    return record


def move_follower_to_location(
    store: Dict[str, Any], entity_id: str, new_location: str
) -> bool:
    """Move within the follower's already recorded module."""
    entity_key = str(entity_id or "").strip().lower()
    if not entity_key:
        return False
    followers = get_follower_records(store)
    for rec in followers:
        if str(rec.get("entity_id", "") or "").strip().lower() == entity_key:
            rec["current_location"] = str(new_location or "").strip().upper()
            store["followers"] = followers
            return True
    return False


def _is_traveling_follower_record(
    record: Dict[str, Any],
    old_location_id: str,
) -> bool:
    """Return True when follower should travel with party transition."""
    if not isinstance(record, dict):
        return False

    if not follower_is_scene_present(record):
        return False

    current_location = str(record.get("current_location", "") or "").strip().upper()
    if not current_location or current_location != old_location_id:
        return False

    disposition = normalize_scene_follower_disposition(record.get("disposition"))
    if disposition in _FOLLOWER_TRAVEL_DISPOSITIONS:
        return True

    if follower_visible_in_strip(record) and disposition in {
        "friendly",
        "neutral",
        "hostile",
    }:
        return True

    return False


def sync_traveling_followers_to_location(
    old_location_id: str,
    new_location_id: str,
    *,
    reason: str = "transitionLocation",
    old_module: str = "",
    new_module: str = "",
) -> Dict[str, Any]:
    """Move conservative traveling followers after successful party transition.

    This helper is fail-open by design. It returns summary diagnostics and
    never raises to callers that already committed party travel.
    """
    summary: Dict[str, Any] = {
        "ok": True,
        "reason": str(reason or "transitionLocation"),
        "old_location_id": str(old_location_id or "").strip().upper(),
        "new_location_id": str(new_location_id or "").strip().upper(),
        "moved": [],
        "skipped": [],
        "errors": [],
    }

    old_location = summary["old_location_id"]
    new_location = summary["new_location_id"]

    destination_module = _module_key(new_module)
    module_changed = bool(destination_module) and destination_module != _module_key(old_module)
    if not old_location or not new_location or (old_location == new_location and not module_changed):
        summary["ok"] = False
        summary["errors"].append("invalid_transition_locations")
        return summary

    try:
        store = load_followers()
        records = get_follower_records(store, module_name=old_module)
        if not records:
            return summary

        changed = False
        for record in records:
            normalized = normalize_scene_follower_record(record)
            entity_id = str(
                normalized.get("entity_id") or record.get("entity_id") or ""
            ).strip()
            if not entity_id:
                summary["skipped"].append("unknown_entity")
                continue

            if _is_traveling_follower_record(normalized, old_location):
                record["current_location"] = new_location
                if new_module or old_module:
                    record["current_module"] = new_module or old_module
                changed = True
                summary["moved"].append(entity_id)
                continue

            # A legacy record at the departure room must not appear at a matching ID in the new module.
            if module_changed and not _follower_module(record) and normalized.get("current_location") == old_location:
                record["current_module"] = old_module
                changed = True
            summary["skipped"].append(entity_id)

        if changed:
            saved = save_followers(store)
            if not saved:
                summary["ok"] = False
                summary["errors"].append("persist_failed")
                warning(
                    "STATE_SYNC: Scene follower sync could not persist updated locations",
                    category="scene_followers",
                )
            elif summary["moved"]:
                info(
                    f"STATE_SYNC: Scene follower sync moved={len(summary['moved'])} old={old_location} new={new_location}",
                    category="scene_followers",
                )

        return summary
    except Exception as e:
        summary["ok"] = False
        summary["errors"].append("exception")
        warning(
            f"STATE_SYNC: Scene follower sync degraded: {e}",
            category="scene_followers",
        )
        return summary


def remove_follower_record(store: Dict[str, Any], entity_id: str) -> bool:
    entity_key = str(entity_id or "").strip().lower()
    if not entity_key:
        return False
    followers = get_follower_records(store)
    updated = [rec for rec in followers
               if str(rec.get("entity_id", "") or "").strip().lower() != entity_key]
    if len(updated) == len(followers):
        return False
    store["followers"] = updated
    return True


def validate_follower_schema(store: Dict[str, Any]) -> bool:
    if not isinstance(store, dict):
        return False
    followers = store.get("followers")
    if not isinstance(followers, list):
        return False
    for rec in followers:
        if not isinstance(rec, dict):
            return False
        for key in _FOLLOWER_SCHEMA_KEYS:
            if key not in rec:
                return False
        if not normalize_scene_follower_entity_id(rec.get("entity_id")):
            return False
        if not str(rec.get("current_location", "") or "").strip():
            return False
        if "visible_in_strip" in rec and not isinstance(
            normalize_scene_follower_visibility(rec.get("visible_in_strip")), bool
        ):
            return False
        for key in _FOLLOWER_OPTIONAL_STRING_KEYS:
            if key in rec and rec.get(key) not in (None, "") and not str(rec.get(key)).strip():
                return False
    return True
