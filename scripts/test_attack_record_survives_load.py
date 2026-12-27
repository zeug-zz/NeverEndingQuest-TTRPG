# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free regression for the round-local companion finishing-blow rule."""

import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.combat import combat_manager
from core.combat.commands import FastCommandIO, run_fast_commands_stage
from core.combat.enemy_turn import build_enemy_prompt
from core.combat.multi_pc.manager import MultiPCCombatManager
from core.combat.multi_pc.state import PCCombatState
from core.combat.turn_commit import TurnCommitError
from core.combat.turn_recovery import capture_turn_state, restore_turn_state
from utils.encoding_utils import safe_json_load
from utils.file_operations import safe_write_json


class AttackRecordSurvivesLoadTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory(dir="tmp"))
        self.path = str(Path(scratch) / "encounter_fixture.json")
        self.history_path = str(Path(scratch) / "history.json")
        self.paths = SimpleNamespace(
            get_encounter_path_from_id=lambda _: self.path,
            get_character_path=lambda name: str(Path(scratch) / f"{name}.json"),
        )
        self.enterContext(patch("utils.pc_manager.get_character_state", return_value=None))
        self.enterContext(patch("utils.player_host_publication.submit_player_host_change"))
        self.enterContext(patch.object(combat_manager, "trace_enabled", return_value=False))

    def encounter(self, pcs):
        encounter = {
            "encounterId": "fixture",
            "combat_round": 1,
            "creatures": [
                {"name": f"Hero{i}", "type": "player", "currentHitPoints": 20,
                 "maxHitPoints": 20, "armorClass": 15} for i in range(pcs)
            ] + [
                {"name": "Bandit", "type": "enemy", "currentHitPoints": 10,
                 "maxHitPoints": 10, "armorClass": 13},
                {"name": "Scout", "type": "npc", "currentHitPoints": 10,
                 "maxHitPoints": 10, "armorClass": 13},
            ],
        }
        self.assertTrue(safe_write_json(self.path, encounter))
        return encounter

    def manager(self, encounter):
        manager = MultiPCCombatManager()
        for row in encounter["creatures"]:
            if row["type"] == "player":
                name = row["name"]
                manager.pc_states[name] = PCCombatState(
                    character_name=name, current_hp=20, max_hp=20)
        manager.initialize_turn_queue(encounter)
        manager.sync_round_from_encounter(encounter)
        self.assertEqual("PC_PHASE", manager.combat_phase)
        self.assertTrue(manager.set_current_pc("Hero0"))
        self.assertEqual([], manager.pc_phase_event_ledger)
        return manager

    def assert_prompt(self, encounter, restricted, manager=None):
        manager = manager or self.manager(encounter)
        manager.force_end_pc_phase()
        prompt = build_enemy_prompt(encounter, {}, manager, [])
        self.assertIn(
            "The finishing blow belongs to the players" if restricted
            else "Companions MAY finish foes", prompt)

    def commit(self, encounter, manager):
        with patch.object(combat_manager, "get_combat_manager", return_value=manager):
            return combat_manager._commit_normal_combat_turn(
                "fixture", str(uuid4()), encounter, {}, self.paths)

    def command(self, text, encounter, manager):
        io = FastCommandIO(
            emit=lambda _: None, flush=lambda: None,
            debug=lambda *a, **kw: None, warning=lambda *a, **kw: None,
            save_json=safe_write_json,
            persist_encounter=lambda _, data: safe_write_json(self.path, data),
        )
        run_fast_commands_stage(
            cmd=text.lower(), clean_input=text, user_input_text=text,
            input_actor_name="Hero0", multi_pc_manager=manager, encounter_data=encounter,
            encounter_id="fixture", party_tracker_data={}, active_encounter_id="fixture",
            conversation_history=[], conversation_history_file=self.history_path, io=io,
        )

    def assert_survives_load_for_one_round(self):
        self.assert_prompt(safe_json_load(self.path), restricted=True)
        following = safe_json_load(self.path)
        following["combat_round"] += 1
        self.assertTrue(safe_write_json(self.path, following))
        self.assert_prompt(safe_json_load(self.path), restricted=False)

    def test_model_hit_is_in_the_receipt_bearing_write(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                encounter = self.encounter(pcs)
                self.assert_prompt(encounter, restricted=False)
                manager = self.manager(encounter)
                encounter["creatures"][-2]["currentHitPoints"] -= 3
                result = self.commit(encounter, manager)
                self.assertEqual(1, result.write_count)
                self.assertEqual(result.encounter_data, safe_json_load(self.path))
                self.assert_survives_load_for_one_round()

    def test_command_miss_survives_a_stale_turn_projection(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                encounter = self.encounter(pcs)
                stale = copy.deepcopy(encounter)
                manager = self.manager(encounter)
                self.command("/att Bandit 2", encounter, manager)
                self.assert_prompt(safe_json_load(self.path), restricted=True)
                self.commit(stale, manager)
                self.assert_survives_load_for_one_round()

    def test_dmg_counts_with_a_selected_target_but_no_prior_attack(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                encounter = self.encounter(pcs)
                manager = self.manager(encounter)
                manager.last_target = manager.find_target("Bandit", encounter)
                self.command("/dmg 3", encounter, manager)
                self.assertEqual(7, safe_json_load(self.path)["creatures"][-2]["currentHitPoints"])
                self.assert_survives_load_for_one_round()

    def test_failed_model_commit_leaves_no_attack_evidence(self):
        encounter = self.encounter(1)
        manager = self.manager(encounter)
        encounter["creatures"][-2]["currentHitPoints"] -= 3
        with patch.object(combat_manager, "safe_write_json", return_value=False):
            with self.assertRaises(TurnCommitError):
                self.commit(encounter, manager)
        self.assertEqual([], manager.pc_phase_event_ledger)
        self.assert_prompt(safe_json_load(self.path), restricted=False)

    def test_rollback_restores_disk_and_ledger_with_or_without_an_earlier_attack(self):
        for earlier_attack in (False, True):
            with self.subTest(earlier_attack=earlier_attack):
                encounter = self.encounter(1)
                manager = self.manager(encounter)
                if earlier_attack:
                    self.command("/att Bandit 2", encounter, manager)
                snapshot = capture_turn_state(self.path, self.paths, [], manager)
                self.command("/att Bandit 3", encounter, manager)
                self.assert_prompt(safe_json_load(self.path), restricted=True)
                restore_turn_state(snapshot, self.history_path, manager)
                restored = safe_json_load(self.path)
                self.assert_prompt(restored, restricted=earlier_attack, manager=manager)
                self.assert_prompt(restored, restricted=earlier_attack)


if __name__ == "__main__":
    unittest.main()
