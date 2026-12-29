# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# ============================================================================
# LOCATION_MANAGER.PY - GAME SYSTEMS LAYER - EXPLORATION
# ============================================================================
# 
# ARCHITECTURE ROLE: Game Systems Layer - Location and Movement Management
# 
# This module manages 5e exploration mechanics including location transitions,
# area connectivity, and spatial relationships. It implements our hierarchical
# module organization with ID-based location management.
# 
# KEY RESPONSIBILITIES:
# - Manage location data loading and caching
# - Handle area-to-area and location-to-location transitions
# - Validate movement requests against connectivity rules
# - Coordinate with path finding system for movement validation
# - Maintain location state and discovery tracking
# 
# LOCATION HIERARCHY:
# Module -> Areas (HH001, G001) -> Locations (A01, B02) -> Local Features
# 
# ID CONVENTION:
# - Area IDs: 3-letter prefix + 3-digit number (HH001, G001, TBM001)
# - Location IDs: Letter + 2-digit number (A01, B02, C15)
# - Encounter IDs: Location-Encounter format (B02-E1)
# 
# CONNECTIVITY SYSTEM:
# - Within-area connectivity through location connections
# - Cross-area connectivity through special transition locations
# - Graph-based pathfinding for movement validation
# - Support for hidden passages and conditional connections
# 
# ARCHITECTURAL INTEGRATION:
# - Called by action_handler.py for location transitions
# - Uses ModulePathManager for area file loading
# - Integrates with party_tracker.json for current location state
# - Coordinates with location_path_finder.py for validation
# 
# DESIGN PATTERNS:
# - Facade Pattern: Simplifies complex location operations
# - Flyweight Pattern: Efficient location data caching
# - Observer Pattern: Location change notifications
# 
# This module demonstrates our approach to complex spatial relationships
# while maintaining performance and data consistency.
# ============================================================================

import functools
import json
import shutil
import subprocess
import os
import sys
import tempfile
import time
import unicodedata
import traceback
from datetime import datetime
from utils.file_operations import safe_read_json, safe_write_json
from utils.module_path_manager import ModulePathManager
from utils.location_path_finder import RoomRef
from utils.person_names import block_traveling_additions, traveling_names  # TABLETOP MODE
from utils.weather import KEPT_KEYS  # TABLETOP MODE
import core.ai.cumulative_summary as cumulative_summary
from core.managers import after_move  # TABLETOP MODE
import utils.reconcile_location_state as reconcile_location_state
from utils.encoding_utils import (
    sanitize_text,
    sanitize_dict,
    safe_json_load,
    safe_json_dump,
    fix_corrupted_location_name
)
from utils.enhanced_logger import debug, info, warning, error, game_event, set_script_name

_DEPARTURE_ARGS = "finish_args.json"

# Set script name for logging
set_script_name(__name__)

def get_storage_at_location(location_id, area_id=None):
    """Get all player storage containers at a specific location"""
    try:
        from core.managers.storage_manager import get_storage_manager
        manager = get_storage_manager()
        return manager.get_storage_at_location(location_id, area_id)
    except Exception as e:
        debug(f"FILE_OP: Could not load storage at location {location_id}", category="storage_operations")
        return []

def format_storage_description(storage_containers):
    """Format storage containers for location description"""
    if not storage_containers:
        return ""
    
    descriptions = []
    for storage in storage_containers:
        name = storage.get("deviceName", "Storage Container")
        storage_type = storage.get("deviceType", "container")
        contents_count = len(storage.get("contents", []))
        
        if contents_count > 0:
            descriptions.append(f"A {storage_type} named '{name}' containing {contents_count} item{'s' if contents_count != 1 else ''}")
        else:
            descriptions.append(f"An empty {storage_type} named '{name}'")
    
    if descriptions:
        return f"\n\nPLAYER STORAGE: {'; '.join(descriptions)}."
    
    return ""

def load_json_file(file_path):
    """Load a JSON file, with error handling"""
    try:
        if file_path.endswith('.txt'):
            with open(file_path, "r", encoding="utf-8") as file:
                return file.read()
        else:
            # Use safe_json_load for JSON files
            return safe_json_load(file_path)
    except FileNotFoundError:
        # This message is misleading - we're not creating the file, just noting it doesn't exist
        debug(f"FILE_OP: File {file_path} not found", category="file_operations")
        return None
    except json.JSONDecodeError:
        error(f"FILE_OP: Invalid JSON in {file_path}", category="file_operations")
        return None
    except UnicodeDecodeError:
        error(f"FILE_OP: Unable to decode {file_path} using UTF-8 encoding", category="file_operations")
        return None

def normalize_string(s):
    """Simple string normalization for fallback comparison"""
    if not s:
        return ""
    # First sanitize the text to fix encoding issues
    s = sanitize_text(s)
    s = unicodedata.normalize('NFC', s)
    s = s.lower().strip()
    return s

def get_location_info(location_name, current_area, current_area_id):
    """Get location information based on ID first, then name"""
    # Get current module from party tracker for consistent path resolution
    try:
        party_tracker = load_json_file("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else None
        path_manager = ModulePathManager(current_module)
    except:
        path_manager = ModulePathManager()  # Fallback to reading from file
    area_file = path_manager.get_area_path(current_area_id)
    area_data = load_json_file(area_file)
    if area_data and "locations" in area_data:
        # First try to find by locationId (most reliable)
        for location in area_data["locations"]:
            if location["locationId"] == location_name:
                return location
                
        # Then try exact name matching
        for location in area_data["locations"]:
            if location["name"] == location_name:
                return location
    return None

def get_location_data(location_id, area_id):
    """Get location data based on location ID and area ID"""
    # Get current module from party tracker for consistent path resolution
    try:
        party_tracker = load_json_file("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else None
        path_manager = ModulePathManager(current_module)
    except:
        path_manager = ModulePathManager()  # Fallback to reading from file
    area_file = path_manager.get_area_path(area_id)
    try:
        with open(area_file, "r", encoding="utf-8") as file:
            area_data = json.load(file)
        for location in area_data["locations"]:
            if location["locationId"] == location_id:
                return location
        warning(f"VALIDATION: Location {location_id} not found in {area_file}", category="location_transitions")
    except FileNotFoundError:
        error(f"FILE_OP: Area file {area_file} not found", category="file_operations")
    except json.JSONDecodeError:
        error(f"FILE_OP: Invalid JSON in {area_file}", category="file_operations")
    return None

def update_world_conditions(current_conditions: dict, location_info: dict, current_area: str, current_area_id: str) -> dict:
    """Update world conditions based on location change"""
    from datetime import datetime, timedelta
    current_time = datetime.strptime(current_conditions["time"], "%H:%M:%S")
    new_time = current_time.strftime("%H:%M:%S")  # Don't automatically add time - let DM handle it

    if location_info:
        return {
            "year": current_conditions["year"],
            "month": current_conditions["month"],
            "day": current_conditions["day"],
            "time": new_time,
            # TABLETOP MODE: a move keeps the weather, not the area's blank one.
            **{key: current_conditions[key] for key in KEPT_KEYS if key in current_conditions},
            "weather": current_conditions.get("weather", ""),
            "season": current_conditions["season"],
            "dayNightCycle": "Day" if 6 <= int(new_time[:2]) < 18 else "Night",
            "moonPhase": current_conditions["moonPhase"],
            "currentLocation": sanitize_text(location_info["name"]),
            "currentLocationId": location_info["locationId"],
            "currentArea": current_area,
            "currentAreaId": current_area_id,
            "majorEventsUnderway": current_conditions["majorEventsUnderway"],
            "politicalClimate": "",
            "activeEncounter": "",
            "activeCombatEncounter": current_conditions.get("activeCombatEncounter", "")
        }
    else:
        return current_conditions

def _leaving_history_segment() -> list:
    """Return the history of the visit that is ending."""
    conversation_history = load_json_file("modules/conversation_history/conversation_history.json") or []
    # Find the start of this location's history by looking for the last transition message
    start_index = 0
    for i in range(len(conversation_history) - 1, -1, -1):
        msg = conversation_history[i]
        content = msg.get("content", "")
        if msg.get("role") == "user" and ("Location transition:" in content or "Module transition:" in content):
            start_index = i + 1
            break
    return conversation_history[start_index:]


def _finish_departure(area_id: str, room: dict, module: str, history_segment: list | None,
                      history_file: str, tracker_file: str | None,
                      from_name: str, new_location: str, *, area_file: str | None = None) -> None:
    """Update the area state of the room left: reconcile, then adventure summary."""
    if after_move.in_job() and area_file is None:  # TABLETOP MODE: never target campaign state.
        raise ValueError("After-move departure requires a private area copy")
    leaving_location_name = room.get('name', from_name)
    try:
        if history_segment is not None:
            # Call the new reconciler for the location we are LEAVING
            # TABLETOP MODE: a worker can only reconcile its private copy.
            reconcile_location_state.run(
                area_id=area_id,
                location_id=room['locationId'],
                conversation_history_segment=history_segment,
                module=module,
                **({"area_file": area_file} if area_file is not None else {}),
            )
            info(f"STATE_RECONCILIATION: Ran reconciler for {room['name']} ({room['locationId']}).")
    except Exception as e:
        error(f"FAILURE: Location State Reconciliation failed for {leaving_location_name}", exception=e)
        if area_file is not None:
            raise

    # Run adventure summary update
    try:
        # Get the path to adv_summary.py relative to the project root
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        adv_summary_path = os.path.join(project_root, "core", "ai", "adv_summary.py")

        command = [sys.executable, adv_summary_path, history_file, "current_location.json",
                   leaving_location_name, area_id]
        if tracker_file:
            command.append(tracker_file)
        if area_file is not None:
            command.extend((area_file, room["locationId"]))  # TABLETOP MODE: exact staged target
        if after_move.in_job():
            after_move.run_process(command)  # TABLETOP MODE: killable
        else:
            subprocess.run(command, check=True, capture_output=True, text=True,
                           timeout=after_move.LIMIT_SECONDS)
        info("SUCCESS: Adventure summary updated successfully", category="summary_building")
    except subprocess.CalledProcessError as e:
        error(f"FAILURE: Failed to run adv_summary.py", exception=e, category="summary_building")
        debug(f"SUBPROCESS: stdout: {e.stdout}", category="subprocess_output")
        debug(f"SUBPROCESS: stderr: {e.stderr}", category="subprocess_output")
        if area_file is not None:
            raise

    if area_file is not None:
        return  # TABLETOP MODE: no shared diagnostics from staged cleanup.

    # Log the transition for debugging
    debug_log_file = "transition_debug.log"
    try:
        with open(debug_log_file, "a", encoding="utf-8") as debug_file:
            debug_file.write(f"\n--- TRANSITION DEBUG: {from_name} to {new_location} ---\n")
            debug_file.write(f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            debug_file.write(f"Area ID: {area_id}\n")
            debug_file.write(f"Adventure summary has been generated\n")
    except Exception as e:
        error(f"FILE_OP: Failed to write to debug log", exception=e, category="file_operations")


# TABLETOP MODE: Never replace an occupied or independently changed room, even
# when another room in the same area can take the computed update.
def _apply_departure_area(path: str, module: str, area_id: str,
                          baseline: dict, updated: dict) -> None:
    old_rooms = {room["locationId"]: room for room in baseline["locations"]}
    changed = {
        room["locationId"]: room for room in updated["locations"]
        if room["locationId"] in old_rooms and old_rooms[room["locationId"]] != room
    }
    if not changed:
        return
    tracker = safe_read_json("party_tracker.json")
    current = safe_read_json(path)
    if not isinstance(tracker, dict) or not isinstance(current, dict):
        raise OSError("Could not read current party or area for departure")
    occupied = RoomRef.from_tracker(tracker)
    if not (occupied.module and occupied.area_id and occupied.location_id):
        raise ValueError("Cannot apply departure with no authoritative current room")
    applied = False
    from core.managers.world_weaver import protect_walked_npcs  # TABLETOP MODE
    travelers = traveling_names(tracker)
    live_rooms = current["locations"].copy()  # TABLETOP MODE: compare with the area as read.
    for index, room in enumerate(live_rooms):
        room_id = room["locationId"]
        if room_id not in changed or room != old_rooms[room_id]:
            continue
        if occupied == RoomRef(module.replace(" ", "_"), area_id, room_id):
            continue
        rewritten_room = dict(changed[room_id])
        protect_walked_npcs(module.replace(" ", "_"), area_id, current, room_id, rewritten_room)
        block_traveling_additions(room, rewritten_room, travelers, live_rooms)
        current["locations"][index] = rewritten_room
        applied = True
    if applied and not safe_write_json(path, current):
        raise OSError(f"Could not apply departure to {path}")


def _prepare_departure(snapshot: str, finish, area_id: str, module: str) -> after_move.DepartureCompute:
    """Capture the baseline before starting; keep it if we must replay."""
    live_area = ModulePathManager(module).get_area_path(area_id)
    baseline_file = os.path.join(snapshot, "area_baseline.json")
    if not os.path.exists(baseline_file):
        baseline = safe_read_json(live_area)
        if not isinstance(baseline, dict):
            raise OSError(f"Could not read departure area {live_area}")
        if not safe_write_json(baseline_file, baseline, create_backup=False):
            raise OSError("Could not write departure area baseline")
    else:
        baseline = safe_read_json(baseline_file)
    if not isinstance(baseline, dict) or not isinstance(baseline.get("locations"), list):
        raise ValueError("Invalid departure area baseline")

    def compute() -> tuple[after_move.Apply, after_move.Apply]:
        with tempfile.TemporaryDirectory(prefix="area_", dir=snapshot) as work:
            area_copy = os.path.join(work, "area.json")
            if not safe_write_json(area_copy, baseline, create_backup=False):
                raise OSError("Could not write working area copy")
            with after_move.model_slot():
                finish(area_file=area_copy)
            updated = safe_read_json(area_copy)
            if not isinstance(updated, dict) or not isinstance(updated.get("locations"), list):
                raise ValueError("Invalid computed departure area")
        return (
            functools.partial(_apply_departure_area, live_area, module, area_id, baseline, updated),
            functools.partial(shutil.rmtree, snapshot),
        )

    return compute


def _clean_up_departure(area_id: str, room: dict, module: str, from_name: str,
                        new_location: str, defer: bool) -> None:
    """Clean up the room left, from what is on disk before the tracker moves."""
    try:
        history_segment = _leaving_history_segment()
    except Exception as e:
        history_segment = None
        error(f"FAILURE: Location State Reconciliation failed for {room.get('name', from_name)}", exception=e)
    history_file = "modules/conversation_history/conversation_history.json"
    finish = functools.partial(
        _finish_departure, area_id, room, module, history_segment,
        from_name=from_name, new_location=new_location,
    )
    if defer:
        # TABLETOP MODE: the tracker and history move on before the job runs.
        snapshot = None
        try:
            os.makedirs("modules/logs", exist_ok=True)
            snapshot = tempfile.mkdtemp(prefix=after_move.DEPARTURE_PREFIX,
                                        dir=after_move.DEPARTURE_DIR)
            history_copy = os.path.join(snapshot, "conversation_history.json")
            tracker_copy = os.path.join(snapshot, "party_tracker.json")
            shutil.copyfile(history_file, history_copy)
            shutil.copyfile("party_tracker.json", tracker_copy)
            # What a later start needs if this job never finishes.
            if not safe_write_json(os.path.join(snapshot, _DEPARTURE_ARGS), {
                **finish.keywords, "area_id": area_id, "room": room,
                "module": module, "history_segment": history_segment,
            }, create_backup=False):
                raise OSError("departure arguments were not written")
        except OSError as e:
            warning(f"FILE_OP: No departure snapshot, cleaning up now: {e}", category="file_operations")
            if snapshot:
                shutil.rmtree(snapshot, ignore_errors=True)
        else:
            finish = functools.partial(finish, history_copy, tracker_copy)

            def finish_from_snapshot() -> None:
                finish()
                # Kept when abandoned or failed, for the next start.
                shutil.rmtree(snapshot)

            after_move.defer(finish_from_snapshot, prepare=functools.partial(
                _prepare_departure, snapshot, finish, area_id, module,
            ), room=(module, area_id, room["locationId"]))
            return
    finish(history_file, None)


# TABLETOP MODE: a room is narrated on return from what players last heard in it.
LAST_HEARD_KEY = "playersLastHeardHere"
_MAX_LAST_HEARD_CHARS = 1200


def last_heard_narration(history: list) -> str:
    """The narrator's latest words since the party entered the current room."""
    for message in reversed(history):
        content = str(message.get("content") or "")
        if content.startswith(("Location transition:", "Module transition:")):
            break
        if message.get("role") != "assistant" or content.startswith("==="):
            continue
        try:
            content = str(json.loads(content).get("narration") or "")
        except (ValueError, AttributeError):
            pass  # Plain prose is already the narration.
        if content.strip():
            return content.strip()[:_MAX_LAST_HEARD_CHARS]
    return ""


def _replay_departure(snapshot: str) -> after_move.Compute | None:
    """Prepare one leftover for the same guarded application as a new move."""
    try:
        args_file = os.path.join(snapshot, _DEPARTURE_ARGS)
        with open(args_file, encoding="utf-8") as handle:
            args = json.load(handle)
        fields = {"area_id", "room", "module", "history_segment", "from_name", "new_location"}
        if not isinstance(args, dict) or args.keys() != fields:
            raise ValueError("Unexpected departure arguments")
        if not all(
            isinstance(args[key], str) and args[key] not in ("", ".", "..")
            and all(mark not in args[key] for mark in ("/", "\\", ":"))
            for key in ("area_id", "module")
        ):
            raise ValueError("Invalid departure module or area")
        if not isinstance(args["room"], dict) or not isinstance(args["room"].get("locationId"), str):
            raise ValueError("Invalid departure room")
        finish = functools.partial(
            _finish_departure, **args,
            history_file=os.path.join(snapshot, "conversation_history.json"),
            tracker_file=os.path.join(snapshot, "party_tracker.json"),
        )
        area_id, module = args["area_id"], args["module"]
    except (FileNotFoundError, ValueError, KeyError) as exc:
        error(f"FAILURE: Invalid leftover departure: {snapshot}", exception=exc,
              category="file_operations")
        shutil.rmtree(snapshot)
        return None
    try:
        compute = _prepare_departure(snapshot, finish, area_id, module)
    except (OSError, ValueError) as exc:
        error(f"FAILURE: Could not prepare leftover departure: {snapshot}", exception=exc,
              category="file_operations")
        return None

    def work() -> after_move.Apply:
        try:
            apply_area, remove = compute()
        except (TimeoutError, subprocess.TimeoutExpired):
            raise
        except Exception as exc:
            error(f"FAILURE: Leftover departure replay failed: {snapshot}", exception=exc,
                  category="file_operations")
            # Drop an ordinary failed replay at the apply barrier. A timed-out
            # or abandoned job never runs this callback, so its snapshot stays.
            return functools.partial(shutil.rmtree, snapshot)

        def apply() -> None:
            apply_area()
            remove()

        return apply

    return work


def _departure_age(snapshot: str) -> float:
    try:
        return os.path.getmtime(os.path.join(snapshot, _DEPARTURE_ARGS))
    except OSError:
        return 0.0


def finish_leftover_departures() -> None:
    """TABLETOP MODE: at game start, finish cleanups that never completed."""
    after_move.join()  # no live snapshot may be taken for a leftover
    deadline = time.monotonic() + after_move.LIMIT_SECONDS
    for snapshot in sorted(after_move.departure_snapshots(), key=_departure_age):
        if time.monotonic() >= deadline:
            warning("DEPARTURE: Remaining snapshots will be retried at the next start", category="file_operations")
            break
        work = _replay_departure(snapshot)
        if work is not None:
            after_move.start(work)
            after_move.join(max(0.0, deadline - time.monotonic()))


def handle_location_transition(
    origin: RoomRef, destination: RoomRef, *, defer_departure: bool = False,
    last_heard: str = "",
) -> str | None:
    """Commit the room selected by travel authority, never re-resolve a bare ID."""
    # TABLETOP MODE: Validate the tracker origin and load the exact resolved room.
    # The atomic writer needs the unmodified read baseline, including room name punctuation.
    party_tracker = safe_read_json("party_tracker.json")
    if not party_tracker or RoomRef.from_tracker(party_tracker) != origin or destination.module != origin.module:
        error("VALIDATION: Transition origin or destination module no longer matches the party tracker", category="location_transitions")
        return None
    path_manager = ModulePathManager(origin.module)
    current_area_id = origin.area_id
    new_area_id_for_conditions = destination.area_id
    new_location = destination.location_id
    current_location = party_tracker["worldConditions"]["currentLocation"]
    current_area = party_tracker["worldConditions"]["currentArea"]
    info(f"STATE_CHANGE: Location transition from '{current_location}' to '{new_location}'", category="location_transitions")
    debug(f"STATE_CHANGE: Current area: '{current_area}', Current area ID: '{current_area_id}'", category="location_transitions")

    current_area_data = load_json_file(path_manager.get_area_path(current_area_id)) or {}
    new_area_data = current_area_data if destination.area_id == current_area_id else (
        load_json_file(path_manager.get_area_path(destination.area_id)) or {}
    )
    current_location_info = next(
        (room for room in current_area_data.get("locations", []) if room.get("locationId") == origin.location_id), None,
    )
    new_location_info = next(
        (room for room in new_area_data.get("locations", []) if room.get("locationId") == destination.location_id), None,
    )
    if not current_location_info or not new_location_info or not new_location_info.get("name"):
        error(f"VALIDATION: Origin or resolved destination '{new_location}' not found in its area", category="location_transitions")
        return None

    if current_location_info:
        # TABLETOP MODE: written before the departure rewrite reads the area.
        if last_heard:
            current_location_info[LAST_HEARD_KEY] = last_heard
            if not safe_write_json(path_manager.get_area_path(current_area_id), current_area_data):
                warning("FILE_OP: Could not record what was last heard here", category="location_transitions")

        # Update current_location.json with current location info
        try:
            safe_json_dump(current_location_info, "current_location.json")
        except Exception as e:
            error(f"FILE_OP: Failed to update current_location.json", exception=e, category="file_operations")

        # TABLETOP MODE: reconcile and summarize the place being LEFT, now or
        # behind the arrival text.
        _clean_up_departure(
            current_area_id, current_location_info, origin.module,
            current_location, new_location, defer_departure,
        )

        # Update party tracker with new location information
        if party_tracker and new_location_info:
            # Use the new area data if we're transitioning to a different area
            area_for_conditions = new_area_data if new_area_data else current_area_data
            area_id_for_conditions = new_area_id_for_conditions if new_area_id_for_conditions else current_area_id
            
            party_tracker["worldConditions"] = update_world_conditions(
                party_tracker["worldConditions"], new_location_info,
                area_for_conditions.get("areaName", current_area if destination.area_id == current_area_id else "Unknown Area"),
                area_id_for_conditions,
            )

            try:
                if not safe_write_json("party_tracker.json", party_tracker):
                    error("FAILURE: Party tracker rejected the location transition", category="file_operations")
                    return None
                info("SUCCESS: Updated party_tracker.json with new location", category="file_operations")
                
                # Log successful location transition as a game event
                game_event("location_transition", {
                    "from": current_location,
                    "to": new_location_info["name"],
                    "from_id": current_location_info.get("locationId", current_location) if current_location_info else current_location,
                    "to_id": new_location,
                    "area_change": new_area_id_for_conditions != current_area_id
                })
            except Exception as e:
                error(f"FAILURE: Failed to update party_tracker.json", exception=e, category="file_operations")
                return None

        # Get storage information for the new location
        storage_containers = get_storage_at_location(new_location, destination.area_id)
        storage_description = format_storage_description(storage_containers)
        
        base_prompt = f"Describe the immediate surroundings and any notable features or encounters in {new_location_info['name']}, based on its recent history and current state."
        
        return base_prompt + storage_description
    else:
        error(f"FAILURE: Could not find information for current location: {current_location}", category="location_transitions")
        return None
