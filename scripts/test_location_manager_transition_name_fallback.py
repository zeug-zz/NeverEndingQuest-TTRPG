#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Transition commit identity comes from the tracker, not room display names."""

import importlib
import sys
import types
import unittest
from unittest.mock import Mock, mock_open, patch

from scripts.core_chat_test_safety import arm_process_tripwires
from utils.location_path_finder import RoomRef

_TRIPWIRES = arm_process_tripwires()


def _import_location_manager():
    """Import the real owner; its narration and reconciliation deps are stubbed."""
    stubs = {
        name: types.ModuleType(name)
        for name in ("core.ai.cumulative_summary", "utils.reconcile_location_state")
    }
    with patch.dict(sys.modules, stubs):
        importlib.import_module("core.ai")
        return importlib.import_module("core.managers.location_manager")


location_manager = _import_location_manager()


class TestLocationManagerTransitionIdentity(unittest.TestCase):
    def _fixture(self, departure_name):
        tracker = {"module": "Fixture", "worldConditions": {
            "year": 1492, "month": 1, "day": 1, "time": "06:55:00", "season": "winter",
            "moonPhase": "", "majorEventsUnderway": [], "currentArea": "Hall",
            "currentAreaId": "A001", "currentLocationId": "A01", "currentLocation": departure_name,
        }}
        origin = {"name": "Gallery", "locationId": "A01", "source_room_title": "Room 1: Gallery"}
        destination = {"name": "Landing", "locationId": "A01"}
        files = {
            "party_tracker.json": tracker,
            "A001": {"areaName": "Hall", "locations": [{"name": departure_name, "locationId": "A02"}, origin]},
            "B001": {"areaName": "Balcony", "locations": [destination]},
        }
        fakes = dict(
            ModulePathManager=lambda _module: types.SimpleNamespace(get_area_path=lambda area: area),
            load_json_file=files.get, safe_read_json=files.get, safe_json_dump=Mock(), safe_write_json=Mock(),
            sanitize_text=lambda text: text,
            subprocess=types.SimpleNamespace(run=Mock()),
            reconcile_location_state=types.SimpleNamespace(run=Mock()),
            get_storage_at_location=lambda *_: [], format_storage_description=lambda _: "",
            **{name: Mock() for name in ("debug", "info", "error", "game_event")},
        )
        for patcher in (
            patch.multiple(location_manager, **fakes),
            # create=True shadows the builtin for this module only (debug log file).
            patch.object(location_manager, "open", mock_open(), create=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        return fakes, tracker, origin

    def test_storage_is_listed_only_in_its_own_area_when_room_ids_repeat(self):
        from core.managers import storage_manager

        records = [{"id": area, "locationId": "A01", "areaId": area} for area in ("A001", "B001")]
        records += [{"id": "legacy", "locationId": "A01"}]
        manager = storage_manager.StorageManager.__new__(storage_manager.StorageManager)
        manager.storage_file = "player_storage.json"
        with patch.object(storage_manager, "safe_read_json", return_value={"playerStorage": records}):
            found = manager.get_storage_at_location("A01", "B001")
        self.assertEqual([record["id"] for record in found], ["B001", "legacy"])

    def test_transition_uses_tracker_room_even_when_another_room_matches_display_name(self):
        for name in ("Room 1: Gallery", "Room 1: Obsolete Name", "Spoofed Name"):
            with self.subTest(name=name):
                env, tracker, authored_origin = self._fixture(name)
                prompt = location_manager.handle_location_transition(RoomRef("Fixture", "A001", "A01"), RoomRef("Fixture", "B001", "A01"))
                self.assertIn("Landing", prompt)
                self.assertEqual(env["safe_json_dump"].call_args_list[0].args, (authored_origin, "current_location.json"))
                self.assertEqual(tracker["worldConditions"]["currentAreaId"], "B001")
                self.assertEqual(tracker["worldConditions"]["currentLocationId"], "A01")

    def test_stale_origin_or_foreign_room_does_not_write(self):
        env, _, _ = self._fixture("Room 1: Gallery")
        move = location_manager.handle_location_transition
        origin = RoomRef("Fixture", "A001", "A01")
        destination = RoomRef("Fixture", "B001", "A01")
        self.assertIsNone(move(RoomRef("Fixture", "B001", "A01"), destination))
        self.assertIsNone(move(origin, RoomRef("Foreign", "B001", "A01")))
        env["safe_json_dump"].assert_not_called()
        env["safe_write_json"].assert_not_called()

    def test_rejected_tracker_write_does_not_return_an_arrival_prompt(self):
        env, _, _ = self._fixture("Room 1: Gallery")
        env["safe_write_json"].return_value = False
        self.assertIsNone(
            location_manager.handle_location_transition(RoomRef("Fixture", "A001", "A01"), RoomRef("Fixture", "B001", "A01"))
        )
        env["game_event"].assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
