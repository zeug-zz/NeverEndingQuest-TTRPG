# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests for FR-16 pre/post prompt baseline comparison."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from scripts.compare_single_runtime_prompt_baselines import (
    BaselineComparisonError,
    DEFAULT_POST_EDIT_PATH,
    DEFAULT_PRE_EDIT_PATH,
    compare_baseline_files,
    compare_prompt_baselines,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CompareSingleRuntimePromptBaselinesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pre_path = PROJECT_ROOT / DEFAULT_PRE_EDIT_PATH
        if not self.pre_path.is_file():
            self.skipTest(
                "missing pre-edit prompt baseline: "
                + str(self.pre_path.relative_to(PROJECT_ROOT))
            )
        self.post_path = PROJECT_ROOT / DEFAULT_POST_EDIT_PATH
        if not self.post_path.is_file():
            self.fail(
                "missing post-edit prompt baseline: "
                + str(self.post_path.relative_to(PROJECT_ROOT))
            )

    def _reports(self) -> tuple[Dict[str, Any], Dict[str, Any]]:
        pre_report = json.loads(self.pre_path.read_text(encoding="utf-8"))
        post_report = json.loads(self.post_path.read_text(encoding="utf-8"))
        return pre_report, post_report

    def test_pre_post_byte_contract_and_result_json(self) -> None:
        result = compare_baseline_files(self.pre_path, self.post_path)
        self.assertEqual(result["status"], "passed")
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(len(result["comparisons"]), 8)
        self.assertEqual(
            {row["verdict"] for row in result["comparisons"]},
            {"IDENTICAL", "EXPECTED_MOVE"},
        )

        result_path = self.post_path.parent / "prompt_baseline_comparison.json"
        self.assertTrue(result_path.is_file())
        self.assertEqual(
            json.loads(result_path.read_text(encoding="utf-8")),
            result,
        )

    def test_flag_true_byte_change_is_rejected_as_regression(self) -> None:
        pre_report, post_report = self._reports()
        changed_post = json.loads(json.dumps(post_report))
        true_one_pc = next(
            case
            for case in changed_post["fresh_history_cases"]
            if case["case_id"] == "legacy_true_1pc_context"
        )
        true_one_pc["first_system_message_utf8_bytes"] += 1

        with self.assertRaisesRegex(
            BaselineComparisonError, "FLAG-TRUE BYTE REGRESSION"
        ):
            compare_prompt_baselines(pre_report, changed_post)


class MissingPreEditBaselineTests(unittest.TestCase):
    def test_missing_pre_edit_report_is_recorded_as_a_named_skip(self) -> None:
        tmp_root = PROJECT_ROOT / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix="missing-prompt-baseline-",
            dir=str(tmp_root),
        ) as temp_name:
            temp_dir = Path(temp_name)
            missing_pre = temp_dir / "baseline-pre-edit.json"
            post_report = temp_dir / "baseline-post-edit.json"
            output_report = temp_dir / "comparison.json"
            post_report.write_text("{}", encoding="utf-8")

            result = compare_baseline_files(
                missing_pre,
                post_report,
                output_report,
            )

            self.assertEqual(result["status"], "skipped")
            self.assertEqual(result["reason"], "missing pre-edit baseline")
            self.assertTrue(result["missing_path"].endswith("baseline-pre-edit.json"))
            self.assertEqual(result["comparisons"], [])
            self.assertEqual(
                json.loads(output_report.read_text(encoding="utf-8")),
                result,
            )


if __name__ == "__main__":
    unittest.main()
