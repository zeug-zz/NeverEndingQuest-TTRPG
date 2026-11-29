# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests for the single-runtime prompt baseline capture."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from scripts.capture_single_runtime_prompt_baseline import (
    STATIC_PROMPT_ASSETS,
    capture_prompt_baseline,
    write_prompt_baseline,
)


class CaptureSingleRuntimePromptBaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_root = Path("tmp")
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="single-runtime-prompt-baseline-",
            dir=str(self.tmp_root),
        )
        self.addCleanup(self.temp_dir.cleanup)

    @staticmethod
    def _without_timestamp(report: Dict[str, Any]) -> Dict[str, Any]:
        stable_report = dict(report)
        stable_report.pop("timestamp_utc", None)
        return stable_report

    def test_report_contains_required_baseline_fields(self) -> None:
        report = capture_prompt_baseline()
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(len(report["source_sha"]), 40)
        self.assertTrue(report["python_version"])
        self.assertTrue(report["timestamp_utc"])

        self.assertEqual(
            {
                asset["path"]: {
                    "sha256": asset["sha256"],
                    "byte_length": asset["byte_length"],
                }
                for asset in report["static_prompt_assets"]
            },
            {
                path: {
                    "sha256": expected["sha256"],
                    "byte_length": expected["byte_length"],
                }
                for path, expected in STATIC_PROMPT_ASSETS.items()
            },
        )
        cases = {case["case_id"]: case for case in report["fresh_history_cases"]}
        self.assertEqual(
            set(cases),
            {
                "legacy_false_1pc",
                "legacy_false_4pc",
                "legacy_true_1pc_context",
                "legacy_true_4pc_context",
            },
        )
        for case in cases.values():
            self.assertTrue(case["selected_prompt_path"].startswith("prompts/combat/"))
            self.assertIsInstance(case["pc_list_substitution_attempted"], bool)
            self.assertEqual(case["placeholder_status"], "placeholder_absent")
            self.assertIsInstance(
                case["prompt_asset_contains_pc_list_placeholder"], bool
            )
            self.assertFalse(case["prompt_asset_contains_pc_list_placeholder"])
            self.assertIsInstance(case["pc_list_substituted"], bool)
            self.assertFalse(case["pc_list_substituted"])
            self.assertTrue(case["first_system_message_identical_to_asset"])
            self.assertTrue(case["pc_names"])
            self.assertEqual(len(case["first_system_message_sha256"]), 64)
            self.assertGreater(case["first_system_message_utf8_bytes"], 0)
            self.assertEqual(len(case["ordered_message_list_sha256"]), 64)
            self.assertGreater(case["ordered_message_list_utf8_bytes"], 0)

        static_assets = {
            asset["path"]: asset for asset in report["static_prompt_assets"]
        }
        for case in cases.values():
            selected_asset = static_assets[case["selected_prompt_path"]]
            self.assertEqual(
                case["first_system_message_sha256"], selected_asset["sha256"]
            )
            self.assertEqual(
                case["first_system_message_utf8_bytes"],
                selected_asset["byte_length"],
            )

        self.assertTrue(
            all(
                case["selected_prompt_path"]
                == "prompts/combat/combat_sim_prompt_multipc_compressed.txt"
                for case in cases.values()
            )
        )
        self.assertTrue(
            all(
                not case["prompt_asset_contains_pc_list_placeholder"]
                and not case["pc_list_substituted"]
                for case in cases.values()
            )
        )
        self.assertEqual(
            cases["legacy_false_1pc"]["first_system_message_sha256"],
            cases["legacy_true_1pc_context"]["first_system_message_sha256"],
        )
        self.assertEqual(
            cases["legacy_false_1pc"]["ordered_message_list_sha256"],
            cases["legacy_true_1pc_context"]["ordered_message_list_sha256"],
        )
        self.assertEqual(
            cases["legacy_false_4pc"]["first_system_message_sha256"],
            cases["legacy_true_4pc_context"]["first_system_message_sha256"],
        )
        self.assertEqual(
            cases["legacy_false_4pc"]["ordered_message_list_sha256"],
            cases["legacy_true_4pc_context"]["ordered_message_list_sha256"],
        )

        self.assertEqual(
            [case["case_id"] for case in report["context_prompt_baselines"]],
            [
                "one-pc-pc-phase",
                "four-pc-active-rotation",
                "four-pc-enemy-phase-resume-ledger",
            ],
        )
        self.assertEqual(
            [case["user_prompt_utf8_bytes"] for case in report["context_prompt_baselines"]],
            [1842, 1925, 1976],
        )
        self.assertEqual(
            [
                case["user_prompt_sha256"]
                for case in report["context_prompt_baselines"]
            ],
            [
                "74ddf6085ae97c6cdf4db1f6e9c44efbf1215b9f686c8e69f5f5186df55c1abc",
                "d8a918288a02bc0bf0ad438ed6956774cbe54f33bcde658ae6ca46fc98813a6b",
                "6b8e0ca216870084f87f23d284142b460bdb5529c871d2f34d9287874538bba4",
            ],
        )

        output_dir = Path(self.temp_dir.name) / "written-report"
        report_path = write_prompt_baseline(output_dir, report)
        self.assertEqual(report_path.name, "prompt_baseline.json")
        self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), report)

    def test_capture_is_deterministic_except_for_timestamp(self) -> None:
        first = capture_prompt_baseline()
        second = capture_prompt_baseline()
        self.assertEqual(
            self._without_timestamp(first),
            self._without_timestamp(second),
        )

    def test_legacy_false_uses_unified_compressed_asset(self) -> None:
        report = capture_prompt_baseline()
        cases = {case["case_id"]: case for case in report["fresh_history_cases"]}

        self.assertEqual(
            cases["legacy_false_1pc"]["selected_prompt_path"],
            "prompts/combat/combat_sim_prompt_multipc_compressed.txt",
        )
        self.assertTrue(cases["legacy_false_1pc"]["multi_pc"])
        self.assertTrue(cases["legacy_false_1pc"]["pc_list_substitution_attempted"])
        self.assertFalse(
            cases["legacy_false_1pc"]["prompt_asset_contains_pc_list_placeholder"]
        )
        self.assertFalse(cases["legacy_false_1pc"]["pc_list_substituted"])

        four_pc_multi_pc = cases["legacy_true_4pc_context"]
        self.assertTrue(four_pc_multi_pc["multi_pc"])
        self.assertTrue(four_pc_multi_pc["pc_list_substitution_attempted"])
        self.assertEqual(
            four_pc_multi_pc["pc_names"],
            ["Acheron", "Merisiel", "Lidda", "Vitreol"],
        )


if __name__ == "__main__":
    unittest.main()
