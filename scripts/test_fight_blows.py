# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free regression tests for authoritative fight attribution."""

import copy
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import mock_open, patch

from core.ai import cumulative_summary
from core.combat.bootstrap import recover_pending_combat_turn
from core.combat.enemy_batch_apply import EnemyBatchApplyError, apply_enemy_batch
from core.combat.enemy_narration import NarrationResult
from core.combat.enemy_resolution import CombatantIdentity
from core.combat.fight_blows import FIGHT_BLOWS_HEADING
from scripts.test_combat_aftermath_handoff import _FixturePaths, combat_manager
from scripts.test_combat_bad_commands import PARTIES, _fight, _turn
from scripts.test_combat_enemy_batch_execution import FIXED_TURN_ID, _ledger, _PathManager
from updates import update_encounter
from utils import combat_pc_action_parser, encoding_utils, file_operations
from utils.combat_summary_history import build_historical_combat_summary_message


ENC_ID = "T-1"
ENC_PATH = f"modules/encounters/encounter_{ENC_ID}.json"
PC_BLOW = "Acheron felled Wolf 2."
ALLY_BLOW = "Scout Kira felled Bandit."
PC_DOWN = "Wolf brought Acheron down."


class FightBlowsTests(unittest.TestCase):
    def test_slash_damage_persists_once_and_feeds_visit_writers(self):
        for party in PARTIES:
            with self.subTest(party=len(party)):
                manager, encounter = _fight(party, enemies=("Wolf", "Wolf_2"))
                _turn(manager, encounter, "/att Wolf 2 18")
                _, _, io, _, _ = _turn(manager, encounter, "/dmg 7")
                io.persist_encounter.assert_called_once()
                saved = copy.deepcopy(io.persist_encounter.call_args.args[1])
                self.assertEqual(saved["fightBlows"], [PC_BLOW])
                _turn(manager, encounter, "/dmg 7")
                self.assertEqual(encounter["fightBlows"], [PC_BLOW])
                self._check_summary_and_visit(saved)

    def test_parsed_weapon_attack_sets_up_the_same_damage_command(self):
        manager, encounter = _fight(PARTIES[1], enemies=("Wolf",))
        result = combat_pc_action_parser.parse_pc_phase_action(
            "attack Wolf roll 18", encounter, {"partyMembers": PARTIES[1]}, "Acheron",
        )
        self.assertTrue(combat_pc_action_parser.apply_pc_phase_parse_result(
            result, manager, encounter, ENC_ID, "Acheron",
        ))
        _, _, io, _, _ = _turn(manager, encounter, "/dmg 7")
        self.assertEqual(io.persist_encounter.call_args.args[1]["fightBlows"], ["Acheron felled Wolf."])

    def _check_summary_and_visit(self, saved):
        tracker = {"worldConditions": {"activeCombatEncounter": ENC_ID, "currentLocationId": "T"}}
        with patch.object(combat_manager, "safe_json_load", side_effect=lambda path: (
            saved if path == ENC_PATH else None
        )), patch("utils.module_path_manager.ModulePathManager", _FixturePaths):
            self.assertIn(PC_BLOW, combat_manager._combat_aftermath_line(tracker))
            with patch.object(combat_manager.llm, "call", return_value="The fight ends.") as call:
                handoff = combat_manager.summarize_dialogue([], None, tracker)
                system, prompt = call.call_args.kwargs["messages"]
                self.assertIn("outrank the record", system["content"])
                self.assertIn(PC_BLOW, prompt["content"].split("RECORD")[0])
            with patch.object(combat_manager.llm, "call", side_effect=RuntimeError("offline")):
                fallback = combat_manager.summarize_dialogue([], None, tracker)
            self.assertIn("The fight is over.", fallback)
            self.assertEqual(fallback.count(PC_BLOW), 1)

        record = {"role": "user", "content": build_historical_combat_summary_message(handoff)}
        unrelated = {"role": "assistant", "content": f"{FIGHT_BLOWS_HEADING}\n- False credit."}
        with patch.object(cumulative_summary.llm, "call", return_value="The fight ends.") as call:
            for writer in (cumulative_summary._write_diary_page, cumulative_summary.generate_location_summary):
                writer("Gate", [unrelated, record], tracker, recovered=True)
                prompt = call.call_args.kwargs["messages"][-1]["content"]
                facts = prompt.split("\n\nRECORD", 1)[0]
                self.assertTrue(facts.startswith("FACTS\n"))
                self.assertIn(PC_BLOW, facts)
                self.assertNotIn("False credit", facts)

    def test_batch_commits_companion_blow_and_pc_down_without_replay_or_failed_write(self):
        paths = _PathManager(Path("fixture"))
        encounter_path = paths.get_encounter_path_from_id(ENC_ID)
        pc_path = paths.get_character_path("Acheron")
        _, encounter = _fight(("Acheron",), enemies=("Wolf", "Bandit"), allies=("Scout Kira",))
        pc = encounter["creatures"][0]
        pc["currentHitPoints"] = 7
        encounter["combat_phase"] = "PC_PHASE"
        files = {
            encounter_path: copy.deepcopy(encounter),
            pc_path: {"name": "Acheron", "hitPoints": 7, "status": "alive"},
        }
        base = _ledger()
        first = replace(
            base.entries[0], actor=CombatantIdentity("Wolf", "enemy"),
            target_hp_before=7, target_hp_after=0, target_status_after="unconscious",
        )
        second = replace(
            first, actor=CombatantIdentity("Scout Kira", "npc"),
            target=CombatantIdentity("Bandit", "enemy"), target_status_after="dead",
        )
        ledger = replace(base, encounter_id=ENC_ID, entries=(first, second))
        history = []

        def read(path):
            return copy.deepcopy(files.get(path))

        def write(path, value):
            files[path] = copy.deepcopy(value)
            return True

        def apply(writer=write):
            return apply_enemy_batch(
                ledger, NarrationResult("Two fall.", "template", "fixture"),
                user_input_text="Enemies turn.", turn_id=FIXED_TURN_ID, conversation_history=history,
                conversation_history_file="fixture/history.json", encounter_projection=encounter,
                path_manager=paths, read_json=read,
                write_json=writer, validate_character=lambda *_: True,
            )

        with self.assertRaises(EnemyBatchApplyError) as raised:
            apply(lambda path, value: False if path == encounter_path else write(path, value))
        self.assertEqual(raised.exception.stage, "encounter")
        self.assertNotIn("fightBlows", files[encounter_path])
        recovered = recover_pending_combat_turn(
            encounter_id=ENC_ID, encounter_path=encounter_path, history=history,
            path_manager=paths, encounter_data=read(encounter_path), party_tracker_data={},
            session=None, multi_pc_manager=None,
            dependencies=SimpleNamespace(
                safe_json_load=read, write_json=write, validate_character=lambda *_: True,
                publish_narration=lambda *_args, **_kwargs: None,
            ),
        )
        self.assertTrue(recovered.recovered)
        apply()
        self.assertEqual(files[encounter_path]["fightBlows"], [PC_DOWN, ALLY_BLOW])

    def test_parsed_healing_credits_only_actual_recovery(self):
        _, encounter = _fight(PARTIES[1])
        files = {ENC_PATH: copy.deepcopy(encounter)}
        sheet = {"hitPoints": 0, "status": "unconscious"}
        result = {
            "handled": True, "kind": "healing", "target_name": "Vitreol",
            "character_updates": [{"characterName": "Vitreol", "ops": [{"op": "hp_delta", "delta": 3}]}],
        }

        def heal(*_args, **_kwargs):
            sheet["hitPoints"] += 3
            return True

        def write(path, value):
            files[path] = copy.deepcopy(value)
            return True

        with patch.object(combat_pc_action_parser, "get_character_state", side_effect=lambda _: dict(sheet)), \
                patch.dict(sys.modules, {"updates.update_character_info": SimpleNamespace(update_character_info=heal)}), \
                patch.object(encoding_utils, "safe_json_load", side_effect=lambda path: copy.deepcopy(files[path])), \
                patch.object(file_operations, "safe_write_json", side_effect=write) as save:
            for _ in range(2):
                self.assertTrue(combat_pc_action_parser.apply_pc_phase_parse_result(
                    result, None, encounter, ENC_ID, "Acheron",
                ))
            save.assert_called_once()
        self.assertEqual(files[ENC_PATH]["fightBlows"], ["Acheron got Vitreol back on their feet."])

    def test_pc_spell_damage_stages_fact_on_same_encounter_payload(self):
        _, encounter = _fight(PARTIES[0], enemies=("Wolf_2",))
        ops = [{"op": "hp_delta", "creature": "Wolf_2", "delta": -7}]
        # Capture exactly what would be validated and written, without using real campaign state.
        with patch("builtins.open", mock_open(read_data=json.dumps(encounter))), \
                patch.object(update_encounter, "load_encounter_schema", return_value={}), \
                patch.object(update_encounter, "ModulePathManager", return_value=SimpleNamespace()), \
                patch.object(encoding_utils, "safe_json_load", return_value={}), \
                patch.object(update_encounter, "_sync_non_enemy_creatures"), \
                patch.object(file_operations, "safe_write_json", return_value=True) as save, \
                patch("utils.player_host_publication.submit_player_host_change"), \
                patch.object(update_encounter.llm, "call", side_effect=AssertionError("unexpected model call")):
            saved = update_encounter.apply_pc_encounter_damage(ENC_ID, "Magic Missile", ops, "Acheron")
        self.assertEqual(saved["fightBlows"], [PC_BLOW])
        save.assert_called_once_with(ENC_PATH, saved)
