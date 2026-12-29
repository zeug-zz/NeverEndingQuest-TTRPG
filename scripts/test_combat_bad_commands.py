# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A mistyped combat command only says so; numbered names resolve exactly."""

import copy
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.combat.commands import FastCommandIO, run_fast_commands_stage
from core.combat.display_tags import display_combatant_names
from core.combat.multi_pc.manager import MultiPCCombatManager
from core.combat.turn import CombatNormalTurnInputs, prepare_combat_normal_turn
from web.extensions.player.projections import _project_combatant

PARTIES = (["Acheron"], ["Acheron", "Merisiel", "Vitreol", "Sable"])
ENEMIES = ("Giant Rat", "Giant Rat_2", "Giant Rat_3")


def _fight(party, enemies=ENEMIES, allies=()):
    creatures = [{"name": n, "type": "player", "status": "alive"} for n in party]
    creatures += [{"name": n, "type": "npc", "status": "alive"} for n in allies]
    creatures += [
        {"name": n, "type": "enemy", "status": "alive", "armorClass": 12,
         "currentHitPoints": 7, "maxHitPoints": 7}
        for n in enemies
    ]
    encounter = {"encounterId": "T-1", "creatures": creatures, "combat_round": 1}
    manager = MultiPCCombatManager()
    manager.initialize_from_party(
        {"partyMembers": list(party), "active_character": party[0]}
    )
    manager.initialize_turn_queue(encounter)
    return manager, encounter


def _io():
    return FastCommandIO(
        emit=MagicMock(), flush=MagicMock(), debug=MagicMock(), warning=MagicMock(),
        save_json=MagicMock(), persist_encounter=MagicMock(return_value=True),
    )


def _turn(manager, encounter, text):
    """Run one typed line through the real command stage with a stubbed model."""
    io = _io()
    history = []
    deps = MagicMock()
    deps.input_phase_gate.return_value = SimpleNamespace(
        clean_input=text, input_actor_name="Acheron", control_action="proceed",
        raw_input=text, pc_phase_started=False,
    )
    deps.fast_command_stage = run_fast_commands_stage
    deps.fast_command_io_factory.return_value = io
    deps.deterministic_command_stage.return_value = SimpleNamespace(
        control_action="proceed", status="ok"
    )
    deps.pc_action_enabled = False
    deps.assemble_context.return_value = SimpleNamespace(
        return_early=True, return_value=None
    )
    state = SimpleNamespace(
        session=MagicMock(), encounter_data=encounter, multi_pc_manager=manager,
        party_tracker_data={}, conversation_history=history, user_input_text=text,
        path_manager=None, npc_templates={}, player_file="", player_info={},
        player_name_display="Acheron", current_hp=1, max_hp=1, fresh_player_data=None,
    )
    result = prepare_combat_normal_turn(
        CombatNormalTurnInputs(state, "T-1", "", "", {}), deps
    )
    shown = " ".join(str(call.args[0]) for call in io.emit.call_args_list)
    return result, deps, io, history, shown


class BadCommandTest(unittest.TestCase):
    def test_bad_commands_say_so_and_nothing_else(self):
        cases = {
            "/att 17": "Usage: /att",
            "/att Giant Rat longsword": "Invalid roll",
            "/dmg": "Usage: /dmg",
            "/dmg 7": "No target selected",
            "/att wolf 17": "Living targets: Giant Rat, Giant Rat 2, Giant Rat 3.",
            "/foo": "Unknown command '/foo'",
            "/init 12": "Unknown command '/init'",
        }
        for party in PARTIES:
            for text, expected in cases.items():
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party)
                    before = copy.deepcopy(encounter)
                    result, deps, io, history, shown = _turn(manager, encounter, text)
                    self.assertEqual(result.control_action, "continue")
                    self.assertIn(expected, shown)
                    self.assertEqual(io.emit.call_count, 1)
                    deps.assemble_context.assert_not_called()
                    deps.deterministic_command_stage.assert_not_called()
                    self.assertEqual((encounter, history), (before, []))
                    io.persist_encounter.assert_not_called()

    def test_ambiguous_roll_asks_which_living_target_without_attacking(self):
        for party in PARTIES:
            for text, name in (("/att rat 2", "rat"), ("/att giant rat 1 longsword", "giant rat")):
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party, (*ENEMIES, "Wolf"))
                    next(c for c in manager._turns.turn_queue if c.name == "Giant Rat_3").status = "dead"
                    before = copy.deepcopy(encounter)
                    result, deps, io, history, shown = _turn(manager, encounter, text)
                    self.assertEqual(result.control_action, "continue")
                    self.assertEqual(
                        shown,
                        "Dungeon Master: [SYSTEM] Which target do you mean? "
                        "Living matches: Giant Rat, Giant Rat 2. "
                        f"Type /att {name} <creature number> <roll> [weapon].",
                    )
                    deps.assemble_context.assert_not_called()
                    io.persist_encounter.assert_not_called()
                    self.assertIsNone(manager.last_target)
                    self.assertEqual(encounter, before)
                    self.assertEqual((history, manager.pc_phase_event_ledger), ([], []))

    def test_one_living_numbered_target_takes_the_number_as_the_roll(self):
        for party in PARTIES:
            for text, outcome in (
                ("/att wolf 4 battleaxe", "Miss. (Rolled 4 vs AC 12)"),
                ("/att wolf 4 14", "Hit!"),
                ("/att wolf 14", "Hit!"),
            ):
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party, ("Wolf", "Wolf_2", "Wolf_3", "Wolf_4"))
                    for combatant in manager._turns.turn_queue:
                        if combatant.name in ("Wolf", "Wolf_2", "Wolf_3"):
                            combatant.status = "dead"
                    self.assertIn(outcome, _turn(manager, encounter, text)[4])
                    self.assertEqual(manager.last_target.name, "Wolf_4")

    def test_unambiguous_rolls_and_explicit_targets(self):
        for party in PARTIES:
            for text, target in (
                ("/att rat 17", "Giant Rat"), ("/att rat 2 14", "Giant Rat_2"),
            ):
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party)
                    self.assertIn("Hit!", _turn(manager, encounter, text)[4])
                    self.assertEqual(manager.last_target.name, target)
        manager, encounter = _fight(PARTIES[0], ("Goblin",))
        self.assertIn("Miss", _turn(manager, encounter, "/att goblin 1")[4])

    def test_player_view_shows_a_space(self):
        shown = _project_combatant(
            {"name": "Giant Rat_2", "type": "enemy", "initiative": 3, "status": "alive"}
        )
        self.assertEqual(shown["name"], "Giant Rat 2")

    def test_numbered_targets(self):
        for party in PARTIES:
            manager, encounter = _fight(party)
            for typed, expected in (
                ("rat", "Giant Rat"), ("rat 1", "Giant Rat"), ("rat 2", "Giant Rat_2"),
                ("giant rat 2", "Giant Rat_2"), ('"Giant Rat_2"', "Giant Rat_2"),
                ('"Giant Rat"', "Giant Rat"), ("giant rat 3", "Giant Rat_3"),
            ):
                with self.subTest(size=len(party), typed=typed):
                    self.assertEqual(
                        manager.find_target(typed, encounter).name, expected
                    )
            self.assertIsNone(manager.find_target("rat 4", encounter))
            next(c for c in manager._turns.turn_queue if c.name == "Giant Rat").status = "dead"
            self.assertEqual(manager.find_target("rat", encounter).name, "Giant Rat_2")
            self.assertIsNone(manager.find_target("rat 1", encounter))

    def test_loose_names_never_guess(self):
        manager, encounter = _fight(
            ["Acheron"], ("Giant Rat", "Dire Rat", "Goblin"), allies=("Goblin Scout",)
        )
        self.assertIsNone(manager.find_target("rat", encounter))
        self.assertEqual(manager.find_target("dire rat", encounter).name, "Dire Rat")
        self.assertEqual(manager.find_target("goblin", encounter).name, "Goblin")
        self.assertEqual(manager.find_target("gob", encounter).name, "Goblin")

    def test_hit_line_shows_a_space_and_stores_the_id(self):
        manager, encounter = _fight(PARTIES[0])
        _, _, _, _, shown = _turn(manager, encounter, "/att rat 2 17 longsword")
        self.assertIn("Hit!", shown)
        self.assertEqual(manager.last_target.name, "Giant Rat_2")
        _, _, _, history, shown = _turn(manager, encounter, "/dmg 9")
        self.assertNotIn("Rat_2", shown)
        self.assertIn("Giant Rat 2", shown)
        self.assertIn("Giant Rat_2", history[-1]["content"])
        self.assertEqual(display_combatant_names("save_2 AE06_1"), "save_2 AE06_1")

    def test_end_clears_a_stale_enemy_batch_marker(self):
        for party in PARTIES:
            manager, encounter = _fight(party)
            encounter["openingEnemyBatchPending"] = True
            result, _, io, history, _ = _turn(manager, encounter, "/end")
            self.assertEqual(result.control_action, "return")
            self.assertFalse(encounter["openingEnemyBatchPending"])
            io.persist_encounter.assert_called_once_with("T-1", encounter)


if __name__ == "__main__":
    unittest.main()
