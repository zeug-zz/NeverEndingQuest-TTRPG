# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Regression tests for scene follower transition synchronization."""

import os
import sys
import unittest
from types import ModuleType
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
os.environ["TMPDIR"] = os.path.join(REPO_ROOT, "tmp")

import tempfile

from scripts.core_chat_test_safety import arm_process_tripwires

_TRIPWIRES = arm_process_tripwires()

# Keep this lazy import provider-free; migrated character updates resolve the
# facade only when an update is requested.
import utils.ai_client_factory as _ai_client_factory


_CONFIG_FIXTURE = ModuleType("config")
_CONFIG_FIXTURE.OPENAI_API_KEY = "fixture-only-never-a-real-credential"
_CONFIG_FIXTURE.PLAYER_INFO_UPDATE_MODEL = "fixture-player-update-model"
_CONFIG_FIXTURE.NPC_INFO_UPDATE_MODEL = "fixture-npc-update-model"
_CONFIG_FIXTURE.CHARACTER_VALIDATOR_MODEL = "fixture-character-validator-model"
_CONFIG_FIXTURE.MULTIPLAYER_MODE = False
_CONFIG_PATCHER = patch.dict(sys.modules, {"config": _CONFIG_FIXTURE})
_CONFIG_PATCHER.start()
unittest.addModuleCleanup(_CONFIG_PATCHER.stop)
_FACTORY_PATCHER = patch.object(
    _ai_client_factory,
    "create_chat_client",
    side_effect=AssertionError("character update import constructed a provider client"),
)
_CLIENT_FACTORY = _FACTORY_PATCHER.start()
unittest.addModuleCleanup(_FACTORY_PATCHER.stop)
import updates.update_character_info as _guarded_update_character_info

_CLIENT_FACTORY.assert_not_called()
assert not hasattr(_guarded_update_character_info, "client")

from utils.file_operations import safe_write_json
import utils.scene_follower_state as follower_state
from utils.multi_pc_dm_note import build_multi_pc_dm_note


class TestSceneFollowerTransitionSync(unittest.TestCase):
    """Validate conservative follower sync after party transition."""

    def setUp(self):
        self.temp_dir = self.enterContext(tempfile.TemporaryDirectory(prefix="scene_follower_sync_"))
        self.original_store_path = follower_state.FOLLOWER_STORE_PATH
        self.temp_store_path = os.path.join(self.temp_dir, "scene_followers.json")
        follower_state.FOLLOWER_STORE_PATH = self.temp_store_path

    def tearDown(self):
        follower_state.FOLLOWER_STORE_PATH = self.original_store_path

    def _write_store(self, records):
        safe_write_json(self.temp_store_path, {"followers": records})

    def test_traveling_follower_moves_on_transition(self):
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "present",
                    "current_location": "NC02",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        result = follower_state.sync_traveling_followers_to_location("NC02", "NC05")
        self.assertIn("corrupted_ranger_thane", result.get("moved", []))

        store = follower_state.load_followers()
        record = follower_state.find_follower(store, "corrupted_ranger_thane")
        self.assertEqual(record.get("current_location"), "NC05")

    def test_present_following_npc_moves_on_departure(self):
        self._write_store([{
            "entity_id": "road_guide",
            "display_name": "Road Guide",
            "entity_type": "npc",
            "disposition": "following",
            "lifecycle_state": "present",
            "current_location": "NC02",
        }])
        result = follower_state.sync_traveling_followers_to_location("NC02", "NC05")
        self.assertEqual(result["moved"], ["road_guide"])
        record = follower_state.find_follower(follower_state.load_followers(), "road_guide")
        self.assertEqual(record["current_location"], "NC05")

    def test_location_bound_follower_does_not_move(self):
        self._write_store(
            [
                {
                    "entity_id": "nexus_warden",
                    "display_name": "Nexus Warden",
                    "entity_type": "monster",
                    "disposition": "hostile",
                    "lifecycle_state": "present",
                    "current_location": "NC02",
                    "since_turn": 1,
                    "visible_in_strip": False,
                }
            ]
        )

        result = follower_state.sync_traveling_followers_to_location("NC02", "NC05")
        self.assertEqual(result.get("moved", []), [])
        self.assertIn("nexus_warden", result.get("skipped", []))

        store = follower_state.load_followers()
        record = follower_state.find_follower(store, "nexus_warden")
        self.assertEqual(record.get("current_location"), "NC02")

    def test_absent_follower_does_not_move(self):
        self._write_store(
            [
                {
                    "entity_id": "escort_mirna",
                    "display_name": "Escort Mirna",
                    "entity_type": "npc",
                    "disposition": "escorted",
                    "lifecycle_state": "hidden",
                    "current_location": "NC02",
                    "since_turn": 1,
                    "visible_in_strip": False,
                }
            ]
        )

        result = follower_state.sync_traveling_followers_to_location("NC02", "NC05")
        self.assertEqual(result.get("moved", []), [])

        store = follower_state.load_followers()
        record = follower_state.find_follower(store, "escort_mirna")
        self.assertEqual(record.get("current_location"), "NC02")

    def test_follower_at_other_location_does_not_teleport(self):
        self._write_store(
            [
                {
                    "entity_id": "thane",
                    "display_name": "Thane",
                    "entity_type": "npc",
                    "disposition": "following",
                    "lifecycle_state": "present",
                    "current_location": "NC07",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        result = follower_state.sync_traveling_followers_to_location("NC02", "NC05")
        self.assertEqual(result.get("moved", []), [])

        store = follower_state.load_followers()
        record = follower_state.find_follower(store, "thane")
        self.assertEqual(record.get("current_location"), "NC07")

    def test_restrained_captive_moves_on_transition(self):
        """restrained + guarded_guide + visible follower moves on transition."""
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "monster_type": "Corrupted Ranger Thane",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "restrained",
                    "current_location": "NC04",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        result = follower_state.sync_traveling_followers_to_location("NC04", "NC02")
        self.assertIn("corrupted_ranger_thane", result.get("moved", []))

        store = follower_state.load_followers()
        record = follower_state.find_follower(store, "corrupted_ranger_thane")
        self.assertEqual(record.get("current_location"), "NC02")

    def test_cleanup_states_do_not_move(self):
        """hidden/released/escaped/dead/joined_party/combat_started followers stay put."""
        cleanup_states = ["hidden", "released", "escaped", "dead", "joined_party", "combat_started"]
        for state in cleanup_states:
            self._write_store(
                [
                    {
                        "entity_id": "test_follower",
                        "display_name": "Test Follower",
                        "entity_type": "npc",
                        "disposition": "following",
                        "lifecycle_state": state,
                        "current_location": "NC04",
                        "since_turn": 1,
                        "visible_in_strip": True,
                    }
                ]
            )

            result = follower_state.sync_traveling_followers_to_location("NC04", "NC02")
            self.assertEqual(
                result.get("moved", []),
                [],
                f"Cleanup state '{state}' should not move",
            )


class TestSceneFollowerDMNoteProjection(unittest.TestCase):
    """Validate DM Note projection of present scene followers."""

    def setUp(self):
        self.temp_dir = self.enterContext(tempfile.TemporaryDirectory(prefix="scene_follower_dm_note_"))
        self.original_store_path = follower_state.FOLLOWER_STORE_PATH
        self.temp_store_path = os.path.join(self.temp_dir, "scene_followers.json")
        follower_state.FOLLOWER_STORE_PATH = self.temp_store_path

    def tearDown(self):
        follower_state.FOLLOWER_STORE_PATH = self.original_store_path

    def _write_store(self, records):
        safe_write_json(self.temp_store_path, {"followers": records})

    def _base_party_state(self):
        return {
            "module": "",
            "partyMembers": [],
            "partyNPCs": [],
            "worldConditions": {
                "currentLocationId": "NC05",
                "currentLocation": "North Chapel",
                "currentAreaId": "NC001",
                "currentArea": "Nexus Chapel",
            },
        }

    def test_dm_note_includes_present_scene_followers_without_party_npcs(self):
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "present",
                    "current_location": "NC05",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        party_state = self._base_party_state()
        dm_note = build_multi_pc_dm_note(
            party_tracker_data=party_state,
            location_data=None,
            world_conditions=party_state["worldConditions"],
            date_time_str="1492 Ches 20 08:00",
            current_season="Spring",
            current_module_name="Nexus",
            current_location_id="NC05",
            plot_points_str="None",
            side_quests_str="None",
            monsters_str="None",
            traps_str="None",
            travel_hints="",
        )

        self.assertIn("--- SCENE FOLLOWERS PRESENT HERE ---", dm_note)
        self.assertIn("Corrupted Ranger Thane", dm_note)

    def test_dm_note_excludes_followers_at_other_location(self):
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "present",
                    "current_location": "NC07",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        party_state = self._base_party_state()
        dm_note = build_multi_pc_dm_note(
            party_tracker_data=party_state,
            location_data=None,
            world_conditions=party_state["worldConditions"],
            date_time_str="1492 Ches 20 08:00",
            current_season="Spring",
            current_module_name="Nexus",
            current_location_id="NC05",
            plot_points_str="None",
            side_quests_str="None",
            monsters_str="None",
            traps_str="None",
            travel_hints="",
        )

        self.assertNotIn("--- SCENE FOLLOWERS PRESENT HERE ---", dm_note)

    def test_dm_note_includes_restrained_follower_at_current_location(self):
        """Restrained captive with guarded_guide disposition appears in DM Note."""
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "monster_type": "Corrupted Ranger Thane",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "restrained",
                    "current_location": "NC05",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        party_state = self._base_party_state()
        dm_note = build_multi_pc_dm_note(
            party_tracker_data=party_state,
            location_data=None,
            world_conditions=party_state["worldConditions"],
            date_time_str="1492 Ches 20 08:00",
            current_season="Spring",
            current_module_name="Nexus",
            current_location_id="NC05",
            plot_points_str="None",
            side_quests_str="None",
            monsters_str="None",
            traps_str="None",
            travel_hints="",
        )

        self.assertIn("--- SCENE FOLLOWERS PRESENT HERE ---", dm_note)
        self.assertIn("Corrupted Ranger Thane", dm_note)

    def test_dm_note_excludes_cleanup_state_followers(self):
        """hidden follower is excluded from DM Note even at current location."""
        self._write_store(
            [
                {
                    "entity_id": "test_follower",
                    "display_name": "Test Follower",
                    "entity_type": "npc",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "hidden",
                    "current_location": "NC05",
                    "since_turn": 1,
                    "visible_in_strip": False,
                }
            ]
        )

        party_state = self._base_party_state()
        dm_note = build_multi_pc_dm_note(
            party_tracker_data=party_state,
            location_data=None,
            world_conditions=party_state["worldConditions"],
            date_time_str="1492 Ches 20 08:00",
            current_season="Spring",
            current_module_name="Nexus",
            current_location_id="NC05",
            plot_points_str="None",
            side_quests_str="None",
            monsters_str="None",
            traps_str="None",
            travel_hints="",
        )

        self.assertNotIn("--- SCENE FOLLOWERS PRESENT HERE ---", dm_note)

    def test_visible_follower_projection_matches_one_and_four_pc_parties(self):
        self._write_store(
            [
                {
                    "entity_id": "thorn_touched_dryad_sylara",
                    "display_name": "Thorn-Touched Dryad Sylara",
                    "entity_type": "npc",
                    "source_entity_slug": "thorn_touched_dryad_sylara",
                    "current_location": "LOC01",
                    "disposition": "following",
                    "visible_in_strip": True,
                }
            ]
        )

        from scripts.test_prompt_assembly_goldens import _run_live_note_case, main

        projected_lines = []
        for party_size in (1, 4):
            dm_note = _run_live_note_case(party_size, self)
            self.assertIn("--- SCENE FOLLOWERS PRESENT HERE ---", dm_note)
            projected_lines.append(
                [
                    line
                    for line in dm_note.splitlines()
                    if "Thorn-Touched Dryad Sylara" in line
                ]
            )

        self.assertEqual(projected_lines[0], projected_lines[1])
        self.assertEqual(len(projected_lines[0]), 1)

        road = {"from": "Prompt_Assembly_Golden", "to": "Next", "stop": "A cart waits.", "shown": False}
        with patch.object(main.world_weaver, "road_scene", return_value=road):
            for party_size in (1, 4):
                dm_note = _run_live_note_case(party_size, self, on_road=True)
                self.assertIn("On the road between", dm_note)
                self.assertEqual(dm_note.count("Thorn-Touched Dryad Sylara"), 1)

        self._write_store([])
        solo_note_without_followers = _run_live_note_case(1, self)
        self.assertNotIn(
            "--- SCENE FOLLOWERS PRESENT HERE ---", solo_note_without_followers
        )


class TestAuthoritativePacketSceneFollowers(unittest.TestCase):
    """Validate scene followers appear in the authoritative state packet."""

    def setUp(self):
        self.temp_dir = self.enterContext(tempfile.TemporaryDirectory(prefix="scene_follower_packet_"))
        self.original_store_path = follower_state.FOLLOWER_STORE_PATH
        self.temp_store_path = os.path.join(self.temp_dir, "scene_followers.json")
        follower_state.FOLLOWER_STORE_PATH = self.temp_store_path

    def tearDown(self):
        follower_state.FOLLOWER_STORE_PATH = self.original_store_path

    def _write_store(self, records):
        safe_write_json(self.temp_store_path, {"followers": records})

    def test_packet_includes_restrained_follower_at_current_location(self):
        """Authoritative packet includes restrained follower at current location."""
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "monster_type": "Corrupted Ranger Thane",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "restrained",
                    "current_location": "NC02",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        from utils.authoritative_state_packet import build_authoritative_state_packet

        party_data = {
            "module": "The_Thornwood_Watch",
            "partyMembers": [],
            "partyNPCs": [],
            "worldConditions": {
                "currentLocationId": "NC02",
                "currentLocation": "Blighted Thornbriar Grove",
                "currentAreaId": "NCW001",
                "currentArea": "Northern Corrupted Woods",
            },
        }
        packet = build_authoritative_state_packet(party_data)
        followers = packet.get("scene_followers", [])
        self.assertTrue(any("corrupted_ranger_thane" in str(r) for r in followers))

    def test_packet_excludes_follower_at_other_location(self):
        """Authoritative packet excludes follower not at current location."""
        self._write_store(
            [
                {
                    "entity_id": "corrupted_ranger_thane",
                    "display_name": "Corrupted Ranger Thane",
                    "entity_type": "monster",
                    "monster_type": "Corrupted Ranger Thane",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "restrained",
                    "current_location": "NC07",
                    "since_turn": 1,
                    "visible_in_strip": True,
                }
            ]
        )

        from utils.authoritative_state_packet import build_authoritative_state_packet

        party_data = {
            "module": "The_Thornwood_Watch",
            "partyMembers": [],
            "partyNPCs": [],
            "worldConditions": {
                "currentLocationId": "NC02",
                "currentLocation": "Blighted Thornbriar Grove",
                "currentAreaId": "NCW001",
                "currentArea": "Northern Corrupted Woods",
            },
        }
        packet = build_authoritative_state_packet(party_data)
        followers = packet.get("scene_followers", [])
        self.assertFalse(any("corrupted_ranger_thane" in str(r) for r in followers))

    def test_packet_excludes_hidden_follower(self):
        """Authoritative packet excludes hidden follower even at current location."""
        self._write_store(
            [
                {
                    "entity_id": "hidden_follower",
                    "display_name": "Hidden Follower",
                    "entity_type": "npc",
                    "disposition": "guarded_guide",
                    "lifecycle_state": "hidden",
                    "current_location": "NC02",
                    "since_turn": 1,
                    "visible_in_strip": False,
                }
            ]
        )

        from utils.authoritative_state_packet import build_authoritative_state_packet

        party_data = {
            "module": "The_Thornwood_Watch",
            "partyMembers": [],
            "partyNPCs": [],
            "worldConditions": {
                "currentLocationId": "NC02",
                "currentLocation": "Blighted Thornbriar Grove",
                "currentAreaId": "NCW001",
                "currentArea": "Northern Corrupted Woods",
            },
        }
        packet = build_authoritative_state_packet(party_data)
        followers = packet.get("scene_followers", [])
        self.assertFalse(any("hidden_follower" in str(r) for r in followers))

    def test_packet_follower_projection_matches_one_and_four_pc_parties(self):
        self._write_store(
            [
                {
                    "entity_id": "thorn_touched_dryad_sylara",
                    "display_name": "Thorn-Touched Dryad Sylara",
                    "entity_type": "npc",
                    "source_entity_slug": "thorn_touched_dryad_sylara",
                    "current_location": "NC02",
                    "visible_in_strip": True,
                }
            ]
        )
        from utils.authoritative_state_packet import build_authoritative_state_packet

        projected_followers = []
        for party_members in (
            ["Acheron"],
            ["Acheron", "Merisiel", "Kira", "Vitreol"],
        ):
            party_data = {
                "module": "The_Thornwood_Watch",
                "partyMembers": party_members,
                "partyNPCs": [],
                "worldConditions": {
                    "currentLocationId": "NC02",
                    "currentLocation": "Blighted Thornbriar Grove",
                    "currentAreaId": "NCW001",
                    "currentArea": "Northern Corrupted Woods",
                },
            }
            packet = build_authoritative_state_packet(party_data)
            projected_followers.append(packet.get("scene_followers", []))

        self.assertEqual(projected_followers[0], projected_followers[1])
        self.assertEqual(len(projected_followers[0]), 1)
        self.assertEqual(
            projected_followers[0][0]["entity_id"],
            "thorn_touched_dryad_sylara",
        )


class _chdir:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.old = os.getcwd()
        os.chdir(self.path)

    def __exit__(self, *exc):
        os.chdir(self.old)


class TestRecentFightGrounding(unittest.TestCase):
    """A foe this module recorded fighting here within 24 game hours is grounded."""

    SUMMARY = "The party beat the Collector and bound him."

    def setUp(self):
        from core.ai import action_handler

        self.resolve = action_handler._resolve_scene_follower_grounding
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="fight_ground_", dir=os.path.join(REPO_ROOT, "tmp")))
        self.enterContext(_chdir(temp))
        store_path = follower_state.FOLLOWER_STORE_PATH
        follower_state.FOLLOWER_STORE_PATH = os.path.join(temp, "scene_followers.json")
        self.addCleanup(setattr, follower_state, "FOLLOWER_STORE_PATH", store_path)

    def _setup(self, creatures=None, encounter_id="RO06-E6", day=6, room="RO06", summary=None, module="Mod_A"):
        if creatures is None:
            creatures = [{"name": "Collector", "type": "enemy", "status": "unconscious"}]
        loc = {"locationId": room, "encounters": [{
            "encounterId": encounter_id, "summary": self.SUMMARY if summary is None else summary,
            "worldConditions": {"year": 1492, "month": "Springmonth", "day": day, "time": "16:01:00"}}]}
        os.makedirs(f"modules/{module}/areas", exist_ok=True)
        os.makedirs("modules/encounters", exist_ok=True)
        safe_write_json(f"modules/{module}/areas/RO001.json", {"locations": [loc]})
        safe_write_json("modules/encounters/encounter_RO06-E6.json", {"encounterId": "RO06-E6", "creatures": creatures})

    def _ground(self, name="Collector", pcs=1, module="Mod_A", location="RO06", params=None):
        tracker = {"module": module, "partyMembers": [{"name": f"Pc{i}"} for i in range(pcs)], "partyNPCs": [],
                   "worldConditions": {"currentAreaId": "RO001", "currentLocationId": location,
                                       "year": 1492, "month": "Springmonth", "day": 6, "time": "18:00:00"}}
        return self.resolve(name, tracker, {}, params or {})

    def test_recent_fight_foe_is_grounded_for_one_and_four_pcs(self):
        self._setup()
        for pcs in (1, 4):
            result = self._ground(pcs=pcs, name="collector")
            self.assertTrue(result["ok"], result)
            self.assertEqual((result["entity_name"], result["entity_type"], result["source"]),
                             ("Collector", "monster", "module_monster"))

    def test_unknown_other_module_other_room_and_parameters_are_refused(self):
        self._setup()
        for pcs in (1, 4):
            self.assertFalse(self._ground(name="Stranger", pcs=pcs)["ok"])
            self.assertFalse(self._ground(pcs=pcs, module="Mod_B")["ok"])
            self.assertFalse(self._ground(pcs=pcs, location="RO07")["ok"])
        self.assertFalse(self._ground(name="Stranger", params={"encounterId": "RO06-E6"})["ok"])

    def test_old_dead_unrecorded_unmentioned_and_inexact_are_refused(self):
        cases = [
            {"day": 4},
            {"creatures": [{"name": "Collector", "type": "enemy", "status": "dead"}]},
            {"encounter_id": "RO06-E9"},
            {"summary": "Someone else was beaten."},
            {"creatures": [{"name": "Collector_1", "type": "enemy", "status": "alive"}]},
            {"creatures": [{"name": "Collector", "type": "npc", "status": "alive"}]},
            {"creatures": [{"name": "Collector", "type": "enemy", "status": "alive"}] * 2},
        ]
        for case in cases:
            with self.subTest(case=case):
                self._setup(**case)
                self.assertFalse(self._ground()["ok"])


class TestFollowerImportSafety(unittest.TestCase):
    def test_import_constructs_no_provider_client_and_tripwires_remain_safe(self):
        _CLIENT_FACTORY.assert_not_called()
        self.assertFalse(hasattr(_guarded_update_character_info, "client"))
        _TRIPWIRES.assert_untouched(self)
