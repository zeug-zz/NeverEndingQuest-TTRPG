# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free tests for remote N4 client-bundle verification and import."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from scripts.n4_gate import client_bundle, manifest
from scripts.n4_gate.collector import verify_bundle
from scripts.n4_gate.evidence_api import write_sums
from scripts import test_n4_gate_collector as collector_test_helpers
from scripts.test_n4_gate_collector import (
    _CLIENT_IDENTITY,
    _DRAFT_PATH,
    _external_proof,
    _frozen_manifest,
    _write_json,
    _write_sums,
)


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_CELL = "macos-arm64__linux-chrome"
_E2E_CELL = "macos-arm64__windows-chrome"
_RUN_ID = "n4-20261206T120000Z-client-fixture"
_SOURCE_SHA = "a" * 40
def _cell_value(cell_id: str) -> dict[str, str]:
    host, client = cell_id.split("__", 1)
    return {"host": host, "client": client}


def _rows_for_cell(
    fixture: dict[str, object], cell_id: str
) -> list[tuple[str, str]]:
    host, client = cell_id.split("__", 1)
    matrix = fixture["matrix"]
    assert isinstance(matrix, dict)
    cells = matrix["cells"]
    assert isinstance(cells, list)
    selected = next(
        value
        for value in cells
        if isinstance(value, dict)
        and value.get("host") == host
        and value.get("client") == client
    )
    scenario_ids = selected["scenarios"]
    assert isinstance(scenario_ids, list)
    scenarios = fixture["scenarios"]
    assert isinstance(scenarios, list)
    by_id = {
        value["id"]: value
        for value in scenarios
        if isinstance(value, dict) and type(value.get("id")) is str
    }
    rows: list[tuple[str, str]] = []
    for scenario_id in scenario_ids:
        shapes = by_id[str(scenario_id)]["party_shapes"]
        assert isinstance(shapes, list)
        rows.extend((str(scenario_id), str(shape)) for shape in shapes)
    return rows


def _client_document(
    *,
    cell_id: str,
    digest: str,
    attempted: list[tuple[str, str]],
    metadata: dict[str, str] | None = None,
    run_id: str = _RUN_ID,
    source_sha: str = _SOURCE_SHA,
) -> dict[str, object]:
    host, client_name = cell_id.split("__", 1)
    identity = _CLIENT_IDENTITY[client_name]
    client_metadata = metadata or {
        "os": identity[0],
        "os_version": "1.0",
        "browser": identity[1],
        "browser_version": "1.0.0",
    }
    return {
        "run_id": run_id,
        "source_sha": source_sha,
        "manifest_sha256": digest,
        "booking_digest": digest,
        "preflight_digest": digest,
        "cell": {"host": host, "client": client_name},
        "attempted": [
            {"scenario": scenario, "party_shape": shape}
            for scenario, shape in attempted
        ],
        "client": client_metadata,
        "started_utc": "2026-12-06T12:00:00Z",
        "ended_utc": "2026-12-06T12:30:00Z",
        "operator_label": "external-operator",
    }


def _write_run_metadata(
    run_root: Path,
    fixture: dict[str, object],
    digest: str,
    *,
    run_id: str = _RUN_ID,
    source_sha: str = _SOURCE_SHA,
    manifest_digest: str | None = None,
    booking_digest: str | None = None,
    preflight_digest: str | None = None,
) -> None:
    matrix = fixture["matrix"]
    assert isinstance(matrix, dict)
    hosts = matrix["hosts"]
    assert isinstance(hosts, list)
    _write_json(
        run_root / "run.json",
        {
            "run_id": run_id,
            "source_sha": source_sha,
            "clean_tree": True,
            "manifest_sha256": manifest_digest or digest,
            "booking_digest": booking_digest or digest,
            "preflight_digest": preflight_digest or digest,
            "started_utc": "2026-12-06T12:00:00Z",
            "ended_utc": "2026-12-06T12:30:00Z",
            "host_lanes": hosts,
            "tunnel_creations": {host: 1 for host in hosts},
        },
    )


def _result_document(
    fixture: dict[str, object],
    cell_id: str,
    scenario_id: str,
    party_shape: str,
) -> dict[str, object]:
    client_name = cell_id.split("__", 1)[1]
    client_os, browser = _CLIENT_IDENTITY[client_name]
    scenarios = fixture["scenarios"]
    assert isinstance(scenarios, list)
    scenario = next(
        value
        for value in scenarios
        if isinstance(value, dict) and value.get("id") == scenario_id
    )
    assertion_ids = scenario["assertion_ids"]
    assert isinstance(assertion_ids, list)
    seed = fixture["seed_identity"]
    assert isinstance(seed, dict)
    return {
        "cell": cell_id,
        "scenario": scenario_id,
        "party_shape": party_shape,
        "seed_identity": {
            "fixture_id": seed["fixture_id"],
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


def _snapshot(root: Path) -> tuple[tuple[str, str | bytes], ...]:
    entries: list[tuple[str, str | bytes]] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            entries.append((relative, "symlink:" + os.readlink(path)))
        elif path.is_dir():
            entries.append((relative, "directory"))
        else:
            entries.append((relative, path.read_bytes()))
    return tuple(entries)


class N4GateClientBundleTests(unittest.TestCase):
    def _build_bundle(
        self,
        *,
        cell_id: str = _DEFAULT_CELL,
    ) -> tuple[Path, Path, dict[str, object], str, list[tuple[str, str]]]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        root = base / "client-bundle"
        root.mkdir()
        fixture = _frozen_manifest()
        manifest_path = base / "manifest.json"
        _write_json(manifest_path, fixture)
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        rows = _rows_for_cell(fixture, cell_id)
        _write_json(
            root / "client.json",
            _client_document(cell_id=cell_id, digest=digest, attempted=rows),
        )
        for scenario_id, party_shape in rows:
            _write_json(
                root / "results" / scenario_id / party_shape / "result.json",
                _result_document(fixture, cell_id, scenario_id, party_shape),
            )
        _write_sums(root)
        return root, manifest_path, fixture, digest, rows

    def _verify(
        self,
        root: Path,
        manifest_path: Path,
        digest: str,
        *,
        run_id: str = _RUN_ID,
        cell: str = _DEFAULT_CELL,
        source_sha: str = _SOURCE_SHA,
        booking_digest: str | None = None,
        preflight_digest: str | None = None,
        secret_file: Path | None = None,
    ) -> client_bundle.ClientVerificationResult:
        return client_bundle.verify_client_bundle(
            root,
            manifest_path=manifest_path,
            booking_digest=booking_digest or digest,
            preflight_digest=preflight_digest or digest,
            run_id=run_id,
            cell=cell,
            source_sha=source_sha,
            secret_file=secret_file,
        )

    def _rewrite_client(self, root: Path, changes: dict[str, object]) -> None:
        path = root / "client.json"
        document = json.loads(path.read_text(encoding="ascii"))
        document.update(changes)
        _write_json(path, document)
        _write_sums(root)

    def _write_step_observations(
        self,
        root: Path,
        row: tuple[str, str],
        *,
        raw: bytes | None = None,
    ) -> Path:
        path = root / "artifacts" / row[0] / row[1] / "step-observations.json"
        if raw is None:
            document = {
                "schema_id": "neq.n4.step-observations.v1",
                "cell": _DEFAULT_CELL,
                "scenario": row[0],
                "party_shape": row[1],
                "observations": [
                    {
                        "step_id": "step-login",
                        "type": "login",
                        "result": {"accepted": True, "status": 200},
                    }
                ],
            }
            raw = json.dumps(
                document,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def _rewrite_result(
        self,
        root: Path,
        row: tuple[str, str],
        changes: dict[str, object],
    ) -> None:
        path = root / "results" / row[0] / row[1] / "result.json"
        document = json.loads(path.read_text(encoding="ascii"))
        document.update(changes)
        _write_json(path, document)
        _write_sums(root)

    def _cli(
        self,
        command: str,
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
                "scripts.n4_gate.client_bundle",
                command,
                str(root),
                "--manifest",
                str(manifest_path),
                "--booking-digest",
                digest,
                "--preflight-digest",
                digest,
                "--run-id",
                _RUN_ID,
                "--cell",
                _DEFAULT_CELL,
                "--sha",
                _SOURCE_SHA,
                *extra,
            ],
            cwd=_REPOSITORY_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_clean_bundle_and_cli_are_ready_without_pass_or_contents(self) -> None:
        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", result.verdict)
        self.assertEqual((), result.reasons)
        cli = self._cli("verify", root, manifest_path, digest)
        self.assertEqual(0, cli.returncode)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW\n", cli.stdout)
        self.assertEqual("", cli.stderr)
        self.assertNotIn("PASS", cli.stdout + cli.stderr)

    def test_each_run_cell_sha_manifest_and_digest_identity_is_bound(self) -> None:
        mismatch_cases = (
            ("run_id", {"run_id": "n4-20261206T120000Z-other"}, "client_run_id_mismatch"),
            ("source_sha", {"source_sha": "b" * 40}, "client_source_sha_mismatch"),
            (
                "manifest",
                {"manifest_sha256": "0" * 64},
                "client_manifest_digest_mismatch",
            ),
            (
                "booking",
                {"booking_digest": "0" * 64},
                "client_booking_digest_mismatch",
            ),
            (
                "preflight",
                {"preflight_digest": "0" * 64},
                "client_preflight_digest_mismatch",
            ),
            (
                "cell",
                {"cell": {"host": "linux-arm64", "client": "linux-chrome"}},
                "client_cell_mismatch",
            ),
        )
        for label, changes, reason in mismatch_cases:
            with self.subTest(identity=label):
                root, manifest_path, _fixture, digest, _rows = self._build_bundle()
                self._rewrite_client(root, changes)
                result = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn(reason, result.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        wrong_cell = self._verify(
            root, manifest_path, digest, cell="linux-arm64__linux-chrome"
        )
        self.assertEqual("FAIL", wrong_cell.verdict)
        self.assertIn("client_cell_mismatch", wrong_cell.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
        changed_bytes = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", changed_bytes.verdict)
        self.assertIn("manifest_digest_mismatch", changed_bytes.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        booking_only = self._verify(
            root, manifest_path, digest, booking_digest="0" * 64
        )
        self.assertEqual("FAIL", booking_only.verdict)
        self.assertIn("manifest_digest_mismatch", booking_only.reasons)
        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        preflight_only = self._verify(
            root, manifest_path, digest, preflight_digest="0" * 64
        )
        self.assertEqual("FAIL", preflight_only.verdict)
        self.assertIn("manifest_digest_mismatch", preflight_only.reasons)

    def test_unapproved_cell_and_draft_manifest_are_blocked(self) -> None:
        root, manifest_path, fixture, _digest, rows = self._build_bundle()
        host, client_name = _DEFAULT_CELL.split("__", 1)
        selected = next(
            value
            for value in fixture["matrix"]["cells"]
            if value["host"] == host and value["client"] == client_name
        )
        selected["owner_approved"] = False
        _write_json(manifest_path, fixture)
        changed_digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        self._rewrite_client(
            root,
            {
                "manifest_sha256": changed_digest,
                "booking_digest": changed_digest,
                "preflight_digest": changed_digest,
            },
        )
        unapproved = self._verify(root, manifest_path, changed_digest)
        self.assertEqual("BLOCKED", unapproved.verdict, unapproved.reasons)
        self.assertIn("manifest_cell_unapproved", unapproved.reasons)

        root, manifest_path, _fixture, _digest, _rows = self._build_bundle()
        draft = json.loads(_DRAFT_PATH.read_text(encoding="ascii"))
        draft_digest = manifest.manifest_digest(
            json.dumps(draft, ensure_ascii=True, sort_keys=True, indent=2).encode("ascii")
            + b"\n"
        )
        _write_json(manifest_path, draft)
        self._rewrite_client(
            root,
            {
                "manifest_sha256": draft_digest,
                "booking_digest": draft_digest,
                "preflight_digest": draft_digest,
                "attempted": [
                    {"scenario": scenario, "party_shape": shape}
                    for scenario, shape in _rows
                ],
            },
        )
        draft_result = self._verify(root, manifest_path, draft_digest)
        self.assertEqual("BLOCKED", draft_result.verdict)
        self.assertIn("manifest_not_frozen", draft_result.reasons)

    def test_attempts_must_cover_required_rows_without_duplicates_or_extras(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        client = json.loads((root / "client.json").read_text(encoding="ascii"))
        client["attempted"].append({"scenario": "S3", "party_shape": "1pc"})
        _write_json(root / "client.json", client)
        _write_sums(root)
        extra = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", extra.verdict)
        self.assertIn("client_attempt_not_required", extra.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        client = json.loads((root / "client.json").read_text(encoding="ascii"))
        client["attempted"].append(client["attempted"][0])
        _write_json(root / "client.json", client)
        _write_sums(root)
        duplicate = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", duplicate.verdict)
        self.assertIn("client_attempt_duplicate", duplicate.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        client = json.loads((root / "client.json").read_text(encoding="ascii"))
        omitted = client["attempted"].pop(0)
        _write_json(root / "client.json", client)
        (root / "results" / omitted["scenario"] / omitted["party_shape"] / "result.json").unlink()
        _write_sums(root)
        missing_attempt = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", missing_attempt.verdict)
        self.assertIn("client_attempt_missing", missing_attempt.reasons)

    def test_missing_extra_and_disagreeing_results_have_closed_outcomes(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        result_path = root / "results" / row[0] / row[1] / "result.json"
        result_path.unlink()
        _write_sums(root)
        missing = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", missing.verdict)
        self.assertIn("client_result_missing", missing.reasons)

        root, manifest_path, fixture, digest, rows = self._build_bundle()
        extra_path = root / "results" / "S3" / "1pc" / "result.json"
        _write_json(extra_path, _result_document(fixture, _DEFAULT_CELL, "S3", "1pc"))
        _write_sums(root)
        extra = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", extra.verdict)
        self.assertIn("client_result_extra", extra.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        self._rewrite_result(root, row, {"scenario": "S8"})
        mismatch = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", mismatch.verdict)
        self.assertIn("result_identity_mismatch", mismatch.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        self._rewrite_result(root, row, {"cell": "linux-arm64__linux-chrome"})
        mismatch = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", mismatch.verdict)
        self.assertIn("client_result_identity_mismatch", mismatch.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        path = root / "results" / row[0] / row[1] / "result.json"
        original = json.loads(path.read_text(encoding="ascii"))["client"]
        self._rewrite_result(
            root,
            row,
            {"client": {**original, "browser_version": "2.0.0"}},
        )
        mismatch = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", mismatch.verdict)
        self.assertIn("client_result_identity_mismatch", mismatch.reasons)

    def test_result_proof_absence_blocks_and_assertion_failure_fails(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        path = root / "results" / row[0] / row[1] / "result.json"
        result_doc = json.loads(path.read_text(encoding="ascii"))
        result_doc.pop("external_network_proof")
        _write_json(path, result_doc)
        _write_sums(root)
        blocked = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", blocked.verdict)
        self.assertIn("external_proof_incomplete", blocked.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        row = rows[0]
        path = root / "results" / row[0] / row[1] / "result.json"
        result_doc = json.loads(path.read_text(encoding="ascii"))
        result_doc["assertions"][0]["verdict"] = "not-ok"
        _write_json(path, result_doc)
        _write_sums(root)
        failed = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", failed.verdict)
        self.assertIn("assertion_failed", failed.reasons)

    def test_sums_tamper_unlisted_removed_and_format_failures(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        result_path = root / "results" / rows[0][0] / rows[0][1] / "result.json"
        result_path.write_bytes(result_path.read_bytes().replace(b"synthetic", b"tampered!", 1))
        tampered = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", tampered.verdict)
        self.assertIn("client_sums_invalid", tampered.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        (root / "unlisted.log").write_text("unlisted\n", encoding="ascii")
        unlisted = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", unlisted.verdict)
        self.assertIn("client_sums_invalid", unlisted.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        (root / "results" / rows[0][0] / rows[0][1] / "result.json").unlink()
        removed = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", removed.verdict)
        self.assertIn("client_sums_invalid", removed.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        (root / "client.json").unlink()
        _write_sums(root)
        missing_client = self._verify(root, manifest_path, digest)
        self.assertEqual("BLOCKED", missing_client.verdict)
        self.assertIn("client_json_missing", missing_client.reasons)

        format_mutations = (
            ("crlf", lambda raw: raw.replace(b"\n", b"\r\n")),
            (
                "uppercase",
                lambda raw: raw[:64].upper() + raw[64:],
            ),
            (
                "backslash",
                lambda raw: raw.replace(b"results/", b"results\\", 1),
            ),
        )
        for label, mutate in format_mutations:
            with self.subTest(format=label):
                root, manifest_path, _fixture, digest, _rows = self._build_bundle()
                sums_path = root / "SHA256SUMS"
                sums_path.write_bytes(mutate(sums_path.read_bytes()))
                invalid = self._verify(root, manifest_path, digest)
                self.assertEqual("FAIL", invalid.verdict)
                self.assertIn("client_sums_format_invalid", invalid.reasons)

    def test_symlink_path_escape_and_non_ascii_names_fail(self) -> None:
        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        outside = root.parent / "outside.txt"
        outside.write_text("outside\n", encoding="ascii")
        (root / "artifacts").mkdir()
        (root / "artifacts" / "escape.txt").symlink_to(outside)
        linked = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", linked.verdict)
        self.assertIn("bundle_file_unsafe", linked.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        sums_path = root / "SHA256SUMS"
        sums_path.write_bytes(
            sums_path.read_bytes() + b"0" * 64 + b"  ../outside.txt\n"
        )
        escaped = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", escaped.verdict)
        self.assertIn("client_sums_format_invalid", escaped.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        target = root / "artifacts" / "S1" / "1pc"
        target.mkdir(parents=True)
        (target / "caf\N{LATIN SMALL LETTER E WITH ACUTE}.txt").write_text(
            "non-ascii filename\n", encoding="ascii"
        )
        non_ascii = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", non_ascii.verdict)
        self.assertIn("client_bundle_non_ascii", non_ascii.reasons)

    def test_artifact_extensions_and_file_and_total_caps_fail(self) -> None:
        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        artifact = root / "artifacts" / "S1" / "1pc" / "capture.exe"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"binary")
        _write_sums(root)
        invalid_extension = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", invalid_extension.verdict)
        self.assertIn("client_artifact_extension_invalid", invalid_extension.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        artifact = root / "artifacts" / "S1" / "1pc" / "capture.log"
        artifact.parent.mkdir(parents=True)
        with artifact.open("wb") as stream:
            stream.truncate(client_bundle._MAX_ARTIFACT_BYTES + 1)
        _write_sums(root)
        oversize = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", oversize.verdict)
        self.assertIn("client_artifact_too_large", oversize.reasons)

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        for index, payload in enumerate((b"1234", b"5678")):
            artifact = root / "artifacts" / "S1" / "1pc" / f"part-{index}.log"
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_bytes(payload)
        _write_sums(root)
        with mock.patch.object(client_bundle, "_MAX_TOTAL_ARTIFACT_BYTES", 7):
            total_oversize = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", total_oversize.verdict)
        self.assertIn("client_artifacts_too_large", total_oversize.reasons)

    def test_typed_step_observation_artifact_is_accepted_when_checksums_match(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        self._write_step_observations(root, rows[0])
        _write_sums(root)

        result = self._verify(root, manifest_path, digest)

        self.assertEqual("READY_FOR_PRIMARY_REVIEW", result.verdict)
        self.assertEqual((), result.reasons)

    def test_step_observation_artifact_tamper_and_removal_break_checksums(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        artifact = self._write_step_observations(root, rows[0])
        _write_sums(root)
        artifact.write_bytes(artifact.read_bytes().replace(b"200", b"201"))

        tampered = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", tampered.verdict)
        self.assertIn("client_sums_invalid", tampered.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        artifact = self._write_step_observations(root, rows[0])
        _write_sums(root)
        artifact.unlink()

        missing = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", missing.verdict)
        self.assertIn("client_sums_invalid", missing.reasons)

    def test_step_observation_artifact_must_belong_to_an_expected_row(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        expected_rows = set(rows)
        unexpected_row = next(
            (scenario, shape)
            for scenario in (f"S{index}" for index in range(1, 9))
            for shape in ("1pc", "4pc")
            if (scenario, shape) not in expected_rows
        )
        self._write_step_observations(root, unexpected_row)
        _write_sums(root)

        result = self._verify(root, manifest_path, digest)

        self.assertEqual("FAIL", result.verdict)
        self.assertIn("client_artifact_path_invalid", result.reasons)

    def test_step_observation_artifact_rejects_non_ascii_and_oversize_bytes(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        artifact = self._write_step_observations(
            root,
            rows[0],
            raw=b'{"schema_id":"neq.n4.step-observations.v1","value":"\xff"}',
        )
        _write_sums(root)

        non_ascii = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", non_ascii.verdict)
        self.assertIn("bundle_non_ascii", non_ascii.reasons)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        artifact = self._write_step_observations(
            root,
            rows[0],
            raw=b"x" * (client_bundle._MAX_ARTIFACT_BYTES + 1),
        )
        _write_sums(root)

        oversize = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", oversize.verdict)
        self.assertIn("client_artifact_too_large", oversize.reasons)

    def test_secret_scan_and_sensitive_value_detection_do_not_echo_contents(self) -> None:
        for destination in ("artifact", "client"):
            with self.subTest(destination=destination):
                root, manifest_path, _fixture, digest, rows = self._build_bundle()
                marker_path = root.parent / "planted-marker-file"
                planted_marker = "planted_marker_for_n4_client_bundle_06"
                marker_path.write_text(planted_marker, encoding="ascii")
                marker_path.chmod(0o600)
                self.addCleanup(lambda path=marker_path: path.unlink(missing_ok=True))
                if destination == "artifact":
                    target = root / "artifacts" / rows[0][0] / rows[0][1] / "trace.log"
                    target.parent.mkdir(parents=True)
                    target.write_text(planted_marker, encoding="ascii")
                    _write_sums(root)
                else:
                    self._rewrite_client(root, {"operator_label": planted_marker})
                result = self._verify(
                    root,
                    manifest_path,
                    digest,
                    secret_file=marker_path,
                )
                self.assertEqual("FAIL", result.verdict)
                self.assertIn("bundle_marker_found", result.reasons)
                cli = self._cli(
                    "verify",
                    root,
                    manifest_path,
                    digest,
                    "--secret-file",
                    str(marker_path),
                )
                self.assertNotEqual(0, cli.returncode)
                self.assertIn("bundle_marker_found", cli.stdout)
                self.assertNotIn(planted_marker, cli.stdout + cli.stderr)

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        target = root / "artifacts" / rows[0][0] / rows[0][1] / "trace.log"
        target.parent.mkdir(parents=True)
        invitation_text = "https://join.example.invalid/one-time/invitation-value"
        target.write_text(invitation_text, encoding="ascii")
        _write_sums(root)
        result = self._verify(root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("manifest_secret_value", result.reasons)
        cli = self._cli("verify", root, manifest_path, digest)
        self.assertNotEqual(0, cli.returncode)
        self.assertNotIn("join.example.invalid", cli.stdout + cli.stderr)
        self.assertNotIn("one-time", cli.stdout + cli.stderr)

    def _build_from_host_bundle(
        self,
        host_root: Path,
        manifest_path: Path,
        fixture: dict[str, object],
        digest: str,
        *,
        cell_id: str,
        destination: Path,
    ) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        result_root = host_root / "cells" / cell_id
        for source in sorted(result_root.rglob("result.json")):
            relative = source.relative_to(result_root)
            scenario_id = relative.parts[0]
            party_shape = relative.parts[1]
            rows.append((scenario_id, party_shape))
            _write_json(
                destination / "results" / scenario_id / party_shape / "result.json",
                json.loads(source.read_text(encoding="ascii")),
            )
        first = json.loads(
            (
                destination
                / "results"
                / rows[0][0]
                / rows[0][1]
                / "result.json"
            ).read_text(encoding="ascii")
        )
        run_metadata = json.loads((host_root / "run.json").read_text(encoding="ascii"))
        _write_json(
            destination / "client.json",
            _client_document(
                cell_id=cell_id,
                digest=digest,
                attempted=rows,
                metadata=first["client"],
                run_id=run_metadata["run_id"],
                source_sha=run_metadata["source_sha"],
            ),
        )
        artifact = destination / "artifacts" / rows[0][0] / rows[0][1] / "capture.png"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
        _write_sums(destination)
        return rows

    def test_import_then_n3_seal_composes_with_host_collector(self) -> None:
        builder = collector_test_helpers.N4GateCollectorTests()
        self.addCleanup(builder.doCleanups)
        host_root, manifest_path, fixture, digest = builder._build_bundle()
        client_root = host_root.parent / "remote-client"
        client_root.mkdir()
        rows = self._build_from_host_bundle(
            host_root,
            manifest_path,
            fixture,
            digest,
            cell_id=_E2E_CELL,
            destination=client_root,
        )
        shutil.rmtree(host_root / "cells" / _E2E_CELL)
        (host_root / "SHA256SUMS").unlink()
        imported = client_bundle.import_client_bundle(
            client_root,
            into=host_root,
            manifest_path=manifest_path,
            booking_digest=digest,
            preflight_digest=digest,
            run_id="n4-20261206T120000Z-synthetic",
            cell=_E2E_CELL,
            source_sha=_SOURCE_SHA,
        )
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", imported.verdict, imported.reasons)
        self.assertFalse((host_root / "SHA256SUMS").exists())
        for scenario_id, party_shape in rows:
            self.assertTrue(
                (
                    host_root
                    / "cells"
                    / _E2E_CELL
                    / scenario_id
                    / party_shape
                    / "result.json"
                ).is_file()
            )
        self.assertTrue(
            (
                host_root
                / "cells"
                / _E2E_CELL
                / rows[0][0]
                / rows[0][1]
                / "client"
                / "capture.png"
            ).is_file()
        )
        sealed = client_bundle.seal_run_bundle(host_root)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", sealed.verdict)
        sums = (host_root / "SHA256SUMS").read_bytes()
        self.assertTrue(sums.endswith(b"\n"))
        self.assertNotIn(b"\r", sums)
        host_result = verify_bundle(
            host_root,
            manifest_path=manifest_path,
            booking_digest=digest,
            preflight_digest=digest,
        )
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", host_result.verdict)
        self.assertNotIn("PASS", host_result.verdict)

    def _import(
        self,
        root: Path,
        into: Path,
        manifest_path: Path,
        digest: str,
    ) -> client_bundle.ClientVerificationResult:
        return client_bundle.import_client_bundle(
            root,
            into=into,
            manifest_path=manifest_path,
            booking_digest=digest,
            preflight_digest=digest,
            run_id=_RUN_ID,
            cell=_DEFAULT_CELL,
            source_sha=_SOURCE_SHA,
        )

    def test_import_success_refusal_cases_and_no_partial_writes(self) -> None:
        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        run_root = root.parent / "run-bundle"
        run_root.mkdir()
        _write_run_metadata(run_root, _fixture, digest)
        imported = self._import(root, run_root, manifest_path, digest)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", imported.verdict, imported.reasons)
        for scenario_id, party_shape in rows:
            self.assertTrue(
                (
                    run_root
                    / "cells"
                    / _DEFAULT_CELL
                    / scenario_id
                    / party_shape
                    / "result.json"
                ).is_file()
            )
        self.assertFalse((run_root / "SHA256SUMS").exists())
        self.assertFalse((run_root / "cells" / _DEFAULT_CELL / "client.json").exists())
        self.assertEqual([], list(run_root.glob(".client-import-stage-*")))

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        incomplete_run = root.parent / "incomplete-run"
        incomplete_run.mkdir()
        before_incomplete = _snapshot(incomplete_run)
        incomplete = self._import(root, incomplete_run, manifest_path, digest)
        self.assertEqual("BLOCKED", incomplete.verdict)
        self.assertIn("run_missing", incomplete.reasons)
        self.assertEqual(before_incomplete, _snapshot(incomplete_run))

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        absent_run = root.parent / "missing-run"
        before_absent = _snapshot(root.parent)
        missing = self._import(root, absent_run, manifest_path, digest)
        self.assertEqual("BLOCKED", missing.verdict)
        self.assertIn("run_bundle_missing", missing.reasons)
        self.assertEqual(before_absent, _snapshot(root.parent))

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        sealed_run = root.parent / "sealed-run"
        sealed_run.mkdir()
        (sealed_run / "SHA256SUMS").write_text("sealed\n", encoding="ascii")
        before_sealed = _snapshot(sealed_run)
        sealed = self._import(root, sealed_run, manifest_path, digest)
        self.assertEqual("FAIL", sealed.verdict)
        self.assertIn("run_bundle_sealed", sealed.reasons)
        self.assertEqual(before_sealed, _snapshot(sealed_run))

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        existing_run = root.parent / "existing-run"
        existing_row = (
            existing_run
            / "cells"
            / _DEFAULT_CELL
            / rows[0][0]
            / rows[0][1]
        )
        existing_row.mkdir(parents=True)
        _write_run_metadata(existing_run, _fixture, digest)
        before_existing = _snapshot(existing_run)
        overwrite = self._import(root, existing_run, manifest_path, digest)
        self.assertEqual("FAIL", overwrite.verdict)
        self.assertIn("import_destination_exists", overwrite.reasons)
        self.assertEqual(before_existing, _snapshot(existing_run))

        root, manifest_path, _fixture, digest, rows = self._build_bundle()
        failed_run = root.parent / "failed-run"
        failed_run.mkdir()
        _write_run_metadata(failed_run, _fixture, digest)
        result_path = root / "results" / rows[0][0] / rows[0][1] / "result.json"
        result_path.write_text("invalid\n", encoding="ascii")
        before_failed = _snapshot(failed_run)
        failed = self._import(root, failed_run, manifest_path, digest)
        self.assertEqual("FAIL", failed.verdict)
        self.assertEqual(before_failed, _snapshot(failed_run))

        root, manifest_path, _fixture, digest, _rows = self._build_bundle()
        escaped_run = root.parent / "escaped-run"
        escaped_run.mkdir()
        _write_run_metadata(escaped_run, _fixture, digest)
        outside = root.parent / "outside-run-cells"
        outside.mkdir()
        (escaped_run / "cells").symlink_to(outside, target_is_directory=True)
        before_outside = _snapshot(outside)
        escaped = self._import(root, escaped_run, manifest_path, digest)
        self.assertEqual("FAIL", escaped.verdict)
        self.assertIn("run_bundle_unsafe", escaped.reasons)
        self.assertEqual(before_outside, _snapshot(outside))

    def test_import_failure_cleans_staging_and_rolls_back_rows(self) -> None:
        root, manifest_path, fixture, digest, _rows = self._build_bundle()
        run_root = root.parent / "rollback-run"
        run_root.mkdir()
        _write_run_metadata(run_root, fixture, digest)
        before = _snapshot(run_root)
        original = client_bundle._rename_staged_row
        calls = 0

        def fail_on_second(source: Path, destination: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected import failure")
            original(source, destination)

        with mock.patch.object(
            client_bundle, "_rename_staged_row", side_effect=fail_on_second
        ):
            result = self._import(root, run_root, manifest_path, digest)
        self.assertEqual("FAIL", result.verdict)
        self.assertIn("client_import_failed", result.reasons)
        self.assertEqual(before, _snapshot(run_root))

    def test_import_refuses_run_identity_mismatches(self) -> None:
        mismatches = (
            ("run_id", "n4-20261206T120000Z-other", "run_identity_invalid"),
            ("source_sha", "b" * 40, "source_identity_invalid"),
            ("manifest_digest", "c" * 64, "run_manifest_digest_mismatch"),
            ("booking_digest", "d" * 64, "booking_digest_mismatch"),
            ("preflight_digest", "e" * 64, "preflight_digest_mismatch"),
        )
        for field_name, value, reason in mismatches:
            with self.subTest(field=field_name):
                root, manifest_path, fixture, digest, _rows = self._build_bundle()
                run_root = root.parent / "mismatched-run"
                run_root.mkdir()
                arguments = {field_name: value}
                _write_run_metadata(run_root, fixture, digest, **arguments)
                before = _snapshot(run_root)
                result = self._import(root, run_root, manifest_path, digest)
                self.assertEqual("FAIL", result.verdict)
                self.assertIn(reason, result.reasons)
                self.assertEqual(before, _snapshot(run_root))

    def test_seal_refuses_existing_sums_and_unsafe_files(self) -> None:
        run_root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(run_root, ignore_errors=True))
        (run_root / "nested").mkdir()
        (run_root / "nested" / "record.txt").write_text("safe\n", encoding="ascii")
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, client_bundle.main(["seal", str(run_root)]))
        self.assertEqual("READY_FOR_PRIMARY_REVIEW\n", output.getvalue())
        before = _snapshot(run_root)
        duplicate = client_bundle.seal_run_bundle(run_root)
        self.assertEqual("FAIL", duplicate.verdict)
        self.assertIn("run_bundle_sealed", duplicate.reasons)
        self.assertEqual(before, _snapshot(run_root))

        unsafe_root = run_root.parent / (run_root.name + "-unsafe")
        unsafe_root.mkdir()
        self.addCleanup(lambda: shutil.rmtree(unsafe_root, ignore_errors=True))
        outside = unsafe_root.parent / "outside-seal.txt"
        outside.write_text("external\n", encoding="ascii")
        (unsafe_root / "linked.txt").symlink_to(outside)
        unsafe = client_bundle.seal_run_bundle(unsafe_root)
        self.assertEqual("FAIL", unsafe.verdict)
        self.assertIn("bundle_file_unsafe", unsafe.reasons)
        self.assertFalse((unsafe_root / "SHA256SUMS").exists())

        special_root = run_root.parent / (run_root.name + "-special")
        if hasattr(os, "mkfifo"):
            special_root.mkdir()
            self.addCleanup(lambda: shutil.rmtree(special_root, ignore_errors=True))
            os.mkfifo(special_root / "pipe")
            special = client_bundle.seal_run_bundle(special_root)
            self.assertEqual("FAIL", special.verdict)
            self.assertIn("bundle_file_unsafe", special.reasons)
            self.assertFalse((special_root / "SHA256SUMS").exists())


if __name__ == "__main__":
    unittest.main()
