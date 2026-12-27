# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A fight finds the NPC sheet, and a failed setup is never silent."""

import io
import importlib
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from scripts.test_prompt_assembly_goldens import main, _make_config_stub
with patch("logging.basicConfig"):  # its log file sits outside tmp/
    from core.generators import combat_builder, npc_builder
from scripts.core_chat_test_safety import TMP_ROOT
from utils import xp
from utils.scene_entity_contract import evaluate_scene_entity_encounter_resolution
from utils.turn_fallback import ENCOUNTER_FAILED_LINE


def _write(slug, name, role="npc"):
    with open(f"characters/{slug}.json", "w", encoding="utf-8") as handle:
        json.dump({"name": name, "character_role": role}, handle)


def _sheet(name, role="npc", status="alive"):
    slug = combat_builder.format_type_name(name)
    with open(f"characters/{slug}.json", "w", encoding="utf-8") as handle:
        json.dump({"name": name, "character_role": role, "characterType": role,
                   "status": status, "hitPoints": 9, "maxHitPoints": 9,
                   "armorClass": 12}, handle)


def _build(name):
    """Run npc_builder.main with a stubbed model; return what it printed."""
    output = io.StringIO()
    with patch.object(npc_builder.sys, "argv", ["npc_builder.py", "x"]), \
            patch.object(npc_builder, "load_schema", return_value={"type": "object"}), \
            patch.object(npc_builder, "generate_npc", return_value={"name": name}), \
            redirect_stdout(output):
        npc_builder.main()
    return output.getvalue()


def _action_handler():
    """Import the real action owner without reading local configuration."""
    with patch.dict(sys.modules, {"config": _make_config_stub(),
                                  "web.web_interface": Mock(socketio=Mock())}):
        return importlib.import_module("core.ai.action_handler")


class NpcSheetTest(unittest.TestCase):
    def setUp(self):
        previous = os.getcwd()
        scratch = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(scratch.cleanup)
        self.addCleanup(os.chdir, previous)
        os.chdir(scratch.name)
        os.makedirs("characters")
        with open("party_tracker.json", "w", encoding="utf-8") as handle:
            json.dump({"module": "Test", "partyMembers": []}, handle)

    def _load(self, requested, built_name=None):
        def run(*_args, **_kwargs):
            return Mock(returncode=0, stdout=_build(built_name), stderr="")

        with patch.object(combat_builder.subprocess, "run", side_effect=run) as runner:
            return combat_builder.load_or_create_npc(requested), runner.call_count

    def test_existing_sheet_is_used_without_building(self):
        _write("ranger_thane", "Ranger Thane")
        sheet, builds = self._load("Corrupted Ranger Thane")
        self.assertEqual((sheet["name"], builds), ("Ranger Thane", 0))
        self.assertEqual(os.listdir("characters"), ["ranger_thane.json"])

    def test_new_sheet_saved_under_base_name_is_loaded_once(self):
        first, builds = self._load("Corrupted Ranger Thane", "Ranger Thane")
        self.assertEqual((first["name"], builds), ("Ranger Thane", 1))
        second, builds = self._load("Corrupted Ranger Thane", "Ranger Thane")
        self.assertEqual((second["name"], builds), ("Ranger Thane", 0))
        self.assertEqual(os.listdir("characters"), ["ranger_thane.json"])

    def test_builder_keeps_an_existing_sheet(self):
        _write("thane", "Thane")
        sheet, _ = self._load("Wounded Thane", "Thane")
        self.assertEqual(sheet["character_role"], "npc")
        self.assertEqual(os.listdir("characters"), ["thane.json"])

    def test_player_sheet_is_not_borrowed(self):
        _write("ranger_thane", "Ranger Thane", role="player")
        sheet, builds = self._load("Evil Ranger Thane", "Evil Ranger Thane")
        self.assertEqual((sheet["name"], builds), ("Evil Ranger Thane", 1))


class FailedSetupLineTest(unittest.TestCase):
    def test_line_is_shown_once_for_one_and_four_pcs(self):
        for party in (["Vitreol"], ["Vitreol", "Acheron", "Merisiel", "Sable"]):
            with self.subTest(size=len(party)):
                output = io.StringIO()
                action = Mock(return_value={"status": "error", "error_message": "no"})
                reply = json.dumps(
                    {"narration": "Blades out.", "actions": [{"action": "createEncounter"}]}
                )
                with patch.object(main, "is_creation_mode_active", return_value=False), \
                        patch.object(main, "load_json_file",
                                     return_value={"partyMembers": party}), \
                        patch.object(main, "save_conversation_history"), \
                        patch.object(main.story_moments, "capture_story_moment_turn"), \
                        patch.object(main.action_handler, "process_action",
                                     action, create=True), \
                        redirect_stdout(output):
                    main.process_ai_response(reply, {"partyMembers": party}, {}, [])
                self.assertEqual(ENCOUNTER_FAILED_LINE, "The moment passes without a fight. Type your line to go on.")
                self.assertEqual(output.getvalue().count(ENCOUNTER_FAILED_LINE), 1)
                self.assertEqual(action.call_count, 1)


class EncounterSidesTest(unittest.TestCase):
    """Companions fight too, and nobody stands on both sides."""

    PARTIES = (["Vitreol"], ["Vitreol", "Acheron", "Merisiel", "Sable"])

    def setUp(self):
        NpcSheetTest.setUp(self)

    def _fight(self, party, companions, npcs, monsters):
        with open("party_tracker.json", "w", encoding="utf-8") as handle:
            json.dump({"module": "Test", "partyMembers": party, "active_character": party[0],
                       "partyNPCs": [{"name": n, "role": "Scout"} for n in companions],
                       "worldConditions": {"currentLocationId": "RO01"}}, handle)
        for name in party:
            _sheet(name, role="player")
        path = combat_builder.ModulePathManager("Test").get_monster_path("Commoner")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"name": "Commoner", "hitPoints": 4, "armorClass": 10,
                       "challengeRating": 0}, handle)
        with patch.object(combat_builder.subprocess, "run") as builder, \
                redirect_stdout(io.StringIO()):
            encounter = combat_builder.generate_encounter(
                {"player": party[0], "npcs": npcs, "monsters": monsters})
        self.assertEqual(builder.call_count, 0)
        sides = {side: [c["name"] for c in encounter["creatures"] if c["type"] == side]
                 for side in ("player", "npc", "enemy")}
        self.assertEqual(sides["player"], party)
        return sides, encounter

    def _handle(self, party, monsters, history):
        """Run createEncounter up to the builder call; return result and input."""
        action_handler = _action_handler()
        tracker = {"module": "Test", "partyMembers": party, "worldConditions": {}}
        with open("party_tracker.json", "w", encoding="utf-8") as handle:
            json.dump(tracker, handle)
        action = {"action": "createEncounter",
                  "parameters": {"player": party[0], "npcs": [], "monsters": monsters}}
        with patch.object(action_handler.subprocess, "run",
                          side_effect=RuntimeError("stop at builder")) as builder, \
                patch.object(action_handler, "_is_tabletop_ownership_guard_active",
                             return_value=False), \
                redirect_stdout(io.StringIO()):
            result = action_handler.process_action(action, tracker, {}, history)
        sent = [json.loads(call.kwargs["input"])["parameters"]["monsters"]
                for call in builder.call_args_list]
        return result, sent, tracker

    def test_party_member_alone_as_enemy_builds_nothing(self):
        action_handler = _action_handler()
        note = action_handler.NO_PLAYER_FIGHT_NOTE
        for party in self.PARTIES:
            for label in (party[-1], party[-1].lower(), f"{party[-1]}|Commoner"):
                with self.subTest(size=len(party), label=label):
                    history = [{"role": "user", "content": "I headbutt them."}]
                    result, sent, tracker = self._handle(party, [label], history)
                    self.assertEqual(result["status"], "needs_response")
                    self.assertEqual(result["response_data"]["note_after_reply"], note)
                    self.assertEqual((sent, tracker["worldConditions"]), ([], {}))
                    self.assertFalse(os.path.exists("modules/encounters"))
                    self.assertEqual(len(history), 1)
                    history.append({"role": "system", "content": note})
                    repeat, sent, _ = self._handle(party, [label], history)
                    self.assertEqual((repeat["status"], sent), ("continue", []))

    def test_real_enemies_stay_and_each_player_is_in_once(self):
        for party in self.PARTIES:
            _, sent, _ = self._handle(
                party, [party[-1], f"{party[0]}|Commoner", "Commoner",
                        f"{party[0]} Cultist|Commoner"], [])
            kept = ["Commoner", f"{party[0]} Cultist|Commoner"]
            with self.subTest(size=len(party)):
                self.assertEqual(sent, [kept])
                sides, _ = self._fight(party, [], [], sent[0])
                self.assertEqual(sides["enemy"], ["Commoner", f"{party[0]} Cultist"])

    def test_note_follows_the_reply_and_no_error_line_is_shown(self):
        note = "[SYSTEM] resolve it with a check"
        for party in self.PARTIES:
            with self.subTest(size=len(party)):
                output = io.StringIO()
                saved = []
                action = Mock(return_value={"status": "needs_response",
                                            "response_data": {"note_after_reply": note}})
                reply = json.dumps(
                    {"narration": "Heads crack.", "actions": [{"action": "createEncounter"}]})
                with patch.object(main, "is_creation_mode_active", return_value=False), \
                        patch.object(main, "load_json_file",
                                     side_effect=lambda *_: saved[-1] if saved else
                                     {"partyMembers": party}), \
                        patch.object(main, "save_conversation_history",
                                     side_effect=lambda h, **_: saved.append(list(h))), \
                        patch.object(main, "get_ai_response", return_value=None), \
                        patch.object(main.story_moments, "capture_story_moment_turn"), \
                        patch.object(main.action_handler, "process_action",
                                     action, create=True), \
                        redirect_stdout(output):
                    main.process_ai_response(reply, {"partyMembers": party}, {}, [])
                self.assertEqual([m["role"] for m in saved[-1]], ["assistant", "system"])
                self.assertEqual(saved[-1][-1]["content"], note)
                self.assertIn("Heads crack.", output.getvalue())
                self.assertNotIn(ENCOUNTER_FAILED_LINE, output.getvalue())

    def test_travelling_companions_join_and_dead_or_departed_do_not(self):
        _sheet("Scout Kira")
        _sheet("Ranger Thane")
        _sheet("Old Bram", status="dead")
        _sheet("Departed Ann")
        for party in self.PARTIES:
            for listed in ([], ["Kira"], ["Scout Kira", "Scout Kira", "Old Bram"]):
                with self.subTest(size=len(party), listed=listed):
                    sides, _ = self._fight(
                        party, ["Scout Kira", "Ranger Thane", "Old Bram"], listed,
                        ["Commoner"])
                    self.assertEqual(sorted(sides["npc"]), ["Ranger Thane", "Scout Kira"])

    def test_companion_whose_sheet_drops_status_words_still_joins(self):
        _sheet("Ranger Thane")
        for party in self.PARTIES:
            with self.subTest(size=len(party)):
                sides, _ = self._fight(party, ["Corrupted Ranger Thane"], [], ["Commoner"])
                self.assertEqual(sides["npc"], ["Ranger Thane"])

    def test_errand_remove_and_return_preserve_sheet_for_one_and_four_pcs(self):
        action_handler = _action_handler()
        _sheet("Scout Kira")
        sheet_path = "characters/scout_kira.json"
        with open(sheet_path, encoding="utf-8") as handle:
            sheet = json.load(handle)
        sheet.update(hitPoints=3, experience_points=175,
                     inventory=[{"name": "Rope", "quantity": 1}])
        with open(sheet_path, "w", encoding="utf-8") as handle:
            json.dump(sheet, handle)
        with open(sheet_path, "rb") as handle:
            original = handle.read()

        for party in self.PARTIES:
            with self.subTest(size=len(party)), \
                    patch.object(action_handler.subprocess, "run",
                                 side_effect=AssertionError("No NPC regeneration")), \
                    patch("utils.npc_arrival_validator.load_module_npc_names",
                          return_value={"scout kira"}):
                self._fight(party, ["Scout Kira"], [], ["Commoner"])
                tracker = action_handler.safe_json_load("party_tracker.json")
                history = [{"role": "user",
                            "content": "Run to Trader's Rest and warn Mila."}]
                before = json.loads(json.dumps(tracker))
                for operation in ("remove", "add", "add"):
                    result = action_handler.process_action(
                        {"action": "updatePartyNPCs", "parameters": {
                            "operation": operation, "npc": {"name": "Scout Kira"}}},
                        tracker, {}, history)
                    self.assertEqual(result["status"], "continue")
                    self.assertEqual(history, [{"role": "user",
                                               "content": "Run to Trader's Rest and warn Mila."}])
                    with open(sheet_path, "rb") as handle:
                        self.assertEqual(handle.read(), original)
                    with open("party_tracker.json", encoding="utf-8") as handle:
                        self.assertEqual(json.load(handle), tracker)
                    with redirect_stdout(io.StringIO()):
                        encounter = combat_builder.generate_encounter({
                            "player": party[0], "npcs": [], "monsters": ["Commoner"]})
                    allies = [c for c in encounter["creatures"] if c["type"] == "npc"]
                    if operation == "remove":
                        self.assertEqual(allies, [])
                        self.assertEqual(tracker, {**before, "partyNPCs": []})
                    else:
                        self.assertEqual([c["name"] for c in allies], ["Scout Kira"])
                        self.assertEqual(allies[0]["currentHitPoints"], 3)
                        self.assertEqual(len(tracker["partyNPCs"]), 1)
                        self.assertEqual(tracker["partyNPCs"][0]["name"], "Scout Kira")
                        self.assertEqual(
                            {k: v for k, v in tracker.items() if k != "partyNPCs"},
                            {k: v for k, v in before.items() if k != "partyNPCs"})

    def test_returning_companion_passes_the_name_check(self):
        # Not in partyNPCs (removed for the errand) and not a module NPC.
        _sheet("Scout Kira")
        _sheet("Borin", role="player")
        for party in self.PARTIES:
            tracker = {"module": "Test", "partyMembers": party, "partyNPCs": []}
            with self.subTest(size=len(party)), \
                    patch("utils.npc_arrival_validator.load_module_npc_names",
                          return_value={"elder mirna"}), redirect_stdout(io.StringIO()):
                for name, accepted in (("scout kira", True), ("Nobody Here", False),
                                       ("Borin", False)):
                    response = json.dumps({"narration": "", "actions": [
                        {"action": "updatePartyNPCs", "parameters": {
                            "operation": "add", "npc": {"name": name}}}]})
                    fixed, message = main.normalize_character_names_in_response(response, tracker)
                    self.assertEqual(fixed is not None, accepted, message)
                    if accepted:
                        self.assertEqual(
                            json.loads(fixed)["actions"][0]["parameters"]["npc"]["name"],
                            "Scout Kira")

    def test_named_nonparty_ally_is_not_dropped(self):
        # No away/errand record exists: this also documents why a stale npcs[]
        # name can reintroduce a removed companion, indistinguishable from an ally.
        _sheet("Scout Kira")
        for party in self.PARTIES:
            with self.subTest(size=len(party)):
                sides, _ = self._fight(party, [], [], ["Commoner"])
                self.assertEqual(sides["npc"], [])
                sides, _ = self._fight(party, [], ["Scout Kira"], ["Commoner"])
                self.assertEqual(sides["npc"], ["Scout Kira"])

    def test_struck_person_is_the_enemy_under_their_own_name(self):
        _sheet("One-eyed veteran")
        _sheet("Trader Sila")
        for party in self.PARTIES:
            with self.subTest(size=len(party)):
                sides, encounter = self._fight(
                    party, [], ["one-eyed veteran", "Trader Sila"],
                    ["one-eyed veteran|Commoner", "Commoner"])
                self.assertEqual(sides["npc"], ["Trader Sila"])
                self.assertEqual(sides["enemy"], ["One-eyed veteran", "Commoner"])
                enemy = next(c for c in encounter["creatures"]
                             if c["name"] == "One-eyed veteran")
                self.assertEqual((enemy["monsterType"], enemy["currentHitPoints"]),
                                 ("commoner", 4))
                enemy["status"] = "dead"
                _, defeated, breakdown, _ = xp.calculate_xp(
                    encounter, {"module": "Test", "partyMembers": party, "partyNPCs": []})
                self.assertEqual((defeated, breakdown[0][0]), (1, "Commoner"))

    def test_struck_companion_is_only_an_enemy(self):
        _sheet("Scout Kira")
        for party in self.PARTIES:
            for listed in ([], ["Scout Kira"], ["Kira"]):
                with self.subTest(size=len(party), listed=listed):
                    sides, _ = self._fight(
                        party, ["Scout Kira"], listed, ["Kira|Commoner"])
                    self.assertEqual((sides["npc"], sides["enemy"]), ([], ["Kira"]))

    def test_scene_entity_rules_still_apply_to_a_named_label(self):
        location = {"npcs": [{"name": "Pale Echo", "sceneEntity": {
            "combatValidity": "scene_only"}}]}
        result = evaluate_scene_entity_encounter_resolution(
            ["Pale Echo|Commoner"], location)
        self.assertEqual(result["status"], "error")


if __name__ == "__main__":
    unittest.main()
