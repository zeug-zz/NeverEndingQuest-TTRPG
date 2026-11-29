# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free contracts for the single tabletop runtime compatibility."""

from __future__ import annotations

import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import legacy_config_compat


class SingleTabletopRuntimeCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        legacy_config_compat._CHECKED = False

    @staticmethod
    def _config_module(value: object = ...) -> types.ModuleType:
        config = types.ModuleType("config")
        if value is not ...:
            config.MULTIPLAYER_MODE = value
        return config

    def test_legacy_false_warns_once_and_has_no_runtime_selection_result(self) -> None:
        config = self._config_module(False)
        with patch.dict(sys.modules, {"config": config}), patch.object(
            legacy_config_compat, "warning"
        ) as warning:
            first_result = legacy_config_compat.warn_if_legacy_multiplayer_mode_false()
            second_result = legacy_config_compat.warn_if_legacy_multiplayer_mode_false()

        self.assertIsNone(first_result)
        self.assertIsNone(second_result)
        warning.assert_called_once()
        self.assertIn("tabletop mode remains enabled", warning.call_args.args[0])
        self.assertEqual(warning.call_args.kwargs["category"], "startup")

    def test_true_legacy_value_does_not_warn(self) -> None:
        config = self._config_module(True)
        with patch.dict(sys.modules, {"config": config}), patch.object(
            legacy_config_compat, "warning"
        ) as warning:
            legacy_config_compat.warn_if_legacy_multiplayer_mode_false()

        warning.assert_not_called()

    def test_missing_legacy_key_is_harmless(self) -> None:
        config = self._config_module()
        with patch.dict(sys.modules, {"config": config}), patch.object(
            legacy_config_compat, "warning"
        ) as warning:
            legacy_config_compat.warn_if_legacy_multiplayer_mode_false()

        warning.assert_not_called()

    def test_missing_config_module_is_harmless(self) -> None:
        with patch.dict(sys.modules, {"config": None}), patch.object(
            legacy_config_compat, "warning"
        ) as warning:
            legacy_config_compat.warn_if_legacy_multiplayer_mode_false()

        warning.assert_not_called()

    def test_combat_manager_is_enabled_for_either_legacy_value(self) -> None:
        manager = importlib.import_module("core.combat.multi_pc.manager")
        for value in (False, True):
            with self.subTest(legacy_value=value), patch.dict(
                sys.modules, {"config": self._config_module(value)}
            ):
                self.assertTrue(manager.MultiPCCombatManager.is_enabled())
                self.assertTrue(manager.is_multi_pc_combat_enabled())

    def test_character_access_and_compression_use_shared_paths_for_nonempty_parties(self) -> None:
        pc_manager = importlib.import_module("utils.pc_manager")
        compressor = importlib.import_module(
            "utils.compression.multi_pc_conversation_compressor"
        )
        multi_pc_party = {"partyMembers": ["Acheron", "Merisiel"]}
        one_pc_party = {"partyMembers": ["Acheron"]}
        empty_party = {"partyMembers": []}

        for value in (False, True):
            with self.subTest(legacy_value=value), patch.dict(
                sys.modules, {"config": self._config_module(value)}
            ):
                self.assertTrue(pc_manager.should_use_abstraction_layer(multi_pc_party))
                self.assertTrue(pc_manager.should_use_abstraction_layer(one_pc_party))
                self.assertFalse(pc_manager.should_use_abstraction_layer(empty_party))
                self.assertTrue(
                    compressor.should_use_multi_pc_compression(multi_pc_party)
                )
                self.assertTrue(
                    compressor.should_use_multi_pc_compression(one_pc_party)
                )
                self.assertFalse(
                    compressor.should_use_multi_pc_compression(empty_party)
                )

    def test_missing_monster_uses_authorized_hydration_for_either_value(self) -> None:
        combat_builder = importlib.import_module("core.generators.combat_builder")
        monster_data = {"name": "Goblin", "characterType": "monster"}

        for value in (False, True):
            with self.subTest(legacy_value=value):
                config = self._config_module(value)
                with (
                    patch.dict(sys.modules, {"config": config}),
                    patch.object(combat_builder, "format_type_name", return_value="goblin"),
                    patch.object(combat_builder, "ModulePathManager") as path_manager_class,
                    patch(
                        "utils.encoding_utils.safe_json_load",
                        return_value={"module": "Test Module"},
                    ),
                    patch.object(
                        combat_builder, "load_json", side_effect=[None, monster_data]
                    ),
                    patch.object(
                        combat_builder,
                        "materialize_authorized_monster_file",
                        return_value={
                            "ok": True,
                            "canonical_slug": "goblin",
                            "canonical_name": "Goblin",
                            "target_path": "hydrated-goblin.json",
                        },
                    ) as hydrate,
                    patch.object(combat_builder.subprocess, "run") as subprocess_run,
                ):
                    path_manager = path_manager_class.return_value
                    path_manager.get_monster_path.return_value = "missing-goblin.json"

                    result = combat_builder.load_or_create_monster("Goblin")

                self.assertEqual(result["monster_data"], monster_data)
                hydrate.assert_called_once()
                subprocess_run.assert_not_called()

    def test_unauthorized_monster_stays_fail_closed_for_legacy_false(self) -> None:
        combat_builder = importlib.import_module("core.generators.combat_builder")
        with (
            patch.dict(sys.modules, {"config": self._config_module(False)}),
            patch.object(combat_builder, "format_type_name", return_value="unknown"),
            patch.object(combat_builder, "ModulePathManager") as path_manager_class,
            patch(
                "utils.encoding_utils.safe_json_load",
                return_value={"module": "Test Module"},
            ),
            patch.object(combat_builder, "load_json", return_value=None),
            patch.object(
                combat_builder,
                "materialize_authorized_monster_file",
                return_value={
                    "ok": False,
                    "error_class": "unauthorized_monster",
                    "error_message": "Monster is not authored.",
                },
            ) as hydrate,
            patch.object(combat_builder, "error"),
            patch.object(combat_builder.subprocess, "run") as subprocess_run,
        ):
            path_manager_class.return_value.get_monster_path.return_value = (
                "missing-monster.json"
            )

            result = combat_builder.load_or_create_monster("Unknown")

        self.assertIsNone(result)
        hydrate.assert_called_once()
        subprocess_run.assert_not_called()

    def test_new_config_template_omits_retired_mode_key(self) -> None:
        template = Path("config_template.py").read_text(encoding="utf-8")

        self.assertNotIn("MULTIPLAYER_MODE", template)


if __name__ == "__main__":
    unittest.main()
