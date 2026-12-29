# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free regressions for the shared place packet and read-only graph loads."""

import json
import os
import tempfile
import unittest
from itertools import zip_longest
from pathlib import Path
from unittest.mock import patch

from utils.authoritative_state_packet import _extract_landmarks, build_authoritative_state_packet
from utils.authoritative_transition_validator import validate_same_module_transition_authority
from utils.dm_note_place import format_dm_note_place
from utils.encoding_utils import sanitize_text
from utils.location_path_finder import LocationGraph, RoomRef, query_authored_exits
from utils.path_encounter_analyzer import analyze_path_for_encounters

_ROOT = Path(__file__).resolve().parents[1]
_SCRATCH = _ROOT / "tmp"


class TestAuthoredModuleNotes(unittest.TestCase):
    def test_same_area_connections_are_named_in_every_authored_module(self) -> None:
        missing = []
        checked = 0
        for module in sorted((_ROOT / "modules").glob("*/areas")):
            areas = {
                path.stem.removesuffix("_BU"): json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(module.glob("*_BU.json"))
            }
            for area_id, area in areas.items():
                count, absent = self._check_area(module.parent.name, area_id, area, areas)
                checked += count
                missing.extend(absent)
        self.assertGreater(checked, 0, "No authored same-area connections were exercised")
        self.assertEqual(len(missing), 0, f"{len(missing)} missing of {checked}: {missing[:5]}")

    def _check_area(self, module: str, area_id: str, area: dict, areas: dict) -> tuple[int, list]:
        names = {room["locationId"]: sanitize_text(room["name"]) for room in area["locations"]}
        missing = []
        checked = 0
        for room in area["locations"]:
            exits = query_authored_exits(module, area_id, room, areas)
            landmarks = _extract_landmarks(room)
            source = (module, area_id, room["name"])
            direct_rows = sum(len(room.get(key, [])) for key in ("connectivity", "connectedLocations", "doors"))
            external_rows = sum(bool(label or target) for label, target in zip_longest(
                room.get("areaConnectivity", []), room.get("areaConnectivityId", []),
            ))
            self.assertEqual(len(exits), direct_rows + external_rows, source)
            self.assertEqual(len(landmarks), sum(len(room.get(key, [])) for key in ("features", "landmarks")), source)
            note = format_dm_note_place({
                "name": room["name"], "area_name": area["areaName"], "landmarks": landmarks, "exits": exits,
            })
            # Ignore the current place header: it isn't an exit.
            details = "\n".join(note.splitlines()[1:])
            targets = [
                names[target] for target in room.get("connectivity", [])
                if isinstance(target, str) and target in names
            ]
            checked += len(targets)
            missing.extend((*source, name) for name in targets if name not in details)
        return checked, missing


class TestAuthoredTravel(unittest.TestCase):
    MODULES = (
        "Murder_at_the_Drowning_Lass", "Into_the_Deepvault", "The_Ancients_Lab",
        "The_Garden_of_Demons", "Xhalruuns_Masquerade", "A_Pottsfield_Burial",
        "The_Hidden_City_of_Numillian",
    )

    def test_routes_keep_their_authored_room_identity(self) -> None:
        graph = LocationGraph()
        areas_by_module = {}
        for module in self.MODULES:
            areas = {
                path.stem.removesuffix("_BU"): json.loads(path.read_text(encoding="utf-8"))
                for path in sorted((_ROOT / "modules" / module / "areas").glob("*_BU.json"))
            }
            self.assertTrue(areas, module)
            areas_by_module[module] = areas
            graph.add_module(module, areas, reverse_external=False)

        counts = {"local": 0, "named": 0, "unique_with_wrong_name": 0, "ambiguous": 0}
        with patch("utils.authoritative_transition_validator._build_module_topology", return_value=graph):
            for module, areas in areas_by_module.items():
                self._check_module(graph, module, areas, counts)
        self.assertEqual(counts, {
            "local": 166, "named": 38, "unique_with_wrong_name": 6, "ambiguous": 22,
        })

    def _check_module(self, graph, module, areas, counts):
        room_lookup = {
            area: {room["locationId"]: room for room in authored["locations"]}
            for area, authored in areas.items()
        }
        area_names = {authored["areaName"]: area for area, authored in areas.items()}
        for area, rooms in room_lookup.items():
            for room_id, room in rooms.items():
                self._check_authored_routes(graph, RoomRef(module, area, room_id), room, room_lookup, area_names, counts)

    def _check_authored_routes(self, graph, origin, room, room_lookup, area_names, counts):
        local = room_lookup[origin.area_id]
        # The cross-area ledger covers the five published collision modules.
        cross = {}
        if origin.module in self.MODULES[:5]:
            cross = self._cross_routes(room, room_lookup, area_names, counts)
        for target_id in room.get("connectivity", []):
            if target_id not in local:
                continue
            counts["local"] += 1
            selection = target_id
            if target_id in cross:
                counts["ambiguous"] += 1
                self.assertIsNone(graph.resolve(origin, target_id), origin)
                selection = local[target_id]["name"]
            target = RoomRef(origin.module, origin.area_id, target_id)
            self._assert_direct_path(graph, origin, selection, target)
        for target_id, target_area in cross.items():
            selection = target_area if target_id in room.get("connectivity", []) and target_id in local else target_id
            self._assert_direct_path(graph, origin, selection, RoomRef(origin.module, target_area, target_id))

    def _cross_routes(self, room, room_lookup, area_names, counts):
        cross = {}
        for label, target in zip_longest(room.get("areaConnectivity", []), room.get("areaConnectivityId", [])):
            label = label.get("name") if isinstance(label, dict) else label
            target_area = area_names.get(label)
            counter = "named"
            if target not in room_lookup.get(target_area, {}):
                matches = [area for area, rooms in room_lookup.items() if target in rooms]
                self.assertEqual(len(matches), 1, (room["locationId"], label, target))
                target_area, = matches
                counter = "unique_with_wrong_name"
            counts[counter] += 1
            self.assertNotIn(target, cross)
            cross[target] = target_area
        return cross

    def _assert_direct_path(self, graph, origin, selection, target):
        self.assertEqual(graph.resolve(origin, selection), target, (origin, selection))
        self.assertEqual(graph.find_travel_path(origin, selection)[1], [origin, target] if origin != target else [origin])
        authority = validate_same_module_transition_authority(origin.module, origin.location_id, selection, origin.area_id)
        self.assertTrue(authority["valid"], (origin, selection, authority["error_message"]))
        self.assertEqual(authority["destination"], target)


class TestSharedPlaceTopology(unittest.TestCase):
    def setUp(self) -> None:
        _SCRATCH.mkdir(exist_ok=True)
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=_SCRATCH))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory)
        self.enterContext(patch("utils.location_path_finder.write_debug"))
        self.party = {
            "module": "Fixture",
            "partyMembers": ["First"],
            "worldConditions": {"currentAreaId": "A001", "currentLocationId": "A01"},
        }
        self._write_json("party_tracker.json", self.party)
        self._write_json("modules/world_registry.json", {"modules": {"Fixture": {}, "Other": {}}})

    def _write_json(self, path: str, data: dict) -> bytes:
        contents = (json.dumps(data) + "\n").encode("ascii")
        self._write_bytes(path, contents)
        return contents

    def _write_bytes(self, path: str, contents: bytes) -> None:
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(contents)

    def test_exit_names_exclude_travelers_and_people_in_multiple_rooms(self) -> None:
        self._write_json("modules/Fixture/areas/A001.json", {"locations": [
            {"locationId": "A01", "name": "Entry", "connectivity": ["A02", "A03"]},
            {"locationId": "A02", "name": "Gallery", "npcs": [
                "Scout Kira", {"name": "Sylara"}, "Thane", "Vera", "Merchant Kael", "Guard",
            ]},
            {"locationId": "A03", "name": "Study", "npcs": ["Gate Guard"]},
        ]})
        self._write_json("modules/Fixture/areas/B001.json", {"locations": [
            {"locationId": "B01", "name": "Landing", "npcs": [{"name": "Merchant Vera"}]},
        ]})
        self._write_json("modules/Other/areas/A001.json", {"locations": [
            {"locationId": "A02", "name": "Gallery", "npcs": ["Kael"]},
        ]})
        self.party["partyNPCs"] = [{"name": "Kira"}]
        path = "data/runtime/scene_followers.json"
        for size in (1, 4):
            self.party["partyMembers"] = [f"PC {i}" for i in range(size)]
            for store, expected in (
                (b'{"followers":[{"display_name":"Guide Sylara","disposition":"following"},'
                 b'{"entity_id":"thane","disposition":"captive"}]}', [["Merchant Kael"], []]),
                (b"{", [[], []]),
                (b'{"followers":null}', [[], []]),
            ):
                with self.subTest(size=size, store=store):
                    self._write_bytes(path, store)
                    exits = build_authoritative_state_packet(self.party)["place"]["exits"]
                    self.assertEqual([row["arrival_npcs"] for row in exits], expected)

    def test_travel_authority_names_both_authored_exits_with_the_same_id(self) -> None:
        entry = {
            "locationId": "A01", "name": "Entry", "connectivity": ["A02"],
            "areaConnectivity": ["Landing"], "areaConnectivityId": ["A02"],
        }
        hall = {"areaName": "Hall", "locations": [
            entry, {"locationId": "A02", "name": "Gallery"},
        ]}
        self._write_json("modules/Fixture/areas/A001.json", hall)
        self._write_json("modules/Fixture/areas/B001.json", {
            "areaName": "Landing", "locations": [{"locationId": "A02", "name": "Bridge"}],
        })
        result = validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")
        self.assertTrue(result["applies"])
        self.assertFalse(result["valid"])
        self.assertEqual(result["path"], [])
        self.assertIn("Gallery (Hall, A001)", result["error_message"])
        self.assertIn("Bridge (Landing, B001)", result["error_message"])
        self.assertIn("use 'Gallery'", result["error_message"])
        self.assertIn("use 'B001'", result["error_message"])
        for selection, expected_area in (("Gallery", "A001"), ("B001", "B001")):
            alternative = validate_same_module_transition_authority("Fixture", "A01", selection, "A001")
            self.assertTrue(alternative["valid"])
            self.assertEqual(alternative["destination"], RoomRef("Fixture", expected_area, "A02"))

        self._write_json("modules/Fixture/areas/A001_BU.json", hall)
        del entry["areaConnectivity"]
        del entry["areaConnectivityId"]
        self._write_json("modules/Fixture/areas/A001.json", hall)
        self.assertFalse(validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")["valid"])

        Path("modules/Fixture/areas/A001_BU.json").unlink()
        result = validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")
        self.assertTrue(result["valid"])
        self.assertEqual(result["destination_area_id"], "A001")

    def test_linked_area_request_bypasses_default_entry(self) -> None:
        self._write_json("modules/Fixture/areas/A001.json", {
            "areaName": "Hall", "locations": [{
                "locationId": "A01", "name": "Entry", "areaConnectivity": ["Landing"],
                "areaConnectivityId": ["B02"],
            }],
        })
        self._write_json("modules/Fixture/areas/B001.json", {
            "areaName": "Landing", "locations": [
                {"locationId": "B01", "name": "Default entry"},
                {"locationId": "B02", "name": "Linked balcony"},
            ],
        })
        result = validate_same_module_transition_authority("Fixture", "A01", "B001", "A001")
        self.assertTrue(result["valid"])
        self.assertEqual(result["path"], ["A01", "B02"])

    def test_wrong_area_label_never_selects_one_of_multiple_matching_rooms(self) -> None:
        self._write_json("modules/Fixture/areas/A001.json", {
            "areaName": "Hall", "locations": [{
                "locationId": "A01", "name": "Entry", "areaConnectivity": ["Misspelled Landing"],
                "areaConnectivityId": ["A02"],
            }, {"locationId": "A02", "name": "Gallery"}],
        })
        self._write_json("modules/Fixture/areas/B001.json", {
            "areaName": "Landing", "locations": [{"locationId": "A02", "name": "Bridge"}],
        })
        result = validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")
        self.assertTrue(result["applies"])
        self.assertFalse(result["valid"])
        self.assertIsNone(result["destination"])

    def test_wrong_area_name_with_unique_room_id_resolves_to_that_room(self) -> None:
        start = {
            "locationId": "A01", "name": "Entry",
            "areaConnectivity": [{"name": "Cellar"}], "areaConnectivityId": ["B02"],
        }
        areas = {
            "A001": {"areaName": "Hall", "locations": [start, {"locationId": "A02", "name": "Gallery"}]},
            "B001": {"areaName": "Landing", "locations": [{"locationId": "B02", "name": "Bridge"}]},
            "C001": {"areaName": "Cellar", "locations": [{"locationId": "C01", "name": "Wine Store"}]},
        }
        for area_id, area in areas.items():
            self._write_json(f"modules/Fixture/areas/{area_id}.json", area)
        origin = RoomRef("Fixture", "A001", "A01")
        destination = RoomRef("Fixture", "B001", "B02")

        graph = LocationGraph()
        graph.add_module("Fixture", areas, reverse_external=False)
        self.assertEqual(graph.resolve(origin, "B02"), destination)
        self.assertEqual(graph.find_travel_path(origin, "B02")[1], [origin, destination])

        exits = query_authored_exits("Fixture", "A001", start, areas)
        self.assertEqual([row["destination_id"] for row in exits], ["Fixture:B001:B02"])
        self.assertEqual(exits[0]["travel_id"], "B02")
        note = format_dm_note_place({"name": "Entry", "area_name": "Hall", "exits": exits, "landmarks": []})
        self.assertIn("Exits: Bridge [B02].", note)
        self.assertNotIn("Cellar", note)

    def test_encounter_path_uses_resolved_area_even_when_origin_and_target_share_id(self) -> None:
        hall = {"areaName": "Hall", "locations": [{
            "locationId": "A01", "name": "Entry", "areaConnectivity": ["Landing"], "areaConnectivityId": ["A01"],
        }]}
        landing = {"areaName": "Landing", "locations": [{
            "locationId": "A01", "name": "Bridge", "monsters": [{"name": "Guard"}],
        }]}
        self._write_json("modules/Fixture/areas/A001.json", hall)
        self._write_json("modules/Fixture/areas/B001.json", landing)
        graph = LocationGraph()
        graph.add_module("Fixture", {"A001": hall, "B001": landing})
        origin = RoomRef("Fixture", "A001", "A01")
        success, path, _ = graph.find_travel_path(origin, "A01")
        self.assertTrue(success)
        analysis = analyze_path_for_encounters(path, graph, origin.module)
        self.assertEqual(
            [(seg["area_id"], seg["has_monsters"]) for seg in analysis["path_segments"]],
            [("A001", False), ("B001", True)],
        )

    def test_packet_preserves_authored_ways_and_scopes_destinations_to_module(self) -> None:
        start = {
            "locationId": "A01",
            "name": "Entry",
            "connectivity": ["A02", "NO_LOCAL"],
            "areaConnectivity": [
                {"name": "Landing", "way": "Stone stairs"},
                {"name": "Landing", "way": "Collapsed stairs"},
                {"name": "Duplicate Name", "way": "North passage"},
                {"name": "Only in Other", "way": "Foggy path"},
            ],
            "areaConnectivityId": ["B01", "MISSING_EXIT"],
            "doors": [
                {"name": "Copper door", "locationId": "A02", "description": "Green handle"},
                {"name": "Iron door", "description": "Beyond it is dark"},
            ],
            "features": [{"name": "Old well", "description": "At the center"}],
        }
        self._write_json("modules/Fixture/areas/A001.json", {
            "areaName": "Hall", "locations": [
                start, {"locationId": "A02", "name": "Gallery"},
            ],
        })
        self._write_json("modules/Fixture/areas/B001.json", {"locations": [
            {"locationId": "B01", "name": "Landing"},
            {"locationId": "B02", "name": "Duplicate Name"},
            {"locationId": "B03", "name": "Duplicate Name"},
        ]})
        self._write_json("modules/Other/areas/A001.json", {"locations": [
            {"locationId": "A01", "name": "Other Entry"},
            {"locationId": "A02", "name": "Wrong Gallery"},
            {"locationId": "B01", "name": "Landing"},
            {"locationId": "NO_LOCAL", "name": "Only in Other"},
        ]})
        with patch("builtins.open", wraps=open) as opened:
            packet = build_authoritative_state_packet(self.party)
        module_reads = {
            str(call.args[0]) for call in opened.call_args_list
            if str(call.args[0]).startswith("modules/")
        }
        self.assertTrue(module_reads)
        self.assertTrue(all(path.startswith("modules/Fixture/areas/") for path in module_reads), module_reads)
        place = packet["place"]
        self.assertEqual((place["id"], place["name"], place["area_id"]), ("Fixture:A001:A01", "Entry", "A001"))
        self.assertEqual(place["landmarks"], [
            {"name": "Old well", "description": "At the center", "concealed": False},
        ])
        self.assertEqual(packet["location"]["adjacent_location_ids"], ["A02", "NO_LOCAL", "B01", "MISSING_EXIT"])
        self.assertEqual(packet["location"]["adjacent_location_names"], ["Gallery", "Landing"])

        known = {
            row["destination_id"]: (row["destination_name"], row["relation"], row["way"], row["way_description"])
            for row in place["exits"] if row["destination_known"]
        }
        self.assertEqual(known, {
            "Fixture:A001:A02": ("Gallery", "same_area", "Copper door", "Green handle"),
            "Fixture:B001:B01": ("Landing", "other_area", "Stone stairs", None),
        })
        unknown = [row for row in place["exits"] if not row["destination_known"]]
        self.assertCountEqual(
            [row["way"] for row in unknown],
            [None, "Collapsed stairs", "North passage", "Foggy path", "Iron door"],
        )
        for row in unknown:
            self.assertEqual((row["destination_id"], row["destination_name"], row["relation"]), (None, None, None))
        self.assertEqual(len(place["exits"]), 8)
        note = format_dm_note_place(place)
        self.assertIn("Exits: Gallery [A02];", note)
        self.assertIn("Landing [B01] via Stone stairs", note)
        self.assertNotIn("[B001]", note)

        self.party["partyMembers"].extend(["Second", "Third", "Fourth"])
        self.assertEqual(build_authoritative_state_packet(self.party)["place"], place)

    def test_duplicate_room_ids_resolve_locally_or_by_paired_area_name(self) -> None:
        start = {
            "locationId": "A01", "name": "Entry", "connectivity": ["R01", "R02"],
            "areaConnectivity": ["The Resonant Abyss", "Elsewhere", "Abyss Entrance"],
            "areaConnectivityId": ["R01", "R01"],
        }
        areas = {
            "A001": {"areaName": "Hall", "locations": [
                start, {"locationId": "R01", "name": "Gallery"},
                {"locationId": "R02", "name": "Study"},
            ]},
            "BA001": {"areaName": "The Resonant Abyss", "locations": [
                {"locationId": "R01", "name": "Abyss Entrance"},
            ]},
        }
        exits = query_authored_exits("Fixture", "A001", start, areas)
        self.assertEqual([row["destination_id"] for row in exits], [
            "Fixture:A001:R01", "Fixture:A001:R02", "Fixture:BA001:R01", None, "Fixture:BA001:R01",
        ])
        note = format_dm_note_place({"name": "Entry", "area_name": "Hall", "exits": exits, "landmarks": []})
        self.assertIn("Gallery; Study [R02]; The Resonant Abyss [BA001]; Elsewhere (unexplored)", note)
        self.assertNotIn("[R01]", note)

    def test_load_and_reload_resolve_legacy_name_without_rewriting_area_files(self) -> None:
        start = {
            "locationId": "A01", "name": "Entry", "areaConnectivity": [{"name": "Landing"}],
        }
        files = {
            "modules/Fixture/areas/A001.json": {"areaId": "A001", "locations": [start]},
            "modules/Fixture/areas/B001.json": {"areaId": "B001", "locations": [
                {"locationId": "B01", "name": "Landing"},
            ]},
            "modules/Fixture/map_A001.json": {"rooms": []},
        }
        snapshots = {path: self._write_json(path, data) for path, data in files.items()}
        backup_path = "modules/Fixture/areas/A001_BU.json"
        snapshots[backup_path] = snapshots["modules/Fixture/areas/A001.json"] + b"\n"
        self._write_bytes(backup_path, snapshots[backup_path])

        graph = LocationGraph()
        for load in (graph.load_module_data, graph.reload):
            load()
            origin = RoomRef("Fixture", "A001", "A01")
            destination = RoomRef("Fixture", "B001", "B01")
            self.assertEqual(graph.find_path(origin, destination)[1], [origin, destination])
            self.assertEqual(graph.find_path(destination, origin)[1], [destination, origin])
            self.assertEqual(graph.nodes[origin]["areaConnectivity"], [{"name": "Landing"}])
            exits = build_authoritative_state_packet(self.party)["place"]["exits"]
            self.assertEqual([row["destination_id"] for row in exits], ["Fixture:B001:B01"])
            for path, contents in snapshots.items():
                self.assertEqual(Path(path).read_bytes(), contents, path)


if __name__ == "__main__":
    unittest.main()
