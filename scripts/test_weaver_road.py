# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free road lifecycle tests for one and four PCs."""

import importlib
import json
import io
import sys
import threading
import time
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
        modules = self._dispatch_modules()  # road_scene asks the action handler for the arrival.
        modules.start()
        self.addCleanup(modules.stop)
        importlib.import_module("core.ai.action_handler")  # One copy for the whole test.
        for module, objective in (("Origin", "Honor the promise"), ("Next", "Aid the mill")):
            directory = Path("modules", module)
            directory.mkdir()
            (directory / "module_plot_BU.json").write_text(json.dumps({"mainObjective": objective}))

    def _step(self, party):
        return world_weaver.road_step(party, "Next", [
            {"role": "assistant", "content": "=== LOCATION SUMMARY ===\n\nMira promised to return the seal."},
            {"role": "user", "content": "Location transition: Inn (A02) to Gate (A01)"},
            {"role": "assistant", "content": "They set out from the gate."},
            {"role": "user", "content": "Location transition: Gate (A01) to Road (A03)"},
        ], world_weaver.road_scene(party))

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
                    self.assertEqual(self._step(party), (True, True))
                    self._wait()
                    self.assertEqual(self._step(party), (True, True))
                    world_weaver.finish_road_turn(party, world_weaver.road_scene(party))
                    self.assertEqual(self._step(party), (False, True))
                self.assertEqual(self._state()["jobsUsed"], 1)
                self.assertNotIn("road", self._state())
                for text in ("Honor the promise", "Aid the mill", "promised to return the seal", "They just left Origin for Next"):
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
                        self.assertEqual(self._step(party), (True, True))
                        self._wait()
                    self.assertEqual(self._step(party), (False, True))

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
                    with (
                        mock.patch.object(llm, "call", side_effect=call),
                        mock.patch.object(world_weaver, "_ROAD_WAIT_SECONDS", 0),
                    ):
                        try:
                            self.assertEqual(self._step(party), (True, True))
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
                            else:
                                self.assertEqual(self._step(party), (False, True))
                        finally:
                            release.set()
                            self._wait()
                    if restore:
                        self.assertEqual(self._step(party), (False, True))
                    self.assertNotIn("road", self._state())

    def test_road_scene_waits_for_stop_publication(self):
        party = _party("A01", SOLO, "Origin")
        started = threading.Event()
        release = threading.Event()

        def model(*args, **kwargs):
            started.set()
            if not release.wait(2):
                return "{}"
            return '{"stop":"Rain clears at the ford."}'

        with mock.patch.object(llm, "call", side_effect=model):
            self.assertEqual(self._step(party), (True, True))
            worker = world_weaver._road_job
            real_join = worker.join

            def join(timeout):
                release.set()
                real_join(timeout)

            try:
                self.assertTrue(started.wait(2))
                with (
                    mock.patch.object(world_weaver, "_ROAD_WAIT_SECONDS", 1),
                    mock.patch.object(worker, "join", side_effect=join) as wait,
                ):
                    scene = world_weaver.road_scene(party)
                wait.assert_called_once_with(1)
                self.assertEqual(scene["stop"], "Rain clears at the ford.")
                self.assertFalse(scene["shown"])
                self.assertNotIn("arrival", scene)
            finally:
                release.set()
                self._wait()

    def test_road_scene_times_out_to_arrival(self):
        party = _party("A01", FOUR, "Origin")
        Path("modules/world_registry.json").write_text(json.dumps({"modules": {"Next": {"startingLocation": {
            "locationId": "B01", "locationName": "Mill", "areaId": "R02",
        }}}}))
        areas = Path("modules/Next/areas")
        areas.mkdir()
        (areas / "R02.json").write_text(json.dumps({"locations": [
            {"locationId": "B01", "description": "A wheel turns. A bird sings."},
        ]}))
        started = threading.Event()
        release = threading.Event()

        def model(*args, **kwargs):
            started.set()
            release.wait(3)
            return '{"stop":"Rain clears at the ford."}'

        with mock.patch.object(llm, "call", side_effect=model):
            self.assertEqual(self._step(party), (True, True))
            worker = world_weaver._road_job
            try:
                self.assertTrue(started.wait(2))
                with (
                    mock.patch.object(world_weaver, "_ROAD_WAIT_SECONDS", 0.02),
                    mock.patch.object(worker, "join", wraps=worker.join) as wait,
                ):
                    before = time.monotonic()
                    scene = world_weaver.road_scene(party)
                    elapsed = time.monotonic() - before
                wait.assert_called_once_with(0.02)
                self.assertLess(elapsed, 1)
                self.assertTrue(worker.is_alive())
                self.assertEqual(scene["stop"], "")
                self.assertEqual(scene["arrival"], "Mill")
                self.assertEqual(scene["sight"], "A wheel turns")
            finally:
                release.set()
                self._wait()

    def test_road_scene_does_not_join_without_a_running_job(self):
        party = _party("A01", SOLO, "Origin")
        for job in (None, threading.Thread()):
            with (
                self.subTest(job=job),
                mock.patch.object(world_weaver, "_road_job", job),
                mock.patch.object(threading.Thread, "join", autospec=True) as wait,
            ):
                self.assertEqual(world_weaver.road_scene(party), {})
                wait.assert_not_called()

    def test_ordinary_turn_counts_and_only_traveling_followers_are_present(self):
        for members in (SOLO, FOUR):
            with self.subTest(members=members):
                world_weaver.discard()
                party = _party("A01", members, "Origin")
                records = [
                    {"entity_id": name.lower(), "display_name": name, "disposition": disposition,
                     "source_module": "Origin", "current_location": "A01", "lifecycle_state": "present"}
                    for name, disposition in (("Guide", "following"), ("Watcher", "present"))
                ]
                with (
                    mock.patch("utils.multi_pc_dm_note.load_followers", return_value={"followers": records}),
                    mock.patch.object(llm, "call", return_value='{"stop":"Rain clears at the ford."}') as call,
                ):
                    self._step(party)
                    self._wait()
                request = json.loads(call.call_args.args[1][1]["content"].split("\n", 1)[1])
                self.assertEqual(request["roster"]["partyMembers"], members)
                self.assertEqual(request["roster"]["partyNPCs"], ["Old Kessa"])
                self.assertIn("Guide", str(request["roster"]["traveling scene followers"]))
                self.assertNotIn("Watcher", str(request["roster"]))
                system = call.call_args.args[1][0]["content"]
                for text in ("open road", "never at or in a known place", "come out to the road",
                             "The roster is the whole party",
                             "speak to or name nobody else as one of them",
                             "Whoever they meet is someone outside it",
                             "A promise made by an absent companion still counts"):
                    self.assertIn(text, system)
                road = world_weaver.road_scene(party)
                with mock.patch("utils.multi_pc_dm_note.load_followers", return_value={"followers": records}):
                    followers = format_present_scene_followers("A01", module_name="Origin", traveling_only=True)
                self.assertEqual(len(followers), 1)
                self.assertIn("Guide", followers[0])
                note = world_weaver.road_note(road, party)
                world = party["worldConditions"]
                self.assertEqual(
                    note,
                    "On the road between Origin and Next. "
                    "If they turn back, they have met nobody; do not mention or hint at this stop. "
                    "Otherwise, this reply brings them to this stop and no further; tell it in your own words: "
                    "Rain clears at the ford. Go on: updatePartyTracker module=\"Next\". "
                    f"Turn back: transitionLocation to {world['currentLocation']} ({world['currentLocationId']}), "
                    "or another known room in the origin module. No combat or travel updateTime.",
                )
                note = "\n".join([note, *followers])
                messages, _ = prompt_assembly.compose_narrator_prompt([
                    {"role": "system", "content": 'Current Location:\n{"npcs":["Watcher"]}'},
                    {"role": "user", "content": "I watch the rain."},
                ], party, 1, None, road_note=note)
                wire = str(messages)
                for text in ("Origin", "Next", "ford", "Guide", "updatePartyTracker", "transitionLocation"):
                    self.assertIn(text, wire)
                self.assertNotIn("Watcher", wire)
                world_weaver.finish_road_turn(party, road)
                shown = world_weaver.road_note(
                    {"from": "Origin", "to": "Next", "stop": "Rain clears at the ford.", "shown": True,
                     "arrival": "Mill", "sight": "A wheel turns."},
                    party,
                )
                no_stop = world_weaver.road_note(
                    {"from": "Origin", "to": "Next", "stop": "", "shown": False,
                     "arrival": "Mill", "sight": "A wheel turns."},
                    party,
                )
                choices = (
                    "Stay here (default):",
                    "Go on (only if the player explicitly says to go on):",
                    "Turn back:",
                )
                for stage, stage_note in (("shown stop", shown), ("no stop", no_stop)):
                    with self.subTest(stage=stage):
                        self.assertTrue(stage_note.startswith("On the road between Origin and Next."))
                        positions = [stage_note.index(choice) for choice in choices]
                        self.assertEqual(positions, sorted(positions))
                        stay, remainder = stage_note.split(choices[1], 1)
                        go_on, turn_back = remainder.split(choices[2], 1)
                        self.assertIn("anything but an explicit choice to go on or turn back", stay)
                        self.assertIn("answer here by whoever is here. No travel action.", stay)
                        self.assertNotIn("updatePartyTracker", stay)
                        self.assertNotIn("transitionLocation", stay)
                        self.assertIn("updatePartyTracker module=\"Next\" only in this choice.", go_on)
                        self.assertNotIn("transitionLocation", go_on)
                        self.assertIn("transitionLocation to ", turn_back)
                        self.assertNotIn("updatePartyTracker", turn_back)
                self.assertIn("The party is at this stop: Rain clears at the ford.", shown)
                self.assertIn("ARRIVAL at Mill", shown)
                self.assertIn("tell the time of day in words, never the digits.", shown)
                self.assertIn("A wheel turns.", shown)
                self.assertIn(
                    "Whoever waits at the stop stays, and what they asked stays open; do not imply an escort",
                    shown,
                )
                self.assertIn(
                    "unless the player's own words explicitly accept it or bring them along.", shown,
                )
                self.assertNotIn("The party is at this stop:", no_stop)
                for text in ("Rain clears", "what they asked", "Whoever waits", "escort"):
                    self.assertNotIn(text, no_stop)
                self.assertEqual(self._step(party), (False, True))
        for time, expected in (("10:00:00", "14:00"), ("22:30:00", "02:30")):
            with self.subTest(time=time):
                party = _party("A01", SOLO, "Origin", time)
                note = world_weaver.road_note(
                    {"from": "Origin", "to": "Next", "stop": "", "shown": False,
                     "arrival": "Mill", "sight": "A wheel turns."},
                    party,
                )
                self.assertIn(
                    f"ARRIVAL at Mill. The clock then reads {expected}; tell the time of day in words, "
                    "never the digits. A wheel turns.",
                    note,
                )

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
                    scene = world_weaver.road_scene(party)
                    action_handler.process_action(action, party, {}, history, road=scene)
                    world_weaver.finish_road_turn(party, scene)
                    self.assertEqual(json.loads(path.read_text()), party)
                    result = action_handler.process_action(action, party, {}, history, road=world_weaver.road_scene(party))
                    tracker = json.loads(path.read_text())
                    self.assertIn("pending_archive", result["response_data"])
                    self.assertEqual(tracker["module"], "Next")
                    self.assertEqual(tracker["worldConditions"]["time"], "14:00:00")


class RoadReturnTests(unittest.TestCase):
    def test_load_on_the_road_asks_for_no_scene_and_stays(self):
        from scripts.test_storyteller_unreachable import _Game, _campaign

        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _campaign(party_size, resumed=True):
                world_weaver.discard()
                Path("modules/campaign.json").write_text(json.dumps({"campaign_instance_id": "road-load-fixture"}))
                party = json.loads(Path("party_tracker.json").read_text())
                with mock.patch.object(llm, "call", return_value='{"stop":"A cart waits."}'):
                    world_weaver.road_step(party, "Next", [])
                    world_weaver._job.join(2)
                game = _Game({})
                game.play([])
                self.assertEqual(game.calls["dm_main"], 0)
                self.assertEqual(json.loads(Path("party_tracker.json").read_text())["module"], party["module"])
                self.assertFalse(world_weaver.road_scene(party)["shown"])

    def test_accepted_snapshot_controls_the_road_and_startup_cannot_travel(self):
        from scripts.test_shared_place_validation import _make_config_stub, _scene, main, validation_routing
        from core.managers.campaign_manager import CampaignManager

        for party_size in (1, 4):
            for first in ("ordinary", "go on", "late stop"):
                with (
                    self.subTest(party_size=party_size, first=first),
                    _scene(party_size),
                    mock.patch.dict(sys.modules, {
                        "config": _make_config_stub(), "main": main,
                        "web.web_interface": types.ModuleType("web.web_interface"),
                    }),
                    mock.patch.object(main, "is_creation_mode_active", return_value=False),
                    mock.patch.object(main.after_move, "flush"),
                    mock.patch.object(main, "save_conversation_history", return_value=True),
                    mock.patch.object(validation_routing, "should_skip_llm_validation", return_value=(False, "test")),
                    mock.patch.object(CampaignManager, "get_accumulated_summaries_context", return_value=""),
                    mock.patch.object(CampaignManager, "_archive_conversation_history", return_value=False),
                    mock.patch.object(sys, "stdout", new_callable=io.StringIO) as output,
                ):
                    from core.ai import action_handler

                    world_weaver.discard()
                    path = Path("party_tracker.json")
                    tracker = json.loads(path.read_text())
                    tracker["worldConditions"]["month"] = "Springmonth"
                    path.write_text(json.dumps(tracker))
                    Path("modules/campaign.json").write_text(json.dumps({"campaign_instance_id": "road-turn-fixture"}))
                    Path("modules/world_registry.json").write_text(json.dumps({"modules": {"Next": {"startingLocation": {
                        "areaId": "A001", "locationId": "N02", "locationName": "The Mill", "areaName": "Valley",
                    }}}}))
                    areas = Path("modules/Next/areas")
                    areas.mkdir(parents=True)
                    (areas / "A001.json").write_text(json.dumps({"areaName": "Valley", "locations": [
                        {"locationId": "N01", "name": "Unused Fork"},
                        {"locationId": "N02", "name": "The Mill", "description": "A wheel turns in the stream."},
                    ]}))
                    release = threading.Event()

                    def model(*args, **kwargs):
                        if args:
                            release.wait(2)
                            return '{"stop":"A cart waits at the ford."}'
                        self.assertEqual(kwargs["task"], "dm_validation")
                        return '{"valid":true}'

                    with (
                        mock.patch.object(main, "action_handler", action_handler),
                        mock.patch.object(action_handler, "_settle_departures_before_move", return_value=None),
                        mock.patch.object(llm, "call", side_effect=model),
                        mock.patch.object(world_weaver, "_ROAD_WAIT_SECONDS", 0),
                    ):
                        history = [{"role": "assistant", "content": "The last reply from the saved game."}]
                        move = [{"action": "updatePartyTracker", "parameters": {
                            "module": "Next", "currentLocationId": "N01",
                        }}]
                        setting_out = json.dumps({"narration": "We set out.", "actions": move})
                        main.process_ai_response(setting_out, tracker, {}, history)
                        self.assertFalse(Path(world_weaver.STATE_FILE).exists())
                        if first != "late stop":
                            release.set()
                        main.process_ai_response(setting_out, tracker, {}, history, ordinary_player_input="Set out.")
                        if first != "late stop":
                            world_weaver._job.join(2)
                        scene = world_weaver.road_scene(tracker)
                        try:
                            note = world_weaver.road_note(scene, tracker)
                            main.process_ai_response(setting_out, tracker, {}, history)
                            self.assertEqual(json.loads(path.read_text())["module"], tracker["module"])
                            self.assertFalse(world_weaver.road_scene(tracker)["shown"])
                        finally:
                            release.set()
                            world_weaver._job.join(2)
                        frames = [(scene, note, first)]
                        if first != "late stop":
                            self.assertIn("tell it in your own words: A cart waits at the ford.", note)
                        for turn_scene, turn_note, kind in frames:
                            arrives = kind in ("late stop", "arrival")
                            prose = "You reach The Mill." if arrives else "At the crossing, a wagon stands idle."
                            reply = json.dumps({"narration": prose, "actions": [] if kind == "ordinary" else move})
                            valid, accepted = main.validate_ai_response(
                                reply, "Continue.", "Fixture validator.", history, tracker, road_note=turn_note,
                            )
                            self.assertTrue(valid, accepted)
                            main.process_ai_response(accepted, tracker, {}, history, road=turn_scene,
                                                     ordinary_player_input="Continue.")
                            self.assertEqual(json.loads(history[-1]["content"])["narration"], prose)
                            if not arrives:
                                self.assertEqual(json.loads(path.read_text())["module"], tracker["module"])
                                shown = world_weaver.road_scene(tracker)
                                self.assertTrue(shown["shown"])
                                frames.append((shown, world_weaver.road_note(shown, tracker), "arrival"))
                            else:
                                self.assertIn("ARRIVAL at The Mill. The clock then reads ", turn_note)
                        self.assertNotIn("A cart waits at the ford.", output.getvalue())
                        self.assertEqual(json.loads(path.read_text())["worldConditions"]["currentLocationId"], "N02")
                        self.assertFalse(world_weaver.road_scene(tracker))

    def test_return_and_set_out_again_through_validation_and_commit(self):
        from scripts.test_shared_place_validation import _make_config_stub, _scene, main, validation_routing

        for party_size in (1, 4):
            for room_id, room_name in (("LOC01", "Quiet Gallery"), ("LOC02", "Blue Room")):
                with (
                    self.subTest(party_size=party_size, room_id=room_id),
                    _scene(party_size),
                    mock.patch.dict(sys.modules, {
                        "config": _make_config_stub(), "main": main,
                        "web.web_interface": types.ModuleType("web.web_interface"),
                    }),
                    mock.patch.object(main, "is_creation_mode_active", return_value=False),
                    mock.patch.object(main.after_move, "flush"),
                    mock.patch.object(main, "save_conversation_history", return_value=True),
                    mock.patch.object(validation_routing, "should_skip_llm_validation", return_value=(False, "test")),
                ):
                    from core.ai import action_handler

                    world_weaver.discard()
                    path = Path("party_tracker.json")
                    tracker = json.loads(path.read_text())
                    tracker["worldConditions"].update(month="Springmonth", moonPhase="Full", majorEventsUnderway=[])
                    path.write_text(json.dumps(tracker))
                    identity_path = Path("modules/campaign.json")
                    identity_path.write_text(json.dumps({"campaign_instance_id": "road-back-fixture"}))
                    with (
                        mock.patch.object(main, "action_handler", action_handler),
                        mock.patch.object(main, "location_graph", types.SimpleNamespace(nodes={"fixture": True})),
                        mock.patch.object(llm, "call", side_effect=lambda *args, **kwargs: (
                            '{"stop":"A cart waits at the ford."}' if args else '{"valid":true}'
                        )),
                        mock.patch.object(sys, "stdout", new_callable=io.StringIO) as output,
                    ):
                        history = []
                        set_out = {"action": "updatePartyTracker", "parameters": {"module": "Next"}}
                        setting_out = json.dumps({"narration": "We set out.", "actions": [set_out]})
                        main.process_ai_response(setting_out, tracker, {}, history, ordinary_player_input="Set out.")
                        world_weaver._job.join(2)
                        road = world_weaver.road_scene(tracker)
                        self.assertEqual(road["stop"], "A cart waits at the ford.")
                        note = world_weaver.road_note(road, tracker)
                        self.assertIn("transitionLocation to Quiet Gallery (LOC01)", note)
                        reply = json.dumps({"narration": f"You turn back to {room_name}.", "actions": [
                            {"action": "transitionLocation", "parameters": {"newLocation": room_id}},
                            *([{"action": "updateTime", "parameters": {"timeEstimate": "5"}}] if room_id == "LOC01" else []),
                        ]})
                        valid, accepted = main.validate_ai_response(
                            reply, f"Go back to {room_name}.", "Fixture validator.", history, tracker, road_note=note,
                        )
                        self.assertTrue(valid, accepted)
                        with mock.patch.object(action_handler, "process_action", return_value={"status": "error"}):
                            main.process_ai_response(accepted, tracker, {}, history.copy(), road=road,
                                                     ordinary_player_input="Turn back.")
                        self.assertFalse(world_weaver.road_scene(tracker)["shown"])
                        main.process_ai_response(accepted, tracker, {}, history, road=road, ordinary_player_input="Turn back.")
                        returned = json.loads(path.read_text())
                        self.assertEqual(returned["worldConditions"]["currentLocationId"], room_id, output.getvalue()[-2400:])
                        expected_time = tracker["worldConditions"]["time"] if room_id == "LOC01" else "09:50:00"
                        self.assertEqual(returned["worldConditions"]["time"], expected_time)
                        self.assertFalse(world_weaver.road_scene(returned))
                        self.assertNotIn("A cart waits at the ford.", output.getvalue())
                        self.assertNotIn("A cart waits at the ford.", str(history))
                        if room_id == "LOC01":
                            self.assertFalse(any("Location transition:" in m["content"] for m in history))
                        main.process_ai_response(setting_out, returned, {}, history, ordinary_player_input="Set out again.")
                        world_weaver._job.join(2)
                        self.assertEqual(world_weaver.road_scene(returned)["to"], "Next")
                        self.assertEqual(json.loads(Path(world_weaver.STATE_FILE).read_text())["jobsUsed"], 2)
                    world_weaver.discard()


if __name__ == "__main__":
    unittest.main()
