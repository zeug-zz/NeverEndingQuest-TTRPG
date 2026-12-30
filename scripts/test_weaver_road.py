# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free road lifecycle tests for one and four PCs."""

import json
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from scripts.test_world_weaver import FOUR, SOLO, _TempCampaign, _party
from core.ai import prompt_assembly
from core.managers import world_weaver
from updates.save_game_manager import SaveGameManager
from utils.llm_router import llm
from utils.location_path_finder import RoomRef
from utils.multi_pc_dm_note import format_present_scene_followers


class RoadTests(_TempCampaign):
    def setUp(self):
        super().setUp()
        self.addCleanup(world_weaver.invalidate)
        for module, objective in (("Origin", "Honor the promise"), ("Next", "Aid the mill")):
            directory = Path("modules", module)
            directory.mkdir()
            (directory / "module_plot_BU.json").write_text(json.dumps({"mainObjective": objective}))

    def _step(self, party):
        return world_weaver.road_step(party, "Next", [
            {"role": "assistant", "content": "Mira promised to return the seal."},
        ])

    def _wait(self):
        worker = world_weaver._job
        self.assertIsNotNone(worker)
        worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_one_stop_then_arrival(self):
        for members in (SOLO, FOUR):
            with self.subTest(members=members):
                world_weaver.discard()
                party = _party("A01", members, "Origin")
                with mock.patch.object(llm, "call", return_value='{"stop":"A peddler offers to carry the seal."}') as call:
                    self.assertEqual(self._step(party), (True, True, ""))
                    self._wait()
                    self.assertEqual(self._step(party), (True, True, "A peddler offers to carry the seal."))
                    self.assertEqual(self._step(party), (False, True, ""))
                self.assertEqual(self._state()["jobsUsed"], 1)
                self.assertNotIn("road", self._state())
                for text in ("Honor the promise", "Aid the mill", "promised to return the seal"):
                    self.assertIn(text, str(call.call_args))

    def test_failed_and_bad_stop_arrive(self):
        for members in (SOLO, FOUR):
            for outcome in (RuntimeError("offline"), '{"stop":["bad"]}'):
                with self.subTest(members=members, outcome=outcome):
                    world_weaver.discard()
                    party = _party("A01", members, "Origin")
                    with mock.patch.object(
                        llm, "call", side_effect=outcome if isinstance(outcome, Exception) else None,
                        return_value=outcome,
                    ):
                        self.assertEqual(self._step(party), (True, True, ""))
                        self._wait()
                    self.assertEqual(self._step(party), (False, True, ""))

    def test_pending_and_restore_fence(self):
        for members in (SOLO, FOUR):
            for restore in (False, True):
                with self.subTest(members=members, restore=restore):
                    world_weaver.discard()
                    party = _party("A01", members, "Origin")
                    release = threading.Event()
                    def call(*args, **kwargs):
                        release.wait(2)
                        return '{"stop":"Rain clears at the ford."}'
                    with mock.patch.object(llm, "call", side_effect=call):
                        try:
                            self.assertEqual(self._step(party), (True, True, ""))
                            if restore:
                                saved = Path("save/modules/world_weaver.json")
                                saved.parent.mkdir(parents=True, exist_ok=True)
                                saved.write_bytes(Path(world_weaver.STATE_FILE).read_bytes())
                                manager = SaveGameManager()
                                with (
                                    mock.patch.object(manager, "_import_memory_package",
                                                      return_value={"status": "disabled"}),
                                    mock.patch.object(manager, "_setup_restore_context"),
                                ):
                                    ok, message = manager._execute_restore_core("save", {})
                                self.assertTrue(ok, message)
                            self.assertEqual(self._step(party), (False, True, ""))
                        finally:
                            release.set()
                            self._wait()
                    self.assertNotIn("road", self._state())

    def test_ordinary_turn_counts_and_only_traveling_followers_are_present(self):
        for members in (SOLO, FOUR):
            with self.subTest(members=members):
                world_weaver.discard()
                party = _party("A01", members, "Origin")
                with mock.patch.object(llm, "call", return_value='{"stop":"Rain clears at the ford."}'):
                    self._step(party)
                    self._wait()
                road = world_weaver.road_scene(party)
                records = [
                    {"entity_id": name.lower(), "display_name": name, "disposition": disposition,
                     "source_module": "Origin", "current_location": "A01", "lifecycle_state": "present"}
                    for name, disposition in (("Guide", "following"), ("Watcher", "present"))
                ]
                with mock.patch("utils.multi_pc_dm_note.load_followers", return_value={"followers": records}):
                    followers = format_present_scene_followers("A01", module_name="Origin", traveling_only=True)
                self.assertEqual(len(followers), 1)
                self.assertIn("Guide", followers[0])
                note = "\n".join([world_weaver.road_note(road), *followers])
                self.assertIn("The game adds these words BELOW your reply.", note)
                self.assertIn("Do not retell them; only answer the player and lead up to them:", note)
                messages, _ = prompt_assembly.compose_narrator_prompt([
                    {"role": "system", "content": 'Current Location:\n{"npcs":["Watcher"]}'},
                    {"role": "user", "content": "I watch the rain."},
                ], party, 1, None, road_note=note)
                wire = str(messages)
                for text in ("Origin", "Next", "ford", "Guide", "updatePartyTracker", "transitionLocation"):
                    self.assertIn(text, wire)
                self.assertNotIn("Watcher", wire)
                self.assertEqual(world_weaver.finish_road_turn(party, road), "Rain clears at the ford.")
                shown = world_weaver.road_note(world_weaver.road_scene(party))
                self.assertIn("At the stop: Rain clears at the ford.", shown)
                self.assertNotIn("Do not retell", shown)
                self.assertEqual(self._step(party), (False, True, ""))

    def _dispatch_modules(self):
        config = types.ModuleType("config")
        config.__getattr__ = lambda name: False
        fake_main = types.ModuleType("main")
        fake_main.location_graph = types.SimpleNamespace(nodes={"A01": object()})
        fake_main.save_conversation_history = mock.Mock()
        return mock.patch.dict(sys.modules, {
            "config": config, "main": fake_main, "web.web_interface": types.ModuleType("web.web_interface"),
        })

    def test_normal_room_transition_cancels_the_road_without_rewrite(self):
        with self._dispatch_modules():
            from core.ai import action_handler
            from core.managers import location_manager

            for members in (SOLO, FOUR):
                with self.subTest(members=members):
                    world_weaver.discard()
                    party = _party("A01", members, "Origin")
                    Path("party_tracker.json").write_text(json.dumps(party))
                    with mock.patch.object(llm, "call", return_value="{}"):
                        self._step(party)
                        self._wait()
                    destination = RoomRef("Origin", "R01", "A02")
                    action = {"action": "transitionLocation", "parameters": {"newLocation": "A02"}}
                    with (
                        mock.patch.object(action_handler, "validate_same_module_transition_authority",
                                          return_value={"applies": True, "valid": True, "destination": destination}),
                        mock.patch.object(location_manager, "handle_location_transition",
                                          return_value="A transition prompt") as transition,
                    ):
                        action_handler.process_action(action, party, {}, [])
                    self.assertEqual(transition.call_args.args[1], destination)
                    self.assertTrue(transition.call_args.kwargs["skip_departure"])
                    self.assertNotIn("road", self._state())

    def test_actual_module_action_charges_four_hours_only_on_arrival(self):
        with self._dispatch_modules():
            from core.ai import action_handler

            campaign = types.ModuleType("core.managers.campaign_manager")
            campaign.CampaignManager = mock.Mock()
            campaign.CampaignManager.return_value.get_accumulated_summaries_context.return_value = ""
            for members in (SOLO, FOUR):
                with (
                    self.subTest(members=members),
                    mock.patch.dict(sys.modules, {"core.managers.campaign_manager": campaign}),
                    mock.patch.object(action_handler, "_settle_departures_before_move", return_value=None),
                    mock.patch.object(llm, "call", return_value='{"stop":"Rain clears at the ford."}'),
                ):
                    world_weaver.discard()
                    party = _party("A01", members, "Origin")
                    path = Path("party_tracker.json")
                    path.write_text(json.dumps(party))
                    action = {"action": "updatePartyTracker", "parameters": {
                        "module": "Next", "currentLocationId": "B01", "currentAreaId": "R02",
                    }}
                    history = []
                    action_handler.process_action(action, party, {}, history)
                    self._wait()
                    action_handler.process_action(action, party, {}, history)
                    self.assertEqual(json.loads(path.read_text()), party)
                    result = action_handler.process_action(action, party, {}, history)
                    tracker = json.loads(path.read_text())
                    self.assertIn("pending_archive", result["response_data"])
                    self.assertEqual(tracker["module"], "Next")
                    self.assertEqual(tracker["worldConditions"]["time"], "14:00:00")


if __name__ == "__main__":
    unittest.main()
