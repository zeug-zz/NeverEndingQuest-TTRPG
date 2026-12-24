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
from utils.location_path_finder import LocationGraph, query_authored_exits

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

        self._write_json("modules/Fixture/areas/A001_BU.json", hall)
        del entry["areaConnectivity"]
        del entry["areaConnectivityId"]
        self._write_json("modules/Fixture/areas/A001.json", hall)
        self.assertFalse(validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")["valid"])

        Path("modules/Fixture/areas/A001_BU.json").unlink()
        self.assertTrue(validate_same_module_transition_authority("Fixture", "A01", "A02", "A001")["valid"])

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
        packet = build_authoritative_state_packet(self.party)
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
        self.assertIn("Exits: Gallery;", note)
        self.assertIn("Landing [B001] via Stone stairs", note)
        self.assertNotIn("[A02]", note)
        self.assertNotIn("[B01]", note)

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
            self.assertEqual(graph.find_path("A01", "B01")[1], ["A01", "B01"])
            self.assertEqual(graph.find_path("B01", "A01")[1], ["B01", "A01"])
            self.assertEqual(graph.nodes["A01"]["data"]["areaConnectivity"], ["Landing"])
            exits = build_authoritative_state_packet(self.party)["place"]["exits"]
            self.assertEqual([row["destination_id"] for row in exits], ["Fixture:B001:B01"])
            for path, contents in snapshots.items():
                self.assertEqual(Path(path).read_bytes(), contents, path)


if __name__ == "__main__":
    unittest.main()
