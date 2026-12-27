# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests for the post-combat aftermath facts and summary input."""

import importlib
import json
import os
import sys
import tempfile
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import core.ai.cumulative_summary as cumulative_summary
from utils import ai_client_factory, encoding_utils
from utils.combat_summary_history import (
    COMBAT_HISTORY_PATH,
    build_historical_combat_summary_message,
)


def _load_combat_manager():
    """Import the owner with inert config and client bindings (Linux CI safe)."""
    test_config = ModuleType("config")
    for name in ("COMBAT_MAIN_MODEL", "DM_VALIDATION_MODEL", "COMBAT_DIALOGUE_SUMMARY_MODEL",
                 "DM_MINI_MODEL", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        setattr(test_config, name, "")
    updates = ModuleType("updates.update_character_info")
    updates.update_character_info = lambda *_args, **_kwargs: {}
    updates.normalize_character_name = str.lower
    with patch("os.makedirs"), \
            patch.dict(sys.modules, {"config": test_config, "updates.update_character_info": updates}), \
            patch.object(ai_client_factory, "create_chat_client", return_value=None):
        return importlib.import_module("core.combat.combat_manager")


combat_manager = _load_combat_manager()

ENCOUNTER_ID = "LOC1-E1"
ENCOUNTER_PATH = "modules/encounters/encounter_%s.json" % ENCOUNTER_ID


def _creature(name, kind, status, **extra):
    row = {"name": name, "type": kind, "status": status, "currentHitPoints": 5}
    row.update(extra)
    return row


class _FixturePaths:
    def __init__(self, *args, **kwargs):
        pass

    def get_character_path(self, name):
        return "characters/%s.json" % name

    def get_area_path(self, area_id):
        return "area.json"


class CombatAftermathHandoffTests(unittest.TestCase):
    def test_record_ends_by_stating_who_in_the_party_is_down(self):
        for size in (1, 4):
            party = ["Acheron", "Merisiel", "Vitreol", "Sable"][:size]
            with self.subTest(party=size):
                creatures = [{"name": name, "type": "player"} for name in party]
                creatures.append({"name": "Scout Kira", "type": "npc"})
                creatures.append({"name": "Bandit", "type": "enemy", "status": "dead"})
                sheets = {}
                _, history, _, _ = self._run(creatures, party, sheets=sheets)
                record = self._next_narrator_message(history)
                self.assertNotIn("Fact from the character sheets", record)

                sheets[party[0]] = {"hitPoints": 0, "status": "unconscious"}
                creatures[-2]["status"] = "dead"  # the companion
                _, history, _, _ = self._run(creatures, party, sheets=sheets)
                record = self._next_narrator_message(history)
                fact = record.rsplit("\n\n", 1)[1]
                self.assertIn(f"{party[0]} (unconscious); dead: Scout Kira.", fact)
                self.assertIn("must not contradict", fact)
                for name in (*party[1:], "Bandit"):
                    self.assertNotIn(name, fact)

    def _run(self, creatures, party, history=None, sheets=None):
        files = {
            ENCOUNTER_PATH: {"creatures": creatures},
            "party_tracker.json": {"module": "Fixture"},
            "area.json": {"locations": [{"locationId": "LOC1"}]},
        }
        for name in party:
            files["characters/%s.json" % name.lower()] = (sheets or {}).get(
                name, {"status": "alive", "hitPoints": 9}
            )
        tracker = {
            "module": "Fixture",
            "partyMembers": party,
            "worldConditions": {
                "currentLocationId": "LOC1", "activeCombatEncounter": ENCOUNTER_ID,
                "year": 1, "month": "M", "day": 1, "time": "noon",
            },
        }
        history = history if history is not None else [{"role": "user", "content": "I charge."}]
        location = {"locationId": "LOC1", "encounters": []}
        requests = []

        def provider(**kwargs):
            requests.append(kwargs["messages"])
            return "The fight ends."

        def read(path, *args, **kwargs):
            return files.get(path)

        with patch.object(combat_manager.llm, "call", side_effect=provider), \
                patch.object(combat_manager, "safe_json_load", side_effect=read), \
                patch.object(encoding_utils, "safe_json_load", side_effect=read), \
                patch.object(combat_manager, "safe_write_json", return_value=True), \
                patch.object(combat_manager, "normalize_character_name", str.lower), \
                patch.object(combat_manager, "get_current_area_id", return_value="A1"), \
                patch("utils.module_path_manager.ModulePathManager", _FixturePaths):
            result = combat_manager.summarize_dialogue(history, location, tracker)
        return result, history, location, requests[0]

    def _next_narrator_message(self, history):
        entry = next(row for row in reversed(history) if "Combat Summary:" in row["content"])
        return build_historical_combat_summary_message(entry["content"])

    def test_killed_yielded_and_fled_are_named_for_one_and_four_pcs(self):
        enemies = [
            _creature("Grub", "enemy", "dead", currentHitPoints=0),
            _creature("Vask", "enemy", "defeated", defeatReason="surrendered"),
            _creature("Orrin", "enemy", "defeated", defeatReason="fled"),
        ]
        for party in (["Ana"], ["Ana", "Bo", "Cy", "Dee"]):
            with self.subTest(party=len(party)):
                creatures = [_creature(name, "player", "alive") for name in party] + enemies
                result, history, location, _ = self._run(creatures, party)
                message = self._next_narrator_message(history)
                for text in (result, message):
                    self.assertIn("overrides older room text such as 'Aggressive'", text)
                    self.assertIn("Dead: Grub.", text)
                    self.assertIn("Defeated, NOT dead: Vask (yielded), Orrin (fled).", text)
                    self.assertNotIn("Party down", text)
                    self.assertNotIn("Ana", text.split("Aftermath")[1])
                self.assertEqual(location["encounters"][0]["summary"], "The fight ends.")

    def test_typed_lines_and_aftermath_both_reach_the_journal_writer(self):
        for party in (["Ana"], ["Ana", "Bo", "Cy", "Dee"]):
            with self.subTest(party=len(party)):
                creatures = [_creature(name, "player", "alive") for name in party]
                creatures.append(_creature("Grub", "enemy", "dead", currentHitPoints=0))
                fight = [
                    {"role": "user", "content":
                        "--- PLAYER ACTION ---\n [%s]: %s holds the door.\n\n Respond." % (name, name)}
                    for name in party
                ]
                result, history, _, _ = self._run(creatures, party, history=fight)
                typed = ["%s: %s holds the door." % (name, name) for name in party]
                self._assert_handoff_reaches_journal(result, history, typed)

    def _assert_handoff_reaches_journal(self, result, combat_history, typed):
        aftermath = "Aftermath (final; overrides older room text such as 'Aggressive'): Dead: Grub."
        tracker = {"module": "Fixture", "partyMembers": [], "worldConditions": {
            "year": 1, "month": "M", "day": 1, "time": "noon"}}
        requests = []

        def provider(**kwargs):
            requests.append(kwargs["messages"][-1]["content"])
            return "The party passed the day."

        previous = os.getcwd()
        with tempfile.TemporaryDirectory(prefix="neq_aftermath_journal_") as sandbox:
            os.chdir(sandbox)
            try:
                os.makedirs(os.path.dirname(COMBAT_HISTORY_PATH))
                for path, payload in ((COMBAT_HISTORY_PATH, combat_history), ("journal.json", {"entries": []})):
                    with open(path, "w", encoding="utf-8") as handle:
                        json.dump(payload, handle)
                stored = next(row["content"] for row in reversed(combat_history)
                              if row["role"] == "assistant" and "Combat Summary:" in row["content"])
                # The live handoff wraps the stored message; the resumed one wraps the return value.
                for source in (stored, result):
                    record = build_historical_combat_summary_message(source)
                    self.assertIn(aftermath, record)
                    self.assertIn("Show the party doing the players' last stated action", record)
                    for line in typed:
                        self.assertIn("- " + line, record)
                main_history = [
                    {"role": "system", "content": "DM"},
                    {"role": "user", "content": record},
                    {"role": "user", "content": "Location transition: Gate (LOC1) to Inn (LOC2)"},
                ]
                with patch.object(cumulative_summary.llm, "call", side_effect=provider):
                    summary = cumulative_summary.generate_enhanced_adventure_summary(main_history, tracker, "Gate")
                    cumulative_summary.update_journal_with_summary(summary, tracker, "Gate")
                with open("journal.json", "r", encoding="utf-8") as handle:
                    journal = json.load(handle)["entries"][0]["summary"]
            finally:
                os.chdir(previous)
        # The prose is model-written, so the Aftermath fact is checked on the writer's input.
        self.assertIn(aftermath, requests[0])
        for line in typed:
            self.assertIn("Player: " + line, requests[0])
            self.assertIn("- " + line, journal)

    def test_groups_are_counted_and_down_party_comes_from_character_sheets(self):
        creatures = [
            _creature("Ana", "player", "alive"),
            _creature("Bo", "npc", "alive"),
            _creature("Bandit", "enemy", "dead"),
            _creature("Bandit_2", "enemy", "dead"),
            _creature("Bandit_3", "enemy", "defeated"),
            _creature("Wolf", "enemy", "unconscious"),
        ]
        sheets = {"Ana": {"status": "unconscious", "hitPoints": 0},
                  "Bo": {"status": "dead", "hitPoints": 0}}
        result, _, _, _ = self._run(creatures, ["Ana", "Bo"], sheets=sheets)
        self.assertIn("Dead: Bo, 2 x Bandit.", result)
        self.assertIn("Defeated, NOT dead: 1 x Bandit.", result)
        self.assertIn("Unconscious: Wolf.", result)
        self.assertIn("Party down: Ana (unconscious).", result)

    def test_nothing_ended_leaves_the_handoff_unchanged(self):
        creatures = [_creature("Ana", "player", "alive"), _creature("Grub", "enemy", "alive")]
        result, history, _, _ = self._run(creatures, ["Ana"])
        self.assertEqual(result, "The fight ends.")
        self.assertEqual(history[-2]["content"], "Combat Summary: The fight ends.")

    def test_summary_input_keeps_narration_and_speech_without_mechanics(self):
        turn_prompt = (
            "Initiative: Ana (18)\n --- CREATURE STATES ---\n Ana: HP 3/9, alive\n"
            " --- DICE POOLS ---\n d20: 17, 4\n --- PLAYER ACTION ---\n"
            " Yield, Vask, and you live.\n\n --- REQUIRED RESPONSE ---\n Narrate."
        )
        multi_prompt = (
            "--- DICE POOLS ---\nd20: 11\n --- PLAYER ACTION ---\n I spare him.\n\n \n"
            "==========\nCURRENT PHASE: PC_PHASE\n"
        )
        history = [
            {"role": "user", "content": "Dungeon Master Note: Respond with JSON. HP: 3/9\nPlayer: Describe."},
            {"role": "user", "content": turn_prompt},
            {"role": "assistant", "content": '{"narration":"Vask drops his blade.","actions":[]}'},
            {"role": "user", "content": multi_prompt},
            {"role": "user", "content": "[ALREADY_APPLIED] [System: Ana dealt 7 damage to Grub. HP 0/7]"},
            {"role": "user", "content": "System: Player has manually ended the PC Phase."},
            {"role": "user", "content": "Round 1 ends and Round 2 begins"},
            {"role": "assistant", "content": 'COMBAT ROUND 1 SUMMARY:\n{"deterministic": true, "applied_events": ["HP 0/7"]}'},
            {"role": "user", "content": "Enemies turn."},
            {"role": "user", "content": "Run while you can!"},
        ]
        _, _, _, messages = self._run([], ["Ana"], history=history)
        self.assertEqual(
            messages[1]["content"],
            "Player: Yield, Vask, and you live.\n\nDungeon Master: Vask drops his blade.\n\n"
            "Player: I spare him.\n\nPlayer: Run while you can!",
        )
        self.assertIn("spared or yielded", messages[0]["content"])
        self.assertIn("promised or threatened, and by whom", messages[0]["content"])


def _companion_sheet(attacks):
    return {
        "name": "Brann", "character_type": "npc", "level": 3, "race": "Human", "class": "Ranger",
        "alignment": "neutral good", "background": "Outlander", "armorClass": 14, "speed": 30,
        "status": "alive", "condition": "none", "condition_affected": [],
        "abilities": {"strength": 12, "dexterity": 16, "constitution": 13,
                      "intelligence": 10, "wisdom": 14, "charisma": 8},
        "savingThrows": [], "skills": {}, "proficiencyBonus": 2,
        "attacksAndSpellcasting": attacks,
    }


class CompanionAttackProjectionTests(unittest.TestCase):
    ATTACKS = [
        {"name": "Shortbow", "type": "ranged", "attackBonus": 4, "damageDice": "1d6", "damageType": "piercing"},
        {"name": "Dagger", "type": "melee", "attackBonus": -1, "damageDice": "1d4", "damageType": "piercing"},
        {"name": "Club", "type": "melee", "damageDice": "1d4", "damageType": "bludgeoning"},
    ]
    EXPECTED_ATK = (
        "ATK: Shortbow (ranged, +4 to hit, 1d6 piercing), "
        "Dagger (melee, -1 to hit, 1d4 piercing), Club (melee, 1d4 bludgeoning)"
    )

    def test_single_companion_attacks_carry_sheet_to_hit(self):
        prompt = combat_manager.format_npc_for_combat(_companion_sheet(self.ATTACKS), "Ally")
        self.assertIn("ROLE: Ally", prompt)
        self.assertIn(self.EXPECTED_ATK, prompt.splitlines())

    def test_four_pc_party_companion_projection_keeps_to_hit(self):
        from core.combat import bootstrap as combat_bootstrap

        tracker = {
            "partyMembers": ["Ana", "Bo", "Cy", "Dee"],
            "partyNPCs": [{"name": "Brann", "role": "Ally"}],
        }
        templates = {"brann.json": _companion_sheet(self.ATTACKS)}
        deps = SimpleNamespace(format_npc=combat_manager.format_npc_for_combat)
        messages = combat_bootstrap._npc_messages(templates, tracker, deps)
        self.assertEqual([name for name, _ in messages], ["Brann"])
        content = messages[0][1]["content"]
        self.assertIn("ROLE: Ally", content)
        self.assertIn(self.EXPECTED_ATK, content.splitlines())


if __name__ == "__main__":
    unittest.main()
