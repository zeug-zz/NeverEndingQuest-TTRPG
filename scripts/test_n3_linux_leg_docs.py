# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Keep the N3 Linux owner sheet synchronized with the runner contract."""

from __future__ import annotations

import json
import re
import shlex
import unittest
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
_OWNER_SHEET_PATH = (
    _REPO_ROOT
    / "openspec"
    / "changes"
    / "v2-opentunnel-sharing-lifecycle"
    / "reports"
    / "n3-linux-owner-sheet.md"
)
_PROCEDURE_PATH = (
    _REPO_ROOT
    / "openspec"
    / "changes"
    / "v2-opentunnel-sharing-lifecycle"
    / "reports"
    / "n3-live-gate-procedure.md"
)
_CONTRACT_PATH = (
    _REPO_ROOT
    / "openspec"
    / "changes"
    / "v2-opentunnel-sharing-lifecycle"
    / "reports"
    / "n3-live-gate-contract.md"
)
_RUNNER_PATH = _REPO_ROOT / "scripts" / "n3_linux_leg" / "run_n3_linux_leg.sh"
_LIVE_DRIVER_PATH = _REPO_ROOT / "scripts" / "n3_live_lifecycle_gate.py"
_OD6_DRIVER_PATH = _REPO_ROOT / "scripts" / "n3_lifecycle_gate.py"
_COMPANION_MANIFEST_PATH = (
    _REPO_ROOT / "packaging" / "opentunnel-v0.6.2.manifest.json"
)
_LIVE_MANIFEST_SHA256 = (
    "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
)
_OD6_MANIFEST_SHA256 = (
    "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
)
_CONFIRMATION_FORMAT = "LINUX-N3-<run-id>-<first-12-sha-hex>"
_RUNNER_COMMAND = "scripts/n3_linux_leg/run_n3_linux_leg.sh"


class N3LinuxLegDocsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.owner_sheet = _OWNER_SHEET_PATH.read_text(encoding="ascii")
        self.runner = _RUNNER_PATH.read_text(encoding="utf-8")

    def test_owner_commands_match_runner_usage_and_parser(self) -> None:
        usage = self.runner.split("<<'EOF'\n", 1)[1].split("\nEOF", 1)[0]
        usage_operations = set(
            re.findall(r"^\s*run_n3_linux_leg\.sh ([a-z-]+)", usage, re.MULTILINE)
        )
        parser_operations = set(
            re.findall(r'\$operation"\s*==\s*"([a-z-]+)"', self.runner)
        )
        self.assertEqual(usage_operations, parser_operations)

        command_blocks = re.findall(
            r"```(?:sh|bash)\n(.*?)```", self.owner_sheet, re.DOTALL
        )
        used_operations: set[str] = set()
        used_flags: set[str] = set()
        for block in command_blocks:
            lines = block.splitlines()
            index = 0
            while index < len(lines):
                if _RUNNER_COMMAND not in lines[index]:
                    index += 1
                    continue
                command_lines = [lines[index].strip()]
                while command_lines[-1].endswith("\\"):
                    command_lines[-1] = command_lines[-1][:-1]
                    index += 1
                    self.assertLess(index, len(lines), "incomplete runner command")
                    command_lines.append(lines[index].strip())
                arguments = shlex.split(" ".join(command_lines))
                command_index = arguments.index(_RUNNER_COMMAND)
                self.assertGreater(command_index + 1, command_index)
                used_operations.add(arguments[command_index + 1])
                used_flags.update(
                    item
                    for item in arguments[command_index + 2 :]
                    if item.startswith("--")
                )
                index += 1

        self.assertTrue(used_operations)
        self.assertLessEqual(used_operations, usage_operations)
        parser_flags = set(re.findall(r"--[a-z][a-z-]*", self.runner))
        self.assertTrue(used_flags)
        self.assertLessEqual(used_flags, parser_flags)

    def test_sheet_safety_requirements_and_size(self) -> None:
        self.assertLessEqual(len(self.owner_sheet.splitlines()), 140)
        self.assertTrue(self.owner_sheet.isascii())
        self.assertIn(_CONFIRMATION_FORMAT, self.owner_sheet)
        self.assertIn("0600", self.owner_sheet)
        self.assertIn("Linux arm64", self.owner_sheet)
        self.assertIn("max 40 characters", self.owner_sheet)
        self.assertIn("uname -s", self.owner_sheet)
        self.assertIn("uname -m", self.owner_sheet)
        self.assertIn("Docker Desktop on a Mac", self.owner_sheet)
        self.assertIn("rehearsal-only", self.owner_sheet)
        self.assertIn("A provider-free rehearsal", self.owner_sheet)
        self.assertIn("--player-bundle", self.owner_sheet)
        self.assertIn("--player-bundle-sidecar", self.owner_sheet)
        self.assertIn("--install-attestation", self.owner_sheet)
        self.assertIn("install_attestation_checked=false", self.owner_sheet)
        procedure = _PROCEDURE_PATH.read_text(encoding="ascii")
        self.assertIn("--player-bundle", procedure)
        self.assertIn("--player-bundle-sidecar", procedure)
        self.assertIn("installed_attestation.py attest", procedure)
        self.assertIn("install_attestation_checked=false", procedure)

    def test_companion_pins_match_packaging_manifest(self) -> None:
        manifest = json.loads(_COMPANION_MANIFEST_PATH.read_text(encoding="ascii"))
        linux = next(
            item
            for item in manifest["platforms"]
            if item["os"] == "linux" and item["arch"] == "arm64"
        )
        self.assertIn(linux["asset_name"], self.owner_sheet)
        self.assertIn(linux["archive_sha256"], self.owner_sheet)
        self.assertIn(
            manifest["sha256sums_provenance"]["sha256"], self.owner_sheet
        )
        self.assertIn(manifest["release_url"], self.owner_sheet)

    def test_v6_digest_and_two_run_procedure_match_contract(self) -> None:
        contract = _CONTRACT_PATH.read_text(encoding="utf-8")
        procedure = _PROCEDURE_PATH.read_text(encoding="utf-8")
        live_driver = _LIVE_DRIVER_PATH.read_text(encoding="utf-8")
        od6_driver = _OD6_DRIVER_PATH.read_text(encoding="utf-8")
        for name, text in (
            ("contract", contract),
            ("procedure", procedure),
            ("live driver", live_driver),
        ):
            with self.subTest(source=name):
                self.assertIn(_LIVE_MANIFEST_SHA256, text)
        for name, text in (
            ("contract", contract),
            ("procedure", procedure),
            ("OD-6 driver", od6_driver),
        ):
            with self.subTest(source=name):
                self.assertIn(_OD6_MANIFEST_SHA256, text)
        self.assertIn("macOS v6 rerun at the final SHA", procedure)
        self.assertIn("Two-run N3 judgement checklist", procedure)


if __name__ == "__main__":
    unittest.main()
