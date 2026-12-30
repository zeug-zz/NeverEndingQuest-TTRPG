#!/usr/bin/env python3
"""
Regression tests for transition-time fail-open fallback.
Tests deterministic auto-time injection when transitionLocation lacks updateTime.
"""

import copy
import json
import unittest
from unittest.mock import Mock, patch

# Importing main through the prompt-assembly owner arms provider-free tripwires.
from scripts.test_prompt_assembly_goldens import main


class TestTransitionTimeFailOpen(unittest.TestCase):
    """Test suite for transition-time auto-fallback logic."""

    def setUp(self):
        """Set up common test fixtures."""
        self.party_tracker_data = {
            "module": "Fixture",
            "worldConditions": {
                "currentAreaId": "BOO001",
                "currentLocationId": "V04",
                "time": "06:55:00"
            }
        }

        # main's own class: its import isolation drops modules from sys.modules.
        self.location_graph = main.LocationGraph()
        self.location_graph.add_module("Fixture", {
            "BOO001": {"areaName": "Hall", "locations": [
                {"locationId": "V04", "name": "Origin", "connectivity": ["V05"],
                 "areaConnectivity": ["Landing"], "areaConnectivityId": ["V06"]},
                {"locationId": "V05", "name": "Local room"},
                {"locationId": "V06", "name": "Unlinked room"},
            ]},
            "HFG001": {"areaName": "Landing", "locations": [
                {"locationId": "V01", "name": "Default entry"},
                {"locationId": "V06", "name": "Linked room"},
            ]},
        })

    def _simulate_fallback_logic(self, actions, party_tracker_data, location_graph):
        """
        Run main.process_ai_response and record what it dispatches.
        Returns: (dispatched_actions, injected_update_time, fallback_minutes, log_message)
        """
        dispatched, logs = [], []

        def process_action(action, *_args):
            dispatched.append(copy.deepcopy(action))

        response = json.dumps({"narration": "", "actions": actions})
        with patch.multiple(
            main,
            location_graph=location_graph,
            is_creation_mode_active=lambda: False,
            load_json_file=lambda _path: copy.deepcopy(party_tracker_data),
            save_conversation_history=Mock(),
            debug=Mock(), info=lambda message, **_: logs.append(message),
        ), patch.object(main, "print", Mock(), create=True), patch.object(main.action_handler, "process_action", process_action, create=True):
            result = main.process_ai_response(response, party_tracker_data, {}, [])

        # The turn must complete; the decode/error paths return something else.
        self.assertEqual(result["role"], "assistant")
        injected = next((a for a in dispatched
                         if a["action"] == "updateTime" and a not in actions), None)
        minutes = injected["parameters"]["timeEstimate"] if injected else None
        log = next((message for message in logs if "Scheduled updateTime=" in message), None)
        return dispatched, injected, minutes, log

    def test_move_and_followup_long_rest_dispatch_in_reply_order(self):
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}},
            {"action": "updateTime", "parameters": {"timeEstimate": 15}},
            {"action": "rest", "parameters": {"type": "long"}},
            {"action": "updateTime", "parameters": {"timeEstimate": 480}},
        ]
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                tracker = dict(self.party_tracker_data, partyMembers=[
                    f"Adventurer {i}" for i in range(party_size)
                ])
                dispatched, _, _, _ = self._simulate_fallback_logic(actions, tracker, self.location_graph)
                self.assertEqual(dispatched, actions)

    def test_injects_update_time_when_transition_missing_time_same_area(self):
        """Test: Same-area transition without updateTime gets 10-minute fallback."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        self.assertIsNotNone(injected, "Should inject synthetic updateTime")
        self.assertEqual(minutes, 10, "Same-area transition should get 10 minutes")
        self.assertEqual(injected["parameters"]["timeEstimate"], 10)
        self.assertIn("STATE_SYNC", log)
        self.assertIn("cross_area=False", log)

        # Travel time is applied only after the move succeeds.
        self.assertEqual(modified[0]["action"], "transitionLocation")
        self.assertEqual(modified[1]["action"], "updateTime")

    def test_injects_update_time_when_transition_missing_time_cross_area(self):
        """Test: Cross-area transition without updateTime gets 20-minute fallback."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "HFG001"}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        self.assertIsNotNone(injected, "Should inject synthetic updateTime")
        self.assertEqual(minutes, 20, "Cross-area transition should get 20 minutes")
        self.assertEqual(injected["parameters"]["timeEstimate"], 20)
        self.assertIn("STATE_SYNC", log)
        self.assertIn("cross_area=True", log)

    def test_does_not_inject_when_update_time_already_present(self):
        """Test: No injection when explicit updateTime is already in bundle."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}},
            {"action": "updateTime", "parameters": {"timeEstimate": 15}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        self.assertIsNone(injected, "Should NOT inject when updateTime already exists")
        self.assertIsNone(minutes)
        self.assertIsNone(log)
        self.assertEqual(len(modified), 2, "Actions should remain unchanged")

    def test_moves_explicit_time_after_transition_with_other_order_intact(self):
        time = {"action": "updateTime", "parameters": {"timeEstimate": 15}}
        move = {"action": "transitionLocation", "parameters": {"newLocation": "V05"}}
        plot = {"action": "updatePlot"}
        roll = {"action": "requestRoll"}
        dispatched, injected, _, _ = self._simulate_fallback_logic(
            [time, plot, move, roll], self.party_tracker_data, self.location_graph,
        )
        self.assertIsNone(injected)
        self.assertEqual(dispatched, [plot, move, time, roll])

    def test_no_injection_for_non_transition_turn(self):
        """Test: No injection when no transitionLocation present."""
        actions = [
            {"action": "updateCharacterInfo", "parameters": {"characterName": "Test"}},
            {"action": "moveBackgroundNPC", "parameters": {"npcName": "NPC1", "location": "V05"}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        self.assertIsNone(injected, "Should NOT inject without transitionLocation")
        self.assertIsNone(minutes)
        self.assertIsNone(log)
        self.assertEqual(len(modified), 2, "Actions should remain unchanged")

    def test_graph_lookup_failure_defaults_cross_area_minutes(self):
        """An exception during lookup retains the cross-area fallback."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "UNKNOWN_LOCATION"}}
        ]

        with patch.object(self.location_graph, "resolve", side_effect=ValueError("test lookup failure")):
            modified, injected, minutes, log = self._simulate_fallback_logic(
                actions, self.party_tracker_data, self.location_graph
            )

        self.assertIsNotNone(injected, "Should inject fallback for unknown location")
        self.assertEqual(minutes, 20, "Lookup exceptions should default to 20 minutes (cross-area)")
        self.assertIn("cross_area=True", log)

    def test_duplicate_id_uses_the_cross_area_exit_for_time(self):
        actions = [{"action": "transitionLocation", "parameters": {"newLocation": "V06"}}]
        _, _, minutes, log = self._simulate_fallback_logic(actions, self.party_tracker_data, self.location_graph)
        self.assertEqual(minutes, 20)
        self.assertIn("cross_area=True", log)

    def test_multiple_transitions_same_response(self):
        """Test: Multiple transitions in same response still get single fallback."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}},
            {"action": "transitionLocation", "parameters": {"newLocation": "HFG001"}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        self.assertIsNotNone(injected, "Should inject fallback for multi-transition")
        # Only one updateTime should be injected
        update_time_count = sum(1 for a in modified if a["action"] == "updateTime")
        self.assertEqual(update_time_count, 1, "Should inject exactly one updateTime")

    def test_transition_with_existing_update_time_preserved(self):
        """Test: Original explicit updateTime is preserved, no duplicate."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}},
            {"action": "updateTime", "parameters": {"timeEstimate": 25}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        # Should keep original, not inject new
        update_times = [a for a in modified if a["action"] == "updateTime"]
        self.assertEqual(len(update_times), 1)
        self.assertEqual(update_times[0]["parameters"]["timeEstimate"], 25)

    def test_log_format_ascii_only(self):
        """Test: Log message uses ASCII characters only."""
        actions = [
            {"action": "transitionLocation", "parameters": {"newLocation": "V05"}}
        ]

        modified, injected, minutes, log = self._simulate_fallback_logic(
            actions, self.party_tracker_data, self.location_graph
        )

        # Check no non-ASCII characters in log
        self.assertTrue(all(ord(c) < 128 for c in log), "Log must be ASCII only")
        self.assertIn("STATE_SYNC:", log)
        self.assertIn("Scheduled updateTime=", log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
