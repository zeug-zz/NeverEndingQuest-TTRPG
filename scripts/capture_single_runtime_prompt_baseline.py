# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Capture provider-free fresh combat prompt and context baselines."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from unittest.mock import patch

from core.combat.bootstrap import CombatHistoryDependencies, build_fresh_combat_history
from core.combat.prompts import assemble_combat_context
from scripts.test_combat_decomposition_contract import (
    REVIEWED_CASES,
    make_reviewed_fixture,
)
from utils.file_operations import safe_write_json


PROJECT_ROOT = Path(__file__).resolve().parents[1]

STATIC_PROMPT_ASSETS = {
    "prompts/combat/combat_sim_prompt.txt": {
        "sha256": "148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b",
        "byte_length": 74726,
    },
    "prompts/combat/combat_sim_prompt_multipc_compressed.txt": {
        "sha256": "b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e",
        "byte_length": 36270,
    },
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_prompt_asset(prompt_path: str) -> bytes:
    asset_path = PROJECT_ROOT / "prompts" / prompt_path
    return asset_path.read_bytes()


def _source_sha() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result.stdout.strip()


def _production_multi_pc_value(legacy_flag_value: bool) -> bool:
    """Call the production flag accessor with its module-level flag patched."""
    manager_module = importlib.import_module("core.combat.multi_pc.manager")
    with patch.object(manager_module, "MULTIPLAYER_MODE", legacy_flag_value):
        return bool(manager_module.is_multi_pc_combat_enabled())


def _history_dependencies(prompt_reads: Dict[str, bytes]) -> CombatHistoryDependencies:
    def read_prompt(prompt_path: str) -> str:
        prompt_bytes = _read_prompt_asset(prompt_path)
        prompt_reads[prompt_path] = prompt_bytes
        return prompt_bytes.decode("utf-8")

    return CombatHistoryDependencies(
        exists=lambda _path: False,
        getsize=lambda _path: 0,
        load_json=lambda _path: {},
        read_prompt=read_prompt,
        save_json=lambda _path, _data: None,
        format_character=lambda _info, **_kwargs: "",
        format_npc=lambda _info, _role: "",
        filter_dynamic_fields=lambda value: value,
        filter_encounter=lambda value: value,
        log_structure=lambda _history: None,
        debug=lambda *_args, **_kwargs: None,
        error=lambda *_args, **_kwargs: None,
        emit=lambda _message: None,
        remove=lambda _path: None,
    )


def _capture_fresh_history_case(
    fixture_case: Dict[str, Any],
    legacy_flag_value: bool,
    case_id: str,
) -> Dict[str, Any]:
    inputs, _context_dependencies, _calls, _writes = make_reviewed_fixture(fixture_case)
    encounter_data = inputs.encounter_data
    party_tracker_data = inputs.party_tracker_data
    pc_names = [
        creature.get("name", "Unknown PC")
        for creature in encounter_data.get("creatures", [])
        if creature.get("type") == "player"
    ]

    # The production caller ANDs manager availability with this exact accessor.
    # The manager import succeeded above, and the accessor is called under the
    # requested flag patch without invoking combat startup or persistence.
    multi_pc = _production_multi_pc_value(legacy_flag_value)
    prompt_reads: Dict[str, bytes] = {}
    history = build_fresh_combat_history(
        encounter_id=str(encounter_data["encounterId"]),
        encounter_data=encounter_data,
        party_tracker_data=party_tracker_data,
        multi_pc=multi_pc,
        dependencies=_history_dependencies(prompt_reads),
    )

    if len(prompt_reads) != 1:
        raise RuntimeError(f"Expected one prompt read, got {sorted(prompt_reads)}")
    prompt_argument, prompt_bytes = next(iter(prompt_reads.items()))
    selected_prompt_path = f"prompts/{prompt_argument}"
    raw_prompt = prompt_bytes.decode("utf-8")
    first_system_bytes = history[0]["content"].encode("utf-8")
    ordered_message_bytes = json.dumps(
        history,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=False,
    ).encode("utf-8")

    return {
        "case_id": case_id,
        "fixture_case_id": fixture_case["name"],
        "party_size": len(pc_names),
        "legacy_mode_flag": legacy_flag_value,
        "multi_pc": multi_pc,
        "bootstrap_prompt_argument": prompt_argument,
        "selected_prompt_path": selected_prompt_path,
        "pc_list_substitution_attempted": multi_pc,
        "prompt_asset_contains_pc_list_placeholder": "[PC_LIST]" in raw_prompt,
        "pc_list_substituted": bool(multi_pc and "[PC_LIST]" in raw_prompt),
        "pc_names": pc_names,
        "first_system_message_sha256": _sha256(first_system_bytes),
        "first_system_message_utf8_bytes": len(first_system_bytes),
        "ordered_message_list_sha256": _sha256(ordered_message_bytes),
        "ordered_message_list_utf8_bytes": len(ordered_message_bytes),
    }


def _capture_static_prompt_assets() -> List[Dict[str, Any]]:
    assets = []
    for asset_path, expected in STATIC_PROMPT_ASSETS.items():
        prompt_bytes = (PROJECT_ROOT / asset_path).read_bytes()
        actual = {
            "sha256": _sha256(prompt_bytes),
            "byte_length": len(prompt_bytes),
        }
        if actual != expected:
            raise RuntimeError(
                f"Static prompt asset changed from the pre-edit baseline: {asset_path}"
            )
        assets.append({"path": asset_path, **actual})
    return assets


def _capture_reviewed_context_prompts() -> List[Dict[str, Any]]:
    baselines = []
    for fixture_case in REVIEWED_CASES:
        inputs, dependencies, _calls, writes = make_reviewed_fixture(fixture_case)
        result = assemble_combat_context(inputs, dependencies)
        if result.return_early or writes:
            raise RuntimeError(
                f"Context fixture did not remain read-only: {fixture_case['name']}"
            )
        prompt_bytes = result.user_prompt.encode("utf-8")
        dynamic_state_bytes = result.dynamic_state.encode("utf-8")
        prompt_sha = _sha256(prompt_bytes)
        dynamic_state_sha = _sha256(dynamic_state_bytes)
        if (
            prompt_sha != fixture_case["prompt_sha256"]
            or len(prompt_bytes) != fixture_case["prompt_bytes"]
            or dynamic_state_sha != fixture_case["dynamic_state_sha256"]
            or len(dynamic_state_bytes) != fixture_case["dynamic_state_bytes"]
        ):
            raise RuntimeError(
                f"Reviewed context baseline changed: {fixture_case['name']}"
            )
        baselines.append(
            {
                "case_id": fixture_case["name"],
                "user_prompt_sha256": prompt_sha,
                "user_prompt_utf8_bytes": len(prompt_bytes),
                "dynamic_state_sha256": dynamic_state_sha,
                "dynamic_state_utf8_bytes": len(dynamic_state_bytes),
            }
        )
    return baselines


def capture_prompt_baseline() -> Dict[str, Any]:
    """Build a deterministic report without provider calls or state writes."""
    fixture_by_name = {case["name"]: case for case in REVIEWED_CASES}
    one_pc = fixture_by_name["one-pc-pc-phase"]
    four_pc = fixture_by_name["four-pc-active-rotation"]

    cases = [
        _capture_fresh_history_case(one_pc, False, "legacy_false_1pc"),
        _capture_fresh_history_case(four_pc, False, "legacy_false_4pc"),
        _capture_fresh_history_case(one_pc, True, "legacy_true_1pc_context"),
        _capture_fresh_history_case(four_pc, True, "legacy_true_4pc_context"),
    ]
    return {
        "schema_version": 1,
        "source_sha": _source_sha(),
        "python_version": platform.python_version(),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "production_selection": {
            "bootstrap_caller": "core/combat/bootstrap.py:422-430",
            "production_dependency_binding": "core/combat/combat_manager.py:1555-1560",
            "manager_import_availability": "core/combat/combat_manager.py:302-317",
            "flag_accessor": "core/combat/multi_pc/manager.py:2400-2402",
            "selection_expression": (
                "multi_pc_combat_available and is_multi_pc_enabled()"
            ),
            "verification": (
                "Called the real is_multi_pc_combat_enabled accessor under a "
                "module-level MULTIPLAYER_MODE patch for each flag value. "
                "The full combat initializer was not invoked."
            ),
            "party_size_affects_selection": False,
        },
        "static_prompt_assets": _capture_static_prompt_assets(),
        "fresh_history_cases": cases,
        "four_pc_multi_pc_flow_case_id": "legacy_true_4pc_context",
        "context_prompt_baselines": _capture_reviewed_context_prompts(),
    }


def write_prompt_baseline(output_dir: Path, report: Dict[str, Any]) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "prompt_baseline.json"
    written = safe_write_json(
        str(output_file),
        report,
        create_backup=False,
        acquire_lock=False,
        json_kwargs={"ensure_ascii": False, "indent": 2},
    )
    if not written:
        raise RuntimeError(f"Failed to atomically write {output_file}")
    return output_file


def _summary(report: Dict[str, Any], report_path: Path) -> Dict[str, Any]:
    return {
        "report_path": str(report_path),
        "source_sha": report["source_sha"],
        "python_version": report["python_version"],
        "fresh_history_cases": [
            {
                key: case[key]
                for key in (
                    "case_id",
                    "party_size",
                    "legacy_mode_flag",
                    "multi_pc",
                    "selected_prompt_path",
                    "pc_list_substitution_attempted",
                    "prompt_asset_contains_pc_list_placeholder",
                    "pc_list_substituted",
                    "pc_names",
                    "first_system_message_sha256",
                    "first_system_message_utf8_bytes",
                    "ordered_message_list_sha256",
                    "ordered_message_list_utf8_bytes",
                )
            }
            for case in report["fresh_history_cases"]
        ],
        "static_prompt_assets": report["static_prompt_assets"],
        "context_prompt_baselines": report["context_prompt_baselines"],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="Output directory")
    args = parser.parse_args(argv)

    output_dir = args.out
    if not output_dir.is_absolute():
        output_dir = PROJECT_ROOT / output_dir
    report = capture_prompt_baseline()
    report_path = write_prompt_baseline(output_dir, report)
    print(json.dumps(_summary(report, report_path), ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
