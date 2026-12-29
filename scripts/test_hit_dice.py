# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import contextlib
import io
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from core.ai.action_handler import process_action
from core.ai.hit_dice import handle_hit_dice
from core.combat.turn import run_input_phase_gate
from scripts.test_rest_action import create_test_character
from utils.file_operations import safe_read_json, safe_write_json
from utils.pc_manager import get_party_tracker, replace_party_tracker_data, update_party_tracker


class HitDiceTests(unittest.TestCase):
    def setUp(self):
        scratch = Path("tmp")
        schema = Path("schemas/char_schema.json").resolve()
        self.addCleanup(os.chdir, Path.cwd())
        workspace = self.enterContext(tempfile.TemporaryDirectory(dir=scratch))
        os.chdir(workspace)
        Path("characters").mkdir()
        Path("schemas").mkdir()
        shutil.copyfile(schema, "schemas/char_schema.json")
        llm = self.enterContext(patch(
            "utils.llm_router.llm.call", side_effect=AssertionError("No model call expected")
        ))
        self.addCleanup(llm.assert_not_called)
        self.enterContext(patch(
            "core.ai.cumulative_summary.maybe_create_long_rest_journal_checkpoint",
            return_value={"status": "no_delta"},
        ))

    def party(self, size):
        names = ["Chronos", "Faye", "Rose", "Kite"][:size]
        for name in names:
            self.write_sheet(name)
        self.assertIsNotNone(replace_party_tracker_data({
            "module": "Test", "partyMembers": names, "active_character": "",
            "partyNPCs": [{"name": "Companion"}],
            "worldConditions": {"currentLocationId": "start"},
        }))

    def write_sheet(self, name="Chronos", **overrides):
        sheet = create_test_character(name, "Fighter", 4, 25)
        sheet["spellcasting"] = {}
        sheet.update(overrides)
        self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", sheet))

    def sheet(self, name="Chronos"):
        return safe_read_json(f"characters/{name.lower()}.json")

    def rest(self, kind="short"):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_action(
                {"action": "rest", "parameters": {"type": kind}},
                get_party_tracker(), {}, [],
            )
        return output.getvalue()

    def test_long_rest_restores_resources_without_a_model(self):
        for size in (1, 4):
            with self.subTest(pcs=size):
                self.party(size)
                spellcasting = create_test_character("Chronos", "Wizard", 4, 25)["spellcasting"]
                spellcasting["spellSlots"] = {"level1": {"current": 1, "max": 4}}
                self.write_sheet(
                    hitDiceRemaining=1,
                    spellcasting=spellcasting,
                    classFeatures=[{
                        "name": "Second Wind", "description": "Test feature",
                        "usage": {"current": 0, "max": 2, "refreshOn": "shortRest"},
                    }],
                    condition="exhaustion",
                    condition_affected=["exhaustion", "poisoned", "Exhaustion (1)"],
                )
                output = self.rest("long")
                sheet = self.sheet()
                self.assertEqual(sheet["hitPoints"], 25, output)
                self.assertEqual(sheet["hitDiceRemaining"], 5)
                self.assertEqual(sheet["spellcasting"]["spellSlots"]["level1"]["current"], 4)
                self.assertEqual(sheet["classFeatures"][0]["usage"]["current"], 2)
                self.assertEqual(sheet["condition_affected"], ["poisoned"])
                for name in get_party_tracker()["partyMembers"][1:]:
                    self.assertEqual(self.sheet(name)["hitPoints"], 25)

    def test_character_update_does_not_open_input_mid_turn(self):
        for size in (1, 4):
            with self.subTest(pcs=size):
                self.party(size)
                with (
                    patch("core.managers.status_manager.status_ready") as ready,
                    patch("updates.update_character_effects.update_character_effects"),
                ):
                    result = process_action({
                        "action": "updateCharacterInfo",
                        "parameters": {"characterName": "Chronos", "ops": [{"op": "hp_delta", "delta": 1}]},
                    }, get_party_tracker(), {}, [])
                self.assertTrue(result["needs_update"])
                self.assertEqual(self.sheet()["hitPoints"], 5)
                ready.assert_not_called()

    def test_ambiguous_rest_feature_uses_prose_only(self):
        from core.ai.action_handler import _process_character_rest
        from updates.update_character_info import get_last_ops_routing_marker

        self.party(1)
        self.write_sheet(classFeatures=[
            {"name": "Test Feature", "description": "Feature fixture",
             "usage": {"current": 0, "max": 1, "refreshOn": "shortRest"}}
            for _ in range(2)
        ])
        with patch("updates.update_character_info.load_conversation_history",
                   side_effect=RuntimeError("stop before prose model call")) as enter_fallback:
            _process_character_rest("Chronos", "long", get_party_tracker())
        enter_fallback.assert_called_once()
        self.assertEqual(get_last_ops_routing_marker()["reason"], "ops_absent")
        self.assertEqual(self.sheet()["hitPoints"], 25)

    def test_offer_roll_cap_and_save_restore(self):
        self.party(1)
        self.write_sheet(hitDiceRemaining=4)
        self.assertIn("Chronos has 4 of 5 hit dice (4 of 25 HP). Type /hd 1 to spend one.", self.rest())
        with patch("core.ai.hit_dice._dice.randint", return_value=10) as roll:
            self.assertIn("regains 11 HP", handle_hit_dice("/hd"))
            roll.assert_called_once_with(1, 10)
        self.assertEqual(self.sheet()["hitDiceRemaining"], 3)
        snapshot = get_party_tracker()
        self.write_sheet(hitPoints=25, hitDiceRemaining=3)
        self.rest("long")
        self.write_sheet(hitPoints=23, hitDiceRemaining=3)
        self.assertIsNotNone(replace_party_tracker_data(snapshot))
        self.assertIn("regains 2 HP", handle_hit_dice("/hd 1 7"))
        self.assertEqual(self.sheet()["hitPoints"], 25)
        self.assertEqual(self.sheet()["hitDiceRemaining"], 2)

    def test_four_pcs_tagged_focus_and_per_die_minimum(self):
        self.party(4)
        self.write_sheet("Companion", character_role="npc", hitDiceRemaining=1)
        self.write_sheet("Rose", hitPoints=25)
        self.write_sheet("Kite", hitPoints=0)
        sheet = self.sheet("Faye")
        sheet["abilities"]["constitution"] = 6
        self.assertTrue(safe_write_json("characters/faye.json", sheet))
        output = self.rest()
        for name in ("Chronos", "Faye"):
            self.assertIn(f"{name} has 5 of 5 hit dice", output)
        for name in ("Rose", "Kite", "Companion"):
            self.assertNotIn(f"{name} has", output)
        update_party_tracker(lambda tracker: tracker.update(active_character="Chronos"))
        self.assertIn("regains 2 HP", handle_hit_dice("[Faye]: /hd 2 1 2"))
        self.assertEqual(self.sheet("Faye")["hitDiceRemaining"], 3)
        self.assertNotIn("hitDiceRemaining", self.sheet())
        self.assertIn("party character", handle_hit_dice("[Companion]: /hd 1"))
        self.assertIn("Chronos spends", handle_hit_dice("/hd 1 7"))
        self.write_sheet("Faye", hitPoints=25, hitDiceRemaining=3)
        self.write_sheet(hitPoints=25, hitDiceRemaining=4)
        self.write_sheet("Kite", hitPoints=25)
        self.rest("long")
        self.assertEqual(self.sheet("Faye")["hitDiceRemaining"], 5)
        self.assertEqual(self.sheet("Companion")["hitDiceRemaining"], 1)

    def test_refusals_do_not_change_sheet(self):
        self.party(1)
        self.assertIsNone(handle_hit_dice("/hdd"))
        self.assertIn("No short rest", handle_hit_dice("/hd"))
        self.rest()
        for command in ("/hd 0", "/hd bad", "/hd 1 0", "/hd 1 11", "/hd 2 7", "/hd 1 1 1"):
            self.assertIn("Usage:", handle_hit_dice(command))
        self.assertIn("only 5", handle_hit_dice("/hd 6"))
        self.assertEqual(self.sheet()["hitPoints"], 4)
        for fields, message in (
            ({"hitDiceRemaining": 0}, "no hit dice"),
            ({"hitPoints": 25}, "full HP"),
            ({"hitPoints": 0}, "at least 1 HP"),
            ({"status": "dead"}, "at least 1 HP"),
        ):
            self.write_sheet(**fields)
            before = self.sheet()
            self.assertIn(message, handle_hit_dice("/hd"))
            self.assertEqual(self.sheet(), before)

    def test_singular_remaining_die_and_level_one_offer(self):
        # TABLETOP MODE: Printed balances agree at one, in 1-PC and 4-PC parties.
        for size in (1, 4):
            self.party(size)
            update_party_tracker(lambda tracker: tracker.update(active_character="Chronos"))
            self.write_sheet(hitDiceRemaining=2)
            self.rest()
            self.assertIn("1 hit die left", handle_hit_dice("/hd 1 1"))
            self.assertIn("only 1 hit die left", handle_hit_dice("/hd 2"))
            self.write_sheet(level=1, hitDiceRemaining=1)
            self.assertIn("has 1 of 1 hit die", self.rest())

    def test_window_closes_on_move_combat_and_long_rest(self):
        self.party(1)
        self.rest()
        update_party_tracker(lambda tracker: tracker["worldConditions"].update(time="09:00:00"))
        self.assertTrue(get_party_tracker()["worldConditions"]["shortRestOpen"])
        update_party_tracker(lambda tracker: tracker["worldConditions"].update(currentLocationId="next"))
        update_party_tracker(lambda tracker: tracker["worldConditions"].update(currentLocationId="start"))
        self.assertIn("No short rest", handle_hit_dice("/hd"))
        self.rest()
        update_party_tracker(lambda tracker: tracker["worldConditions"].update(activeCombatEncounter="fight"))
        self.assertIn("during combat", handle_hit_dice("/hd"))
        update_party_tracker(lambda tracker: tracker["worldConditions"].update(activeCombatEncounter=""))
        self.assertIn("No short rest", handle_hit_dice("/hd"))
        self.rest()
        self.write_sheet(hitPoints=25, hitDiceRemaining=1)
        self.rest("long")
        self.assertEqual(self.sheet()["hitDiceRemaining"], 5)
        self.assertIn("No short rest", handle_hit_dice("/hd"))

    def test_combat_consumes_command_before_initiative(self):
        self.party(1)
        io_mock = Mock()
        manager = Mock()
        initiative = Mock(side_effect=AssertionError("Reached initiative gate"))
        history = []
        result = run_input_phase_gate(
            "[Chronos]: /hd 1", encounter_data={"awaitingPcGroupRoll": True},
            multi_pc_manager=manager, party_tracker_data=get_party_tracker(),
            json_file_path="", conversation_history=history, conversation_history_file="",
            io=io_mock, initiative_gate=initiative,
        )
        self.assertEqual(result.control_action, "continue")
        io_mock.emit.assert_called_once_with("Dungeon Master: You cannot spend hit dice during combat.")
        self.assertEqual(history, [])

    def test_untrusted_ops_cannot_set_hit_dice(self):
        from updates.update_character_info import update_character_info

        self.party(1)
        self.assertFalse(update_character_info("Chronos", "", character_role="player", ops=[
            {"op": "hit_dice_balance", "value": 1}
        ]))
        self.assertNotIn("hitDiceRemaining", self.sheet())
