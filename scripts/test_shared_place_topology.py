# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free regressions for the shared place packet and read-only graph loads."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.authoritative_state_packet import build_authoritative_state_packet
from utils.location_path_finder import LocationGraph

_SCRATCH = Path(__file__).resolve().parents[1] / "tmp"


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
        self.assertEqual((place["id"], place["name"], place["area_id"]), ("Fixture:A01", "Entry", "A001"))
        self.assertEqual(place["landmarks"], [{"name": "Old well", "description": "At the center"}])
        self.assertEqual(packet["location"]["adjacent_location_ids"], ["A02", "NO_LOCAL", "B01", "MISSING_EXIT"])
        self.assertEqual(packet["location"]["adjacent_location_names"], ["Gallery", "Landing"])

        known = {
            row["destination_id"]: (row["destination_name"], row["relation"], row["way"], row["way_description"])
            for row in place["exits"] if row["destination_known"]
        }
        self.assertEqual(known, {
            "Fixture:A02": ("Gallery", "same_area", "Copper door", "Green handle"),
            "Fixture:B01": ("Landing", "other_area", "Stone stairs", None),
        })
        unknown = [row for row in place["exits"] if not row["destination_known"]]
        self.assertCountEqual(
            [row["way"] for row in unknown],
            [None, "Collapsed stairs", "North passage", "Foggy path", "Iron door"],
        )
        for row in unknown:
            self.assertEqual((row["destination_id"], row["destination_name"], row["relation"]), (None, None, None))
        self.assertEqual(len(place["exits"]), 7)

        self.party["partyMembers"].extend(["Second", "Third", "Fourth"])
        self.assertEqual(build_authoritative_state_packet(self.party)["place"], place)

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
            self.assertEqual([row["destination_id"] for row in exits], ["Fixture:B01"])
            for path, contents in snapshots.items():
                self.assertEqual(Path(path).read_bytes(), contents, path)


if __name__ == "__main__":
    unittest.main()
