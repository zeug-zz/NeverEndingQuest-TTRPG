# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free test: a move leaves only its marker and calls no model."""

import sys
import types
import unittest
from unittest import mock

import core.ai.action_handler as action_handler
import core.managers.location_manager as location_manager
import utils.scene_follower_state as scene_follower_state
from utils.location_path_finder import RoomRef


class TransitionLocationHistoryTests(unittest.TestCase):
    def test_move_adds_only_the_marker_and_makes_no_model_call(self):
        origin = RoomRef("Fixture", "A001", "A01")
        destination = RoomRef("Fixture", "B001", "B02")
        tracker = {
            "module": origin.module,
            "worldConditions": {
                "currentLocation": "Old Hall",
                "currentLocationId": origin.location_id,
                "currentAreaId": origin.area_id,
            },
        }
        moved = {
            "module": origin.module,
            "worldConditions": {
                "currentLocation": "North Road",
                "currentLocationId": destination.location_id,
                "currentAreaId": destination.area_id,
            },
        }
        history = [{"role": "user", "content": "We take the north road."}]
        saved = []
        main_stub = types.ModuleType("main")
        main_stub.location_graph = types.SimpleNamespace(nodes={"A01": {}})
        main_stub.save_conversation_history = lambda entries: saved.append(list(entries))

        with mock.patch.dict(sys.modules, {"main": main_stub}), mock.patch.object(
            action_handler,
            "validate_same_module_transition_authority",
            return_value={"applies": True, "valid": True, "destination": destination},
        ), mock.patch.object(
            action_handler, "safe_json_load", return_value=moved
        ), mock.patch.object(
            location_manager, "handle_location_transition", return_value="moved"
        ) as commit, mock.patch.object(
            scene_follower_state,
            "sync_traveling_followers_to_location",
            return_value={},
        ), mock.patch.object(
            action_handler, "status_transitioning_location"
        ), mock.patch.object(
            action_handler, "info"
        ), mock.patch.object(
            action_handler, "debug"
        ), mock.patch.object(
            action_handler.llm, "call"
        ) as model_call:
            result = action_handler.process_action(
                {"action": "transitionLocation", "parameters": {"newLocation": "B02"}},
                tracker,
                {},
                history,
            )

        commit.assert_called_once_with(
            origin, destination, defer_departure=True, last_heard=""
        )
        model_call.assert_not_called()
        self.assertEqual(
            history,
            [
                {"role": "user", "content": "We take the north road."},
                {
                    "role": "user",
                    "content": "Location transition: Old Hall (A01) to North Road (B02)",
                },
            ],
        )
        self.assertEqual(saved, [history])
        self.assertTrue(result["needs_update"])


if __name__ == "__main__":
    unittest.main()
