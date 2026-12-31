# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free regressions for deterministic travel reconciliation."""

import copy
import os
import sys
import tempfile
import types
import unittest
from importlib import import_module
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = REPO_ROOT / "tmp" / "narrator_travel_transition_reliability"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.core_chat_test_safety import arm_process_tripwires

_TRIPWIRES = arm_process_tripwires()

from utils.action_normalization import normalize_action_list_for_authority
from utils.file_operations import safe_read_json, safe_write_json
from utils.travel_intent_cues import classify_travel_intent
from utils.travel_state_sync_guard import (
    evaluate_narrated_location_arrival_decision,
    evaluate_travel_state_sync_decision,
)


def _make_logger_stub():
    logger = types.ModuleType("utils.enhanced_logger")
    for name in (
        "debug",
        "error",
        "game_event",
        "info",
        "set_script_name",
        "warning",
    ):
        setattr(logger, name, lambda *_args, **_kwargs: None)
    return logger


_LOGGER_STUB = _make_logger_stub()
# Keep sibling suites from constructing the production file logger after the
# process-wide outside-write tripwire is armed.
sys.modules["utils.enhanced_logger"] = _LOGGER_STUB

from utils.validation_routing import (
    build_authoritative_domain_handoff,
    should_skip_llm_validation,
)


_KNOWN_LOCATIONS = [
    {
        "id": "CA01",
        "name": "North Gate",
        "area_id": "CTR001",
        "area_name": "Synthetic Grounds",
        "connectivity": ["CA02"],
    },
    {
        "id": "CA02",
        "name": "South Courtyard",
        "area_id": "CTR001",
        "area_name": "Synthetic Grounds",
        "connectivity": ["CA01"],
    },
    {
        "id": "CA03",
        "name": "Clock Tower",
        "area_id": "CTR001",
        "area_name": "Synthetic Grounds",
        "connectivity": ["CA04"],
    },
    {
        "id": "CA04",
        "name": "Sun Shrine",
        "area_id": "CTR001",
        "area_name": "Synthetic Grounds",
        "connectivity": ["CA03"],
    },
]
_KNOWN_LOCATION_NAMES = [location["name"] for location in _KNOWN_LOCATIONS]


def _make_config_stub():
    config = types.ModuleType("config")
    config.MULTIPLAYER_MODE = True
    config.__getattr__ = lambda name: "" if name.endswith("_API_KEY") else False
    return config


def _make_party_tracker(party_size):
    names = ["Acheron", "Merisiel", "Kira", "Vitreol"][:party_size]
    return {
        "module": "Synthetic_Travel_Fixture",
        "partyMembers": [{"name": name} for name in names],
        "worldConditions": {
            "year": 1492,
            "month": 3,
            "day": 8,
            "time": "09:00:00",
            "weather": "clear",
            "season": "spring",
            "dayNightCycle": "Day",
            "moonPhase": "first quarter",
            "currentLocation": "South Courtyard",
            "currentLocationId": "CA02",
            "currentArea": "Synthetic Grounds",
            "currentAreaId": "CTR001",
            "majorEventsUnderway": [],
            "activeEncounter": "",
            "activeCombatEncounter": "",
        },
    }


def _evaluate(user_input, narration):
    return evaluate_travel_state_sync_decision(
        response_json={"narration": narration, "actions": []},
        is_travel_intent=classify_travel_intent(
            user_input, known_location_names=_KNOWN_LOCATION_NAMES
        ),
        current_location_name="South Courtyard",
        current_location_id="CA02",
        user_utterance=user_input,
        known_location_names=_KNOWN_LOCATION_NAMES,
        known_locations=_KNOWN_LOCATIONS,
        adjacent_location_ids=["CA01"],
        reachable_location_ids=["CA01", "CA02"],
    )


class NarratorTravelTransitionReliabilityTests(unittest.TestCase):
    def tearDown(self):
        _TRIPWIRES.assert_untouched(self)

    def test_movement_cue_grammar_recognizes_continuations_and_returns(self):
        travel_inputs = (
            "Continue toward the North Gate.",
            "Let's keep moving toward the North Gate.",
            "Return to the South Courtyard.",
            "Can we proceed to the North Gate?",
            "Go north.",
            "Enter the North Gate.",
            "Return North Gate.",
        )
        for user_input in travel_inputs:
            with self.subTest(user_input=user_input):
                self.assertTrue(
                    classify_travel_intent(
                        user_input, known_location_names=_KNOWN_LOCATION_NAMES
                    )
                )

    def test_dialogue_looking_and_inquiry_near_misses_are_not_travel(self):
        non_travel_inputs = (
            "Ask about the North Gate.",
            "Could you describe the South Courtyard?",
            "Look toward the north.",
            "Examine the courtyard to the north.",
            "Inspect the North Gate.",
            "Listen toward the east.",
            "Talk about returning to the courtyard.",
            "Say that the gate lies north.",
            "Tell me about the courtyard.",
            "Wonder whether the North Gate is to the north.",
            "Can you ask about the North Gate?",
            "We discuss heading north.",
            "Continue asking about the North Gate.",
            "Proceed to ask about the North Gate.",
            "Continue to examine the North Gate.",
        )
        for user_input in non_travel_inputs:
            with self.subTest(user_input=user_input):
                self.assertFalse(
                    classify_travel_intent(
                        user_input, known_location_names=_KNOWN_LOCATION_NAMES
                    )
                )

    def test_unresolved_ambiguous_and_impossible_moves_cannot_skip(self):
        cases = (
            (
                "Continue toward the Moonlit Annex.",
                "You arrive at the Moonlit Annex.",
                "could not be resolved",
            ),
            (
                "Continue toward the Clock Tower or Sun Shrine.",
                "You arrive at the Clock Tower and then the Sun Shrine.",
                "ambiguous",
            ),
            (
                "Return to the Sun Shrine.",
                "You arrive at the Sun Shrine.",
                "not topology-safe",
            ),
        )
        for user_input, narration, reason_fragment in cases:
            with self.subTest(user_input=user_input):
                TMP_ROOT.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(
                    prefix="rejected_", dir=str(TMP_ROOT)
                ) as scratch:
                    party_path = Path(scratch) / "party_tracker.json"
                    safe_write_json(
                        str(party_path),
                        _make_party_tracker(1),
                        create_backup=False,
                    )
                    decision = _evaluate(user_input, narration)
                    self.assertFalse(decision["valid"])
                    self.assertIn(reason_fragment, decision["reason"])
                    self.assertEqual(decision["inferred_actions"], [])
                    self.assertEqual(
                        safe_read_json(str(party_path))["worldConditions"][
                            "currentLocationId"
                        ],
                        "CA02",
                    )
                    handoff = build_authoritative_domain_handoff(
                        travel_sync_decision=decision,
                        npc_sync_decision=None,
                        mechanics_ok=True,
                    )
                    should_skip, reason = should_skip_llm_validation(
                        response_json={"narration": narration, "actions": []},
                        deterministic_passed=handoff["summary"][
                            "all_authoritative_domains_passed"
                        ],
                        reconciled_domains=handoff["summary"][
                            "reconciled_domains"
                        ],
                        user_input=user_input,
                    )
                    self.assertFalse(should_skip)
                    self.assertEqual(reason, "deterministic_failed")

    def test_model_transition_uses_canonical_action_application_for_one_and_four_pcs(
        self,
    ):
        transition_action = {
            "action": "transitionLocation",
            "parameters": {"newLocation": "CA01"},
        }

        self.enterContext(mock.patch.dict(
            sys.modules,
            {
                "config": _make_config_stub(),
                "utils.enhanced_logger": _LOGGER_STUB,
            },
        ))
        from core.ai import action_handler
        from core.managers import location_manager

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                self._apply_transition(
                    action_handler,
                    location_manager,
                    transition_action,
                    party_size,
                )
                self._apply_transition(
                    action_handler, location_manager,
                    {"action": "transitionLocation", "parameters": {"newLocation": "L001"}},
                    party_size, linked_area=True,
                )

    def test_narrated_setout_uses_canonical_transition_for_one_and_four_pcs(self):
        decision = evaluate_narrated_location_arrival_decision(
            {"narration": "The party arrives at North Gate.", "actions": []},
            "We set out for North Gate.",
            "CA02",
            current_area_id="CTR001",
            module_locations=_KNOWN_LOCATIONS,
        )
        self.enterContext(mock.patch.dict(
            sys.modules, {"config": _make_config_stub(), "utils.enhanced_logger": _LOGGER_STUB},
        ))
        from core.ai import action_handler
        from core.managers import location_manager

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                actions, _ = normalize_action_list_for_authority(
                    decision["inferred_actions"], _make_party_tracker(party_size),
                )
                self.assertEqual([action["action"] for action in actions], [
                    "updateTime", "transitionLocation",
                ])
                self._apply_transition(action_handler, location_manager, actions[1], party_size)

    def test_ambiguous_exit_rejects_without_moving_one_or_four_pcs(self):
        self.enterContext(mock.patch.dict(
            sys.modules, {"config": _make_config_stub(), "utils.enhanced_logger": _LOGGER_STUB},
        ))
        from core.ai import action_handler
        from core.managers import location_manager

        self.enterContext(mock.patch.dict(sys.modules, {"main": types.SimpleNamespace(
            location_graph=types.SimpleNamespace(
                nodes={"CA01": {}, "CA02": {}},
                validate_location_id_format=lambda _location_id: True,
            ),
        )}))
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        for party_size in (1, 4):
            with (
                self.subTest(party_size=party_size),
                tempfile.TemporaryDirectory(prefix="ambiguous_", dir=TMP_ROOT) as scratch,
            ):
                self._assert_ambiguous_dispatch(
                    scratch, action_handler, location_manager, party_size,
                )

    def test_module_travel_syncs_only_followers_from_the_departure_room(self):
        self.enterContext(mock.patch.dict(sys.modules, {"config": _make_config_stub()}))
        from core.ai import action_handler
        from utils.authoritative_state_packet import build_authoritative_state_packet
        from utils.multi_pc_dm_note import format_present_scene_followers

        scene_follower_state = import_module("utils.scene_follower_state")
        campaign_stub = types.ModuleType("core.managers.campaign_manager")
        campaign_stub.CampaignManager = mock.Mock()
        campaign_stub.CampaignManager.return_value.get_accumulated_summaries_context.return_value = ""
        self.enterContext(mock.patch.dict(sys.modules, {"core.managers.campaign_manager": campaign_stub}))
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        for party_size in (1, 4):
            for outcome in ("same_id", "different_id", "refused", "write_failed"):
                with (
                    self.subTest(party_size=party_size, outcome=outcome),
                    tempfile.TemporaryDirectory(prefix="module_followers_", dir=TMP_ROOT) as scratch,
                ):
                    tracker = _make_party_tracker(party_size)
                    old_module, new_module = tracker["module"], "Other_Module"
                    old_id = tracker["worldConditions"]["currentLocationId"]
                    new_id = "CA01" if outcome == "different_id" else old_id
                    records = [
                        {"entity_id": "guide", "display_name": "Road Guide", "disposition": "following",
                         "source_module": old_module, "current_location": old_id},
                        {"entity_id": "watcher", "display_name": "Left Watcher", "disposition": "present",
                         "source_module": old_module, "current_location": old_id},
                        {"entity_id": "legacy", "display_name": "Legacy Watcher", "disposition": "present",
                         "current_location": old_id},
                        {"entity_id": "distant", "display_name": "Distant Guide", "disposition": "following",
                         "source_module": "Third_Module", "current_location": old_id},
                    ]
                    for record in records:
                        record.update(lifecycle_state="present", since_turn=1)
                    tracker_path = Path(scratch) / "party_tracker.json"
                    followers_path = Path(scratch) / "scene_followers.json"
                    self.assertTrue(safe_write_json(str(tracker_path), tracker))
                    self.assertTrue(safe_write_json(str(followers_path), {"followers": records}))
                    before = followers_path.read_bytes()
                    original_directory = Path.cwd()
                    try:
                        os.chdir(scratch)
                        with (
                            mock.patch.object(scene_follower_state, "FOLLOWER_STORE_PATH", str(followers_path)),
                            mock.patch.object(action_handler, "_settle_departures_before_move",
                                              return_value="Departure refused" if outcome == "refused" else None),
                            mock.patch.object(action_handler, "safe_json_dump",
                                              wraps=action_handler.safe_json_dump) as save,
                        ):
                            if outcome == "write_failed":
                                save.return_value = False
                            result = action_handler.process_action(
                                {"action": "updatePartyTracker",
                                 "parameters": {"module": new_module, "currentLocationId": new_id}},
                                tracker, {}, [],
                            )
                            committed = safe_read_json(str(tracker_path))
                            if outcome in {"refused", "write_failed"}:
                                self.assertEqual(result["status"], "error")
                                self.assertEqual(committed, tracker)
                                self.assertEqual(followers_path.read_bytes(), before)
                                continue

                            self.assertEqual(committed["module"], new_module)
                            self.assertEqual(committed["partyMembers"], tracker["partyMembers"])
                            store = scene_follower_state.load_followers()
                            guide = scene_follower_state.find_follower(store, "guide")
                            self.assertEqual(guide["current_location"], new_id)
                            self.assertEqual(guide["source_module"], old_module)
                            for entity in ("watcher", "legacy", "distant"):
                                record = scene_follower_state.find_follower(store, entity)
                                self.assertEqual(record["current_location"], old_id)

                            lines = format_present_scene_followers(new_id, module_name=new_module)
                            self.assertEqual(len(lines), 1)
                            self.assertIn("Road Guide", lines[0])
                            old_lines = format_present_scene_followers(old_id, module_name=old_module)
                            self.assertEqual(len(old_lines), 2)
                            self.assertTrue(all("Watcher" in line for line in old_lines))
                            packet = build_authoritative_state_packet(committed)
                            self.assertEqual(
                                [entry["entity_id"] for entry in packet["scene_followers"]], ["guide"],
                            )

                            # A status update is not a move, even with the party's room in context.
                            parameters = {"entity": "watcher", "disposition": "neutral"}
                            room = {"locationId": new_id}
                            result = action_handler.update_scene_follower(committed, room, parameters)
                            self.assertTrue(result["needs_update"], result)
                            watcher = scene_follower_state.find_follower(scene_follower_state.load_followers(), "watcher")
                            self.assertEqual(watcher["current_location"], old_id)
                            self.assertEqual(watcher["disposition"], "neutral")
                            self.assertNotIn("Left Watcher", "\n".join(
                                format_present_scene_followers(new_id, module_name=new_module)
                            ))

                            result = action_handler.update_scene_follower(
                                committed, room, {**parameters, "currentLocation": new_id},
                            )
                            self.assertTrue(result["needs_update"], result)
                            watcher = scene_follower_state.find_follower(scene_follower_state.load_followers(), "watcher")
                            self.assertEqual((watcher["current_module"], watcher["current_location"]), (new_module, new_id))
                            self.assertEqual(watcher["source_module"], old_module)
                            self.assertIn("Left Watcher", "\n".join(
                                format_present_scene_followers(new_id, module_name=new_module)
                            ))
                    finally:
                        os.chdir(original_directory)

    def _assert_ambiguous_dispatch(self, scratch, action_handler, location_manager, party_size):
        tracker = _make_party_tracker(party_size)
        area_dir = Path(scratch) / "modules" / tracker["module"] / "areas"
        area_dir.mkdir(parents=True)
        world = tracker["worldConditions"]
        target_id = "CA01" if world["currentLocationId"] != "CA01" else "CA02"
        safe_write_json(str(area_dir / f'{world["currentAreaId"]}.json'), {
            "areaName": world["currentArea"],
            "locations": [
                {"locationId": world["currentLocationId"], "name": world["currentLocation"],
                 "connectivity": [target_id], "areaConnectivity": ["Landing"], "areaConnectivityId": [target_id]},
                {"locationId": target_id, "name": "Gallery"},
            ],
        }, create_backup=False)
        safe_write_json(str(area_dir / "L001.json"), {
            "areaName": "Landing", "locations": [{"locationId": target_id, "name": "Bridge"}],
        }, create_backup=False)
        party_path = Path(scratch) / "party_tracker.json"
        safe_write_json(str(party_path), tracker, create_backup=False)
        before = party_path.read_bytes()
        original_directory = Path.cwd()
        try:
            os.chdir(scratch)
            with (
                mock.patch.object(location_manager, "handle_location_transition") as move,
                mock.patch.object(action_handler, "status_transitioning_location"),
                mock.patch.object(action_handler.llm, "call", side_effect=AssertionError("Unexpected provider call")),
            ):
                result = action_handler.process_action(
                    {"action": "transitionLocation", "parameters": {"newLocation": target_id}}, tracker, {}, [],
                )
            move.assert_not_called()
        finally:
            os.chdir(original_directory)
        self.assertFalse(result["needs_update"])
        correction = result["response_data"]["error_message"]
        self.assertIn("Gallery", correction)
        self.assertIn("Bridge (Landing, L001)", correction)
        self.assertEqual(party_path.read_bytes(), before)

    def _apply_transition(
        self,
        action_handler,
        location_manager,
        transition_action,
        party_size,
        *,
        linked_area=False,
    ):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="case_", dir=str(TMP_ROOT)) as scratch:
            scratch_path = Path(scratch)
            area_data = {
                "areaName": "Synthetic Grounds",
                "locations": [
                    {
                        "locationId": location["id"],
                        "name": location["name"],
                        "source_room_title": location["name"],
                        "weatherConditions": "clear",
                        "connectivity": location["connectivity"],
                    }
                    for location in _KNOWN_LOCATIONS
                ],
            }
            area_path = (
                scratch_path
                / "modules"
                / "Synthetic_Travel_Fixture"
                / "areas"
                / "CTR001.json"
            )
            area_path.parent.mkdir(parents=True, exist_ok=True)
            if linked_area:
                start = next(room for room in area_data["locations"] if room["locationId"] == "CA02")
                start.update({"areaConnectivity": ["Landing"], "areaConnectivityId": ["CA01"]})
                safe_write_json(str(area_path.with_name("L001.json")), {
                    "areaName": "Landing",
                    "locations": [
                        {"locationId": "LA01", "name": "Default entry"},
                        {"locationId": "CA01", "name": "Linked balcony", "weatherConditions": "windy"},
                    ],
                }, create_backup=False)
                safe_write_json(str(area_path.parent.parent.parent / "world_registry.json"), {
                    "modules": {"Synthetic_Travel_Fixture": {}, "Foreign": {}},
                }, create_backup=False)
                foreign = area_path.parent.parent.parent / "Foreign" / "areas" / "L001.json"
                foreign.parent.mkdir(parents=True)
                safe_write_json(str(foreign), {
                    "areaName": "Foreign area",
                    "locations": [{"locationId": "CA01", "name": "Foreign balcony"}],
                }, create_backup=False)
            safe_write_json(str(area_path), area_data, create_backup=False)
            tracker = _make_party_tracker(party_size)
            tracker["worldConditions"]["currentLocation"] = "South Court\u2019s Yard"
            party_path = scratch_path / "party_tracker.json"
            safe_write_json(str(party_path), tracker, create_backup=False)

            main_stub = types.ModuleType("main")
            main_stub.location_graph = action_handler.LocationGraph()
            main_stub.location_graph.add_module(tracker["module"], {"CTR001": area_data})
            main_stub.save_conversation_history = lambda _history: None
            campaign_stub = types.ModuleType("core.managers.campaign_manager")
            campaign_stub.CampaignManager = mock.Mock(side_effect=AssertionError("Unexpected module lookup"))
            follower_stub = types.ModuleType("utils.scene_follower_state")
            follower_stub.sync_traveling_followers_to_location = (
                lambda **_kwargs: {"moved": [], "skipped": [], "errors": []}
            )
            original_directory = Path.cwd()
            try:
                os.chdir(scratch_path)
                with (
                    mock.patch.dict(
                        sys.modules,
                        {
                            "main": main_stub,
                            "core.managers.campaign_manager": campaign_stub,
                            "utils.scene_follower_state": follower_stub,
                        },
                    ),
                    mock.patch.object(
                        action_handler, "status_transitioning_location"
                    ),
                    mock.patch.object(
                        action_handler,
                        "make_legacy_receipt_observer",
                        return_value=lambda *_args, **_kwargs: None,
                    ),
                    mock.patch.object(
                        action_handler.llm,
                        "call",
                        return_value="The party reaches the North Gate.",
                    ),
                    mock.patch.object(
                        location_manager,
                        "subprocess",
                        types.SimpleNamespace(run=lambda *_args, **_kwargs: None),
                    ),
                    mock.patch.object(
                        location_manager.reconcile_location_state, "run"
                    ),
                    mock.patch.object(
                        location_manager, "get_storage_at_location", return_value=[]
                    ),
                    mock.patch.object(location_manager, "game_event"),
                    mock.patch.object(
                        action_handler, "debug"
                    ),
                    mock.patch.object(action_handler, "info"),
                    mock.patch.object(action_handler, "warning"),
                    mock.patch.object(action_handler, "error"),
                ):
                    action_handler.process_action(
                        copy.deepcopy(transition_action), tracker, {}, []
                    )
            finally:
                os.chdir(original_directory)

            persisted = safe_read_json(str(party_path))
            self.assertEqual(
                persisted["worldConditions"]["currentLocationId"], "CA01"
            )
            self.assertEqual(persisted["module"], "Synthetic_Travel_Fixture")
            self.assertEqual(persisted["worldConditions"]["currentAreaId"], "L001" if linked_area else "CTR001")
            self.assertEqual(persisted["worldConditions"]["currentLocation"], "Linked balcony" if linked_area else "North Gate")
            # TABLETOP MODE: a move keeps the weather, not the area's own.
            self.assertEqual(persisted["worldConditions"]["weather"], "clear")
            self.assertEqual(len(persisted["partyMembers"]), party_size)

    def test_main_calls_the_pure_classifier(self):
        main_source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("from utils.travel_intent_cues import classify_travel_intent", main_source)
        self.assertIn("is_travel_intent = classify_travel_intent(", main_source)


if __name__ == "__main__":
    unittest.main()
