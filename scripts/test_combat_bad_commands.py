# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A mistyped combat command only says so; numbered names resolve exactly."""

import copy
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.combat.commands import FastCommandIO, run_fast_commands_stage
from core.combat.display_tags import display_combatant_names
from core.combat.multi_pc import manager as manager_module
from core.combat.multi_pc.manager import MultiPCCombatManager
from core.combat.turn import CombatNormalTurnInputs, prepare_combat_normal_turn, run_input_phase_gate
from utils.host_input import PlayerLine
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


def _turn(manager, encounter, text, *, parse_natural=False):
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
    deps.pc_action_enabled = parse_natural
    deps.enhance_inventory_context.return_value.user_input_text = text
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
    def test_remote_named_speaker_does_not_switch_the_combat_actor(self):
        for party in PARTIES:
            for remains_in_party in (True, False):
                with self.subTest(size=len(party), remains_in_party=remains_in_party):
                    manager, encounter = _fight(party)
                    pending_speaker = party[-1]
                    manager.set_current_pc(party[0])
                    roster = party if remains_in_party else party[:-1]
                    history = []
                    with (
                        patch("core.combat.turn.last_player_line",
                              return_value=PlayerLine("Move north", pending_speaker)),
                        patch("core.combat.turn.get_party_tracker", return_value={"partyMembers": roster}),
                        patch("core.combat.turn.commit_active_character") as write_focus,
                    ):
                        result = run_input_phase_gate(
                            "[Display name]: Move north", encounter_data=encounter,
                            multi_pc_manager=manager, party_tracker_data={"partyMembers": party},
                            json_file_path="", conversation_history=history,
                            conversation_history_file="", io=_io(), initiative_gate=MagicMock(),
                        )
                    self.assertEqual(result.control_action, "proceed" if remains_in_party else "continue")
                    self.assertEqual(result.input_actor_name, pending_speaker)
                    self.assertEqual(result.clean_input, "Move north")
                    self.assertEqual((manager.current_pc_name, manager.combat_phase), (party[0], "PC_PHASE"))
                    self.assertEqual(history, [])
                    write_focus.assert_not_called()

    def test_facilitator_dispatch_requires_trusted_origin(self):
        for player_origin in (True, False):
            with self.subTest(player_origin=player_origin):
                io = _io()
                history = []
                initiative = MagicMock()
                with (
                    patch("core.combat.turn.last_player_line",
                          return_value=PlayerLine("Move north", "Acheron") if player_origin else None),
                    patch("core.combat.turn.get_party_tracker", return_value={"partyMembers": ["Acheron"]}),
                    patch("core.combat.turn.is_facilitator_command", return_value=True),
                    patch("core.combat.turn.handle_pronouns", return_value="Synthetic host response") as dispatch,
                ):
                    result = run_input_phase_gate(
                        "Move north", encounter_data={}, multi_pc_manager=None,
                        party_tracker_data={}, json_file_path="", conversation_history=history,
                        conversation_history_file="", io=io, initiative_gate=initiative,
                    )
                self.assertEqual(result.control_action, "continue")
                self.assertEqual(history, [])
                initiative.assert_not_called()
                if player_origin:
                    dispatch.assert_not_called()
                    io.emit.assert_not_called()
                else:
                    dispatch.assert_called_once_with("Move north")
                    io.emit.assert_called_once_with("Dungeon Master: Synthetic host response")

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
                    sheet = {"equipment": [
                        {"item_name": "Battleaxe", "item_type": "weapon", "quantity": 1}
                    ]}
                    with patch.object(manager_module, "get_character_state", return_value=sheet):
                        self.assertIn(outcome, _turn(manager, encounter, text)[4])
                    self.assertEqual(manager.last_target.name, "Wolf_4")

    def test_bare_wolf_asks_which_even_when_roll_is_not_a_creature_number(self):
        for party in PARTIES:
            for text in ("/att wolf 4 battleaxe", "/att wolf 17"):
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party, ("Wolf", "Wolf_2", "Wolf_3"))
                    before = copy.deepcopy(encounter)
                    with patch.object(manager_module, "get_character_state") as load:
                        result, deps, io, history, shown = _turn(manager, encounter, text)
                    load.assert_not_called()
                    self.assertEqual(result.control_action, "continue")
                    self.assertIn("Which target do you mean? Living matches: Wolf, Wolf 2, Wolf 3.", shown)
                    self.assertEqual(io.emit.call_count, 1)
                    deps.assemble_context.assert_not_called()
                    io.persist_encounter.assert_not_called()
                    self.assertIsNone(manager.last_target)
                    self.assertEqual((encounter, history, manager.pc_phase_event_ledger), (before, [], []))

    def test_missing_weapon_names_only_carried_weapons_and_spends_nothing(self):
        sheet = {
            "equipment": [
                {"item_name": "Longsword", "item_type": "weapon", "quantity": 1},
                {"item_name": "Shortbow", "item_type": "weapon", "quantity": 1},
                {"item_name": "Battleaxe", "item_type": "weapon", "quantity": 0},
                {"item_name": "Rope", "item_type": "equipment", "quantity": 1},
            ],
            "attacksAndSpellcasting": [{"name": "Battleaxe", "type": "melee"}],
        }
        for party in PARTIES:
            with self.subTest(size=len(party)):
                manager, encounter = _fight(party)
                before = copy.deepcopy(encounter)
                with patch.object(manager_module, "get_character_state", return_value=sheet) as load:
                    result, deps, io, history, shown = _turn(manager, encounter, "/att rat 2 4 battleaxe")
                self.assertEqual(load.call_args.args[0], party[0])
                self.assertEqual(result.control_action, "continue")
                self.assertEqual(
                    shown, "Dungeon Master: You don't have a weapon named battleaxe. "
                    "You're carrying Longsword, Shortbow.",
                )
                self.assertEqual(io.emit.call_count, 1)
                deps.assemble_context.assert_not_called()
                io.persist_encounter.assert_not_called()
                self.assertIsNone(manager.last_target)
                self.assertEqual((encounter, history, manager.pc_phase_event_ledger), (before, [], []))

    def test_attack_accepts_carried_weapon_aliases_and_sheet_attacks(self):
        sheet = {
            "equipment": [
                {"item_name": name, "item_type": "weapon", "quantity": 1}
                for name in ("Light Crossbow", "Greatsword", "Quarterstaff", "Longbow +1", "Handaxe")
            ],
            "spellcasting": {"spells": {"cantrips": ["Fire Bolt"], "level1": ["Magic Missile"]}},
            "attacksAndSpellcasting": [
                {"name": "Ray of Frost", "type": "spell"},
                *({"name": name, "type": "melee"} for name in ("Claws", "Bite", "Unarmed", "Punch", "Kick")),
            ],
        }
        choices = (
            "Greatsword", "crossbow", "sword", "staff", "bow", "longbow", "light-crossbow",
            "hand axe", "hand-axes", "quarter staff", "quarterstaves", "firebolt",
            "magicmissile", "rayoffrost", "claws", "bite", "unarmed", "punch", "kick",
        )
        for party in PARTIES:
            for choice in choices:
                with self.subTest(size=len(party), choice=choice):
                    manager, encounter = _fight(party, ("Wolf",))
                    with patch.object(manager_module, "get_character_state", return_value=sheet):
                        _, _, _, _, shown = _turn(manager, encounter, f"/att wolf 18 {choice}")
                    self.assertIn("Hit!", shown)
                    self.assertEqual(manager.pc_phase_event_ledger[0]["kind"], "attack_hit_pending_damage")

    def test_attack_is_not_blocked_when_sheet_cannot_be_read(self):
        for party in PARTIES:
            with self.subTest(size=len(party)):
                manager, encounter = _fight(party, ("Wolf",))
                with patch.object(manager_module, "get_character_state", return_value=None):
                    _, _, _, _, shown = _turn(manager, encounter, "/att wolf 18 crossbow")
                self.assertIn("Hit!", shown)

    def test_withdrawal_reaches_narrator_and_movement_only_describes_movement(self):
        for party in PARTIES:
            for text in ("I leave the fight and run after Vitreol", "we all pull back", "everyone run",
                         "move behind the pillar"):
                with self.subTest(size=len(party), text=text):
                    manager, encounter = _fight(party)
                    self.assertEqual(manager.combat_phase, "PC_PHASE")
                    result, deps, io, _, _ = _turn(manager, encounter, text, parse_natural=True)
                    if text.startswith("move"):
                        self.assertEqual(result.control_action, "continue")
                        deps.assemble_context.assert_not_called()
                        deps.emit.assert_called_once()
                        self.assertIn("behind the pillar", deps.emit.call_args.args[0])
                    else:
                        deps.assemble_context.assert_called_once()
                        self.assertEqual(deps.assemble_context.call_args.args[0].user_input_text, text)
                        deps.emit.assert_not_called()
                        self.assertFalse(manager.pc_phase_event_ledger)
                    io.persist_encounter.assert_not_called()

    def test_unambiguous_rolls_and_explicit_targets(self):
        for party in PARTIES:
            for text, target in (
                ("/att rat 1 17", "Giant Rat"), ("/att rat 2 14", "Giant Rat_2"),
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
        sheet = {"equipment": [{"item_name": "Longsword", "item_type": "weapon", "quantity": 1}]}
        with patch.object(manager_module, "get_character_state", return_value=sheet):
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
