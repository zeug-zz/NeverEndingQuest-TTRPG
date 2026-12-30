# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Authoritative State Packet Builder
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

This software is free for non-commercial and educational use.
Commercial competing use is prohibited for 2 years from release.
See LICENSE file for full terms.

Builds a narrow, machine-readable packet for narrator and validator truth
surfaces used by the gametest foundation slice.
"""

from typing import Any, Dict, List, Optional, Tuple

from utils.encoding_utils import safe_json_load
from utils.enhanced_logger import debug
from utils.location_path_finder import is_authored_concealed, query_authored_exits
from utils.module_path_manager import ModulePathManager
from utils.path_encounter_analyzer import has_gameplay_encounter


def _safe_string(value: Any) -> str:
    """Return a stripped string, or empty string when unavailable."""
    if isinstance(value, str):
        return value.strip()
    return ""


def unique_companions(entries: Any) -> Any:
    """Party companions: one per name ignoring case, keeping every entry's data."""
    # TABLETOP MODE: The entries passed in are not changed.
    if not isinstance(entries, list):
        return entries
    seen = {}
    unique = []
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else entry
        key = _safe_string(name).casefold()
        if key in seen:
            kept = unique[seen[key]]
            if isinstance(kept, dict) and isinstance(entry, dict):
                merged = {**entry, **{k: v for k, v in kept.items() if v not in (None, "")}}
                # The sheet's spelling is the capitalised one.
                if str(kept["name"]).islower():
                    merged["name"] = entry["name"]
                unique[seen[key]] = merged
            continue
        if key:
            seen[key] = len(unique)
        unique.append(entry)
    return unique


def _safe_list_of_strings(items: Any) -> List[str]:
    """Return list of non-empty strings."""
    if not isinstance(items, list):
        return []
    normalized: List[str] = []
    for item in items:
        if isinstance(item, str):
            item_text = item.strip()
            if item_text:
                normalized.append(item_text)
    return normalized


def _load_area_data(module_name: str, current_area_id: str) -> Optional[Dict[str, Any]]:
    """Load area data for current module/area when available."""
    if not module_name or not current_area_id:
        return None

    try:
        path_manager = ModulePathManager(module_name.replace(" ", "_"))
        area_path = path_manager.get_area_path(current_area_id)
        loaded = safe_json_load(area_path)
        if isinstance(loaded, dict):
            return loaded
    except Exception as exc:
        debug(
            f"AUTHORITATIVE_STATE_PACKET: area load degraded for module='{module_name}' area='{current_area_id}': {exc}",
            category="ai_validation",
        )
    return None


def _extract_location_data(
    area_data: Optional[Dict[str, Any]],
    current_location_id: str,
) -> Optional[Dict[str, Any]]:
    """Extract current location object from area data."""
    if not isinstance(area_data, dict):
        return None

    for location in area_data.get("locations", []):
        if isinstance(location, dict) and location.get("locationId") == current_location_id:
            return location
    return None


def _extract_known_locations(
    area_data: Optional[Dict[str, Any]],
) -> Dict[str, List[str]]:
    """Extract known location IDs and names for current area."""
    known_ids: List[str] = []
    known_names: List[str] = []

    if not isinstance(area_data, dict):
        return {"ids": known_ids, "names": known_names}

    for location in area_data.get("locations", []):
        if not isinstance(location, dict):
            continue
        location_id = _safe_string(location.get("locationId", ""))
        location_name = _safe_string(location.get("name", ""))

        if location_id:
            known_ids.append(location_id)
        if location_name:
            known_names.append(location_name)

    return {"ids": known_ids, "names": known_names}


def _extract_module_locations(
    module_name: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Extract the legacy catalog and retain its authored area payloads."""
    module_locations: List[Dict[str, Any]] = []
    module_areas: Dict[str, Dict[str, Any]] = {}
    if not module_name:
        return module_locations, module_areas

    try:
        path_manager = ModulePathManager(module_name.replace(" ", "_"))
        for area_id in path_manager.get_area_ids():
            area_path = path_manager.get_area_path(area_id)
            area_payload = safe_json_load(area_path)
            if not isinstance(area_payload, dict):
                continue
            module_areas[area_id] = area_payload

            area_name = _safe_string(area_payload.get("areaName", "")) or _safe_string(area_payload.get("name", ""))
            for location in area_payload.get("locations", []):
                if not isinstance(location, dict):
                    continue
                location_id = _safe_string(location.get("locationId", ""))
                location_name = _safe_string(location.get("name", ""))
                if not location_id or not location_name:
                    continue
                module_locations.append(
                    {
                        "id": location_id,
                        "name": location_name,
                        "area_id": area_id,
                        "area_name": area_name,
                        "source_room_title": _safe_string(location.get("source_room_title", "")),
                        "adjacent_location_ids": _extract_adjacent_location_ids(location),
                    }
                )
    except Exception as exc:
        debug(
            f"AUTHORITATIVE_STATE_PACKET: module location extraction degraded for module='{module_name}': {exc}",
            category="ai_validation",
        )

    return module_locations, module_areas


def _extract_adjacent_location_ids(location_data: Optional[Dict[str, Any]]) -> List[str]:
    """Extract adjacent/connected location IDs from current location payload."""
    adjacent: List[str] = []

    if not isinstance(location_data, dict):
        return adjacent

    connectivity = location_data.get("connectivity", [])
    if isinstance(connectivity, list):
        adjacent.extend(_safe_list_of_strings(connectivity))

    connected_locations = location_data.get("connectedLocations", [])
    if isinstance(connected_locations, list):
        for item in connected_locations:
            if isinstance(item, dict):
                location_id = _safe_string(item.get("locationId", ""))
                if location_id:
                    adjacent.append(location_id)
            elif isinstance(item, str):
                location_id = item.strip()
                if location_id:
                    adjacent.append(location_id)

    area_connectivity_id = location_data.get("areaConnectivityId", [])
    if isinstance(area_connectivity_id, list):
        adjacent.extend(_safe_list_of_strings(area_connectivity_id))

    # De-duplicate while preserving order
    deduped: List[str] = []
    seen = set()
    for item in adjacent:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped


def _extract_landmarks(location: Dict[str, Any]) -> List[Dict[str, Any]]:
    landmarks: List[Dict[str, Any]] = []
    for key in ("landmarks", "features"):
        entries = location.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                name = _safe_string(entry.get("name"))
                description = _safe_string(entry.get("description"))
                concealed = is_authored_concealed(entry)
            else:
                name, description, concealed = _safe_string(entry), "", False
            if name or description:
                landmarks.append({"name": name, "description": description, "concealed": concealed})
    return landmarks


def build_authoritative_state_packet(
    party_tracker_data: Dict[str, Any],
    area_data: Optional[Dict[str, Any]] = None,
    location_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a narrow authoritative packet for validator and DM Note parity.

    Args:
        party_tracker_data: Current party tracker payload.
        area_data: Optional already-loaded area data to avoid duplicate I/O.
        location_data: Optional already-loaded current location data.

    Returns:
        Narrow packet with location/module/party/topology truth.
    """
    if not isinstance(party_tracker_data, dict):
        party_tracker_data = {}

    world_conditions = party_tracker_data.get("worldConditions", {})
    if not isinstance(world_conditions, dict):
        world_conditions = {}

    module_name = _safe_string(party_tracker_data.get("module", ""))
    current_area_id = _safe_string(world_conditions.get("currentAreaId", ""))
    current_area_name = _safe_string(world_conditions.get("currentArea", ""))
    current_location_id = _safe_string(world_conditions.get("currentLocationId", ""))
    current_location_name = _safe_string(world_conditions.get("currentLocation", ""))

    resolved_area_data = area_data if isinstance(area_data, dict) else _load_area_data(module_name, current_area_id)
    resolved_location_data = location_data if isinstance(location_data, dict) else _extract_location_data(
        resolved_area_data,
        current_location_id,
    )

    location_name_from_area = _safe_string((resolved_location_data or {}).get("name", ""))
    if location_name_from_area:
        current_location_name = location_name_from_area

    known_locations = _extract_known_locations(resolved_area_data)
    module_locations, module_areas = _extract_module_locations(module_name)
    if current_area_id and resolved_area_data is not None:
        module_areas[current_area_id] = resolved_area_data
    module_slug = module_name.replace(" ", "_")
    place_location = resolved_location_data or {}
    place = {
        "id": f"{module_slug}:{current_area_id}:{current_location_id}"
        if module_slug and current_area_id and current_location_id else None,
        "name": current_location_name,
        "area_id": current_area_id,
        "area_name": _safe_string((resolved_area_data or {}).get("areaName")) or current_area_name,
        "landmarks": _extract_landmarks(place_location),
        "exits": query_authored_exits(module_slug, current_area_id, place_location, module_areas, tracker=party_tracker_data),
    }
    # TABLETOP MODE: Offer recorded visits, not the raw authored room catalog.
    excluded = {current_location_id, *_extract_adjacent_location_ids(place_location)}
    excluded.update(exit_fact["destination_id"].rsplit(":", 1)[-1]
                    for exit_fact in place["exits"] if exit_fact["destination_id"])
    farther = []
    for room in (resolved_area_data or {}).get("locations", []):
        if not isinstance(room, dict) or not has_gameplay_encounter(room.get("encounters")):
            continue
        room_id, name = _safe_string(room.get("locationId")), _safe_string(room.get("name"))
        if room_id and name and room_id not in excluded:
            farther.append({"id": room_id, "name": name})
            excluded.add(room_id)
        if len(farther) == 12:
            break
    if farther:
        place["farther_visited"] = farther
    adjacent_location_ids = _extract_adjacent_location_ids(resolved_location_data)
    if not adjacent_location_ids and current_location_id:
        for location in module_locations:
            if str(location.get("id", "") or "").strip() != current_location_id:
                continue
            adjacent_location_ids = _safe_list_of_strings(location.get("adjacent_location_ids", []))
            if adjacent_location_ids:
                break

    location_names_by_id = {
        str(location.get("id", "") or "").strip(): str(location.get("name", "") or "").strip()
        for location in module_locations
        if str(location.get("id", "") or "").strip() and str(location.get("name", "") or "").strip()
    }
    adjacent_location_names = [
        location_names_by_id[item]
        for item in adjacent_location_ids
        if item in location_names_by_id
    ]

    party_members = _safe_list_of_strings(party_tracker_data.get("partyMembers", []))
    active_character = _safe_string(party_tracker_data.get("active_character", ""))

    raw_party_npcs = unique_companions(party_tracker_data.get("partyNPCs", []))
    if not isinstance(raw_party_npcs, list):
        raw_party_npcs = []

    party_npcs: List[Dict[str, Any]] = []
    party_npc_names: List[str] = []
    for entry in raw_party_npcs:
        if not isinstance(entry, dict):
            continue
        party_npcs.append(entry)
        name = _safe_string(entry.get("name", ""))
        if name:
            party_npc_names.append(name)

    location_description = _safe_string((resolved_location_data or {}).get("description", ""))
    location_dm_instructions = _safe_string((resolved_location_data or {}).get("dmInstructions", ""))

    # Collect present scene followers at current location for context truth.
    scene_followers: List[Dict[str, Any]] = []
    try:
        from utils.scene_follower_state import (
            get_follower_records,
            load_followers,
            follower_is_scene_present,
        )

        follower_limit = 8
        follower_store = load_followers()
        for record in get_follower_records(follower_store, module_name=module_name):
            normalized = dict(record)
            if not follower_is_scene_present(normalized):
                continue
            follower_location = str(
                normalized.get("current_location", "") or ""
            ).strip().upper()
            if follower_location != current_location_id:
                continue
            entry = {
                k: v
                for k, v in normalized.items()
                if k in {
                    "entity_id",
                    "display_name",
                    "entity_type",
                    "monster_type",
                    "lifecycle_state",
                    "disposition",
                    "current_location",
                    "source_module",
                    "source_npc_name",
                    "source_entity_slug",
                }
            }
            scene_followers.append(entry)
            if len(scene_followers) >= follower_limit:
                break
    except Exception:
        pass  # fail-open

    return {
        "version": "v1",
        "module": {
            "name": module_name,
        },
        "world": {
            "current_area_id": current_area_id,
            "current_area_name": current_area_name,
            "current_location_id": current_location_id,
            "current_location_name": current_location_name,
        },
        "party": {
            "party_members": party_members,
            "active_character": active_character,
            "party_npcs": party_npcs,
            "party_npc_names": party_npc_names,
        },
        "location": {
            "description": location_description,
            "dm_instructions": location_dm_instructions,
            "adjacent_location_ids": adjacent_location_ids,
            "adjacent_location_names": adjacent_location_names,
        },
        "place": place,
        "topology": {
            "known_location_ids": known_locations.get("ids", []),
            "known_location_names": known_locations.get("names", []),
            "module_locations": module_locations,
        },
        "scene_followers": scene_followers,
    }
