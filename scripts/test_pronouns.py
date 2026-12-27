# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jsonschema import Draft7Validator

from core.ai.character_sheet_compressor import format_flatlist
from core.ai.conversation_utils import update_character_data
from core.ai import cumulative_summary
from core.combat.combat_manager import format_character_for_combat, format_npc_for_combat
from core.combat.enemy_turn import build_enemy_prompt
from core.combat.turn import run_input_phase_gate
from core.generators.location_summarizer import LocationSummarizer
from core.managers import campaign_manager
from scripts.test_rest_action import create_test_character
from utils.file_operations import safe_write_json
from utils.pc_manager import get_character_state, get_party_tracker, replace_party_tracker_data
from utils.pronouns import handle_pronouns, party_pronouns, pronoun_line

ROOT = Path(__file__).resolve().parents[1]
NOT_GIVEN = 'not given; use the name or "they", never guess'
NPC_NOT_GIVEN = 'not given; as the story has called them so far, otherwise the name or "they"'


class PronounTests(unittest.TestCase):
    def setUp(self):
        self.original_cwd = Path.cwd()
        self.workspace = tempfile.TemporaryDirectory(dir=ROOT / "tmp")
        self.addCleanup(self.workspace.cleanup)
        os.chdir(self.workspace.name)
        self.addCleanup(os.chdir, self.original_cwd)
        Path("characters").mkdir()
        self.enterContext(patch(
            "utils.pc_manager._get_character_path",
            side_effect=lambda name: f"characters/{name.lower().replace(' ', '_')}.json",
        ))
        self.enterContext(patch("utils.pc_manager.should_use_abstraction_layer", return_value=False))
        self.enterContext(patch(
            "utils.llm_router.llm.call", side_effect=AssertionError("Unexpected model call")
        ))
        schema = json.loads((ROOT / "schemas" / "char_schema.json").read_text(encoding="ascii"))
        self.validator = Draft7Validator(schema)

    def make_party(self, size=1, *, active=None, companion=False, pronouns=None):
        names = ["Acheron", "Faye", "Merisiel", "Rose"][:size]
        for name in names:
            self.write_sheet(name, (pronouns or {}).get(name))
        companions = [{"name": "Rowan", "role": "Scout"}] if companion else []
        if companion:
            self.write_sheet("Rowan", (pronouns or {}).get("Rowan"), character_role="npc")
        tracker = {
            "module": "Test", "partyMembers": names,
            "active_character": names[0] if active is None else active,
            "partyNPCs": companions, "activeQuests": [], "worldConditions": {},
        }
        self.assertIsNotNone(replace_party_tracker_data(tracker))
        return tracker

    def write_sheet(self, name, pronouns=None, **overrides):
        sheet = create_test_character(name, "Fighter", 4, 25)
        sheet["spellcasting"] = {}
        if pronouns is not None:
            sheet["pronouns"] = pronouns
        sheet.update(overrides)
        self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", sheet))

    def test_command_and_sentence_save_schema_valid_values(self):
        self.make_party(1, active="")
        self.assertEqual(handle_pronouns("/pronouns she/her"), "Noted: Acheron is she/her.")
        sheet = get_character_state("Acheron")
        self.assertEqual(sheet["pronouns"], "she/her")
        self.validator.validate(sheet)
        self.assertEqual(handle_pronouns("MY PRONOUNS ARE they/them!"), "Noted: Acheron is they/them.")
        self.validator.validate(get_character_state("Acheron"))

    def test_invalid_values_and_ordinary_speech_do_not_save(self):
        self.make_party(1)
        for text in ("/pronouns xe$", "/pronouns " + "a" * 41):
            self.assertIn("Usage:", handle_pronouns(text))
        self.assertIsNone(handle_pronouns("Could you explain pronouns?"))
        self.assertIsNone(handle_pronouns("The word pronouns is in this sentence."))
        self.assertNotIn("pronouns", get_character_state("Acheron"))

    def test_one_pc_fallback_and_four_pc_tag_resolution(self):
        self.make_party(1, active="")
        self.assertIn("Noted: Acheron", handle_pronouns("my pronouns are they/them."))
        self.make_party(4, pronouns={"Acheron": "he/him"})
        self.assertEqual(handle_pronouns("[Rose]: /pronouns ze/zir"), "Noted: Rose is ze/zir.")
        self.assertEqual(get_character_state("Rose")["pronouns"], "ze/zir")
        self.assertEqual(get_character_state("Acheron")["pronouns"], "he/him")

    def test_combat_gate_consumes_pronouns_before_death_saves(self):
        self.make_party(4)
        io = Mock()
        manager = Mock(combat_phase="PC_PHASE")
        manager.get_next_pending_death_save_pc.side_effect = AssertionError("death-save gate reached")
        initiative = Mock(side_effect=AssertionError("initiative gate reached"))
        result = run_input_phase_gate(
            "[Rose]: /pronouns they/them", encounter_data={},
            multi_pc_manager=manager, party_tracker_data=get_party_tracker(),
            json_file_path="", conversation_history=[], conversation_history_file="",
            io=io, initiative_gate=initiative,
        )
        self.assertEqual(result.control_action, "continue")
        io.emit.assert_called_once_with("Dungeon Master: Noted: Rose is they/them.")
        manager.get_next_pending_death_save_pc.assert_not_called()
        initiative.assert_not_called()

    def test_character_facts_builders_include_given_and_missing(self):
        given = {"name": "Acheron", "pronouns": "she/her"}
        missing = {"name": "Faye"}
        self.assertEqual(pronoun_line(given), "PRONOUNS: she/her")
        self.assertEqual(pronoun_line(missing), f"PRONOUNS: {NOT_GIVEN}")
        self.assertEqual(pronoun_line({"name": "Rowan", "character_role": "npc"}), f"PRONOUNS: {NPC_NOT_GIVEN}")
        self.assertEqual(pronoun_line({"name": "Rowan", "character_type": "npc", "pronouns": "they/them"}), "PRONOUNS: they/them")
        self.assertIn("PRONOUNS: she/her", format_flatlist(given))
        self.assertIn(f"PRONOUNS: {NOT_GIVEN}", format_flatlist(missing))
        self.assertIn("PRONOUNS: she/her", format_character_for_combat(given))
        self.assertIn(f"PRONOUNS: {NOT_GIVEN}", format_character_for_combat(missing))
        self.assertIn(f"PRONOUNS: {NPC_NOT_GIVEN}", format_character_for_combat(missing, char_type="npc"))
        self.assertIn("PRONOUNS: she/her", format_npc_for_combat(given))
        self.assertIn(f"PRONOUNS: {NPC_NOT_GIVEN}", format_npc_for_combat(missing))

    def test_missing_party_npc_sheet_uses_npc_pronoun_fallback(self):
        tracker = self.make_party(companion=True)
        Path("characters/rowan.json").unlink()
        self.assertIn(f"Rowan: PRONOUNS: {NPC_NOT_GIVEN}", party_pronouns())
        facts = cumulative_summary._diary_fact_lines("Hall", tracker, recovered=True)
        self.assertIn(f"Rowan: {NPC_NOT_GIVEN}", "\n".join(facts))

    def test_conversation_pc_and_npc_sheets_include_pronouns(self):
        tracker = self.make_party(
            2, companion=True, pronouns={"Acheron": "she/her"}
        )
        blocks = update_character_data([], tracker)
        text = "\n".join(message["content"] for message in blocks)
        self.assertIn("CHAR: Acheron | PRONOUNS: she/her", text)
        self.assertIn(f"CHAR: Faye | PRONOUNS: {NOT_GIVEN}", text)
        self.assertIn(f"NPC: Rowan | PRONOUNS: {NPC_NOT_GIVEN}", text)

    def test_enemy_targets_and_diary_facts_include_given_and_missing(self):
        tracker = self.make_party(
            2, companion=True, pronouns={"Acheron": "she/her", "Rowan": "they/them"}
        )
        manager = SimpleNamespace(
            get_remaining_enemies_for_round=lambda: [],
            get_available_pcs=lambda: [],
            pc_phase_complete=False,
            pc_states={
                "Acheron": SimpleNamespace(current_hp=25, max_hp=25),
                "Faye": SimpleNamespace(current_hp=25, max_hp=25),
            },
        )
        encounter = {"creatures": [
            {"name": "Acheron", "type": "player", "armorClass": 15},
            {"name": "Faye", "type": "player", "armorClass": 12},
        ]}
        prompt = build_enemy_prompt(encounter, {}, manager, [])
        self.assertIn(", she/her", prompt)
        self.assertIn(f", {NOT_GIVEN}", prompt)
        facts = cumulative_summary._diary_fact_lines("Hall", tracker, recovered=True)
        joined = "\n".join(facts)
        self.assertIn("Pronouns: Acheron: she/her", joined)
        self.assertIn(f"Faye: {NOT_GIVEN}", joined)
        self.assertIn("Rowan: they/them", joined)

    def test_campaign_and_location_summary_prompts_include_party_pronouns(self):
        self.make_party(2, companion=True, pronouns={"Acheron": "she/her", "Rowan": "they/them"})
        self.assertIn("Acheron: PRONOUNS: she/her", party_pronouns())
        self.assertIn(f"Faye: PRONOUNS: {NOT_GIVEN}", party_pronouns())
        self.assertIn("record uses it or the FACTS give it", cumulative_summary._diary_page_system("Hall"))
        with patch.object(cumulative_summary, "make_legacy_receipt_observer", return_value=None), patch.object(
            cumulative_summary.llm, "call", return_value="memory"
        ) as memory_call:
            cumulative_summary.generate_location_summary("Hall", [], get_party_tracker(), recovered=True)
        memory_prompt = memory_call.call_args.kwargs["messages"]
        self.assertIn("record does or the FACTS give it", memory_prompt[0]["content"])
        self.assertIn(f"Faye: {NOT_GIVEN}", memory_prompt[1]["content"])
        manager = campaign_manager.CampaignManager.__new__(campaign_manager.CampaignManager)
        with patch.object(manager, "_load_module_plot_data", return_value=None), patch.object(
            campaign_manager.llm, "call", side_effect=["summary", "{}"]
        ) as campaign_call:
            manager._generate_module_summary("Test", get_party_tracker(), [], skip_archiving=True)
        campaign_prompt = campaign_call.call_args_list[0].kwargs["messages"][1]["content"]
        self.assertIn("Acheron: PRONOUNS: she/her", campaign_prompt)
        self.assertIn(f"Faye: PRONOUNS: {NOT_GIVEN}", campaign_prompt)
        summarizer = LocationSummarizer.__new__(LocationSummarizer)
        with patch.object(campaign_manager.llm, "call"), patch(
            "core.generators.location_summarizer.llm.call", return_value="summary"
        ) as location_call:
            summarizer.generate_location_summary("Start", "End", [], {}, [])
        location_prompt = location_call.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Acheron: PRONOUNS: she/her", location_prompt)
        self.assertIn(f"Faye: PRONOUNS: {NOT_GIVEN}", location_prompt)
