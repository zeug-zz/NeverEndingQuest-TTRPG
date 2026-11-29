# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free behavior tests for party-size gate retirement."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import logging
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


TMP_ROOT = Path("tmp/single_runtime_party_size_gates")


def _character_data(name: str) -> dict:
    return {
        "name": name,
        "hitPoints": 18,
        "maxHitPoints": 18,
        "armorClass": 15,
        "status": "alive",
        "condition_affected": [],
    }


class SingleRuntimePartySizeGateTests(unittest.TestCase):
    def _temporary_directory(self) -> tempfile.TemporaryDirectory:
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(
            prefix="case_", dir=str(TMP_ROOT)
        )
        self.addCleanup(temporary.cleanup)
        return temporary

    def test_action_ownership_and_npc_filter_apply_to_one_and_four_pcs(self) -> None:
        logging.basicConfig(stream=io.StringIO())
        from utils import pc_manager

        web_interface_stub = types.ModuleType("web.web_interface")
        web_interface_stub.socketio = None
        with patch.dict(sys.modules, {"web.web_interface": web_interface_stub}):
            action_handler = importlib.import_module("core.ai.action_handler")

        party_shapes = (
            (["Acheron"], ["ACHERON", "Town Guard"]),
            (
                ["Acheron", "Merisiel", "Kira", "Vitreol"],
                ["ACHERON", "Merisiel", "KIRA", "Vitreol", "Town Guard"],
            ),
        )
        for party_names, npc_names in party_shapes:
            with self.subTest(party_size=len(party_names)):
                party_tracker = {
                    "partyMembers": [{"name": name} for name in party_names],
                    "worldConditions": {
                        "activeCombatEncounter": "active-encounter"
                    },
                }
                action = {
                    "action": "createEncounter",
                    "parameters": {"npcs": list(npc_names), "monsters": []},
                }
                with (
                    patch.object(
                        pc_manager, "should_use_abstraction_layer", return_value=False
                    ),
                    patch.object(
                        action_handler,
                        "evaluate_scene_entity_encounter_resolution",
                        return_value={"status": "no_scene_entities"},
                    ),
                    patch.object(action_handler, "MULTI_PC_COMBAT_AVAILABLE", True),
                    patch.object(action_handler, "debug"),
                    patch.object(action_handler, "info"),
                    patch.object(action_handler, "warning"),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    result = action_handler.process_action(
                        action, party_tracker, {}, []
                    )

                self.assertEqual(result["status"], "error")
                self.assertIn("Combat is already active", result["error_message"])
                self.assertEqual(action["parameters"]["npcs"], ["Town Guard"])

    def test_combat_builder_hydrates_each_party_pc_once_for_both_sizes(self) -> None:
        logging.basicConfig(stream=io.StringIO())
        from core.generators import combat_builder
        from utils.character_identity import normalize_character_name

        all_names = ["Acheron", "Merisiel", "Kira", "Vitreol"]
        character_data = {
            normalize_character_name(name): _character_data(name)
            for name in all_names
        }
        monster_resolution = {
            "monster_data": {"name": "Goblin", "hitPoints": 7, "armorClass": 12},
            "canonical_monster_type": "Goblin",
            "display_name": "Goblin",
        }

        class Paths:
            def get_character_path(self, name: str) -> str:
                return name

        def load_character(name: str):
            return character_data.get(normalize_character_name(str(name)))

        for party_names in (all_names[:1], all_names):
            with self.subTest(party_size=len(party_names)):
                party_tracker = {
                    "module": "Test Module",
                    "partyMembers": [
                        {"name": name}
                        for name in party_names + [party_names[0].upper()]
                    ],
                }
                with (
                    patch.object(
                        combat_builder, "get_current_location", return_value="CA01"
                    ),
                    patch.object(
                        combat_builder, "get_next_encounter_number", return_value=1
                    ),
                    patch.object(
                        combat_builder, "ModulePathManager", return_value=Paths()
                    ),
                    patch.object(combat_builder, "backup_player_file"),
                    patch.object(combat_builder, "load_json", side_effect=load_character),
                    patch.object(
                        combat_builder,
                        "load_or_create_monster",
                        return_value=monster_resolution,
                    ),
                    patch.object(combat_builder.logging, "debug"),
                    patch(
                        "utils.encoding_utils.safe_json_load",
                        return_value=party_tracker,
                    ),
                    patch.object(combat_builder.random, "randint", return_value=10),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    encounter = combat_builder.generate_encounter(
                        {"player": party_names[0].upper(), "monsters": ["Goblin"]}
                    )

                self.assertIsNotNone(encounter)
                players = [
                    creature
                    for creature in encounter["creatures"]
                    if creature.get("type") == "player"
                ]
                self.assertEqual(
                    [normalize_character_name(row["name"]) for row in players],
                    [normalize_character_name(name) for name in party_names],
                )
                self.assertEqual(len(players), len(party_names))
                self.assertTrue(
                    all(row.get("type") == "player" for row in players)
                )
                self.assertTrue(
                    any(row.get("type") == "enemy" for row in encounter["creatures"])
                )

    def test_roster_sync_backfills_one_and_four_pc_parties_without_retyping_npcs(
        self,
    ) -> None:
        from core.combat.multi_pc import sync
        from utils.character_identity import normalize_character_name

        all_names = ["Acheron", "Merisiel", "Kira", "Vitreol"]

        class Paths:
            def get_character_path(self, name: str) -> str:
                return "fixture-character:" + name

        def character_for_path(path: str):
            name = path.rsplit(":", 1)[-1]
            return _character_data(name)

        scenarios = (
            (
                ["Acheron"],
                [{"name": "Goblin", "type": "enemy"}],
                ["Acheron"],
            ),
            (
                all_names,
                [
                    {"name": "ACHERON", "type": "player"},
                    {"name": "MERISIEL", "type": "player"},
                    {"name": "Town Guard", "type": "npc"},
                    {"name": "Goblin", "type": "enemy", "currentHitPoints": 7},
                ],
                ["Acheron", "Merisiel", "Kira", "Vitreol"],
            ),
        )
        for party_names, initial_creatures, expected_players in scenarios:
            with self.subTest(party_size=len(party_names)):
                party_members = party_names + [party_names[0].upper()]
                tracker = {"partyMembers": [{"name": name} for name in party_members]}
                encounter = {"creatures": [dict(row) for row in initial_creatures]}
                original_nonplayers = [
                    dict(row)
                    for row in encounter["creatures"]
                    if row.get("type") != "player"
                ]
                with (
                    patch.object(
                        sync, "safe_json_load", side_effect=character_for_path
                    ),
                    patch.object(sync.random, "randint", return_value=11),
                ):
                    encounter, changed = sync.normalize_multi_pc_roster(
                        encounter, tracker, Paths()
                    )
                    encounter, changed_again = sync.normalize_multi_pc_roster(
                        encounter, tracker, Paths()
                    )

                players = [
                    row
                    for row in encounter["creatures"]
                    if row.get("type") == "player"
                ]
                self.assertTrue(changed)
                self.assertFalse(changed_again)
                self.assertEqual(
                    [normalize_character_name(row["name"]) for row in players],
                    [normalize_character_name(name) for name in expected_players],
                )
                self.assertEqual(len(players), len(expected_players))
                self.assertEqual(
                    [
                        row
                        for row in encounter["creatures"]
                        if row.get("type") != "player"
                    ],
                    original_nonplayers,
                )

    def test_pc_abstraction_uses_same_path_for_nonempty_parties(self) -> None:
        from utils import pc_manager

        before_single = pc_manager._character_access_stats["single_player_calls"]
        before_multi = pc_manager._character_access_stats["multiplayer_calls"]
        party_shapes = (
            {"partyMembers": ["Acheron"]},
            {"partyMembers": ["Acheron", "Merisiel", "Kira", "Vitreol"]},
        )
        for party_tracker in party_shapes:
            with self.subTest(party_size=len(party_tracker["partyMembers"])):
                with (
                    patch.object(
                        pc_manager, "get_party_tracker", return_value=party_tracker
                    ),
                    patch.object(
                        pc_manager, "_get_character_path", return_value="fixture.json"
                    ) as get_path,
                    patch.object(
                        pc_manager,
                        "safe_read_json",
                        return_value=_character_data("Acheron"),
                    ),
                ):
                    data = pc_manager.get_character_state("Acheron")

                self.assertEqual(data["name"], "Acheron")
                get_path.assert_called_once_with("Acheron")
                self.assertTrue(pc_manager.should_use_abstraction_layer(party_tracker))

        self.assertEqual(
            pc_manager._character_access_stats["single_player_calls"], before_single
        )
        self.assertEqual(
            pc_manager._character_access_stats["multiplayer_calls"],
            before_multi + 2,
        )

    def test_empty_party_remains_invalid_for_start_game(self) -> None:
        from web.extensions import start_game_preflight
        from utils import pc_manager

        empty_tracker = {"module": "Test Module", "partyMembers": []}
        self.assertFalse(pc_manager.should_use_abstraction_layer(empty_tracker))
        with patch.object(
            start_game_preflight, "safe_read_json", return_value=empty_tracker
        ):
            result = start_game_preflight.run_start_game_module_preflight()

        self.assertEqual(result["status"], "pass")
        self.assertIn("no party members", result["message"])
        self.assertEqual(result["module"], "")

    def test_shared_compressor_handles_active_tagged_histories_for_both_sizes(self) -> None:
        from utils.compression.multi_pc_conversation_compressor import (
            MultiPCConversationCompressor,
            should_use_multi_pc_compression,
        )

        all_names = ["Acheron", "Merisiel", "Kira", "Vitreol"]
        temporary = self._temporary_directory()
        case_root = Path(temporary.name)
        for party_names in (all_names[:1], all_names):
            with self.subTest(party_size=len(party_names)):
                party_tracker = {"partyMembers": party_names}
                self.assertTrue(should_use_multi_pc_compression(party_tracker))
                conversation = []
                for name in party_names:
                    conversation.extend(
                        [
                            {
                                "role": "user",
                                "content": (
                                    "Record before compression.\n\n"
                                    "=== CAMPAIGN CONTEXT ===\n\n"
                                    f"--- Test Module (Chronicle 1) ---\n"
                                    f"{name} history is preserved."
                                ),
                                "active_pc": name,
                            },
                            {
                                "role": "assistant",
                                "content": f"{name}'s earlier turn is recorded.",
                            },
                        ]
                    )
                conversation.extend(
                    message
                    for turn in range(8)
                    for message in (
                        {
                            "role": "user",
                            "content": f"Recent action {turn}.",
                            "active_pc": party_names[turn % len(party_names)],
                        },
                        {
                            "role": "assistant",
                            "content": f"Recent result {turn}.",
                        },
                    )
                )
                history_path = case_root / f"history_{len(party_names)}.json"
                cache_path = case_root / f"cache_{len(party_names)}.json"
                history_path.write_text(
                    json.dumps(conversation), encoding="utf-8"
                )
                compressor = MultiPCConversationCompressor(
                    cache_file=str(cache_path), max_workers=1
                )

                compressed_section_ids = []

                def compress_section_without_provider(section_data):
                    index, _section_type, section_id, full_match, narrative = (
                        section_data
                    )
                    compressed_section_ids.append(section_id)
                    return (
                        index,
                        section_id,
                        full_match,
                        {"compressed": f"Compressed {narrative}"},
                        False,
                    )

                with (
                    patch.object(
                        compressor,
                        "compress_section",
                        side_effect=compress_section_without_provider,
                    ),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    result = compressor.process_conversation_history(
                        str(history_path)
                    )

                self.assertEqual(len(compressed_section_ids), len(party_names))
                self.assertEqual(
                    [
                        section_id.rsplit("_PC_", 1)[-1]
                        for section_id in compressed_section_ids
                    ],
                    party_names,
                )
                compressed_user_messages = [
                    message
                    for message in result
                    if message["role"] == "user"
                    and "CAMPAIGN HISTORY:" in message["content"]
                ]
                self.assertEqual(len(compressed_user_messages), len(party_names))
                self.assertTrue(
                    all(
                        "Compressed " in message["content"]
                        for message in compressed_user_messages
                    )
                )
                self.assertTrue(cache_path.is_file())
                self.assertEqual(
                    [
                        message["active_pc"]
                        for message in compressed_user_messages
                    ],
                    party_names,
                )

    def test_active_pc_user_message_helper_tags_one_and_four_pc_parties(self) -> None:
        from core.ai.conversation_utils import build_active_pc_user_message

        all_names = ["Acheron", "Merisiel", "Kira", "Vitreol"]
        for party_names in (all_names[:1], all_names):
            with self.subTest(party_size=len(party_names)):
                party_tracker = {
                    "partyMembers": party_names,
                    "active_character": party_names[-1],
                }
                self.assertEqual(
                    build_active_pc_user_message("A turn.", party_tracker),
                    {
                        "role": "user",
                        "content": "A turn.",
                        "active_pc": party_names[-1],
                    },
                )

        self.assertEqual(
            build_active_pc_user_message("Unattributed.", {"partyMembers": []}),
            {"role": "user", "content": "Unattributed."},
        )

    def test_main_compressor_dispatch_remains_tag_based(self) -> None:
        main_source = Path("main.py").read_text(encoding="utf-8")
        dispatch_blocks = main_source.split("use_multi_pc_compressor = any(")[1:]
        self.assertEqual(len(dispatch_blocks), 2)
        for block in dispatch_blocks:
            condition = block.split("if use_multi_pc_compressor:", 1)[0]
            self.assertIn('msg.get("active_pc")', condition)
            self.assertNotIn("party_members", condition)
            self.assertNotIn("len(", condition)


if __name__ == "__main__":
    unittest.main(verbosity=2)
