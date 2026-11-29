# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
"""Provider-free contract tests for scripts.run_tests."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = REPO_ROOT / "tmp"
RUNNER_SOURCE = REPO_ROOT / "scripts" / "run_tests.py"


def _entry(path: str, tier: str = "core", **extra: Any) -> dict[str, Any]:
    """Build a complete fixture manifest entry."""
    entry: dict[str, Any] = {
        "path": path,
        "kind": "unittest",
        "tier": tier,
        "tripwire_helpers": [],
        "provider_network_markers": [],
        "browser_markers": [],
        "needs_config": False,
    }
    entry.update(extra)
    return entry


class RunnerFixtureTests(unittest.TestCase):
    """Exercise the real CLI against disposable, committed fixture repos."""

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("git") is None:
            raise unittest.SkipTest(
                "git is unavailable; runner fixture repositories require git"
            )
        TMP_ROOT.mkdir(parents=True, exist_ok=True)

    def setUp(self) -> None:
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self._temporary_directory = tempfile.TemporaryDirectory(
            prefix="test-runner-",
            dir=str(TMP_ROOT),
        )
        self.fixture_root = Path(self._temporary_directory.name) / "fixture"
        self.scripts_root = self.fixture_root / "scripts"
        self.scripts_root.mkdir(parents=True, exist_ok=True)
        (self.scripts_root / "__init__.py").write_text("", encoding="ascii")
        self.marker_one = self.scripts_root / "launched_test_one"
        self.marker_two = self.scripts_root / "launched_test_two"
        self._write_test(
            "test_one.py",
            """
import os
import unittest
from pathlib import Path


class FixtureTest(unittest.TestCase):
    def test_environment_and_process(self):
        print("PID=" + str(os.getpid()))
        Path(__file__).with_name("launched_test_one").write_text("launched")
        for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NEQ_TEST_TOKEN", "HTTPS_PROXY"):
            self.assertNotIn(key, os.environ)
""".lstrip(),
        )
        self._write_test(
            "test_two.py",
            """
import os
import unittest
from pathlib import Path


class FixtureTest(unittest.TestCase):
    def test_process(self):
        print("PID=" + str(os.getpid()))
        print("fixture output: cafe\\u00e9")
        Path(__file__).with_name("launched_test_two").write_text("launched")
""".lstrip(),
        )
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_two.py"),
            ]
        )
        self._initialize_git()
        self.run_id = "test-" + uuid.uuid4().hex[:10]

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _write_test(self, name: str, source: str) -> Path:
        path = self.scripts_root / name
        path.write_text(source, encoding="ascii")
        return path

    def _write_manifest(self, entries: list[dict[str, Any]]) -> None:
        manifest = {"schema_version": 1, "tests": entries}
        (self.scripts_root / "test_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="ascii",
        )

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(self.fixture_root), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def _initialize_git(self) -> None:
        self._git("init", "--quiet")
        self._git("add", ".")
        self._git(
            "-c",
            "user.name=Runner Fixture",
            "-c",
            "user.email=runner-fixture@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture",
        )

    def _commit_fixture_additions(self) -> None:
        self._git("add", ".")
        self._git(
            "-c",
            "user.name=Runner Fixture",
            "-c",
            "user.email=runner-fixture@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture additions",
        )

    def _run_runner(
        self,
        *,
        tier: str = "core",
        timeout: str = "10",
        jobs: str = "1",
        extra_args: tuple[str, ...] = (),
        parent_env: dict[str, str] | None = None,
    ) -> tuple[int, str, int, Path]:
        command = [
            sys.executable,
            "-m",
            "scripts.run_tests",
            "--repo-root",
            str(self.fixture_root),
            "--tier",
            tier,
            "--jobs",
            jobs,
            "--timeout",
            timeout,
            "--run-id",
            self.run_id,
            *extra_args,
        ]
        child_env = os.environ.copy()
        if parent_env:
            child_env.update(parent_env)
        process = subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output, _ = process.communicate(timeout=30)
        report_path = (
            self.fixture_root
            / "tmp"
            / "test-runs"
            / self.run_id
            / "report.json"
        )
        return process.returncode, output, process.pid, report_path

    def _read_report(self, report_path: Path) -> dict[str, Any]:
        return json.loads(report_path.read_text(encoding="ascii"))

    def _add_fixture_test(
        self,
        name: str,
        source: str,
        entry: dict[str, Any],
    ) -> None:
        self._write_test(name, source)
        manifest_path = self.scripts_root / "test_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="ascii"))
        manifest["tests"].append(entry)
        self._write_manifest(manifest["tests"])
        self._commit_fixture_additions()

    def test_missing_manifest_entry_fails_before_any_child_starts(self) -> None:
        self._write_manifest([_entry("scripts/test_one.py")])

        return_code, output, _, _ = self._run_runner()

        self.assertNotEqual(return_code, 0)
        self.assertIn("unclassified candidate test file: scripts/test_two.py", output)
        self.assertFalse(self.marker_one.exists())
        self.assertFalse(self.marker_two.exists())

    def test_duplicate_manifest_path_fails_before_any_child_starts(self) -> None:
        duplicate = _entry("scripts/test_one.py")
        self._write_manifest([duplicate, dict(duplicate), _entry("scripts/test_two.py")])

        return_code, output, _, _ = self._run_runner()

        self.assertNotEqual(return_code, 0)
        self.assertIn("duplicate manifest path: scripts/test_one.py", output)
        self.assertFalse(self.marker_one.exists())
        self.assertFalse(self.marker_two.exists())

    def test_malformed_and_incomplete_quarantine_metadata_fail_closed(self) -> None:
        quarantine = _entry("scripts/test_one.py", "quarantine")
        quarantine["reason"] = "Known baseline failure."
        quarantine["first_seen_sha"] = "not-a-full-sha"
        quarantine["owner"] = ""
        self._write_manifest([quarantine, _entry("scripts/test_two.py")])

        return_code, output, _, _ = self._run_runner()

        self.assertNotEqual(return_code, 0)
        self.assertIn("quarantine entry scripts/test_one.py", output)
        self.assertIn("first_seen_sha", output)
        self.assertIn("owner", output)
        self.assertFalse(self.marker_one.exists())
        self.assertFalse(self.marker_two.exists())

    def test_manifest_entry_for_missing_file_fails_before_launch(self) -> None:
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_missing.py"),
            ]
        )

        return_code, output, _, _ = self._run_runner()

        self.assertNotEqual(return_code, 0)
        self.assertIn("manifest file does not exist: scripts/test_missing.py", output)
        self.assertFalse(self.marker_one.exists())
        self.assertFalse(self.marker_two.exists())

    def test_files_use_distinct_processes_and_provider_keys_are_absent(self) -> None:
        fake_secrets = {
            "OPENAI_API_KEY": "fake-test-value",
            "ANTHROPIC_API_KEY": "fake-test-value",
            "NEQ_TEST_TOKEN": "fake-test-value",
            "HTTPS_PROXY": "http://fake.invalid",
        }
        with mock.patch.dict(os.environ, fake_secrets):
            return_code, output, runner_pid, report_path = self._run_runner(
                jobs="2"
            )

        self.assertEqual(return_code, 0, output)
        report = self._read_report(report_path)
        self.assertEqual(
            [item["path"] for item in report["per_file"]],
            ["scripts/test_one.py", "scripts/test_two.py"],
        )
        pids = []
        for result in report["per_file"]:
            pid_line = next(
                line for line in result["output_tail"] if line.startswith("PID=")
            )
            pids.append(int(pid_line.removeprefix("PID=")))
        self.assertEqual(len(set(pids)), 2)
        self.assertNotIn(runner_pid, pids)
        self.assertNotIn(os.getpid(), pids)
        self.assertNotIn("OPENAI_API_KEY", report["child_environment_keys"])
        self.assertNotIn("ANTHROPIC_API_KEY", report["child_environment_keys"])
        self.assertNotIn("NEQ_TEST_TOKEN", report["child_environment_keys"])
        self.assertNotIn("HTTPS_PROXY", report["child_environment_keys"])
        self.assertIn("cafe\\xe9", " ".join(report["per_file"][1]["output_tail"]))
        output.encode("ascii")

    def test_all_skipped_file_is_pass_and_missing_path_reason_is_retained(self) -> None:
        self._write_test(
            "test_one.py",
            """
import unittest


class FixtureTest(unittest.TestCase):
    def test_skip(self):
        print("missing required path: tmp/fixture-only.json")
        self.skipTest("missing required path: tmp/fixture-only.json")
""".lstrip(),
        )
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_two.py"),
            ]
        )

        return_code, output, _, report_path = self._run_runner()

        self.assertEqual(return_code, 0, output)
        report = self._read_report(report_path)
        result = next(
            item for item in report["per_file"] if item["path"] == "scripts/test_one.py"
        )
        self.assertEqual(result["status"], "skip")
        self.assertEqual(result["skip_count"], 1)
        self.assertTrue(
            any("missing required path: tmp/fixture-only.json" in reason
                for reason in result["skip_reasons"])
        )
        self.assertEqual(report["totals"]["pass"], 2)
        self.assertEqual(report["totals"]["skip_files"], 1)

    def test_timeout_kills_process_group_and_is_reported(self) -> None:
        marker = self.scripts_root / "grandchild_terminated"
        marker_literal = repr(str(marker))
        self._write_test(
            "test_one.py",
            (
                "import subprocess\n"
                "import sys\n"
                "import time\n"
                "import unittest\n"
                "from pathlib import Path\n"
                "\n"
                "class FixtureTest(unittest.TestCase):\n"
                "    def test_timeout(self):\n"
                "        marker = " + marker_literal + "\n"
                "        child_code = '''import signal\\n"
                "import time\\n"
                "from pathlib import Path\\n"
                "def stop(signum, frame):\\n"
                "    Path(" + marker_literal + ").write_text(\"terminated\")\\n"
                "    raise SystemExit(0)\\n"
                "signal.signal(signal.SIGTERM, stop)\\n"
                "time.sleep(60)\\n"
                "'''\n"
                "        subprocess.Popen([sys.executable, \"-c\", child_code])\n"
                "        Path(__file__).with_name(\"grandchild_pid\").write_text(\"started\")\n"
                "        time.sleep(60)\n"
            ),
        )
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_two.py"),
            ]
        )

        return_code, output, _, report_path = self._run_runner(timeout="1")

        self.assertNotEqual(return_code, 0)
        report = self._read_report(report_path)
        result = next(
            item for item in report["per_file"] if item["path"] == "scripts/test_one.py"
        )
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(marker.exists(), "timeout should signal the whole process group")

    def test_failing_test_returns_nonzero_and_writes_report(self) -> None:
        self._write_test(
            "test_one.py",
            """
import unittest


class FixtureTest(unittest.TestCase):
    def test_failure(self):
        self.assertEqual(1, 2)
""".lstrip(),
        )
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_two.py"),
            ]
        )

        return_code, output, _, report_path = self._run_runner()

        self.assertNotEqual(return_code, 0)
        self.assertIn("[FAIL] scripts/test_one.py", output)
        self.assertTrue(report_path.is_file())
        report = self._read_report(report_path)
        result = next(
            item for item in report["per_file"] if item["path"] == "scripts/test_one.py"
        )
        self.assertEqual(result["status"], "fail")
        self.assertEqual(report["source_sha"], self._git("rev-parse", "HEAD").stdout.strip())

    def test_all_tier_includes_quarantine_and_never_runs_manual(self) -> None:
        manual_marker = self.scripts_root / "launched_test_manual"
        self._add_fixture_test(
            "test_quarantine.py",
            """
import unittest


class FixtureTest(unittest.TestCase):
    def test_quarantine_failure(self):
        self.fail("intentional quarantine failure")
""".lstrip(),
            _entry(
                "scripts/test_quarantine.py",
                "quarantine",
                reason="Intentional fixture baseline failure.",
                first_seen_sha="ce6fdccde2b5df38cfef94a85e4a1c4d04518189",
                owner="fixture-owner",
            ),
        )
        self._add_fixture_test(
            "test_manual.py",
            (
                "from pathlib import Path\n"
                "import unittest\n"
                "class FixtureTest(unittest.TestCase):\n"
                "    def test_should_not_run(self):\n"
                "        Path(__file__).with_name(\"launched_test_manual\").write_text(\"bad\")\n"
            ),
            _entry(
                "scripts/test_manual.py",
                "manual",
                external_resource="external provider",
            ),
        )

        return_code, output, _, report_path = self._run_runner(tier="all")

        self.assertNotEqual(return_code, 0)
        self.assertIn("[FAIL] scripts/test_quarantine.py", output)
        report = self._read_report(report_path)
        selected_paths = [item["path"] for item in report["per_file"]]
        self.assertIn("scripts/test_quarantine.py", selected_paths)
        self.assertNotIn("scripts/test_manual.py", selected_paths)
        self.assertEqual(report["totals"]["fail"], 1)
        self.assertEqual(report["totals"]["not_run"], 1)
        self.assertEqual(report["not_run"][0]["external_resource"], "external provider")
        self.assertFalse(manual_marker.exists())

    def test_provider_tripwire_output_is_counted_and_not_a_pass(self) -> None:
        self._write_test(
            "test_one.py",
            """
import unittest


class FixtureTest(unittest.TestCase):
    def test_tripwire_marker(self):
        print("core-chat tripwire: openai.OpenAI")
""".lstrip(),
        )
        self._write_manifest(
            [
                _entry("scripts/test_one.py"),
                _entry("scripts/test_two.py"),
            ]
        )

        return_code, output, _, report_path = self._run_runner()

        self.assertNotEqual(return_code, 0)
        report = self._read_report(report_path)
        result = next(
            item for item in report["per_file"] if item["path"] == "scripts/test_one.py"
        )
        self.assertEqual(result["provider_calls"], 1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(report["provider_calls"], 1)

    def test_list_prints_selection_without_launching(self) -> None:
        return_code, output, _, report_path = self._run_runner(
            extra_args=("--list",)
        )

        self.assertEqual(return_code, 0, output)
        self.assertIn("[SELECT] scripts/test_one.py", output)
        self.assertFalse(self.marker_one.exists())
        self.assertFalse(self.marker_two.exists())
        self.assertFalse(report_path.exists())

    def test_subprocess_calls_do_not_enable_shell_true(self) -> None:
        tree = ast.parse(RUNNER_SOURCE.read_text(encoding="ascii"))
        shell_true = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and any(
                keyword.arg == "shell"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in node.keywords
            )
        ]

        self.assertEqual(shell_true, [])


if __name__ == "__main__":
    unittest.main()
