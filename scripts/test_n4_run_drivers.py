# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Run provider-free N4 finalization, prerequisite, run-part, adapter, and driver tests."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_REAL_AGENT_NODE_TEST_PATHS = (
    "web/frontend/e2e/n4-run/external-client-real-https.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-real-ws.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-real-prompt-ledger.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-real-main.node-test.mjs",
)
_NODE_TEST_PATHS = (
    *_REAL_AGENT_NODE_TEST_PATHS,
    "web/frontend/e2e/n4-run/external-client-real-ports.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-schema.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-agent.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-runner.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-handoff.node-test.mjs",
    "web/frontend/e2e/n4-run/external-client-instructions.node-test.mjs",
    "web/frontend/e2e/n4-run/finalize.node-test.mjs",
    "web/frontend/e2e/n4-run/drivers.node-test.mjs",
    "web/frontend/e2e/n4-run/run-gate.node-test.mjs",
    "web/frontend/e2e/n4-run/live/external-handoff.node-test.mjs",
    "web/frontend/e2e/n4-run/live/factory.node-test.mjs",
    "web/frontend/e2e/n4-run/live/host-controller.node-test.mjs",
    "web/frontend/e2e/n4-run/live/live-e2e.node-test.mjs",
    "web/frontend/e2e/n4-run/live/player-client.node-test.mjs",
    "web/frontend/e2e/n4-run/live/ports.contract.node-test.mjs",
    "web/frontend/e2e/n4-run/live/public-host.node-test.mjs",
    "web/frontend/e2e/n4-run/live/provider-ledger.node-test.mjs",
    "web/frontend/e2e/n4-run/live/real-ports-e2e.node-test.mjs",
    "web/frontend/e2e/n4-run/live/real-ports-guards.node-test.mjs",
    "web/frontend/e2e/n4-run/live/real-ports.node-test.mjs",
    "web/frontend/e2e/n4-run/live/real-ports-sys.node-test.mjs",
    "web/frontend/e2e/n4-run/live/verifier-interpreter.node-test.mjs",
    "web/frontend/e2e/n4-run/live/tunnel-controller.node-test.mjs",
    "web/frontend/e2e/n4-run/drivers/drivers-s1-s4.node-test.mjs",
    "web/frontend/e2e/n4-run/drivers/drivers-s5-s6.node-test.mjs",
    "web/frontend/e2e/n4-run/drivers/drivers-s7-s8.node-test.mjs",
)
_NODE_TIMEOUT_SECONDS = 120
_FAIL_SUMMARY = re.compile(r"(?m)^\W*fail\s+0\s*$", re.IGNORECASE | re.ASCII)
_PASS_SUMMARY = re.compile(r"(?m)^\W*pass\s+(\d+)\s*$", re.IGNORECASE | re.ASCII)


def _test_environment() -> dict[str, str]:
    environment = {
        "N4_GATE_TEST_PYTHON": sys.executable,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for name in ("PATH", "HOME", "TMPDIR"):
        value = os.environ.get(name)
        if value is not None:
            environment[name] = value
    return environment


class N4RunDriverTests(unittest.TestCase):
    def test_agent_node_tests_are_registered_in_manifest(self) -> None:
        node_test = "web/frontend/e2e/n4-run/external-client-instructions.node-test.mjs"
        real_ports_test = (
            "web/frontend/e2e/n4-run/external-client-real-ports.node-test.mjs"
        )
        verifier_interpreter_test = (
            "web/frontend/e2e/n4-run/live/verifier-interpreter.node-test.mjs"
        )
        self.assertIn(node_test, _NODE_TEST_PATHS)
        self.assertIn(real_ports_test, _NODE_TEST_PATHS)
        self.assertIn(verifier_interpreter_test, _NODE_TEST_PATHS)

        manifest_path = _REPOSITORY_ROOT / "scripts" / "test_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = [
            entry for entry in manifest["tests"]
            if entry.get("path") == "scripts/test_n4_run_drivers.py"
        ]
        self.assertEqual(len(entries), 1)
        registered_paths = entries[0].get("node_test_paths", [])
        for test_path in (
            *_REAL_AGENT_NODE_TEST_PATHS,
            real_ports_test,
            verifier_interpreter_test,
            node_test,
        ):
            self.assertIn(test_path, _NODE_TEST_PATHS)
            self.assertIn(test_path, registered_paths)
            self.assertTrue((_REPOSITORY_ROOT / test_path).is_file())

    def test_node_driver_contract_tests_run_provider_free(self) -> None:
        node_path = shutil.which("node")
        if node_path is None:
            self.fail("Node.js executable is required for N4 run-driver tests.")

        for test_path in _NODE_TEST_PATHS:
            try:
                result = subprocess.run(
                    [
                        node_path,
                        "--test",
                        "--test-reporter=tap",
                        test_path,
                    ],
                    cwd=_REPOSITORY_ROOT,
                    env=_test_environment(),
                    capture_output=True,
                    text=True,
                    timeout=_NODE_TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                self.fail(
                    f"N4 run-driver tests exceeded the {_NODE_TIMEOUT_SECONDS}-second timeout."
                )

            output = f"{result.stdout}\n{result.stderr}"
            self.assertEqual(0, result.returncode, output)
            self.assertRegex(
                output,
                _FAIL_SUMMARY,
                f"Node test output must report zero failures.\n{output}",
            )
            pass_summary = _PASS_SUMMARY.search(output)
            self.assertIsNotNone(
                pass_summary,
                f"Node test output must report passing tests.\n{output}",
            )
            self.assertGreaterEqual(int(pass_summary.group(1)), 1, output)


if __name__ == "__main__":
    unittest.main()
