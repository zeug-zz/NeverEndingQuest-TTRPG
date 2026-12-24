# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Fresh, directed same-module travel authority."""

import os
from typing import Any, Dict

from utils.file_operations import safe_read_json
from utils.location_path_finder import LocationGraph, RoomRef
from utils.module_path_manager import ModulePathManager


def _rooms(payload: Any) -> Dict[str, Dict]:
    if not isinstance(payload, dict):
        return {}
    return {
        room["locationId"].strip(): room for room in payload.get("locations", [])
        if isinstance(room, dict) and isinstance(room.get("locationId"), str) and room["locationId"].strip()
    }


def _merge_area(live: Any, backup: Any) -> Dict:
    """Prefer live state; backfill static connectivity from authored backup."""
    current = _rooms(live)
    authored = _rooms(backup)
    locations = []
    for key in dict.fromkeys([*current, *authored]):
        fallback = authored.get(key, {})
        primary = current.get(key, {})
        room = {**fallback, **primary}
        if not room.get("connectivity") and fallback.get("connectivity"):
            room["connectivity"] = fallback["connectivity"]
        if primary.get("areaConnectivityId"):
            room["areaConnectivity"] = primary.get("areaConnectivity") or (
                fallback.get("areaConnectivity") if primary["areaConnectivityId"] == fallback.get("areaConnectivityId") else []
            )
        elif fallback.get("areaConnectivityId"):
            room["areaConnectivityId"] = fallback["areaConnectivityId"]
            room["areaConnectivity"] = fallback.get("areaConnectivity")
        locations.append(room)
    live_name = live.get("areaName") if isinstance(live, dict) else None
    backup_name = backup.get("areaName") if isinstance(backup, dict) else None
    return {"areaName": live_name or backup_name, "locations": locations}


def _build_module_topology(module_name: str) -> LocationGraph:
    graph = LocationGraph()
    paths = ModulePathManager(module_name)
    areas = {}
    for area_id in paths.get_area_ids():
        area_path = paths.get_area_path(area_id)
        backup_path = os.path.splitext(area_path)[0] + "_BU.json"
        live = safe_read_json(area_path)
        backup = safe_read_json(backup_path) if os.path.exists(backup_path) else {}
        areas[area_id] = _merge_area(live, backup)
    graph.add_module(module_name, areas, reverse_external=False)
    return graph


def validate_same_module_transition_authority(
    module_name: str,
    current_location_id: str,
    destination_location_id: str,
    current_area_id: str,
) -> Dict[str, Any]:
    """Return the resolved destination alongside legacy path/display fields."""
    module_slug = str(module_name or "").replace(" ", "_")
    origin = RoomRef(module_slug, str(current_area_id or "").strip(), str(current_location_id or "").strip())
    selection = str(destination_location_id or "").strip()
    result = {
        "applies": False,
        "valid": False,
        "error_message": "Missing transition authority input.",
        "area_connectivity_id": None,
        "destination_area_id": "",
        "destination": None,
        "path": [],
    }
    if not module_slug or not origin.location_id or not selection:
        return result

    topology = _build_module_topology(module_slug)
    destination = topology.resolve(origin, selection)
    if destination is None:
        result["applies"] = topology.knows_selection(origin, selection)
        result["error_message"] = topology.correction(origin, selection)
        return result

    valid, path, _ = topology.find_path(origin, destination)
    result.update({
        "applies": True,
        "valid": valid,
        "error_message": "" if valid else (
            f"No valid same-module path exists between '{origin.location_id}' and '{selection}' in module '{module_slug}'."
        ),
        "area_connectivity_id": (
            f"{destination.area_id}-{destination.location_id}"
            if valid and destination.area_id != origin.area_id else None
        ),
        "destination": destination,
        "destination_area_id": destination.area_id,
        "path": [room.location_id for room in path],
    })
    return result
