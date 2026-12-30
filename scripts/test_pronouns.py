# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import copy
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.ai import cumulative_summary, prompt_assembly
from core.combat import request_context
from core.combat.turn import run_input_phase_gate
from scripts.test_rest_action import create_test_character
from utils.file_operations import safe_write_json
from utils.pc_manager import get_character_state, replace_party_tracker_data
from utils.pronouns import handle_pronouns, normalize_pronouns, pronoun_sentence

ROOT = Path(__file__).resolve().parents[1]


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

    def _request_messages(self):
        return [{"role": "user", "content": "Player: [Acheron]: I enter the hall."}]

    def _outbound_prompts(self, tracker, history):
        narrator, _ = prompt_assembly.compose_narrator_prompt(
            history, tracker, validation_retry_count=1, transient_correction=None
        )
        with patch.object(request_context, "build_active_pc_block", return_value="active"), patch(
            "core.memory.narrator_continuity.build_people_heard_block", return_value=""
        ):
            fight = request_context.with_combat_context(
                history,
                encounter_data={"creatures": [{"name": "Acheron", "type": "player"}]},
                party_tracker_data=tracker,
                multi_pc_manager=SimpleNamespace(current_pc_name="Acheron"),
            )

        with patch.object(cumulative_summary, "_diary_fact_lines", return_value=["Place: Hall"]), patch.object(
            cumulative_summary, "make_legacy_receipt_observer", return_value=None
        ), patch.object(cumulative_summary.llm, "call", return_value="summary") as llm_call:
            cumulative_summary._write_diary_page("Hall", history, tracker)
            journal = llm_call.call_args.kwargs["messages"]
            cumulative_summary.generate_location_summary("Hall", history, tracker)
            memory = llm_call.call_args.kwargs["messages"]
        return narrator, fight, journal, memory

    def test_sentence_forms_and_default_tracker(self):
        cases = (
            ("he/him", "Acheron is he/him, whatever older text says."),
            ("she/her", "Acheron is she/her, whatever older text says."),
            ("they/them", "Acheron is they/them, never he or she, whatever older text says."),
            ("xe/xem", "Acheron is xe/xem, never he, she or they, whatever older text says."),
        )
        for value, expected in cases:
            with self.subTest(pronouns=value):
                tracker = self.make_party(1, pronouns={"Acheron": value})
                self.assertEqual(pronoun_sentence(tracker), expected)
                with patch("utils.pronouns.get_party_tracker", return_value=tracker):
                    self.assertEqual(pronoun_sentence(), expected)

    def test_sentence_is_empty_when_no_player_pronouns_are_stated(self):
        tracker = self.make_party(1)
        self.assertEqual(pronoun_sentence(tracker), "")
        tracker = self.make_party(1, pronouns={"Acheron": "  "})
        self.assertEqual(pronoun_sentence(tracker), "")

    def test_sentence_uses_one_and_four_pcs_but_never_companions(self):
        one_pc = self.make_party(1, pronouns={"Acheron": "he/him"})
        self.assertEqual(
            pronoun_sentence(one_pc),
            "Acheron is he/him, whatever older text says.",
        )
        four_pcs = self.make_party(
            4,
            companion=True,
            pronouns={
                "Acheron": "he/him",
                "Faye": "she/her",
                "Merisiel": "they/them",
                "Rose": "xe/xem",
                "Rowan": "they/them",
            },
        )
        self.assertEqual(
            pronoun_sentence(four_pcs),
            "Acheron is he/him; Faye is she/her; Merisiel is they/them, "
            "never he or she; Rose is xe/xem, never he, she or they, "
            "whatever older text says.",
        )
        self.assertNotIn("Rowan", pronoun_sentence(four_pcs))

    def test_sentence_is_after_player_line_in_outbound_requests_only(self):
        tracker = self.make_party(1, pronouns={"Acheron": "they/them"})
        history = self._request_messages()
        original_message = history[0]
        saved_history = copy.deepcopy(history)
        sentence = pronoun_sentence(tracker)

        narrator, fight, journal, memory = self._outbound_prompts(tracker, history)
        system_prompt = (ROOT / "prompts" / "system_prompt_compressed.txt").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "For PLAYER characters only: use sheet pronouns; if none, use the pronouns "
            "their players use for them; if none, the name or 'they'. For others, keep "
            "pronouns consistent from scene to scene.",
            system_prompt,
        )
        narrator_user = next(message for message in reversed(narrator) if message["role"] == "user")
        fight_user = next(message for message in reversed(fight) if message["role"] == "user")
        for request in (narrator_user["content"], fight_user["content"]):
            self.assertTrue(request.endswith(f"I enter the hall.\n{sentence}"))
        for request in (journal[-1]["content"], memory[-1]["content"]):
            self.assertIn("RECORD\n", request)
            self.assertLess(request.index("I enter the hall."), request.rindex(sentence))
            self.assertTrue(request.endswith("\n" + sentence))

        self.assertIsNot(narrator, history)
        self.assertIsNot(narrator_user, original_message)
        self.assertIsNot(fight, history)
        self.assertIsNot(fight_user, original_message)
        self.assertEqual(history, saved_history)
        self.assertIs(history[0], original_message)

    def test_sentence_is_absent_from_requests_when_nothing_is_stated(self):
        tracker = self.make_party(1)
        history = self._request_messages()
        narrator, fight, journal, memory = self._outbound_prompts(tracker, history)
        narrator_user = next(message for message in reversed(narrator) if message["role"] == "user")
        fight_user = next(message for message in reversed(fight) if message["role"] == "user")
        for request in (
            narrator_user["content"],
            fight_user["content"],
            journal[-1]["content"],
            memory[-1]["content"],
        ):
            self.assertNotIn("whatever older text says.", request)

    def test_command_saves_only_player_stated_pronouns(self):
        self.make_party(1, active="")
        self.assertEqual(handle_pronouns("/pronouns she/her"), "Noted: Acheron is she/her.")
        self.assertEqual(get_character_state("Acheron")["pronouns"], "she/her")
        self.assertEqual(handle_pronouns("MY PRONOUNS ARE they/them!"), "Noted: Acheron is they/them.")
        self.assertIsNone(handle_pronouns("Could you explain pronouns?"))
        self.assertIn("Usage:", handle_pronouns("/pronouns xe$"))

    def test_normalize_pronouns_strips_checks_and_clears_blank_values(self):
        self.assertEqual(normalize_pronouns(" she/her "), "she/her")
        self.assertEqual(normalize_pronouns(""), "")
        self.assertEqual(normalize_pronouns(" " * 40), "")
        self.assertEqual(normalize_pronouns("a" * 40), "a" * 40)
        self.assertEqual(normalize_pronouns(f" {'a' * 40} "), "a" * 40)
        self.assertEqual(normalize_pronouns(" " * 100), "")
        for value in ("a" * 41, "xe$"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalize_pronouns(value)
        with self.assertRaises(TypeError):
            normalize_pronouns(None)

    def test_blank_slash_command_clears_but_incomplete_natural_phrase_does_not(self):
        self.make_party(1, pronouns={"Acheron": "she/her"})
        self.assertEqual(handle_pronouns("my pronouns are"), "Usage: /pronouns <value> (1-40 letters; spaces, /, apostrophes, commas, and hyphens only).")
        self.assertEqual(get_character_state("Acheron")["pronouns"], "she/her")
        self.assertEqual(handle_pronouns("/pronouns"), "Cleared pronouns for Acheron.")
        self.assertEqual(get_character_state("Acheron")["pronouns"], "")

    def test_tagged_four_pc_command_updates_the_selected_sheet(self):
        self.make_party(4, pronouns={"Acheron": "he/him", "Faye": "they/them"})
        self.assertEqual(handle_pronouns("[Faye]: /pronouns xe/xem"), "Noted: Faye is xe/xem.")
        self.assertEqual(get_character_state("Faye")["pronouns"], "xe/xem")
        self.assertEqual(get_character_state("Acheron")["pronouns"], "he/him")

    def test_combat_gate_consumes_pronouns_before_death_saves(self):
        self.make_party(4)
        io = Mock()
        manager = Mock(combat_phase="PC_PHASE")
        manager.get_next_pending_death_save_pc.side_effect = AssertionError("death-save gate reached")
        initiative = Mock(side_effect=AssertionError("initiative gate reached"))
        result = run_input_phase_gate(
            "[Rose]: /pronouns they/them", encounter_data={},
            multi_pc_manager=manager, party_tracker_data={},
            json_file_path="", conversation_history=[], conversation_history_file="",
            io=io, initiative_gate=initiative,
        )
        self.assertEqual(result.control_action, "continue")
        io.emit.assert_called_once_with("Dungeon Master: Noted: Rose is they/them.")
        manager.get_next_pending_death_save_pc.assert_not_called()
        initiative.assert_not_called()


if __name__ == "__main__":
    unittest.main()
