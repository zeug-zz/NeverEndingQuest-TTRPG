# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Runtime Hydration - Deterministic startup hydration helpers.
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

This software is free for non-commercial and educational use.
Commercial competing use is prohibited for 2 years from release.
See LICENSE file for full terms.
"""

import copy
import json
import re
from pathlib import Path
from shutil import copy2
from typing import Any, Dict, List, Optional, Set

from utils.enhanced_logger import warning
from utils.file_operations import safe_write_json

# TABLETOP MODE: The person fields a campaign in progress may gain from its module.
_PERSON_FIELDS = ("wants", "secret", "revealedWhen")
# Rooms have no death field; these words lead a mark that someone is dead or gone.
_GONE_MARK = re.compile(
    r"\s*(dead|deceased|slain|killed|destroyed|defeated|gone|departed|fled|escaped|released)\b",
    re.IGNORECASE,
)
_GONE_KEYS = ("status", "condition", "disposition", "attitude", "lifecycle_state", "state")


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def _merge_live_area_payload(live_payload: Dict[str, Any], canonical_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Merge canonical area structure into live runtime state, preserving mutable fields."""
    if not isinstance(canonical_payload, dict):
        return live_payload

    merged_payload = copy.deepcopy(canonical_payload)
    live_locations = {
        str(location.get("locationId", "") or "").strip(): location
        for location in live_payload.get("locations", [])
        if isinstance(location, dict) and str(location.get("locationId", "") or "").strip()
    }
    runtime_fields = {
        "npcs",
        "encounters",
        "adventure_event_summary",
        "items",
        "objects",
        "doors",
        "traps",
        "monsters",
        "temporaryEffects",
    }

    merged_locations: List[Dict[str, Any]] = []
    for canonical_location in canonical_payload.get("locations", []):
        if not isinstance(canonical_location, dict):
            continue
        location_id = str(canonical_location.get("locationId", "") or "").strip()
        merged_location = copy.deepcopy(canonical_location)
        live_location = live_locations.get(location_id, {})
        if isinstance(live_location, dict):
            for field, value in live_location.items():
                if field in runtime_fields and value:
                    merged_location[field] = copy.deepcopy(value)
                elif field not in merged_location:
                    merged_location[field] = copy.deepcopy(value)
        merged_locations.append(merged_location)

    merged_payload["locations"] = merged_locations
    for field, value in live_payload.items():
        if field not in merged_payload:
            merged_payload[field] = copy.deepcopy(value)
    return merged_payload


def _merge_live_plot_payload(live_payload: Dict[str, Any], canonical_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Merge canonical plot structure into live runtime plot state, preserving progress."""
    if not isinstance(canonical_payload, dict):
        return live_payload

    merged_payload = copy.deepcopy(canonical_payload)
    live_plot_points = {
        str(plot_point.get("id", "") or "").strip(): plot_point
        for plot_point in live_payload.get("plotPoints", [])
        if isinstance(plot_point, dict) and str(plot_point.get("id", "") or "").strip()
    }
    runtime_fields = {
        "status",
        "plotImpact",
        "sideQuests",
        "currentSituation",
        "notes",
        "completed_at",
        "updated_at",
    }

    merged_plot_points: List[Dict[str, Any]] = []
    for canonical_plot_point in canonical_payload.get("plotPoints", []):
        if not isinstance(canonical_plot_point, dict):
            continue
        plot_point_id = str(canonical_plot_point.get("id", "") or "").strip()
        merged_plot_point = copy.deepcopy(canonical_plot_point)
        live_plot_point = live_plot_points.get(plot_point_id, {})
        if isinstance(live_plot_point, dict):
            for field in runtime_fields:
                if field in live_plot_point:
                    merged_plot_point[field] = copy.deepcopy(live_plot_point[field])
            for field, value in live_plot_point.items():
                if field not in merged_plot_point:
                    merged_plot_point[field] = copy.deepcopy(value)
        merged_plot_points.append(merged_plot_point)

    canonical_ids = {str(plot_point.get("id", "") or "").strip() for plot_point in canonical_payload.get("plotPoints", []) if isinstance(plot_point, dict)}
    for plot_point_id, live_plot_point in live_plot_points.items():
        if plot_point_id and plot_point_id not in canonical_ids:
            merged_plot_points.append(copy.deepcopy(live_plot_point))

    merged_payload["plotPoints"] = merged_plot_points
    for field, value in live_payload.items():
        if field not in merged_payload:
            merged_payload[field] = copy.deepcopy(value)
    return merged_payload


def _name_key(name: Any) -> str:
    return " ".join(str(name or "").replace("_", " ").split()).casefold()


def _party_names(party_file: Path) -> Optional[Set[str]]:
    """TABLETOP MODE: Names in the party, or None when the tracker cannot be read."""
    if not party_file.exists():
        return set()
    tracker = _load_json(party_file)
    if not tracker:
        return None
    members = [*(tracker.get("partyMembers") or []), *(tracker.get("partyNPCs") or [])]
    return {
        _name_key(member.get("name") if isinstance(member, dict) else member)
        for member in members
    }


def _room_people(location: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """TABLETOP MODE: One record list per unambiguous name in a room.

    Once in npcs and once in monsters is one person; any other repeat is skipped.
    """
    people: Dict[str, List[Dict[str, Any]]] = {}
    repeated: Set[str] = set()
    for group in ("npcs", "monsters"):
        seen: Set[str] = set()
        for entry in location.get(group) or []:
            name = _name_key(entry.get("name") if isinstance(entry, dict) else entry)
            if name in seen:
                repeated.add(name)
            seen.add(name)
            if name and isinstance(entry, dict):
                people.setdefault(name, []).append(entry)
    return {name: records for name, records in people.items() if name not in repeated}


def _is_gone(record: Dict[str, Any]) -> bool:
    scene = record.get("sceneEntity")
    marked = (record, scene if isinstance(scene, dict) else {})
    return any(_GONE_MARK.match(str(part.get(key) or "")) for part in marked for key in _GONE_KEYS)


def _fill_person(live: List[Dict[str, Any]], canonical: List[Dict[str, Any]]) -> bool:
    """Copy the fields no live record of this person has; never overwrite."""
    changed = False
    for field in _PERSON_FIELDS:
        sources = [record for record in canonical if field in record]
        if not sources or any(field in record for record in live):
            continue
        if any(source[field] != sources[0][field] for source in sources):
            continue
        live[0][field] = copy.deepcopy(sources[0][field])
        changed = True
    return changed


def _fill_person_fields(
    live_payload: Dict[str, Any], canonical_payload: Dict[str, Any], party: Set[str]
) -> bool:
    """TABLETOP MODE: Same name in the same room gains its missing person fields."""
    canonical_rooms = {
        str(location.get("locationId", "") or "").strip(): location
        for location in canonical_payload.get("locations", [])
        if isinstance(location, dict)
    }
    changed = False
    for location in live_payload.get("locations", []):
        if not isinstance(location, dict):
            continue
        room_id = str(location.get("locationId", "") or "").strip()
        canonical = _room_people(canonical_rooms.get(room_id, {})) if room_id else {}
        for name, records in _room_people(location).items():
            if name in party or name not in canonical or any(map(_is_gone, records)):
                continue
            changed = _fill_person(records, canonical[name]) or changed
    return changed


def hydrate_missing_live_area_files_from_bu(modules_root: str = "modules") -> Dict[str, Any]:
    """Hydrate missing live area files from tracked *_BU.json backups.

    Args:
        modules_root: Root directory that contains module folders.

    Returns:
        Summary with restored/skipped/failed counts and deterministic file lists.
    """
    modules_path = Path(modules_root)
    result: Dict[str, Any] = {
        "restored": 0,
        "skipped_existing": 0,
        "failed": 0,
        "restored_files": [],
        "failed_files": [],
        "repaired_existing": 0,
        "repaired_files": [],
        "filled_people_files": [],
    }

    if not modules_path.exists():
        return result

    party = _party_names(modules_path.parent / "party_tracker.json")
    if party is None:
        warning("Startup people hydration skipped: party tracker unreadable", category="startup")

    bu_files: List[Path] = sorted(
        modules_path.glob("*/areas/*_BU.json"),
        key=lambda path: str(path).lower(),
    )

    for bu_file in bu_files:
        if "saved_games" in bu_file.parts:
            continue

        live_file = bu_file.with_name(bu_file.name.replace("_BU.json", ".json"))
        if live_file.exists():
            canonical_payload = _load_json(bu_file)
            live_payload = _load_json(live_file)
            canonical_ids = {
                str(location.get("locationId", "") or "").strip()
                for location in canonical_payload.get("locations", [])
                if isinstance(location, dict)
            }
            live_ids = {
                str(location.get("locationId", "") or "").strip()
                for location in live_payload.get("locations", [])
                if isinstance(location, dict)
            }
            if canonical_ids and canonical_ids != live_ids:
                try:
                    merged_payload = _merge_live_area_payload(live_payload, canonical_payload)
                    _write_json(live_file, merged_payload)
                    result["repaired_existing"] += 1
                    result["repaired_files"].append(str(live_file))
                except Exception as exc:
                    result["failed"] += 1
                    result["failed_files"].append(str(live_file))
                    warning(
                        f"Startup area hydration repair failed for {live_file}: {exc}",
                        category="startup",
                    )
            else:
                result["skipped_existing"] += 1

            if party is not None:
                live_payload = _load_json(live_file)
                if _fill_person_fields(live_payload, canonical_payload, party):
                    if safe_write_json(str(live_file), live_payload):
                        result["filled_people_files"].append(str(live_file))
                    else:
                        result["failed"] += 1
                        result["failed_files"].append(str(live_file))
            continue

        try:
            copy2(bu_file, live_file)
            result["restored"] += 1
            result["restored_files"].append(str(live_file))
        except Exception as exc:
            result["failed"] += 1
            result["failed_files"].append(str(live_file))
            warning(
                f"Startup area hydration failed for {live_file}: {exc}",
                category="startup",
            )

    return result


def hydrate_missing_module_plot_files_from_bu(modules_root: str = "modules") -> Dict[str, Any]:
    """Hydrate missing live module_plot.json files from tracked BU backups.

    Args:
        modules_root: Root directory that contains module folders.

    Returns:
        Summary with restored/skipped/failed counts and deterministic file lists.
    """
    modules_path = Path(modules_root)
    result: Dict[str, Any] = {
        "restored": 0,
        "skipped_existing": 0,
        "failed": 0,
        "restored_files": [],
        "failed_files": [],
        "repaired_existing": 0,
        "repaired_files": [],
    }

    if not modules_path.exists():
        return result

    bu_files: List[Path] = sorted(
        modules_path.glob("*/module_plot_BU.json"),
        key=lambda path: str(path).lower(),
    )

    for bu_file in bu_files:
        if "saved_games" in bu_file.parts:
            continue

        live_file = bu_file.with_name("module_plot.json")
        if live_file.exists():
            canonical_payload = _load_json(bu_file)
            live_payload = _load_json(live_file)
            canonical_ids = {
                str(plot_point.get("id", "") or "").strip()
                for plot_point in canonical_payload.get("plotPoints", [])
                if isinstance(plot_point, dict)
            }
            live_ids = {
                str(plot_point.get("id", "") or "").strip()
                for plot_point in live_payload.get("plotPoints", [])
                if isinstance(plot_point, dict)
            }
            if canonical_ids and canonical_ids != live_ids:
                try:
                    merged_payload = _merge_live_plot_payload(live_payload, canonical_payload)
                    _write_json(live_file, merged_payload)
                    result["repaired_existing"] += 1
                    result["repaired_files"].append(str(live_file))
                except Exception as exc:
                    result["failed"] += 1
                    result["failed_files"].append(str(live_file))
                    warning(
                        f"Startup plot hydration repair failed for {live_file}: {exc}",
                        category="startup",
                    )
            else:
                result["skipped_existing"] += 1
            continue

        try:
            copy2(bu_file, live_file)
            result["restored"] += 1
            result["restored_files"].append(str(live_file))
        except Exception as exc:
            result["failed"] += 1
            result["failed_files"].append(str(live_file))
            warning(
                f"Startup plot hydration failed for {live_file}: {exc}",
                category="startup",
            )

    return result
