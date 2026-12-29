# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free parity tests for combat narration ownership."""

import ast
import builtins
import hashlib
import os
import pathlib
import socket
import unittest
from collections import OrderedDict
from unittest import mock

from core.combat import narration
from core.combat.multi_pc import manager as multi_pc_manager
from utils import combat_pc_action_parser as parser


FLAT_OR_FALSE = (
    r"\b(?:its|he|his|she|her|they|their|bloodied|finds the mark|out of the fight|"
    r"fight is over|telling|cleanly|decisive|blood|fur|bone|armou?r|dead|dies|killed)\b"
)


class ForbiddenSideEffect(BaseException):
    """Fatal guard used to catch writes or network activity in these tests."""


def _forbidden(*args, **kwargs):
    raise ForbiddenSideEffect("unexpected test side effect")


def _guarded_open(path, mode="r", *args, **kwargs):
    if any(flag in mode for flag in "wax+"):
        return _forbidden(path, mode, *args, **kwargs)
    return _real_open(path, mode, *args, **kwargs)


_real_open = builtins.open


class TestCombatNarrationParity(unittest.TestCase):
    def setUp(self):
        self._guards = [
            mock.patch.object(builtins, "open", side_effect=_guarded_open),
            mock.patch.object(os, "open", side_effect=_forbidden),
            mock.patch.object(os, "remove", side_effect=_forbidden),
            mock.patch.object(os, "rename", side_effect=_forbidden),
            mock.patch.object(os, "replace", side_effect=_forbidden),
            mock.patch.object(os, "mkdir", side_effect=_forbidden),
            mock.patch.object(os, "makedirs", side_effect=_forbidden),
            mock.patch.object(pathlib.Path, "write_text", side_effect=_forbidden),
            mock.patch.object(pathlib.Path, "write_bytes", side_effect=_forbidden),
            mock.patch.object(pathlib.Path, "unlink", side_effect=_forbidden),
            mock.patch.object(pathlib.Path, "mkdir", side_effect=_forbidden),
            mock.patch.object(pathlib.Path, "touch", side_effect=_forbidden),
            mock.patch.object(socket, "socket", side_effect=_forbidden),
        ]
        for guard in self._guards:
            guard.start()

    def tearDown(self):
        for guard in reversed(self._guards):
            guard.stop()

    def test_shared_selector_preserves_legacy_seed_and_order_contract(self):
        templates = ["first", "second", "third"]
        seed_parts = [None, 0, False, "\u00e9"]
        seed = "|".join(str(part or "") for part in seed_parts)
        old_index = hashlib.sha1(seed.encode("utf-8")).digest()[0] % len(templates)
        self.assertEqual(narration.select_deterministic_template(seed_parts, templates),
                         templates[old_index])
        self.assertEqual(narration.select_deterministic_template([], []), "")
        empty_seed_index = hashlib.sha1(b"").digest()[0] % len(templates)
        self.assertEqual(narration.select_deterministic_template([], templates), templates[empty_seed_index])

    def _fight(self, size):
        names = ["Alder", "Briar", "Cinder", "Dawn"][:size]
        encounter = {
            "encounterId": f"fight-line-party-{size}",
            "creatures": [
                {"name": name.lower(), "type": "player", "currentHitPoints": 20}
                for name in names
            ] + [{
                "name": "Wolf_4", "monsterType": "Wolf", "type": "enemy",
                "armorClass": 15, "currentHitPoints": 20, "maxHitPoints": 20,
                "status": "alive",
            }],
        }
        manager = multi_pc_manager.MultiPCCombatManager()
        manager._state.pc_states.update({
            name: multi_pc_manager.PCCombatState(name, current_hp=20, max_hp=20) for name in names
        })
        manager.initialize_turn_queue(encounter)
        return encounter, {"partyMembers": names}, manager

    def test_solo_slash_and_natural_language_share_the_miss_rotation(self):
        encounter, party, manager = self._fight(1)
        sheet = {
            "name": "Alder",
            "equipment": [{"item_name": "Longbow", "item_type": "weapon", "quantity": 1}],
            "attacksAndSpellcasting": [{"name": "Longbow", "type": "ranged"}],
        }
        lines = []
        with (
            mock.patch.object(narration, "safe_read_json", return_value=sheet),
            mock.patch.object(multi_pc_manager, "get_character_state", return_value=sheet),
        ):
            for _ in range(3):
                feedback, spoken, log, handled = manager.handle_combat_command(
                    "/att wolf_4 9 longbow", encounter, "alder"
                )
                self.assertTrue(handled)
                self.assertIn("Miss. (Rolled 9 vs AC 15)", feedback)
                parsed = parser.parse_pc_phase_action(
                    "attack Wolf_4 roll 9 with longbow", encounter, party, "alder"
                )
                self.assertEqual(parsed["log_msg"], log)
                lines.extend((spoken, parsed["spoken_narration"]))
            _, next_line, _, _ = manager.handle_combat_command(
                "/att wolf_4 9 longbow", encounter, "alder"
            )
        self.assertEqual(len(set(lines)), 6)
        self.assertIn(next_line, lines)
        for line in lines:
            self.assertRegex(line, r"\barrow\b")
            self.assertIn("Alder", line)
            self.assertIn("the fourth wolf", line.lower())
            self.assertNotRegex(line, r"\b(?:its|he|she|they)\b")

    def test_four_pc_weapon_context_does_not_follow_the_active_tab(self):
        encounter, party, manager = self._fight(4)
        sheets = {
            "alder": {
                "name": "Alder",
                "equipment": [{"item_name": "Longbow", "item_type": "weapon", "quantity": 1}],
                "attacksAndSpellcasting": [{"name": "Longbow", "type": "ranged"}],
            },
            "briar": {"name": "Briar", "attacksAndSpellcasting": [{"name": "Dagger", "type": "ranged"}]},
            "cinder": {"name": "Cinder", "attacksAndSpellcasting": [{"name": "Fire Bolt", "type": "spell"}]},
            "dawn": {"name": "Dawn"},
        }
        with (
            mock.patch.object(
                narration, "safe_read_json", side_effect=lambda path: sheets.get(pathlib.Path(path).stem)
            ),
            mock.patch.object(
                multi_pc_manager, "get_character_state", side_effect=lambda name, **_: sheets.get(name)
            ),
        ):
            manager.handle_combat_command("/att wolf_4 18 longbow", encounter, "alder")
            _, spoken, _, _ = manager.handle_combat_command("/dmg 1", encounter, "briar")
            self.assertIn("Briar", spoken)
            self.assertNotIn("arrow", spoken)
            _, spoken, _, _ = manager.handle_combat_command("/dmg 1", encounter, "alder")
            self.assertIn("arrow", spoken)
            parsed = parser.parse_pc_phase_action(
                "attack Wolf_4 roll 18 with dagger", encounter, party, "briar"
            )
            self.assertTrue(parser.apply_pc_phase_parse_result(parsed, manager, encounter, None, "briar"))
            _, spoken, _, _ = manager.handle_combat_command("/dmg 9", encounter, "briar")
            self.assertRegex(spoken, r"\b(?:throw|hurls|weapon)\b")
            _, spoken, _, _ = manager.handle_combat_command(
                "/att wolf_4 9 fire bolt", encounter, "cinder"
            )
            self.assertRegex(spoken, r"\b(?:spell|magic|power|[Ll]ight)\b")
            self.assertNotRegex(spoken, r"\b(?:arrow|bolt)\b")
            _, spoken, _, _ = manager.handle_combat_command("/att wolf_4 9", encounter, "dawn")
            self.assertIn("Dawn", spoken)
            self.assertNotRegex(spoken, r"\b(?:throw|arrow|spell|blade)\b")

    def test_all_kinds_cycle_six_distinct_safe_lines_per_outcome(self):
        weapons = {
            "Longbow": "arrow", "Heavy Crossbow": "bolt", "Javelin": "throw|hurls|weapon",
            "Greatsword": "blade|cut|steel|edge", "Warhammer": "blow|swing|weapon|thump|hammers|impact",
            "Eldritch Blast": "spell|magic|power|light|shudder", "Unarmed Strike": "blow|strike|lashes",
            None: "attack|actor|rush|connects|misses|reeling|stop|meet|alder",
        }
        for weapon, terms in weapons.items():
            for outcome, args in {
                "miss": {"missed": True}, "hit": {"hp_after": 14},
                "bloodied": {"hp_after": 8}, "last": {"hp_after": 0},
            }.items():
                with self.subTest(weapon=weapon, outcome=outcome):
                    lines = [
                        narration.render_attack_line(
                            f"test-{weapon}-{outcome}", "Alder", "Lord Voss", weapon,
                            hp_before=20, max_hp=20, **args,
                        )
                        for _ in range(7)
                    ]
                    self.assertEqual(len(set(lines[:6])), 6)
                    self.assertEqual(lines[0], lines[-1])
                    for line in lines:
                        self.assertIn("Alder", line)
                        self.assertIn("Lord Voss", line)
                        self.assertRegex(line.lower(), rf"\b(?:{terms})")
                        self.assertNotRegex(line.lower(), FLAT_OR_FALSE)
                        self.assertNotRegex(line.lower(), r"\b(?:a arrow|a bolt|an bolt)\b")
                        self.assertIs(line.isascii(), True)

    def test_each_cell_has_six_lines_with_varied_openings(self):
        for kind, outcomes in narration._ATTACK_LINES.items():
            for outcome, lines in outcomes.items():
                with self.subTest(kind=kind, outcome=outcome):
                    self.assertEqual(len(set(lines)), 6)
                    openings = [line.split()[0].replace("'s", "") for line in lines]
                    self.assertLessEqual(max(map(openings.count, openings)), 2)
                    for line in lines:
                        self.assertNotRegex(line.lower(), FLAT_OR_FALSE)

    def test_every_sentence_starts_with_a_capital_for_a_common_monster(self):
        for _ in range(6):
            line = narration.render_attack_line(
                "capitals", "Alder", "the wolf", "longbow", hp_before=5, hp_after=0, max_hp=5,
            )
            self.assertNotRegex(line, r"(?:^|\. )[a-z]")

    def test_encounter_id_varies_the_first_line_and_reproduces_it_in_fresh_state(self):
        def starting_lines():
            with mock.patch.object(narration, "_FIGHT_COUNTS", OrderedDict()):
                return [
                    narration.render_attack_line(
                        f"opening-{number}", "Alder", "Lord Voss", "longbow", missed=True
                    )
                    for number in range(12)
                ]

        first = starting_lines()
        self.assertGreater(len(set(first)), 1)
        self.assertEqual(starting_lines(), first)

    def test_common_monster_ordinals_preserve_multiword_names_and_possessives(self):
        for name, monster_type, expected in (
            ("Wolf", "Wolf", "the wolf"),
            ("Wolf_1", "Wolf", "the first wolf"),
            ("Wolf_4", "Wolf", "the fourth wolf"),
            ("Wolf_20", "Wolf", "the twentieth wolf"),
            ("Wolf_21", "Wolf", "the wolf 21"),
            ("Corrupted Cave Fisher", "Corrupted Cave Fisher", "the corrupted cave fisher"),
            ("Corrupted Cave Fisher_12", "Corrupted Cave Fisher", "the twelfth corrupted cave fisher"),
            ("Lord Voss", "Knight", "Lord Voss"),
        ):
            with self.subTest(name=name):
                self.assertEqual(narration.combatant_display_name(name, "enemy", monster_type), expected)
        wolf = narration.combatant_display_name("Wolf_4", "enemy", "Wolf")
        self.assertTrue(narration.render_attack_line(None, wolf, "Alder", "longbow", missed=True)
                        .startswith("The fourth wolf's arrow"))

    def test_parser_magic_missile_healing_and_movement_narration_parity(self):
        encounter = {
            "creatures": [
                {"name": "Goblin", "type": "enemy", "armorClass": 15,
                 "currentHitPoints": 7, "maxHitPoints": 7, "status": "alive"},
                {"name": "Merisiel", "type": "player", "armorClass": 14,
                 "currentHitPoints": 6, "maxHitPoints": 20, "status": "alive"},
            ]
        }
        party = {"partyMembers": ["Acheron", "Merisiel"], "active_character": "Acheron"}
        casting_state = {"spellcasting": {"spellSlots": {"level1": {"current": 1, "max": 1}}}}
        with mock.patch.object(parser, "get_character_state", return_value=casting_state):
            missile = parser.parse_pc_phase_action(
                "Magic Missile, 5 to Goblin", encounter, party, "Acheron"
            )
            healing = parser.parse_pc_phase_action(
                "heal Merisiel for 8", encounter, party, "Acheron"
            )
            movement = parser.parse_pc_phase_action(
                "move north", encounter, party, "Acheron"
            )
        self.assertRegex(missile["spoken_narration"], r"Acheron.*spell.*Goblin")
        self.assertEqual(
            healing["spoken_narration"],
            "Dungeon Master: A warm radiance flows from Acheron into Merisiel, mending injuries.",
        )
        self.assertEqual(movement["spoken_narration"], "Dungeon Master: Acheron move north.")

    def test_publication_emits_legacy_line_then_flushes(self):
        events = []
        narration.publish_combat_narration(
            "The line is unchanged.",
            emit=lambda text: events.append(("emit", text)),
            flush=lambda: events.append(("flush", None)),
        )
        self.assertEqual(events, [
            ("emit", "Dungeon Master: The line is unchanged."),
            ("flush", None),
        ])

    def test_committed_publication_correlates_privately_without_payload_change(self):
        events = []
        observations = []
        applied_id = "sha256:" + "a" * 64
        with mock.patch(
            "utils.combat_latency_trace.trace_combat_observation",
            side_effect=lambda name, **fields: observations.append((name, fields)),
        ):
            published_id = narration.publish_combat_narration(
                "The line is unchanged.",
                applied_id=applied_id,
                emit=lambda text: events.append(("emit", text)),
                flush=lambda: events.append(("flush", None)),
            )

        self.assertEqual(published_id, applied_id)
        self.assertEqual(events, [
            ("emit", "Dungeon Master: The line is unchanged."),
            ("flush", None),
        ])
        self.assertEqual(observations, [(
            "combat_turn_success_publication", {"applied_id": applied_id},
        )])

    def test_owner_publishes_correlated_narration_after_commit_and_sync(self):
        source = pathlib.Path("core/combat/combat_manager.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        owner = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_run_combat_simulation_internal"
        )
        loops = [
            node for node in ast.walk(owner)
            if isinstance(node, ast.While)
            and isinstance(node.test, ast.Constant)
            and node.test.value is True
            and any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "run_combat_provider_retry_stage"
                for call in ast.walk(node)
            )
        ]
        self.assertEqual(len(loops), 1, "identify exactly one normal turn loop by its retry-stage call")
        normal_loop = loops[0]
        calls_by_name = {}
        for node in ast.walk(normal_loop):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                calls_by_name.setdefault(node.func.id, []).append(node)

        expected_calls = (
            "run_combat_provider_retry_stage",
            "process_combat_action_batch",
            "stage_combat_turn_snapshot",
            "_commit_normal_combat_turn",
            "sync_committed_combat_turn",
            "publish_combat_narration",
        )
        for name in expected_calls:
            self.assertEqual(len(calls_by_name.get(name, [])), 1, f"normal turn must call {name} once")

        retry_call = calls_by_name["run_combat_provider_retry_stage"][0]
        round_call = calls_by_name["stage_combat_turn_snapshot"][0]
        publish_call = calls_by_name["publish_combat_narration"][0]
        batch_call = calls_by_name["process_combat_action_batch"][0]
        consolidated_call = calls_by_name["_commit_normal_combat_turn"][0]
        self.assertTrue(publish_call.args and isinstance(publish_call.args[0], ast.Name))
        self.assertEqual(publish_call.args[0].id, "narration")
        keywords = {item.arg: item.value for item in publish_call.keywords}
        self.assertIsInstance(keywords.get("emit"), ast.Name)
        self.assertEqual(keywords["emit"].id, "print")
        self.assertEqual(ast.unparse(keywords["flush"]), "sys.stdout.flush")
        self.assertEqual(ast.unparse(keywords["applied_id"]), "turn_commit.applied_id")

        ordered_lines = [
            retry_call.lineno,
            batch_call.lineno,
            round_call.lineno,
            consolidated_call.lineno,
            calls_by_name["sync_committed_combat_turn"][0].lineno,
            publish_call.lineno,
        ]
        self.assertEqual(ordered_lines, sorted(ordered_lines))
        self.assertNotIn("def publish_final_narration", source)


if __name__ == "__main__":
    unittest.main()
