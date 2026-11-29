# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Compare pre- and post-unification fresh combat prompt byte baselines."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from utils.file_operations import safe_write_json


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRE_EDIT_PATH = Path(
    "tmp/router-rollout/fr16/baseline-pre-edit/prompt_baseline.json"
)
DEFAULT_POST_EDIT_PATH = Path(
    "tmp/router-rollout/fr16/baseline-post-edit/prompt_baseline.json"
)
COMPARISON_FILENAME = "prompt_baseline_comparison.json"

ASSET_PATHS = {
    "standard": "prompts/combat/combat_sim_prompt.txt",
    "compressed": "prompts/combat/combat_sim_prompt_multipc_compressed.txt",
}
EXPECTED_STATIC_ASSETS = {
    ASSET_PATHS["standard"]: {
        "sha256": "148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b",
        "byte_length": 74726,
    },
    ASSET_PATHS["compressed"]: {
        "sha256": "b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e",
        "byte_length": 36270,
    },
}
EXPECTED_PROMPT_MESSAGES = {
    "first_system_message": (
        "first_system_message_sha256",
        "first_system_message_utf8_bytes",
        "b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e",
        36270,
    ),
    "ordered_message_list": (
        "ordered_message_list_sha256",
        "ordered_message_list_utf8_bytes",
        "9561c20409da63171e1109cb579f24b7d8bdbd7a03c1faecf2f4983f0ace0347",
        38110,
    ),
}
EXPECTED_PRE_FALSE_MESSAGES = {
    "first_system_message": (
        "first_system_message_sha256",
        "first_system_message_utf8_bytes",
        "148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b",
        74726,
    ),
    "ordered_message_list": (
        "ordered_message_list_sha256",
        "ordered_message_list_utf8_bytes",
        "2c41319458806ae97fedd66e4a94d5ab5494c6b70a25707fb6c443b6b06b1af7",
        76853,
    ),
}
EXPECTED_CONTEXT_PROMPTS = {
    "one-pc-pc-phase": (
        "74ddf6085ae97c6cdf4db1f6e9c44efbf1215b9f686c8e69f5f5186df55c1abc",
        1842,
    ),
    "four-pc-active-rotation": (
        "d8a918288a02bc0bf0ad438ed6956774cbe54f33bcde658ae6ca46fc98813a6b",
        1925,
    ),
    "four-pc-enemy-phase-resume-ledger": (
        "6b8e0ca216870084f87f23d284142b460bdb5529c871d2f34d9287874538bba4",
        1976,
    ),
}
CASE_IDS = {
    (False, 1): "legacy_false_1pc",
    (False, 4): "legacy_false_4pc",
    (True, 1): "legacy_true_1pc_context",
    (True, 4): "legacy_true_4pc_context",
}


class BaselineComparisonError(ValueError):
    """Raised when a baseline violates the FR-16 prompt byte contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BaselineComparisonError(message)


def _case_index(report: Dict[str, Any], report_label: str) -> Dict[str, Dict[str, Any]]:
    cases = report.get("fresh_history_cases")
    _require(isinstance(cases, list), f"{report_label}: missing fresh_history_cases")
    indexed: Dict[str, Dict[str, Any]] = {}
    for case in cases:
        case_id = case.get("case_id")
        _require(isinstance(case_id, str), f"{report_label}: case is missing case_id")
        _require(case_id not in indexed, f"{report_label}: duplicate case {case_id}")
        indexed[case_id] = case
    missing = sorted(set(CASE_IDS.values()) - set(indexed))
    _require(not missing, f"{report_label}: missing cases {missing}")
    return indexed


def _asset_index(report: Dict[str, Any], report_label: str) -> Dict[str, Dict[str, Any]]:
    assets = report.get("static_prompt_assets")
    _require(isinstance(assets, list), f"{report_label}: missing static_prompt_assets")
    indexed: Dict[str, Dict[str, Any]] = {}
    for asset in assets:
        path = asset.get("path")
        _require(isinstance(path, str), f"{report_label}: asset is missing path")
        _require(path not in indexed, f"{report_label}: duplicate asset {path}")
        indexed[path] = {
            "sha256": asset.get("sha256"),
            "byte_length": asset.get("byte_length"),
        }
    _require(
        indexed == EXPECTED_STATIC_ASSETS,
        f"{report_label}: static prompt asset hashes or byte lengths changed",
    )
    return indexed


def _context_index(
    report: Dict[str, Any], report_label: str
) -> Dict[str, Dict[str, Any]]:
    contexts = report.get("context_prompt_baselines")
    _require(
        isinstance(contexts, list),
        f"{report_label}: missing context_prompt_baselines",
    )
    indexed: Dict[str, Dict[str, Any]] = {}
    for context in contexts:
        case_id = context.get("case_id")
        _require(isinstance(case_id, str), f"{report_label}: context is missing case_id")
        _require(case_id not in indexed, f"{report_label}: duplicate context {case_id}")
        indexed[case_id] = context
    _require(
        set(indexed) == set(EXPECTED_CONTEXT_PROMPTS),
        f"{report_label}: reviewed context prompt cases changed",
    )
    for case_id, (expected_sha, expected_bytes) in EXPECTED_CONTEXT_PROMPTS.items():
        context = indexed[case_id]
        _require(
            context.get("user_prompt_sha256") == expected_sha
            and context.get("user_prompt_utf8_bytes") == expected_bytes,
            f"{report_label}: reviewed context prompt changed: {case_id}",
        )
    return indexed


def _message_values(
    case: Dict[str, Any], message_type: str
) -> Tuple[Optional[str], Optional[int]]:
    sha_key, bytes_key, _expected_sha, _expected_bytes = EXPECTED_PROMPT_MESSAGES[
        message_type
    ]
    return case.get(sha_key), case.get(bytes_key)


def _row(
    case_id: str,
    message_type: str,
    pre_case: Dict[str, Any],
    post_case: Dict[str, Any],
    verdict: str,
) -> Dict[str, Any]:
    pre_sha, pre_bytes = _message_values(pre_case, message_type)
    post_sha, post_bytes = _message_values(post_case, message_type)
    return {
        "case": f"{case_id}.{message_type}",
        "pre_sha256": pre_sha,
        "pre_bytes": pre_bytes,
        "post_sha256": post_sha,
        "post_bytes": post_bytes,
        "verdict": verdict,
    }


def compare_prompt_baselines(
    pre_report: Dict[str, Any], post_report: Dict[str, Any]
) -> Dict[str, Any]:
    """Validate expected legacy-false movement and legacy-true byte identity."""
    pre_cases = _case_index(pre_report, "pre-edit")
    post_cases = _case_index(post_report, "post-edit")
    pre_assets = _asset_index(pre_report, "pre-edit")
    post_assets = _asset_index(post_report, "post-edit")
    _require(pre_assets == post_assets, "static prompt assets differ pre vs post")

    pre_contexts = _context_index(pre_report, "pre-edit")
    post_contexts = _context_index(post_report, "post-edit")
    _require(
        pre_contexts == post_contexts,
        "reviewed context prompt baselines differ pre vs post",
    )

    rows: List[Dict[str, Any]] = []
    for party_size in (1, 4):
        false_case_id = CASE_IDS[(False, party_size)]
        true_case_id = CASE_IDS[(True, party_size)]
        pre_false = pre_cases[false_case_id]
        post_false = post_cases[false_case_id]
        pre_true = pre_cases[true_case_id]
        post_true = post_cases[true_case_id]

        _require(
            pre_false.get("legacy_mode_flag") is False
            and post_false.get("legacy_mode_flag") is False
            and pre_false.get("party_size") == party_size
            and post_false.get("party_size") == party_size,
            f"invalid legacy-false {party_size}-PC case metadata",
        )
        _require(
            pre_true.get("legacy_mode_flag") is True
            and post_true.get("legacy_mode_flag") is True
            and pre_true.get("party_size") == party_size
            and post_true.get("party_size") == party_size,
            f"invalid legacy-true {party_size}-PC case metadata",
        )
        _require(
            pre_false.get("selected_prompt_path") == ASSET_PATHS["standard"],
            f"pre-edit legacy-false {party_size}-PC case did not use the standard asset",
        )
        _require(
            pre_true.get("selected_prompt_path") == ASSET_PATHS["compressed"],
            f"pre-edit legacy-true {party_size}-PC case did not use the compressed asset",
        )
        for case in (pre_false, pre_true, post_false, post_true):
            _require(
                case.get("prompt_asset_contains_pc_list_placeholder") is False,
                f"{case.get('case_id')}: prompt asset unexpectedly contains [PC_LIST]",
            )
            _require(
                case.get("pc_list_substituted") is False,
                f"{case.get('case_id')}: PC_LIST was unexpectedly substituted",
            )

        _require(
            post_false.get("selected_prompt_path") == ASSET_PATHS["compressed"]
            and post_true.get("selected_prompt_path") == ASSET_PATHS["compressed"],
            f"post-edit {party_size}-PC cases did not both select the compressed asset",
        )
        for case in (post_false, post_true):
            _require(
                case.get("placeholder_status") == "placeholder_absent",
                f"{case.get('case_id')}: baseline did not record placeholder_absent",
            )
            _require(
                case.get("first_system_message_identical_to_asset") is True,
                f"{case.get('case_id')}: first system message differs from selected asset",
            )

        for message_type, (
            sha_key,
            byte_key,
            expected_sha,
            expected_bytes,
        ) in EXPECTED_PROMPT_MESSAGES.items():
            pre_true_values = (pre_true.get(sha_key), pre_true.get(byte_key))
            post_true_values = (post_true.get(sha_key), post_true.get(byte_key))
            _require(
                pre_true_values == post_true_values,
                "FLAG-TRUE BYTE REGRESSION: "
                f"{true_case_id}.{message_type} differs pre vs post: "
                f"{pre_true_values!r} != {post_true_values!r}",
            )
            _require(
                pre_true_values == (expected_sha, expected_bytes),
                f"legacy-true {party_size}-PC {message_type} does not match its golden bytes",
            )
            rows.append(
                _row(
                    true_case_id,
                    message_type,
                    pre_true,
                    post_true,
                    "IDENTICAL",
                )
            )

            pre_false_values = (pre_false.get(sha_key), pre_false.get(byte_key))
            post_false_values = (post_false.get(sha_key), post_false.get(byte_key))
            true_post_values = (post_true.get(sha_key), post_true.get(byte_key))
            if message_type in EXPECTED_PRE_FALSE_MESSAGES:
                _pre_sha_key, _pre_byte_key, expected_pre_sha, expected_pre_bytes = (
                    EXPECTED_PRE_FALSE_MESSAGES[message_type]
                )
                _require(
                    pre_false_values == (expected_pre_sha, expected_pre_bytes),
                    f"pre-edit legacy-false {party_size}-PC {message_type} "
                    "does not match the standard-asset baseline",
                )
            _require(
                post_false_values == true_post_values,
                f"legacy-false {party_size}-PC {message_type} did not move "
                "to the flag-true compressed bytes",
            )
            _require(
                post_false_values == (expected_sha, expected_bytes),
                f"post-edit legacy-false {party_size}-PC {message_type} "
                "does not match the compressed-asset golden bytes",
            )
            rows.append(
                _row(
                    false_case_id,
                    message_type,
                    pre_false,
                    post_false,
                    "EXPECTED_MOVE",
                )
            )

    return {
        "schema_version": 1,
        "status": "passed",
        "checks": {
            "flag_true_bytes_identical_pre_post": True,
            "flag_false_post_matches_flag_true": True,
            "flag_false_selection_moved_standard_to_compressed": True,
            "static_prompt_assets_unchanged": True,
            "reviewed_context_prompt_hashes_unchanged": True,
            "post_edit_placeholder_absent_and_asset_identical": True,
        },
        "comparisons": rows,
    }


def _resolve_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def compare_baseline_files(
    pre_path: Path,
    post_path: Path,
    output_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Compare report files and persist the result beside the post-edit report."""
    pre_path = _resolve_path(pre_path)
    post_path = _resolve_path(post_path)
    output_path = _resolve_path(
        output_path or post_path.parent / COMPARISON_FILENAME
    )
    if not post_path.is_file():
        raise FileNotFoundError(f"post-edit baseline not found: {_display_path(post_path)}")

    if not pre_path.is_file():
        result: Dict[str, Any] = {
            "schema_version": 1,
            "status": "skipped",
            "reason": "missing pre-edit baseline",
            "missing_path": _display_path(pre_path),
            "comparisons": [],
        }
    else:
        pre_report = json.loads(pre_path.read_text(encoding="utf-8"))
        post_report = json.loads(post_path.read_text(encoding="utf-8"))
        result = compare_prompt_baselines(pre_report, post_report)

    result["pre_edit_report"] = _display_path(pre_path)
    result["post_edit_report"] = _display_path(post_path)
    result["comparison_result_path"] = _display_path(output_path)
    written = safe_write_json(
        str(output_path),
        result,
        create_backup=False,
        acquire_lock=False,
        json_kwargs={"ensure_ascii": False, "indent": 2},
    )
    if not written:
        raise OSError(f"failed to write comparison result: {_display_path(output_path)}")
    return result


def print_comparison_table(result: Dict[str, Any]) -> None:
    print("case | pre sha256/bytes | post sha256/bytes | verdict")
    for row in result.get("comparisons", []):
        print(
            f"{row['case']} | {row['pre_sha256']}/{row['pre_bytes']} | "
            f"{row['post_sha256']}/{row['post_bytes']} | {row['verdict']}"
        )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pre", type=Path, default=DEFAULT_PRE_EDIT_PATH)
    parser.add_argument("--post", type=Path, default=DEFAULT_POST_EDIT_PATH)
    args = parser.parse_args(argv)
    try:
        result = compare_baseline_files(args.pre, args.post)
    except (BaselineComparisonError, OSError, json.JSONDecodeError) as exc:
        print(f"BASELINE COMPARISON FAILED: {exc}", file=sys.stderr)
        return 1

    if result["status"] == "skipped":
        print(f"BASELINE COMPARISON SKIPPED: missing {result['missing_path']}")
    else:
        print("BASELINE COMPARISON PASS")
    print(f"result_json: {result['comparison_result_path']}")
    print_comparison_table(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
