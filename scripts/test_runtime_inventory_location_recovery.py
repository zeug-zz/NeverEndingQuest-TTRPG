# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest - Runtime Inventory/Location Recovery Regressions
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

Lock tests for model-owned party-item transfers and location validation.
"""

import os
import sys
import tempfile
import unittest


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class TestPartyItemTransferByModelAction(unittest.TestCase):
    """Items change only through the model's action or a player's command."""

    def test_reply_actions_move_one_rope_exactly_once(self):
        from scripts.test_mechanical_followthrough_hardening import _load_update_helpers
        from utils.file_operations import safe_read_json, safe_write_json
        from utils.tracked_transfer_runtime import extract_atomic_tracked_transfer_pairs

        apply_ops = _load_update_helpers()["_apply_character_ops_deterministic"]
        # A rope is no weapon; the extracted helpers omit the weapon database.
        apply_ops.__globals__["_infer_weapon_equipment_fields"] = lambda _name: None
        rope = {"item_name": "Rope", "item_type": "equipment", "quantity": 1}
        reply = {
            "narration": "You give Vitreol your rope.",
            "actions": [
                {
                    "action": "updateCharacterInfo",
                    "parameters": {
                        "characterName": name,
                        "changes": "Rope changes hands.",
                        "ops": [{"op": op, "item": "Rope", "quantity": 1}],
                    },
                }
                for name, op in (("Redax", "inventory_remove"), ("Vitreol", "inventory_add"))
            ],
        }

        # Same split main.py uses: a one-word label stays a generic update.
        pairs, updates = extract_atomic_tracked_transfer_pairs(
            reply["actions"], ["Redax", "Vitreol"]
        )
        self.assertEqual(pairs, [])
        self.assertEqual(updates, reply["actions"])

        with tempfile.TemporaryDirectory() as state_dir:
            paths = {
                name: os.path.join(state_dir, name + ".json")
                for name in ("Redax", "Vitreol")
            }
            safe_write_json(paths["Redax"], {"equipment": [rope]})
            safe_write_json(paths["Vitreol"], {"equipment": []})

            for action in updates:
                params = action["parameters"]
                path = paths[params["characterName"]]
                ok, data, error_message, unsupported = apply_ops(
                    safe_read_json(path), params["ops"]
                )
                self.assertTrue(ok, error_message)
                self.assertEqual(unsupported, [])
                safe_write_json(path, data)

            held = {
                name: sum(
                    item.get("quantity", 1)
                    for item in safe_read_json(path)["equipment"]
                    if item["item_name"] == "Rope"
                )
                for name, path in paths.items()
            }

        self.assertEqual(held, {"Redax": 0, "Vitreol": 1})


class TestRuntimeInventoryLocationRecoverySourceContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(REPO_ROOT, "main.py"), "r", encoding="utf-8") as file_handle:
            cls.main_source = file_handle.read()
        with open(
            os.path.join(REPO_ROOT, "prompts", "validation", "validation_prompt_compressed.txt"),
            "r",
            encoding="utf-8",
        ) as file_handle:
            cls.validation_prompt_compressed = file_handle.read()
        with open(
            os.path.join(REPO_ROOT, "prompts", "validation", "validation_prompt.txt"),
            "r",
            encoding="utf-8",
        ) as file_handle:
            cls.validation_prompt = file_handle.read()

    def test_main_has_no_startup_location_guess(self):
        self.assertNotIn("evaluate_startup_scene_location_recovery_decision", self.main_source)

    def test_main_uses_effective_location_context_for_npc_validation(self):
        self.assertIn("effective_location_data = location_data", self.main_source)
        self.assertIn("location_data=effective_location_data", self.main_source)
        self.assertIn("destination_location_data=effective_location_data", self.main_source)

    def test_validation_contract_rejects_one_sided_inventory_transfer(self):
        self.assertIn("invalid_one_sided", self.validation_prompt_compressed)
        self.assertIn("One-sided transfers are invalid", self.validation_prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
