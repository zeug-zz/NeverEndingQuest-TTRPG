# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free regressions: locked Send in combat and companions on a long rest."""

import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.ai import action_handler
from core.combat import combat_manager
from core.managers import after_move
from core.managers.status_manager import status_manager
from scripts.test_rest_action import create_test_character
from utils.llm_router import llm

ROOT = Path(__file__).resolve().parents[1]


class CombatInputLockTests(unittest.TestCase):
    def test_typed_line_locks_send_before_waiting_for_history(self):
        processing = threading.Event()
        seen = []

        def compress():
            seen.append(processing.wait(2))
            return lambda: None

        def on_status(_message, is_processing):
            if is_processing:
                processing.set()

        read_input = combat_manager._build_turn_iteration_dependencies(None).read_input
        with patch.object(status_manager, "_status_callback", on_status), \
                patch("builtins.input", return_value="/end"):
            after_move.start(compress)
            self.assertEqual("/end", read_input("> "))
        status_manager.set_ready()
        self.assertEqual([True], seen)


def _sheet(name, role, **extra):
    sheet = create_test_character(name, "Fighter", hp=4, max_hp=20)
    return {**sheet, "character_role": role, "character_type": role,
            "spellcasting": {}, **extra}


class LongRestCompanionTests(unittest.TestCase):
    def setUp(self):
        previous = os.getcwd()
        work = tempfile.TemporaryDirectory(dir="tmp")
        self.addCleanup(work.cleanup)
        os.chdir(work.name)
        self.addCleanup(os.chdir, previous)
        shutil.copytree(ROOT / "schemas", "schemas")
        os.mkdir("characters")

    def _write(self, path, data):
        Path(path).write_text(json.dumps(data), encoding="utf-8")

    def _hp(self, slug):
        return json.loads(Path("characters/%s.json" % slug).read_text())["hitPoints"]

    def _rest(self, pcs, rest_type, named, model=None, scout=None):
        heroes = ["Hero%s" % n for n in range(pcs)]
        party = {"module": "Test", "partyMembers": heroes, "active_character": "Hero0",
                 "partyNPCs": [{"name": "Scout Kira"}, {"name": "scout kira"},
                               {"name": "Brother Dunn"}]}
        self._write("party_tracker.json", party)
        for hero in heroes:
            self._write("characters/%s.json" % hero.lower(),
                        _sheet(hero, "player", hitDiceRemaining=5))
        self._write("characters/scout_kira.json",
                    _sheet("Scout Kira", "npc", **(scout or {})))
        self._write("characters/brother_dunn.json",
                    _sheet("Brother Dunn", "npc", status="dead", hitPoints=0))
        history = []
        model = model or Mock(side_effect=AssertionError("No model call expected"))
        with patch.object(llm, "call", model), \
                patch("core.ai.hit_dice.set_rest_window"), \
                patch("core.ai.cumulative_summary.maybe_create_long_rest_journal_checkpoint",
                      return_value={"status": "no_delta"}):
            action_handler.process_action(
                {"action": "rest", "parameters": {"type": rest_type, "characters": named}},
                party, {}, history)
        summary = next(m["content"] for m in history if "rest completed" in m["content"])
        self.model = model
        return heroes, summary

    def test_long_rest_heals_the_whole_party_once_for_one_and_four_pcs(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                heroes, summary = self._rest(pcs, "long", ["Hero0"])
                for hero in heroes:
                    self.assertEqual(20, self._hp(hero.lower()))
                self.assertEqual(20, self._hp("scout_kira"))
                self.assertEqual(0, self._hp("brother_dunn"))
                self.assertEqual(1, summary.count("Scout Kira"))
                self.assertIn("Brother Dunn: (skipped -- dead)", summary)

    def test_hp_is_restored_without_a_model_even_from_unconscious(self):
        down = {"hitPoints": 0, "status": "unconscious", "condition": "unconscious",
                "condition_affected": ["unconscious"],
                "deathSaves": {"successes": 1, "failures": 2}}
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                heroes, summary = self._rest(pcs, "long", [], scout=down)
                self.model.assert_not_called()
                for hero in heroes:
                    self.assertEqual(20, self._hp(hero.lower()))
                sheet = json.loads(Path("characters/scout_kira.json").read_text())
                self.assertEqual(
                    (20, "alive", "none", [], {"successes": 0, "failures": 0}),
                    tuple(sheet[key] for key in (
                        "hitPoints", "status", "condition", "condition_affected",
                        "deathSaves")))
                self.assertIn("Scout Kira: +20 HP", summary)

    def test_long_rest_restores_spent_slots_without_a_model(self):
        spent = {"spellcasting": {"spellSlots": {"level1": {"current": 0, "max": 2}}}}
        _, summary = self._rest(1, "long", [], scout=spent)
        self.model.assert_not_called()
        sheet = json.loads(Path("characters/scout_kira.json").read_text())
        self.assertEqual(
            {"current": 2, "max": 2},
            sheet["spellcasting"]["spellSlots"]["level1"])
        self.assertIn("Scout Kira: +16 HP, +2 spell slots", summary)
        self.assertIn("2 spell slots restored", summary)

    def test_failed_model_keeps_the_restored_hp_and_claims_no_slots(self):
        spent = {
            "spellcasting": {"spellSlots": {"level1": {"current": 0, "max": 2}}},
            "classFeatures": [
                {"name": "Second Wind", "description": "Recover once per rest.",
                 "usage": {"refreshOn": "longRest", "current": 1, "max": 1}},
                {"name": "Second Wind", "description": "Recover once per rest.",
                 "usage": {"refreshOn": "longRest", "current": 0, "max": 1}},
            ],
        }
        model = Mock(side_effect=RuntimeError("model down"))
        _, summary = self._rest(1, "long", [], model=model, scout=spent)
        model.assert_called()
        self.assertNotIn("hit points", str(model.call_args_list[0]).split("Long rest:")[1][:200])
        self.assertEqual(20, self._hp("scout_kira"))
        self.assertIn("Scout Kira: +16 HP", summary)
        self.assertNotIn("spell slots", summary)

    def test_short_rest_keeps_to_the_named_characters(self):
        self._rest(1, "short", ["Hero0"])
        self.assertEqual(4, self._hp("scout_kira"))


if __name__ == "__main__":
    unittest.main()
