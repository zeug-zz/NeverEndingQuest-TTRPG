# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free tests for N4 host-side evidence bundle verification."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from scripts.n4_gate import manifest
from scripts.n4_gate.collector import VerificationResult
from scripts.n4_gate.collector import verify_bundle
from scripts.n4_gate.evidence_api import hash_regular_file
from scripts.n4_gate.evidence_api import safe_regular_file
from scripts.n4_gate.evidence_api import verify_checksums


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_DRAFT_PATH = (
    _REPOSITORY_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-live-manifest.draft.json"
)
_CLIENT_IDENTITY = {
    "windows-chrome": ("windows", "chrome"),
    "windows-edge": ("windows", "edge"),
    "linux-chrome": ("linux", "chrome"),
    "linux-firefox": ("linux", "firefox"),
    "macos-safari": ("macos", "safari"),
    "macos-chrome": ("macos", "chrome"),
}


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n",
        encoding="ascii",
    )


def _write_sums(root: Path) -> None:
    lines: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.name == "SHA256SUMS":
            continue
        if path.is_symlink():
            raise AssertionError("fixture checksum writer refuses symlinks")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(digest + "  " + relative)
    (root / "SHA256SUMS").write_text(
        "\n".join(lines) + "\n",
        encoding="ascii",
    )


def _result_path(
    root: Path,
    *,
    cell_id: str = "macos-arm64__windows-chrome",
    scenario_id: str = "S1",
    party_shape: str = "1pc",
) -> Path:
    return (
        root
        / "cells"
        / cell_id
        / scenario_id
        / party_shape
        / "result.json"
    )


def _frozen_manifest() -> dict[str, object]:
    fixture = json.loads(_DRAFT_PATH.read_text(encoding="ascii"))
    fixture["description"] = "Frozen in-test manifest fixture."
    fixture["status"] = "frozen"
    fixture["model_provider_route"] = "test-approved-provider-route"
    matrix = fixture["matrix"]
    assert isinstance(matrix, dict)
    cells = matrix["cells"]
    assert isinstance(cells, list)
    for cell in cells:
        assert isinstance(cell, dict)
        cell["owner_approved"] = True
    return fixture


def _external_proof() -> dict[str, object]:
    return {
        "client_egress_sha256": "1" * 64,
        "host_egress_sha256": "2" * 64,
        "host_lan_cidrs": ["192.168.1.0/24"],
        "client_routes_avoid_host_lan": True,
        "route_evidence_sha256": "3" * 64,
        "operator_attests_different_network": True,
        "client_target_hostname": "join.example.com",
        "request_scheme": "https",
        "observed_at_utc": "2026-12-06T12:15:00Z",
        "dns_a_records": ["1.1.1.1"],
        "dns_aaaa_records": ["2606:4700:4700::1111"],
        "tls_chain_valid": True,
        "tls_hostname_match": True,
        "tls_certificate_valid": True,
        "certificate_fingerprint_sha256": "4" * 64,
        "hosts_file_override_absent": True,
        "os_proxy_override_absent": True,
        "browser_proxy_override_absent": True,
        "request_target_not_local_or_private": True,
        "no_direct_route_to_host_lan": True,
        "host_access_only_configured_ingress": True,
        "host_access_record_sha256": "5" * 64,
        "forwarded_client_ip_headers_trusted": False,
    }


class N4GateCollectorTests(unittest.TestCase):
    def _build_bundle(
        self,
        *,
        frozen: bool = True,
        include_results: bool = True,
    ) -> tuple[Path, Path, dict[str, object], str]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        root = base / "bundle"
        root.mkdir()
        fixture = _frozen_manifest() if frozen else json.loads(
            _DRAFT_PATH.read_text(encoding="ascii")
        )
        manifest_path = base / "manifest.json"
        _write_json(manifest_path, fixture)
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        source_sha = "a" * 40
        run_id = "n4-20261206T120000Z-synthetic"
        hosts = fixture["matrix"]["hosts"]
        _write_json(
            root / "run.json",
            {
                "run_id": run_id,
                "source_sha": source_sha,
                "clean_tree": True,
                "manifest_sha256": digest,
                "booking_digest": digest,
                "preflight_digest": digest,
                "started_utc": "2026-12-06T12:00:00Z",
                "ended_utc": "2026-12-06T12:30:00Z",
                "host_lanes": hosts,
                "tunnel_creations": {
                    "macos-arm64": 1,
                    "linux-arm64": 1,
                },
            },
        )
        _write_json(
            root / "preflight" / "n4-preflight-report.json",
            {
                "run_id": run_id,
                "manifest_sha256": digest,
                "booking_digest": digest,
                "preflight_digest": digest,
                "source_identity": {
                    "git_sha": source_sha,
                    "git_worktree_state": "clean",
                    "git_worktree_clean": True,
                },
                "provider_attempts": 0,
                "tunnel_creations": 0,
                "network_contacts": 0,
                "checks": [
                    {
                        "id": check_id,
                        "expected": expected,
                        "observed": observed,
                        "verdict": "READY_FOR_PRIMARY_REVIEW",
                    }
                    for check_id, expected, observed in (
                        (
                            "run-id-format",
                            "n4-<utc yyyymmddThhmmssZ>-<slug>",
                            run_id,
                        ),
                        (
                            "manifest-digest-binding",
                            "raw-byte SHA-256 matches booking and preflight digests",
                            {
                                "booking_matches": True,
                                "preflight_matches": True,
                            },
                        ),
                        ("manifest-freeze-readiness", "freeze-ready", "freeze-ready"),
                        (
                            "evidence-directory",
                            "contained and empty before report write",
                            "contained-and-empty",
                        ),
                    )
                ],
                "verdict": "READY_FOR_PRIMARY_REVIEW",
            },
        )

        matrix = fixture["matrix"]
        assert isinstance(matrix, dict)
        cells = matrix["cells"]
        assert isinstance(cells, list)
        scenarios = fixture["scenarios"]
        assert isinstance(scenarios, list)
        scenario_by_id = {
            item["id"]: item for item in scenarios if isinstance(item, dict)
        }
        ledger_attempts: list[dict[str, object]] = []
        ledger_pairs: set[tuple[str, str]] = set()
        if include_results:
            for cell in cells:
                assert isinstance(cell, dict)
                host = cell["host"]
                client_id = cell["client"]
                cell_id = str(host) + "__" + str(client_id)
                client_os, browser = _CLIENT_IDENTITY[str(client_id)]
                scenario_ids = cell["scenarios"]
                assert isinstance(scenario_ids, list)
                for scenario_id in scenario_ids:
                    scenario = scenario_by_id[str(scenario_id)]
                    shape_list = scenario["party_shapes"]
                    assertion_ids = scenario["assertion_ids"]
                    assert isinstance(shape_list, list)
                    assert isinstance(assertion_ids, list)
                    for party_shape in shape_list:
                        result = {
                            "cell": cell_id,
                            "scenario": scenario_id,
                            "party_shape": party_shape,
                            "seed_identity": {
                                "fixture_id": fixture["seed_identity"]["fixture_id"],
                                "sha256": "6" * 64,
                            },
                            "client": {
                                "os": client_os,
                                "os_version": "1.0",
                                "browser": browser,
                                "browser_version": "1.0.0",
                            },
                            "external_network_proof": _external_proof(),
                            "assertions": [
                                {
                                    "id": assertion_id,
                                    "expected": "declared assertion",
                                    "observed": "synthetic observation",
                                    "verdict": "ok",
                                }
                                for assertion_id in assertion_ids
                            ],
                        }
                        _write_json(
                            _result_path(
                                root,
                                cell_id=cell_id,
                                scenario_id=str(scenario_id),
                                party_shape=str(party_shape),
                            ),
                            result,
                        )
                    ledger_pair = (str(host), str(scenario_id))
                    if host in hosts and ledger_pair not in ledger_pairs:
                        ledger_pairs.add(ledger_pair)
                        ledger_attempts.append(
                            {
                                "host": host,
                                "scenario": scenario_id,
                                "task": "gameplay",
                                "attempt": 1,
                                "model": "synthetic-model",
                                "provider": "synthetic-provider",
                                "retry_or_fallback": False,
                                "cost_cents": 0,
                            }
                        )

        _write_json(
            root / "provider" / "ledger.json",
            {"attempts": ledger_attempts},
        )
        _write_json(
            root / "teardown.json",
            {
                "owned_processes_stopped": True,
                "port_8360_free": True,
                "port_8370_free": True,
                "public_url_unreachable": True,
                "public_url_unreachable_proof_sha256": "7" * 64,
                "port_8357_touched": False,
                "gate_identity_revoked_or_deleted": True,
                "redacted_evidence_retained": True,
            },
        )
        _write_sums(root)
        return root, manifest_path, fixture, digest

    def _verify(
        self,
        root: Path,
        manifest_path: Path,
        digest: str,
        *,
        booking_digest: str | None = None,
        preflight_digest: str | None = None,
        marker_file: Path | None = None,
    ) -> VerificationResult:
        return verify_bundle(
            root,
            manifest_path=manifest_path,
            booking_digest=booking_digest or digest,
            preflight_digest=preflight_digest or digest,
            marker_file=marker_file,
        )

    def _rewrite_manifest_binding(
        self,
        root: Path,
        manifest_path: Path,
        fixture: dict[str, object],
    ) -> str:
        _write_json(manifest_path, fixture)
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        run_path = root / "run.json"
        run = json.loads(run_path.read_text(encoding="ascii"))
        run["manifest_sha256"] = digest
        run["booking_digest"] = digest
        run["preflight_digest"] = digest
        _write_json(run_path, run)
        preflight_path = root / "preflight" / "n4-preflight-report.json"
        preflight = json.loads(preflight_path.read_text(encoding="ascii"))
        preflight["manifest_sha256"] = digest
        preflight["booking_digest"] = digest
        preflight["preflight_digest"] = digest
        _write_json(preflight_path, preflight)
        _write_sums(root)
        return digest

    def _set_caps(
        self,
        fixture: dict[str, object],
        *,
        attempt_levels: tuple[int, int, int] = (4, 32, 64),
        cost_levels: tuple[int, int, int] = (25, 200, 400),
    ) -> None:
        caps = fixture["caps"]
        assert isinstance(caps, dict)
        attempts = caps["provider_attempts"]
        costs = caps["provider_cost_usd_cents"]
        assert isinstance(attempts, dict)
        assert isinstance(costs, dict)
        attempt_names = (
            "per_scenario_per_host_run",
            "per_host_run",
            "both_host_runs",
        )
        cost_names = attempt_names
        for name, value in zip(attempt_names, attempt_levels):
            entry = attempts[name]
            assert isinstance(entry, dict)
            entry["attempts"] = value
        for name, value in zip(cost_names, cost_levels):
            entry = costs[name]
            assert isinstance(entry, dict)
            entry["usd_cents"] = value

    def _write_ledger(self, root: Path, attempts: list[dict[str, object]]) -> None:
        _write_json(root / "provider" / "ledger.json", {"attempts": attempts})
        _write_sums(root)

    def _cli(
        self,
        root: Path,
        manifest_path: Path,
        digest: str,
        *extra: str,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONPATH"] = os.pathsep.join(
            item
            for item in (
                str(_REPOSITORY_ROOT),
                environment.get("PYTHONPATH", ""),
            )
            if item
        )
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.n4_gate.collector",
                "verify",
                str(root),
                "--manifest",
                str(manifest_path),
                "--booking-digest",
                digest,
                "--preflight-digest",
                digest,
                *extra,
            ],
            cwd=_REPOSITORY_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_complete_bundle_is_ready_and_never_emits_pass(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", result.verdict)
        self.assertEqual((), result.reasons)
        self.assertTrue(
            _result_path(root, scenario_id="S3", party_shape="1pc").is_file()
        )
        self.assertTrue(
            _result_path(root, scenario_id="S3", party_shape="4pc").is_file()
        )
        output = result.verdict + "\n" + "\n".join(result.reasons)
        self.assertNotIn("PASS", output)

    def test_every_manifest_party_shape_is_required_including_s3_both(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        self.assertTrue(
            _result_path(root, scenario_id="S3", party_shape="1pc").is_file()
        )
        self.assertTrue(
            _result_path(root, scenario_id="S3", party_shape="4pc").is_file()
        )
        valid = self._verify(root, manifest_path, digest)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", valid.verdict)

        missing_shape = _result_path(root, scenario_id="S3", party_shape="4pc")
        missing_shape.unlink()
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("result_missing", result.reasons)

    def test_n3_public_evidence_api_wraps_checksum_and_regular_file_helpers(self) -> None:
        root, _manifest_path, _fixture, _digest = self._build_bundle()
        verify_checksums(root)
        path = root / "run.json"
        metadata = safe_regular_file(path)
        self.assertGreater(metadata.st_size, 0)
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(),
            hash_regular_file(path),
        )

    def test_each_missing_required_artifact_is_blocked(self) -> None:
        missing_cases = (
            ("run.json", "run_missing"),
            ("provider/ledger.json", "ledger_missing"),
            ("teardown.json", "teardown_missing"),
            (
                "preflight/n4-preflight-report.json",
                "preflight_missing",
            ),
            (
                "cells/macos-arm64__windows-chrome/S1/1pc/result.json",
                "result_missing",
            ),
        )
        for relative, expected_reason in missing_cases:
            with self.subTest(artifact=relative):
                root, manifest_path, _fixture, digest = self._build_bundle()
                (root / relative).unlink()
                _write_sums(root)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("BLOCKED", result.verdict)
                self.assertIn(expected_reason, result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        (root / "SHA256SUMS").unlink()
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("checksums_missing", result.reasons)

    def test_missing_manifest_required_assertion_or_proof_is_blocked(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        result = json.loads(result_path.read_text(encoding="ascii"))
        result.pop("external_network_proof")
        _write_json(result_path, result)
        _write_sums(root)
        outcome = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", outcome.verdict)
        self.assertIn("external_proof_incomplete", outcome.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        result = json.loads(result_path.read_text(encoding="ascii"))
        result["assertions"] = []
        _write_json(result_path, result)
        _write_sums(root)
        outcome = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", outcome.verdict)
        self.assertIn("assertions_missing", outcome.reasons)

    def test_unknown_provider_cost_is_blocked(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        ledger_path = root / "provider" / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="ascii"))
        ledger["attempts"][0]["cost_cents"] = "unknown"
        _write_json(ledger_path, ledger)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("provider_cost_unknown", result.reasons)

    def test_checksum_tampering_and_unlisted_or_removed_files_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        original = result_path.read_bytes()
        self.assertIn(b"synthetic observation", original)
        result_path.write_bytes(original.replace(b"synthetic", b"tampered!", 1))
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("checksums_invalid", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        (root / "unlisted.log").write_text("synthetic extra file\n", encoding="ascii")
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("checksums_invalid", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        _result_path(root).unlink()
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("checksums_invalid", result.reasons)
        self.assertIn("result_missing", result.reasons)

    def test_duplicate_cell_scenario_shape_and_unapproved_scenario_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        original_path = _result_path(root)
        duplicate = json.loads(original_path.read_text(encoding="ascii"))
        _write_json(
            root / "cells/duplicate-cell/S1/1pc/result.json",
            duplicate,
        )
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("duplicate_result", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        result_value = json.loads(result_path.read_text(encoding="ascii"))
        result_value["scenario"] = "S9"
        _write_json(result_path, result_value)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("scenario_not_approved", result.reasons)

    def test_party_shape_not_declared_for_scenario_fails(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root, party_shape="4pc")
        result_value = json.loads(
            _result_path(root).read_text(encoding="ascii")
        )
        result_value["party_shape"] = "4pc"
        _write_json(result_path, result_value)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("party_shape_invalid", result.reasons)

    def test_result_party_shape_must_match_path_shape(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root, scenario_id="S3", party_shape="4pc")
        result_value = json.loads(result_path.read_text(encoding="ascii"))
        result_value["party_shape"] = "1pc"
        _write_json(result_path, result_value)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("result_identity_mismatch", result.reasons)

    def test_failed_assertion_and_identity_mismatches_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        result_value = json.loads(result_path.read_text(encoding="ascii"))
        result_value["assertions"][0]["verdict"] = "not-ok"
        _write_json(result_path, result_value)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("assertion_failed", result.reasons)

        for field in ("booking_digest", "preflight_digest"):
            with self.subTest(digest_field=field):
                root, manifest_path, _fixture, digest = self._build_bundle()
                wrong_digest = "0" * 64
                arguments = (
                    {"booking_digest": wrong_digest}
                    if field == "booking_digest"
                    else {"preflight_digest": wrong_digest}
                )
                result = self._verify(
                    root,
                    manifest_path,
                    digest,
                    **arguments,
                )
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("manifest_digest_mismatch", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("manifest_digest_mismatch", result.reasons)

    def test_run_and_preflight_inconsistencies_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        run_path = root / "run.json"
        run = json.loads(run_path.read_text(encoding="ascii"))
        run["manifest_sha256"] = "0" * 64
        _write_json(run_path, run)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("run_manifest_digest_mismatch", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        preflight_path = root / "preflight" / "n4-preflight-report.json"
        preflight = json.loads(preflight_path.read_text(encoding="ascii"))
        preflight["provider_attempts"] = 1
        _write_json(preflight_path, preflight)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("preflight_activity_detected", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        preflight_path = root / "preflight" / "n4-preflight-report.json"
        preflight = json.loads(preflight_path.read_text(encoding="ascii"))
        preflight["source_identity"]["git_worktree_state"] = "unknown"
        _write_json(preflight_path, preflight)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("preflight_identity_mismatch", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        preflight_path = root / "preflight" / "n4-preflight-report.json"
        preflight = json.loads(preflight_path.read_text(encoding="ascii"))
        preflight["checks"][0]["id"] = "unrelated-ready-check"
        _write_json(preflight_path, preflight)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("preflight_incomplete", result.reasons)

    def test_provider_attempt_caps_at_scenario_host_and_both_hosts(self) -> None:
        cases: tuple[
            tuple[str, tuple[int, int, int], list[tuple[str, str, int]]],
            ...,
        ] = (
            (
                "scenario",
                (1, 2, 3),
                [
                    ("macos-arm64", "S1", 1),
                    ("macos-arm64", "S1", 1),
                ],
            ),
            (
                "host",
                (1, 2, 3),
                [
                    ("macos-arm64", "S1", 1),
                    ("macos-arm64", "S2", 1),
                    ("macos-arm64", "S3", 1),
                ],
            ),
            (
                "both-hosts",
                (1, 2, 3),
                [
                    ("macos-arm64", "S1", 1),
                    ("macos-arm64", "S2", 1),
                    ("linux-arm64", "S1", 1),
                    ("linux-arm64", "S2", 1),
                ],
            ),
        )
        for label, levels, ledger_shape in cases:
            with self.subTest(cap=label):
                root, manifest_path, fixture, _old_digest = self._build_bundle()
                self._set_caps(fixture, attempt_levels=levels)
                digest = self._rewrite_manifest_binding(root, manifest_path, fixture)
                attempts = [
                    {
                        "host": host,
                        "scenario": scenario,
                        "task": "task-" + str(index),
                        "attempt": 1,
                        "model": "synthetic-model",
                        "provider": "synthetic-provider",
                        "retry_or_fallback": False,
                        "cost_cents": 0,
                    }
                    for index, (host, scenario, _cost) in enumerate(ledger_shape)
                ]
                self._write_ledger(root, attempts)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("provider_cap_exceeded", result.reasons)

    def test_provider_cost_caps_at_scenario_host_and_both_hosts(self) -> None:
        cases: tuple[
            tuple[str, tuple[int, int, int], list[tuple[str, str, int]]],
            ...,
        ] = (
            ("scenario", (10, 20, 30), [("macos-arm64", "S1", 11)]),
            (
                "host",
                (25, 40, 80),
                [
                    ("macos-arm64", "S1", 25),
                    ("macos-arm64", "S2", 25),
                ],
            ),
            (
                "both-hosts",
                (10, 20, 30),
                [
                    ("macos-arm64", "S1", 10),
                    ("macos-arm64", "S2", 10),
                    ("linux-arm64", "S1", 10),
                    ("linux-arm64", "S2", 10),
                ],
            ),
        )
        for label, levels, ledger_shape in cases:
            with self.subTest(cap=label):
                root, manifest_path, fixture, _old_digest = self._build_bundle()
                self._set_caps(fixture, cost_levels=levels)
                digest = self._rewrite_manifest_binding(root, manifest_path, fixture)
                attempts = [
                    {
                        "host": host,
                        "scenario": scenario,
                        "task": "cost-" + str(index),
                        "attempt": 1,
                        "model": "synthetic-model",
                        "provider": "synthetic-provider",
                        "retry_or_fallback": False,
                        "cost_cents": cost,
                    }
                    for index, (host, scenario, cost) in enumerate(ledger_shape)
                ]
                self._write_ledger(root, attempts)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("provider_cap_exceeded", result.reasons)

    def test_tunnel_cap_and_teardown_failures_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        run_path = root / "run.json"
        run = json.loads(run_path.read_text(encoding="ascii"))
        run["tunnel_creations"]["macos-arm64"] = 3
        _write_json(run_path, run)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("tunnel_cap_exceeded", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        run_path = root / "run.json"
        run = json.loads(run_path.read_text(encoding="ascii"))
        run.pop("tunnel_creations")
        _write_json(run_path, run)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("tunnel_counts_incomplete", result.reasons)

        failure_fields = (
            ("owned_processes_stopped", False),
            ("port_8360_free", False),
            ("port_8370_free", False),
            ("public_url_unreachable", False),
            ("port_8357_touched", True),
        )
        for field, value in failure_fields:
            with self.subTest(teardown_field=field):
                root, manifest_path, _fixture, digest = self._build_bundle()
                teardown_path = root / "teardown.json"
                teardown = json.loads(teardown_path.read_text(encoding="ascii"))
                teardown[field] = value
                _write_json(teardown_path, teardown)
                _write_sums(root)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("teardown_failed", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        teardown_path = root / "teardown.json"
        teardown = json.loads(teardown_path.read_text(encoding="ascii"))
        teardown["public_url_unreachable_proof_sha256"] = None
        _write_json(teardown_path, teardown)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("teardown_failed", result.reasons)

    def test_marker_scan_fails_without_echoing_marker(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        marker_path = root.parent / "n4-marker-file"
        marker_value = b"planted_marker_for_n4_test_012345"
        marker_path.write_bytes(marker_value)
        marker_path.chmod(0o600)
        self.addCleanup(lambda: marker_path.unlink(missing_ok=True))
        (root / "client.log").write_bytes(b"client output " + marker_value + b"\n")
        _write_sums(root)
        result = self._verify(
            root,
            manifest_path,
            digest,
            marker_file=marker_path,
        )
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("bundle_marker_found", result.reasons)
        cli = self._cli(
            root,
            manifest_path,
            digest,
            "--secret-file",
            str(marker_path),
        )
        self.assertNotEqual(0, cli.returncode)
        self.assertIn("bundle_marker_found", cli.stdout)
        self.assertNotIn(marker_value.decode("ascii"), cli.stdout + cli.stderr)

    def test_forbidden_fields_and_values_fail_closed_without_echo(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        result_path = _result_path(root)
        result_value = json.loads(result_path.read_text(encoding="ascii"))
        result_value["cookie"] = "planted_marker_cookie_value"
        result_value["authorization"] = "Bearer planted_marker_header"
        result_value["invitation_url"] = (
            "https://public.example.test/join/planted_marker_path"
        )
        _write_json(result_path, result_value)
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("manifest_secret_field", result.reasons)
        self.assertIn("manifest_secret_value", result.reasons)
        cli = self._cli(root, manifest_path, digest)
        self.assertNotEqual(0, cli.returncode)
        self.assertNotIn("planted_marker_cookie_value", cli.stdout + cli.stderr)
        self.assertNotIn("public.example.test", cli.stdout + cli.stderr)

    def test_non_ascii_bundle_content_fails(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        (root / "client.log").write_bytes(b"non-ascii \xc3\xa9\n")
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("bundle_non_ascii", result.reasons)

    def test_local_target_hostname_fails(self) -> None:
        for hostname in ("localhost", "192.168.1.4", "host.lan"):
            with self.subTest(hostname=hostname):
                root, manifest_path, _fixture, digest = self._build_bundle()
                result_path = _result_path(root)
                result_value = json.loads(result_path.read_text(encoding="ascii"))
                result_value["external_network_proof"][
                    "client_target_hostname"
                ] = hostname
                _write_json(result_path, result_value)
                _write_sums(root)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("client_target_unsafe", result.reasons)

    def test_symlink_and_checksum_path_escape_fail(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        outside = root.parent / "outside-evidence.txt"
        outside.write_text("synthetic outside data\n", encoding="ascii")
        link_path = root / "outside-link.txt"
        link_path.symlink_to(outside)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("bundle_file_unsafe", result.reasons)

        root, manifest_path, _fixture, digest = self._build_bundle()
        sums_path = root / "SHA256SUMS"
        sums_path.write_text(
            sums_path.read_text(encoding="ascii") + "0" * 64 + "  ../outside.txt\n",
            encoding="ascii",
        )
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("checksums_invalid", result.reasons)

    def test_row_scoped_client_artifacts_are_allowed_and_checksummed(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        row = root / "cells" / "macos-arm64__windows-chrome" / "S1" / "1pc"
        image_path = row / "client" / "capture.png"
        image_path.parent.mkdir()
        image_path.write_bytes(b"\x89PNG\r\n\x1a\nsynthetic image bytes")
        (image_path.parent / "trace.log").write_text(
            "synthetic redacted trace\n", encoding="ascii"
        )
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", result.verdict)
        self.assertEqual((), result.reasons)

        image_path.write_bytes(b"\x89PNG\r\n\x1a\nchanged image bytes")
        tampered = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", tampered.verdict)
        self.assertIn("checksums_invalid", tampered.reasons)

    def test_draft_manifest_is_blocked(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle(
            frozen=False,
            include_results=False,
        )
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", result.verdict)
        self.assertIn("manifest_not_frozen", result.reasons)

    def test_cli_exit_codes_report_out_and_content_safety(self) -> None:
        root, manifest_path, _fixture, digest = self._build_bundle()
        cli = self._cli(root, manifest_path, digest)
        self.assertEqual(0, cli.returncode)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW\n", cli.stdout)
        self.assertEqual("", cli.stderr)
        self.assertNotIn("PASS", cli.stdout + cli.stderr)

        report_path = root.parent / "verification-report.json"
        report_cli = self._cli(
            root,
            manifest_path,
            digest,
            "--report-out",
            str(report_path),
        )
        self.assertEqual(0, report_cli.returncode)
        report = json.loads(report_path.read_text(encoding="ascii"))
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", report["verdict"])
        self.assertEqual([], report["reasons"])

        inside_report = root / "verification-report.json"
        unsafe_report_cli = self._cli(
            root,
            manifest_path,
            digest,
            "--report-out",
            str(inside_report),
        )
        self.assertNotEqual(0, unsafe_report_cli.returncode)
        self.assertIn("report_path_unsafe", unsafe_report_cli.stdout)
        self.assertFalse(inside_report.exists())

        protected_path = root.parent / "protected-report-target.json"
        protected_path.write_text("untouched\n", encoding="ascii")
        symlink_report = root.parent / "report-symlink.json"
        symlink_report.symlink_to(protected_path)
        unsafe_symlink_cli = self._cli(
            root,
            manifest_path,
            digest,
            "--report-out",
            str(symlink_report),
        )
        self.assertNotEqual(0, unsafe_symlink_cli.returncode)
        self.assertIn("report_path_unsafe", unsafe_symlink_cli.stdout)
        self.assertEqual("untouched\n", protected_path.read_text(encoding="ascii"))

        result_path = _result_path(root)
        result_path.write_text("planted_cli_contents\n", encoding="ascii")
        tampered_cli = self._cli(root, manifest_path, digest)
        self.assertNotEqual(0, tampered_cli.returncode)
        self.assertIn("FAIL", tampered_cli.stdout)
        self.assertNotIn("planted_cli_contents", tampered_cli.stdout + tampered_cli.stderr)
        self.assertNotIn("synthetic observation", tampered_cli.stdout + tampered_cli.stderr)


if __name__ == "__main__":
    unittest.main()
