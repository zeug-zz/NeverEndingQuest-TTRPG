#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# ============================================================================
# LOCATION_PATH_FINDER.PY - SPATIAL VALIDATION SYSTEM
# ============================================================================
# 
# ARCHITECTURE ROLE: Validation Layer - Movement and Connectivity Validation
# 
# This module implements graph-based pathfinding for location transitions,
# ensuring players can only move through connected areas. It demonstrates
# our "Defense in Depth" validation approach for game rule enforcement.
# 
# KEY RESPONSIBILITIES:
# - Build connectivity graphs from module area data
# - Validate movement requests against actual location connections
# - Find shortest paths between locations across multiple areas
# - Detect unreachable locations and connectivity issues
# - Provide detailed path information for DM reference
# 
# PATHFINDING ALGORITHM:
# - Breadth-First Search (BFS) for shortest path finding
# - Graph construction from area connectivity data
# - Support for both within-area and cross-area movement
# - Efficient caching of commonly requested paths
# 
# CONNECTIVITY MODEL:
# Module -> Areas (HH001, G001) -> Locations (A01, B02) -> Connections
# - Within-area: Direct location-to-location connections
# - Cross-area: Special transition locations with areaConnectivity
# - Hidden passages: Conditional connections based on game state
# 
# ARCHITECTURAL INTEGRATION:
# - Used by main.py for movement validation in AI response processing
# - Integrates with ModulePathManager for area data loading
# - Supports action_handler.py location transition validation
# - Implements our "Data Integrity Above All" principle
# 
# VALIDATION FEATURES:
# - Real-time connectivity verification
# - Path distance calculation for DM reference
# - Unreachable location detection
# - ASCII-safe output for cross-platform compatibility
# 
# This module ensures movement rules are consistently enforced while
# providing helpful information for both AI and human DMs.
# ============================================================================

"""
Location Path Finder for NeverEndingQuest

This script determines the path between two locations across areas in the module.
It builds a graph of all locations and their connections, then finds the shortest path.
Uses location IDs (A01, B02, etc.) internally but accepts both IDs and names as input.

Usage:
    python location_path_finder.py <from_location_id_or_name> <to_location_id_or_name>
    
Examples:
    python location_path_finder.py "A01" "C08"
    python location_path_finder.py "Harrow's Hollow General Store" "Secret Passage"
"""

import os
import re
import sys
from collections import deque, defaultdict
from dataclasses import dataclass
from itertools import zip_longest
from typing import Dict, List, Tuple, Optional, TypedDict

from core.ai.build_npc_context import extract_hidden_npcs_from_location
from utils.module_path_manager import ModulePathManager
from utils.file_operations import safe_read_json
from utils.person_names import person_name, same_person, traveling_names


# TABLETOP MODE: Interpret legacy area links without rewriting authored files.
def _authored_text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _legacy_connection_name(entry: object, areas: Dict[str, Dict]) -> str:
    if not isinstance(entry, dict):
        return _authored_text(entry)
    name = _authored_text(entry.get("name")) or _authored_text(entry.get("areaName"))
    if name:
        return name
    description = _authored_text(entry.get("description"))
    for marker in ("toward the", "to the"):
        if marker in description:
            return description.split(marker, 1)[1].split(",", 1)[0].strip()
    area_id = _authored_text(entry.get("areaId"))
    if area_id in areas:
        return _authored_text(areas[area_id].get("areaName")) or f"Area {area_id}"
    return ""


# TABLETOP MODE: Shared authored exit facts, separate from legacy travel authority.
class AuthoredExit(TypedDict):
    destination_known: bool
    destination_id: Optional[str]
    destination_name: Optional[str]
    relation: Optional[str]
    way: Optional[str]
    way_description: Optional[str]
    concealed: bool
    is_door: bool
    travel_id: Optional[str]
    travel_area_name: Optional[str]
    arrival_npcs: List[str]


_CONCEALED_NAME = re.compile(r"\b(?:secret|hidden|concealed)\b", re.IGNORECASE)


def is_authored_concealed(record: Dict) -> bool:
    """Read visibility markers without introducing a discovery state."""
    return (
        _authored_text(record.get("type")).lower() in {"secret", "hidden", "concealed"}
        or any(record.get(key) is True for key in ("secret", "hidden", "isSecret", "isHidden"))
    )


def _authored_entries(record: Dict, key: str) -> List:
    entries = record.get(key)
    return entries if isinstance(entries, list) else []


# TABLETOP MODE: Room identity is qualified in memory, never in saved actions.
@dataclass(frozen=True)
class RoomRef:
    module: str
    area_id: str
    location_id: str

    @classmethod
    def from_tracker(cls, tracker: Dict) -> "RoomRef":
        world = tracker.get("worldConditions")
        world = world if isinstance(world, dict) else {}
        return cls(
            _authored_text(tracker.get("module")).replace(" ", "_"),
            _authored_text(world.get("currentAreaId")),
            _authored_text(world.get("currentLocationId")),
        )


@dataclass(frozen=True)
class RoomLink:
    entry: object
    target_id: str
    label: str
    local: bool
    door: bool
    destination: Optional[RoomRef]


def _only(rooms: list[RoomRef]) -> Optional[RoomRef]:
    return rooms[0] if len(rooms) == 1 else None


def resolve_room(
    rooms_by_id: Dict[str, list[RoomRef]],
    location_id: str,
    current_module: str,
    current_area_id: str,
    *,
    origin_links: list[RoomLink],
    area_entries: Dict[str, Optional[RoomRef]],
    area_names: Dict[str, str],
    rooms: Dict[RoomRef, Dict],
) -> Optional[RoomRef]:
    """Resolve a travel request without I/O or load-order tie breaking."""
    selection = _authored_text(location_id)
    if not selection:
        return None
    links = [link for link in origin_links if not link.door]
    exits = [link for link in links if link.target_id == selection]
    if exits:
        destinations = {link.destination for link in exits}
        return next(iter(destinations)) if len(destinations) == 1 else None

    matches = [ref for ref in rooms_by_id.get(selection, []) if ref.module == current_module]
    if matches:
        nearby = [ref for ref in matches if ref.area_id == current_area_id]
        return _only(nearby or matches)

    if selection in area_entries:
        linked = {
            link.destination for link in links if not link.local
            and ((link.destination and link.destination.area_id == selection)
                 or (not link.destination and link.label == area_names[selection]))
        }
        if linked:
            return next(iter(linked)) if len(linked) == 1 else None
        return area_entries[selection]

    # Exact authored exit names let a correction choose the local side of an
    # ID collision, without introducing another ID syntax.
    named = {
        link.destination for link in links if link.destination
        and _authored_text(rooms[link.destination].get("name")) == selection
    }
    return next(iter(named)) if len(named) == 1 else None


class RoomIndex:
    """Index authored rooms and interpret exits in one module."""

    def __init__(self, module: str, areas: Dict[str, Dict]):
        self.module = module
        self.areas = areas
        self.rooms: Dict[RoomRef, Dict] = {}
        self.by_id: Dict[str, list[RoomRef]] = defaultdict(list)
        self.by_name: Dict[str, list[RoomRef]] = defaultdict(list)
        self.area_names: Dict[str, str] = {}
        self.entries: Dict[str, Optional[RoomRef]] = {}
        for area_id, area in areas.items():
            self.area_names[area_id] = _authored_text(area.get("areaName")) or _authored_text(area.get("name"))
            self._index_area(area_id, _authored_entries(area, "locations"))

    def _index_area(self, area_id: str, records: List) -> None:
        entry = None
        first = None
        for room in records:
            if not isinstance(room, dict) or not _authored_text(room.get("locationId")):
                continue
            ref = RoomRef(self.module, area_id, _authored_text(room["locationId"]))
            self.rooms[ref] = room
            self.by_id[ref.location_id].append(ref)
            self.by_name[_authored_text(room.get("name"))].append(ref)
            first = first or ref
            if entry is None and (room.get("areaConnectivity") or room.get("areaConnectivityId")):
                entry = ref
        self.entries[area_id] = entry or first

    def _link(
        self, area_id: str, entry: object, target_id: str = "", *, local: bool = False, door: bool = False,
    ) -> RoomLink:
        fields = entry if isinstance(entry, dict) else {}
        label = _legacy_connection_name(entry, self.areas)
        target = target_id or _authored_text(fields.get("locationId"))
        if local and not door and label in self.by_id:
            target = target or label
        matches = self.by_id.get(target, [])
        if not target and not door and label:
            matches = self.by_name.get(label, [])
        if local:
            matches = [ref for ref in matches if ref.area_id == area_id]
        elif target and len(matches) > 1:
            matches = [ref for ref in matches if label and self.area_names[ref.area_id] == label]
        # Keep unresolved authored IDs from falling through to a longer walk.
        return RoomLink(entry, target or (matches[0].location_id if len(matches) == 1 else ""), label,
                        local, door, _only(matches))

    def links(self, area_id: str, location: Dict) -> list[RoomLink]:
        local_links = [
            self._link(area_id, entry, local=True)
            for entry in _authored_entries(location, "connectivity") + _authored_entries(location, "connectedLocations")
            if isinstance(entry, dict) or _authored_text(entry)
        ]
        external_links = [
            self._link(area_id, entry, _authored_text(target_id))
            for entry, target_id in zip_longest(
                _authored_entries(location, "areaConnectivity"),
                _authored_entries(location, "areaConnectivityId"),
            )
            if isinstance(entry, dict) or _authored_text(entry) or _authored_text(target_id)
        ]
        doors = [
            self._link(area_id, entry, local=True, door=True)
            for entry in _authored_entries(location, "doors")
            if isinstance(entry, dict) or _authored_text(entry)
        ]
        return local_links + external_links + doors

    def resolve(self, area_id: str, location_id: str, origin_links: list[RoomLink]) -> Optional[RoomRef]:
        return resolve_room(
            self.by_id, location_id, self.module, area_id, origin_links=origin_links,
            area_entries=self.entries, area_names=self.area_names, rooms=self.rooms,
        )

    def travel_id(self, area_id: str, target: RoomRef, links: list[RoomLink]) -> Optional[str]:
        if self.resolve(area_id, target.location_id, links) == target:
            return target.location_id
        if target.area_id != area_id and self.resolve(area_id, target.area_id, links) == target:
            return target.area_id
        return None

    def travel_choice(self, area_id: str, target: RoomRef, links: list[RoomLink]) -> Optional[str]:
        alias = self.travel_id(area_id, target, links)
        if alias is not None:
            return alias
        name = _authored_text(self.rooms[target].get("name"))
        return name if self.resolve(area_id, name, links) == target else None

    def correction(self, origin: RoomRef, selection: str, links: list[RoomLink]) -> str:
        relevant_exits = {
            link.destination for link in links
            if link.destination and not link.door and link.target_id == selection
        }
        ambiguous = len(relevant_exits) > 1
        choices = []
        for ref in dict.fromkeys(link.destination for link in links if not link.door):
            if ref is None or (ambiguous and ref not in relevant_exits):
                continue
            choices.append(self._describe_choice(origin, ref, links))
        heading = "Ambiguous exit" if ambiguous else "Cannot resolve destination"
        return f"{heading} '{selection}'. Available exits: {'; '.join(choices) or 'none'}. The party stays here."

    def _describe_choice(self, origin: RoomRef, target: RoomRef, links: list[RoomLink]) -> str:
        name = _authored_text(self.rooms[target].get("name")) or target.location_id
        area = self.area_names[target.area_id] or target.area_id
        alias = self.travel_choice(origin.area_id, target, links)
        return f"{name} ({area}, {target.area_id})" + (f" - use '{alias}'" if alias else "")


def _arrival_npcs(room: Dict, excluded: list[str]) -> List[str]:
    if not isinstance(room.get("investigation_hooks", []), list):
        return []
    hidden = {name.casefold() for name in extract_hidden_npcs_from_location(room)}
    names = []
    for npc in _authored_entries(room, "npcs"):
        if isinstance(npc, dict) and is_authored_concealed(npc):
            continue
        identity = person_name(npc).split("(")[0]
        name = identity.replace(",", "").strip()
        if (not name or name.casefold() in hidden or name in names
                or any(same_person(identity, other) for other in excluded)):
            continue
        names.append(name)
    # TABLETOP MODE: a weaver walk appends its arrival to the room roster.
    return [names[-1], *names[:3]] if len(names) > 4 else names


def query_authored_exits(
    module_name: str,
    area_id: str,
    location: Dict,
    module_areas: Dict[str, Dict], *, tracker: Dict | None = None,
) -> List[AuthoredExit]:
    """Read exit facts in the source module, never consulting global bare aliases.

    Local IDs belong to the source area. External IDs and labels pair by
    index; the paired area name can disambiguate a reused external ID.
    """
    if not module_name or not area_id:
        return []
    index = RoomIndex(module_name, module_areas)
    links = index.links(area_id, location)

    def fact(link: RoomLink) -> AuthoredExit:
        entry, destination = link.entry, link.destination
        fields = entry if isinstance(entry, dict) else {}
        authored_name = _authored_text(fields.get("name")) or _authored_text(fields.get("areaName"))
        authored_name = authored_name or _authored_text(entry)
        way = _authored_text(fields.get("way")) or _authored_text(fields.get("door"))
        # Unresolved local IDs are not useful prose, but preserve authored names.
        if not way and (link.door or (destination is None and (not link.local or fields))):
            way = link.label
        room = index.rooms[destination] if destination else {}
        destination_name = _authored_text(room.get("name"))
        travel_id = index.travel_id(area_id, destination, links) if destination else None
        travel_area_name = (
            index.area_names[destination.area_id]
            if destination and travel_id is not None and travel_id != destination.location_id else None
        )
        hidden = is_authored_concealed(room)
        concealed = hidden or is_authored_concealed(fields) or any(
            _CONCEALED_NAME.search(name)
            for name in (authored_name, destination_name, _authored_text(fields.get("way")),
                         _authored_text(fields.get("door")))
        )
        return {
            "destination_known": destination is not None,
            "destination_id": f"{module_name}:{destination.area_id}:{destination.location_id}" if destination else None,
            "destination_name": destination_name or None,
            "relation": ("same_area" if destination.area_id == area_id else "other_area") if destination else None,
            "way": way or None,
            "way_description": _authored_text(fields.get("description")) or None,
            "concealed": concealed,
            "is_door": link.door,
            "travel_id": travel_id,
            "travel_area_name": travel_area_name or None,
            "arrival_npcs": [],
        }

    exits = [fact(link) for link in links]
    travelers = traveling_names(tracker or {})
    roster = [(ref, person_name(npc).split("(")[0]) for ref, room in index.rooms.items()
              for npc in _authored_entries(room, "npcs")]

    # An undescribed duplicate of a concealed door should not announce that route.
    concealed_doors = {
        row["destination_id"] for row in exits
        if row["is_door"] and row["concealed"] and row["destination_known"]
    }
    for row, link in zip(exits, links):
        if row["destination_id"] in concealed_doors and not (row["way"] or row["way_description"]):
            row["concealed"] = True
        if (travelers is not None and not row["concealed"] and link.destination is not None
                and (row["destination_name"] or row["travel_area_name"])):
            excluded = travelers + [name for ref, name in roster if ref != link.destination]
            row["arrival_npcs"] = _arrival_npcs(index.rooms[link.destination], excluded)
    return exits


def write_debug(message: str):
    """Write debug message to debug.txt file"""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "debug", "location_pathfinder_debug.txt"), "a", encoding="utf-8") as f:
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            f.write(f"[{timestamp}] {message}\n")
    except Exception:
        pass  # Silently fail if debug file can't be written


class LocationGraph:
    """Graph representation of all locations and their connections"""
    
    def __init__(self):
        self.nodes: Dict[RoomRef, Dict] = {}
        self.edges: Dict[RoomRef, list[RoomRef]] = defaultdict(list)
        self.indexes: Dict[str, RoomIndex] = {}
        self.authored_links: Dict[RoomRef, list[RoomLink]] = {}
        self.current_module = ""

    def reload(self):
        """Clears and reloads all module data for the graph."""
        print("DEBUG: [LocationGraph.reload] Reloading all graph data...")
        self.load_module_data()
        print(f"DEBUG: [LocationGraph.reload] Reload complete. Total nodes: {len(self.nodes)}")

    def load_module_data(self):
        """Load all area data and build the graph"""
        print("DEBUG: [LocationGraph.load_module_data] Starting to load module data...")
        self.nodes.clear()
        self.edges.clear()
        self.indexes.clear()
        self.authored_links.clear()
        tracker = safe_read_json("party_tracker.json")
        party = tracker if isinstance(tracker, dict) else {}
        self.current_module = ModulePathManager(RoomRef.from_tracker(party).module or None).module_name
        registry = safe_read_json("modules/world_registry.json")
        registered = registry.get("modules") if isinstance(registry, dict) else None
        modules = sorted(name for name in registered if isinstance(name, str) and name) if isinstance(registered, (dict, list)) else []
        for module_name in dict.fromkeys([self.current_module, *modules]):
            paths = ModulePathManager(module_name)
            areas = {}
            for area_id in paths.get_area_ids():
                area = safe_read_json(paths.get_area_path(area_id))
                if isinstance(area, dict):
                    areas[area_id] = area
            self.add_module(paths.module_name, areas)
        
        write_debug(f"Graph built: {len(self.nodes)} locations, {sum(len(v) for v in self.edges.values())} connections")
        print(f"DEBUG: [LocationGraph.load_module_data] Load complete. Total nodes: {len(self.nodes)}, Total edges: {sum(len(v) for v in self.edges.values())}")
    
    def add_module(self, module: str, areas: Dict[str, Dict], *, reverse_external: bool = True) -> None:
        """Index one module without connecting it to foreign room aliases."""
        index = RoomIndex(module, areas)
        self.indexes[module] = index
        self.nodes.update(index.rooms)
        for ref, room in index.rooms.items():
            links = index.links(ref.area_id, room)
            self.authored_links[ref] = links
            for link in links:
                self._add_edge(ref, link, reverse_external)

    def _add_edge(self, origin: RoomRef, link: RoomLink, reverse_external: bool) -> None:
        target = link.destination
        if target is None or link.door:
            return
        if target not in self.edges[origin]:
            self.edges[origin].append(target)
        if reverse_external and not link.local and origin not in self.edges[target]:
            self.edges[target].append(origin)

    def resolve(self, origin: RoomRef, selection: str) -> Optional[RoomRef]:
        index = self.indexes.get(origin.module)
        if index and origin in self.nodes:
            return index.resolve(origin.area_id, selection, self.authored_links[origin])
        return None

    def correction(self, origin: RoomRef, selection: str) -> str:
        index = self.indexes.get(origin.module)
        if index and origin in self.nodes:
            return index.correction(origin, selection, self.authored_links[origin])
        return f"Starting location ID '{origin.location_id}' not found in area '{origin.area_id}'"

    def knows_selection(self, origin: RoomRef, selection: str) -> bool:
        """Distinguish an unresolved local request from a foreign-only ID."""
        selection = _authored_text(selection)
        index = self.indexes.get(origin.module)
        return bool(selection and index and (
            selection in index.by_id or selection in index.entries
            or any(link.target_id == selection for link in self.authored_links.get(origin, []))
        ))

    def travel_choice(self, origin: RoomRef, target: RoomRef) -> Optional[str]:
        index = self.indexes.get(origin.module)
        if index and target in index.rooms:
            return index.travel_choice(origin.area_id, target, self.authored_links.get(origin, []))
        return None

    def find_travel_path(self, origin: RoomRef, selection: str) -> Tuple[bool, list[RoomRef], str]:
        destination = self.resolve(origin, selection)
        if destination is None:
            return False, [], self.correction(origin, selection)
        return self.find_path(origin, destination)
    
    def find_path(self, from_location_id: RoomRef, to_location_id: RoomRef) -> Tuple[bool, list[RoomRef], str]:
        """
        Find the shortest path between two locations using BFS
        
        Args:
            from_location_id: Starting room
            to_location_id: Destination room
        
        Returns:
            (success, path_of_room_refs, message)
        """
        # Validate input locations
        print(f"DEBUG: [LocationGraph.find_path] Checking path from '{from_location_id}' to '{to_location_id}'")
        print(f"DEBUG: [LocationGraph.find_path] Total nodes in graph: {len(self.nodes)}")
        if from_location_id not in self.nodes:
            print(f"DEBUG: [LocationGraph.find_path] ERROR - '{from_location_id}' not in nodes. First 10 nodes: {list(self.nodes.keys())[:10]}")
            return False, [], f"Starting location ID '{from_location_id.location_id}' not found"
        
        if to_location_id not in self.nodes:
            return False, [], f"Destination location ID '{to_location_id.location_id}' not found"
        
        if from_location_id == to_location_id:
            return True, [from_location_id], "Already at destination"
        
        # BFS to find shortest path
        queue = deque([(from_location_id, [from_location_id])])
        visited = {from_location_id}
        
        while queue:
            current_location_id, path = queue.popleft()
            
            # Check all connected locations
            for neighbor_id in self.edges[current_location_id]:
                if neighbor_id == to_location_id:
                    # Found the destination
                    final_path = path + [neighbor_id]
                    return True, final_path, f"Path found with {len(final_path)} steps"
                
                if neighbor_id not in visited:
                    visited.add(neighbor_id)
                    queue.append((neighbor_id, path + [neighbor_id]))
        
        return False, [], f"No path exists between '{from_location_id.location_id}' and '{to_location_id.location_id}'"

    def get_area_data(self, ref: RoomRef) -> Dict:
        index = self.indexes.get(ref.module)
        return index.areas.get(ref.area_id, {}) if index else {}

    def get_path_areas(self, path: list[RoomRef]) -> List[str]:
        """Get the areas that a path passes through"""
        return list(dict.fromkeys(self.get_area_data(ref).get("areaName", ref.area_id) for ref in path))

    def get_location_name(self, ref: RoomRef) -> str:
        return self.nodes.get(ref, {}).get("name", f"Unknown location ({ref.location_id})")

    def cli_room(self, selection: str) -> Optional[RoomRef]:
        index = self.indexes.get(self.current_module)
        return _only(index.by_id.get(selection) or index.by_name.get(selection, [])) if index else None


def format_path_result(success: bool, path: list[RoomRef], message: str, graph: LocationGraph) -> str:
    """Format the path finding result for display"""
    result = []
    result.append("=" * 60)
    result.append("LOCATION PATH FINDER RESULT")
    result.append("=" * 60)
    
    if success and path:
        result.append(f"[SUCCESS]: {message}")
        result.append("")
        result.append("Path Details:")
        
        areas_traversed = graph.get_path_areas(path)
        result.append(f"  Areas traversed: {' -> '.join(areas_traversed)}")
        result.append(f"  Total steps: {len(path)}")
        result.append("")
        
        result.append("Step-by-step path:")
        for i, ref in enumerate(path):
            location_name = graph.get_location_name(ref)
            area_name = graph.get_area_data(ref).get('areaName', 'Unknown')
            
            step_marker = "START" if i == 0 else f"Step {i}"
            if i == len(path) - 1:
                step_marker = "DEST"
                
            result.append(f"  {step_marker:>5}: {location_name} [{area_name}:{ref.location_id}]")
    else:
        result.append(f"[FAILURE]: {message}")
    
    result.append("=" * 60)
    return "\n".join(result)


def show_available_locations(graph: LocationGraph):
    """Show all available locations by area for debugging"""
    print("\n" + "=" * 60)
    print("AVAILABLE LOCATIONS BY AREA")
    print("=" * 60)
    
    by_area = defaultdict(list)
    for ref in graph.nodes:
        area_name = graph.get_area_data(ref).get('areaName', ref.area_id)
        by_area[area_name].append((ref.location_id, graph.get_location_name(ref)))
    
    for area_name in sorted(by_area.keys()):
        print(f"\n{area_name}:")
        for location_id, location_name in sorted(by_area[area_name]):
            print(f"  - {location_id}: {location_name}")

def run_tests(graph: LocationGraph):
    """Run a series of test cases to validate the path finder"""
    print("\n" + "=" * 60)
    print("RUNNING PATH FINDER TESTS")
    print("=" * 60)
    
    # Test cases: (from_id, to_id, should_succeed)
    test_cases = [
        # Valid paths within same area
        ("A01", "A02", True),  # General Store to Town Square
        ("B01", "B02", True),  # Witchlight Trailhead to Abandoned Ranger Outpost
        ("C01", "C03", True),  # Outer Courtyard to The Ruined Chapel
        
        # Valid paths across areas
        ("A01", "B02", True),  # General Store to Abandoned Ranger Outpost
        ("A02", "C08", True),  # Town Square to Secret Passage
        ("A05", "C07", True),  # Wyrd Lantern Inn to Lord's Study
        ("B01", "D05", True),  # Witchlight Trailhead to Ancient Standing Stones
        
        # Cross-area long paths
        ("A03", "D06", True),  # East Gate to The Cursed Barrow
        ("A04", "C06", True),  # Militia Barracks to Broken Tower
        
        # Invalid paths (should fail)
        ("XXX", "A01", False),  # Non-existent location ID
        ("A01", "YYY", False),  # Non-existent destination ID
        
        # Edge cases
        ("A01", "A01", True),  # Same location
    ]
    
    passed = 0
    failed = 0
    
    for i, (from_id, to_id, should_succeed) in enumerate(test_cases, 1):
        origin = graph.cli_room(from_id)
        print(f"\nTest {i}: {from_id} -> {to_id}")
        success, path, message = (
            graph.find_travel_path(origin, to_id) if origin else (False, [], "Unknown or ambiguous origin")
        )
        
        if success == should_succeed:
            print(f"  [PASS]: Expected {should_succeed}, got {success}")
            if success and len(path) > 1:
                areas = graph.get_path_areas(path)
                print(f"    Path: {' -> '.join(ref.location_id for ref in path[:3])}{'...' if len(path) > 3 else ''} ({len(path)} steps)")
                print(f"    Areas: {' -> '.join(areas)}")
            passed += 1
        else:
            print(f"  [FAIL]: Expected {should_succeed}, got {success}")
            print(f"    Message: {message}")
            failed += 1
    
    print(f"\n" + "=" * 60)
    print(f"TEST RESULTS: {passed} passed, {failed} failed")
    print("=" * 60)


def main():
    """Main function for command line usage"""
    # Initialize the graph and load module data
    graph = LocationGraph()
    graph.load_module_data()
    
    # If command line arguments provided, find specific path
    if len(sys.argv) == 3:
        from_input = sys.argv[1]
        to_input = sys.argv[2]
        
        origin = graph.cli_room(from_input)
        if origin is None:
            print(f"Error: Could not find location '{from_input}' (tried as both ID and name)")
            return 1

        destination = graph.cli_room(to_input)
        if destination and to_input not in graph.indexes[origin.module].by_id:
            success, path, message = graph.find_path(origin, destination)
        else:
            success, path, message = graph.find_travel_path(origin, to_input)
        
        result = format_path_result(success, path, message, graph)
        print(result)
        
        return 0 if success else 1
    
    # If no arguments, run interactive mode or tests
    elif len(sys.argv) == 1:
        print("\nNo arguments provided. Showing available locations and running test suite...")
        show_available_locations(graph)
        run_tests(graph)
        
        print("\nFor specific path finding, use:")
        print("  python location_path_finder.py \"<from_location_id_or_name>\" \"<to_location_id_or_name>\"")
        print("\nExamples:")
        print("  python location_path_finder.py \"A01\" \"C08\"")
        print("  python location_path_finder.py \"Harrow's Hollow General Store\" \"Secret Passage\"")
        
        return 0
    
    else:
        print("Usage: python location_path_finder.py [from_location] [to_location]")
        print("  Accepts either location IDs (e.g., A01, C08) or location names")
        print("  If no arguments provided, runs test suite")
        return 1


if __name__ == "__main__":
    sys.exit(main())
