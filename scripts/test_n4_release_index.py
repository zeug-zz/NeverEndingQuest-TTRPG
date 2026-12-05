# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free tests for primary-judged N4 release-index handling."""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from scripts.n4_gate import client_bundle, collector, release_index
from scripts.n4_gate.evidence_api import hash_regular_file
from scripts.test_n4_gate_collector import _write_json


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_INDEX_DOC = _REPOSITORY_ROOT / "docs" / "network" / "n4-release-evidence-index.md"
_RATIONALE_REF = "docs/network/n4-external-client-protocol.md"
_N3_LIVE_DIGEST = (
    "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
)
_N3_PREFLIGHT_DIGEST = (
    "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
)
_TAG_NAME = "v2.0.0"


def _manifest_rows(document: dict[str, object]) -> list[dict[str, str]]:
    expected, _cells = collector._expected_result_rows(document)
    return [
        {
            "cell": cell,
            "scenario": scenario,
            "party_shape": shape,
            "verdict": "PASS",
        }
        for cell, scenario, shape in sorted(expected)
    ]


class N4ReleaseIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.input_temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.input_temporary.cleanup)
        self.base = Path(self.input_temporary.name)
        from scripts.test_n4_gate_collector import N4GateCollectorTests

        self.fixture_case = N4GateCollectorTests()
        self.addCleanup(self.fixture_case.doCleanups)
        self.output_temporary = tempfile.TemporaryDirectory(
            prefix="n4-release-index-test-",
            dir=_REPOSITORY_ROOT / "tmp",
        )
        self.addCleanup(self.output_temporary.cleanup)
        self.output_root = Path(self.output_temporary.name)
        self._output_number = 0
        self._new_fixture()

    def _new_output(self) -> Path:
        self._output_number += 1
        return self.output_root / f"output-{self._output_number}"

    def _new_fixture(self, *, frozen: bool = True, include_results: bool = True) -> None:
        (
            self.bundle,
            self.manifest_path,
            self.manifest_document,
            self.manifest_digest,
        ) = self.fixture_case._build_bundle(
            frozen=frozen,
            include_results=include_results,
        )
        sums_path = self.bundle / "SHA256SUMS"
        sums_path.unlink()
        sealed = client_bundle.seal_run_bundle(self.bundle)
        self.assertEqual("READY_FOR_PRIMARY_REVIEW", sealed.verdict)
        self.sums_digest = hash_regular_file(sums_path)

        run_document = json.loads((self.bundle / "run.json").read_text(encoding="ascii"))
        self.source_sha = str(run_document["source_sha"])
        self.run_id = str(run_document["run_id"])

        self.records_dir = self.base / "primary-records"
        self.records_dir.mkdir(exist_ok=True)
        self.n3_macos_path = self.records_dir / "n3-macos.json"
        self.n3_linux_path = self.records_dir / "n3-linux.json"
        self.n4_path = self.records_dir / "n4.json"
        self._write_default_records()

        self.docs_root = self.base / "docs"
        self.docs_root.mkdir(exist_ok=True)
        for name in release_index.REQUIRED_DOCS:
            (self.docs_root / name).write_text(
                "Synthetic release handoff document.\n",
                encoding="ascii",
            )

        self.marker_path = self.base / "scan-marker"
        self.marker_path.write_bytes(b"neutral_marker_fixture_value_012345")
        self.marker_path.chmod(0o600)

    def _write_default_records(self) -> None:
        n3_common = {
            "schema": release_index.PRIMARY_SCHEMA,
            "verdict": "PASS",
            "judged_by": "primary-orchestrator",
            "judged_utc": "2026-12-06T12:45:00Z",
            "source_sha": self.source_sha,
            "manifest_sha256": _N3_LIVE_DIGEST,
            "booking_digest": "b" * 64,
            "preflight_digest": _N3_PREFLIGHT_DIGEST,
            "evidence_sums_sha256": "c" * 64,
            "rationale_ref": _RATIONALE_REF,
        }
        _write_json(
            self.n3_macos_path,
            {
                **n3_common,
                "gate": "N3-macos-arm64",
                "run_id": "n3-20261206-macos",
            },
        )
        _write_json(
            self.n3_linux_path,
            {
                **n3_common,
                "gate": "N3-linux-arm64",
                "run_id": "n3-20261206-linux",
            },
        )
        _write_json(
            self.n4_path,
            {
                "schema": release_index.PRIMARY_SCHEMA,
                "gate": "N4",
                "verdict": "PASS",
                "judged_by": "primary-orchestrator",
                "judged_utc": "2026-12-06T12:50:00Z",
                "run_id": self.run_id,
                "source_sha": self.source_sha,
                "manifest_sha256": self.manifest_digest,
                "booking_digest": self.manifest_digest,
                "preflight_digest": self.manifest_digest,
                "evidence_sums_sha256": self.sums_digest,
                "rationale_ref": _RATIONALE_REF,
                "rows": _manifest_rows(self.manifest_document),
            },
        )

    def _arguments(
        self,
        command: str,
        *,
        output: Path | None = None,
        index_path: Path | None = None,
        secret_file: Path | None = None,
    ) -> list[str]:
        arguments = [
            command,
            "--n3-macos",
            str(self.n3_macos_path),
            "--n3-linux",
            str(self.n3_linux_path),
            "--n4",
            str(self.n4_path),
            "--manifest",
            str(self.manifest_path),
            "--run-bundle",
            str(self.bundle),
            "--tag-name",
            _TAG_NAME,
            "--tag-sha",
            self.source_sha,
            "--docs-root",
            str(self.docs_root),
        ]
        if secret_file is not None:
            arguments.extend(("--secret-file", str(secret_file)))
        if command == "build":
            if output is None:
                output = self._new_output()
            arguments.extend(("--out-dir", str(output)))
        else:
            if index_path is None:
                raise AssertionError("verify requires an index path")
            arguments.extend(("--index", str(index_path)))
        return arguments

    def _cli(self, arguments: list[str]) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = release_index.main(arguments)
        return code, output.getvalue()

    def _build(
        self,
        *,
        secret_file: Path | None = None,
        output: Path | None = None,
    ) -> tuple[Path, dict[str, object], int, str]:
        if output is None:
            output = self._new_output()
        code, text = self._cli(
            self._arguments(
                "build",
                output=output,
                secret_file=secret_file,
            )
        )
        index_path = output / "release-index.json"
        if index_path.exists():
            index = json.loads(index_path.read_text(encoding="ascii"))
        else:
            index = {}
        return index_path, index, code, text

    def _verify(
        self,
        index_path: Path,
        *,
        secret_file: Path | None = None,
    ) -> tuple[str, tuple[str, ...]]:
        return release_index.verify_release_index(
            index_path=index_path,
            n3_macos=self.n3_macos_path,
            n3_linux=self.n3_linux_path,
            n4=self.n4_path,
            manifest_path=self.manifest_path,
            run_bundle=self.bundle,
            tag_name=_TAG_NAME,
            tag_sha=self.source_sha,
            docs_root=self.docs_root,
            secret_file=secret_file,
        )

    def _rewrite_record(self, path: Path, update: object) -> dict[str, object]:
        value = json.loads(path.read_text(encoding="ascii"))
        update(value)
        _write_json(path, value)
        return value

    def test_complete_primary_judged_inputs_build_ready_and_verify_ok(self) -> None:
        index_path, index, code, output = self._build(secret_file=self.marker_path)
        self.assertEqual(0, code)
        self.assertEqual("TESTER_READY", output.splitlines()[0])
        self.assertNotIn("PASS", output.splitlines())
        self.assertTrue(index["tester_ready"])
        self.assertEqual("TESTER_READY", index["status"])
        self.assertEqual(self.source_sha, index["build_identity"]["source_sha"])
        self.assertTrue(index["build_identity"]["tag_matches_sha"])
        self.assertEqual(
            "PASS",
            index["n3"][0]["verdict"],
        )
        self.assertEqual(
            "PASS",
            index["n4"]["rows"][0]["verdict"],
        )
        self.assertEqual("checked", index["n4"]["leak_check"])
        self.assertEqual(
            "OK",
            self._verify(index_path, secret_file=self.marker_path)[0],
        )
        self.assertEqual(
            set(release_index.REQUIRED_DOCS),
            set(index["documents"]),
        )
        for name in release_index.REQUIRED_DOCS:
            self.assertEqual("present", index["documents"][name]["status"])
            self.assertEqual(
                hashlib.sha256((self.docs_root / name).read_bytes()).hexdigest(),
                index["documents"][name]["sha256"],
            )
        self.assertEqual(
            "tmp/router-rollout/v2-network/n3/n3-20261206-macos/",
            index["n3"][0]["evidence_path"],
        )

    def test_missing_primary_record_is_blocked_and_visible(self) -> None:
        self.n3_macos_path.unlink()
        index_path, index, _code, output = self._build(secret_file=self.marker_path)
        self.assertEqual("INCOMPLETE", output.splitlines()[0])
        self.assertFalse(index["tester_ready"])
        self.assertIn("record_missing:n3-macos-arm64", index["reasons"])
        self.assertIsNone(index["n3"][0]["verdict"])
        self.assertEqual("missing", index["n3"][0]["record_status"])
        self.assertEqual("BLOCKED", self._verify(index_path, secret_file=self.marker_path)[0])

    def test_unjudged_n4_bundle_cannot_become_tester_ready(self) -> None:
        self.n4_path.unlink()
        _index_path, index, _code, output = self._build(secret_file=self.marker_path)
        self.assertEqual("INCOMPLETE", output.splitlines()[0])
        self.assertFalse(index["tester_ready"])
        self.assertIsNone(index["n4"]["verdict"])
        self.assertEqual("missing", index["n4"]["record_status"])
        self.assertIn("record_missing:n4", index["reasons"])
        self.assertIn("bundle_not_ready", index["reasons"])

    def test_n4_record_must_identify_primary_judgment(self) -> None:
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.__setitem__("judged_by", "automated-runner"),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertFalse(index["tester_ready"])
        self.assertIn("record_invalid:n4", index["reasons"])

    def test_invalid_or_missing_primary_verdict_is_not_synthesized(self) -> None:
        for verdict in (None, "UNJUDGED"):
            with self.subTest(verdict=verdict):
                self._new_fixture()

                def remove_or_replace_verdict(value: dict[str, object]) -> None:
                    if verdict is None:
                        value.pop("verdict")
                    else:
                        value["verdict"] = verdict

                self._rewrite_record_value(self.n4_path, remove_or_replace_verdict)
                _path, index, _code, _output = self._build(
                    secret_file=self.marker_path,
                )
                self.assertIsNone(index["n4"]["verdict"])
                self.assertEqual("present", index["n4"]["record_status"])
                self.assertFalse(index["tester_ready"])
                self.assertTrue(
                    any(
                        reason in index["reasons"]
                        for reason in ("record_incomplete:n4", "record_invalid:n4")
                    )
                )

    def test_primary_fail_and_blocked_verdicts_are_echoed_without_ready_status(self) -> None:
        for verdict, expected_status, expected_reason in (
            ("FAIL", "FAIL", "primary_verdict_failed:n4"),
            ("BLOCKED", "BLOCKED", "primary_verdict_blocked:n4"),
        ):
            with self.subTest(verdict=verdict):
                self._new_fixture()
                self._rewrite_record(
                    self.n4_path,
                    lambda value: value.__setitem__("verdict", verdict),
                )
                index_path, index, _code, _output = self._build(
                    secret_file=self.marker_path,
                )
                self.assertFalse(index["tester_ready"])
                self.assertEqual(verdict, index["n4"]["verdict"])
                self.assertIn(expected_reason, index["reasons"])
                self.assertEqual(
                    expected_status,
                    self._verify(index_path, secret_file=self.marker_path)[0],
                )

    def _rewrite_record(self, path: Path, update: object) -> dict[str, object]:
        return self._rewrite_record_value(path, update)

    def _rewrite_record_value(self, path: Path, update: object) -> dict[str, object]:
        value = json.loads(path.read_text(encoding="ascii"))
        update(value)
        _write_json(path, value)
        return value

    def test_n3_source_sha_mismatch_fails(self) -> None:
        self._rewrite_record_value(
            self.n3_linux_path,
            lambda value: value.__setitem__("source_sha", "d" * 40),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("source_sha_mismatch", index["reasons"])
        self.assertTrue(index["build_identity"]["tag_matches_sha"])

    def test_tag_sha_mismatch_and_unsafe_name_fail(self) -> None:
        index, _state, _markdown = release_index._build_assessment(
            n3_macos=self.n3_macos_path,
            n3_linux=self.n3_linux_path,
            n4=self.n4_path,
            manifest_path=self.manifest_path,
            run_bundle=self.bundle,
            tag_name=_TAG_NAME,
            tag_sha="e" * 40,
            docs_root=self.docs_root,
            secret_file=self.marker_path,
        )
        self.assertIn("tag_sha_mismatch", index["reasons"])
        unsafe, _state, _markdown = release_index._build_assessment(
            n3_macos=self.n3_macos_path,
            n3_linux=self.n3_linux_path,
            n4=self.n4_path,
            manifest_path=self.manifest_path,
            run_bundle=self.bundle,
            tag_name="--unsafe",
            tag_sha=self.source_sha,
            docs_root=self.docs_root,
            secret_file=self.marker_path,
        )
        self.assertIn("tag_name_unsafe", unsafe["reasons"])

    def test_wrong_n3_live_or_preflight_digest_fails(self) -> None:
        for field_name in ("manifest_sha256", "preflight_digest"):
            with self.subTest(field=field_name):
                self._new_fixture()
                self._rewrite_record_value(
                    self.n3_macos_path,
                    lambda value: value.__setitem__(field_name, "f" * 64),
                )
                _path, index, _code, _output = self._build(
                    secret_file=self.marker_path,
                )
                expected = (
                    "n3_live_manifest_digest_mismatch"
                    if field_name == "manifest_sha256"
                    else "n3_preflight_digest_mismatch"
                )
                self.assertIn(expected, index["reasons"])

    def test_n4_manifest_byte_drift_fails_binding(self) -> None:
        with self.manifest_path.open("ab") as stream:
            stream.write(b" ")
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("n4_manifest_digest_mismatch", index["reasons"])
        self.assertIn("manifest_digest_mismatch", index["reasons"])

    def test_draft_manifest_is_incomplete_and_never_ready(self) -> None:
        self._new_fixture(frozen=False, include_results=False)
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.update(
                {
                    "manifest_sha256": self.manifest_digest,
                    "booking_digest": self.manifest_digest,
                    "preflight_digest": self.manifest_digest,
                    "evidence_sums_sha256": self.sums_digest,
                    "rows": [],
                }
            ),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertFalse(index["tester_ready"])
        self.assertFalse(index["manifest"]["freeze_ready"])
        self.assertIn("manifest_not_frozen", index["reasons"])
        self.assertIn("manifest_cell_unapproved", index["reasons"])

    def test_n4_evidence_sums_record_must_match_run_bundle(self) -> None:
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.__setitem__("evidence_sums_sha256", "f" * 64),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("bundle_sums_mismatch", index["reasons"])
        self.assertFalse(index["tester_ready"])

    def test_missing_bundle_sums_is_blocked_not_reported_as_failure(self) -> None:
        (self.bundle / "SHA256SUMS").unlink()
        index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertFalse(index["tester_ready"])
        self.assertIn("checksums_missing", index["reasons"])
        self.assertEqual(
            "BLOCKED",
            self._verify(index_path, secret_file=self.marker_path)[0],
        )

    def test_unknown_ledger_cost_remains_unknown_in_index(self) -> None:
        ledger_path = self.bundle / "provider" / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="ascii"))
        ledger["attempts"][0]["cost_cents"] = "unknown"
        _write_json(ledger_path, ledger)
        (self.bundle / "SHA256SUMS").unlink()
        self.assertEqual(
            "READY_FOR_PRIMARY_REVIEW",
            client_bundle.seal_run_bundle(self.bundle).verdict,
        )
        self.sums_digest = hash_regular_file(self.bundle / "SHA256SUMS")
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.__setitem__("evidence_sums_sha256", self.sums_digest),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertEqual("unknown", index["n4"]["provider_totals"]["cost_usd_cents"])
        self.assertIn("provider_cost_unknown", index["reasons"])
        self.assertFalse(index["tester_ready"])

    def test_changed_bundle_bytes_fail_collector_and_are_not_hidden(self) -> None:
        run_path = self.bundle / "run.json"
        run_path.write_bytes(run_path.read_bytes().replace(b"clean_tree", b"clear_tree", 1))
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertEqual("FAIL", index["n4"]["bundle_verification"]["verdict"])
        self.assertIn("checksums_invalid", index["reasons"])
        self.assertFalse(index["tester_ready"])

    def test_missing_bundle_row_is_blocked_by_collector(self) -> None:
        missing = (
            self.bundle
            / "cells"
            / "macos-arm64__windows-chrome"
            / "S1"
            / "1pc"
            / "result.json"
        )
        missing.unlink()
        (self.bundle / "SHA256SUMS").unlink()
        self.assertEqual(
            "READY_FOR_PRIMARY_REVIEW",
            client_bundle.seal_run_bundle(self.bundle).verdict,
        )
        self.sums_digest = hash_regular_file(self.bundle / "SHA256SUMS")
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.__setitem__("evidence_sums_sha256", self.sums_digest),
        )
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertEqual("BLOCKED", index["n4"]["bundle_verification"]["verdict"])
        self.assertIn("result_missing", index["reasons"])
        self.assertTrue(
            any(
                row["evidence_present"] is False and row["reason"] == "result_missing"
                for row in index["n4"]["rows"]
                if row["scenario"] == "S1" and row["party_shape"] == "1pc"
            )
        )

    def test_absent_marker_file_is_explicitly_not_leak_checked(self) -> None:
        index_path, index, _code, output = self._build(secret_file=None)
        self.assertEqual("INCOMPLETE", output.splitlines()[0])
        self.assertEqual("not leak-checked", index["n4"]["leak_check"])
        self.assertIn("secret_scan_not_run", index["reasons"])
        self.assertEqual("BLOCKED", self._verify(index_path)[0])

    def test_missing_n4_row_is_blocked_nonpass_is_echoed_and_extra_fails(self) -> None:
        original = json.loads(self.n4_path.read_text(encoding="ascii"))
        original_rows = original["rows"]
        self.assertGreater(len(original_rows), 2)

        self._rewrite_record_value(
            self.n4_path,
            lambda value: value.__setitem__("rows", value["rows"][1:]),
        )
        _path, missing_index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("n4_row_missing", missing_index["reasons"])
        self.assertTrue(
            any(row["reason"] == "n4_row_missing" for row in missing_index["n4"]["rows"])
        )

        self._new_fixture()
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value["rows"][0].__setitem__("verdict", "BLOCKED"),
        )
        _path, blocked_index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("n4_row_blocked", blocked_index["reasons"])
        self.assertTrue(
            any(row["verdict"] == "BLOCKED" for row in blocked_index["n4"]["rows"])
        )

        self._new_fixture()
        self._rewrite_record_value(
            self.n4_path,
            lambda value: value["rows"].append(
                {
                    "cell": "macos-arm64__windows-chrome",
                    "scenario": "S9",
                    "party_shape": "1pc",
                    "verdict": "PASS",
                }
            ),
        )
        _path, extra_index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("n4_row_extra", extra_index["reasons"])
        self.assertTrue(
            any(row["reason"] == "n4_row_extra" for row in extra_index["n4"]["rows"])
        )

    def test_missing_packaging_document_is_a_named_blocker(self) -> None:
        (self.docs_root / "failure-recovery.md").unlink()
        _index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        self.assertIn("doc_missing:failure-recovery.md", index["reasons"])
        self.assertEqual(
            "missing",
            index["documents"]["failure-recovery.md"]["status"],
        )

    def test_verify_detects_hand_edited_json_and_markdown(self) -> None:
        index_path, _index, _code, _output = self._build(secret_file=self.marker_path)
        index_path.write_text(
            index_path.read_text(encoding="ascii").replace('"tester_ready": true', '"tester_ready": false'),
            encoding="ascii",
        )
        self.assertEqual(
            "FAIL",
            self._verify(index_path, secret_file=self.marker_path)[0],
        )

        self._new_fixture()
        index_path, _index, _code, _output = self._build(secret_file=self.marker_path)
        markdown_path = index_path.with_name("release-index.md")
        markdown_path.write_text(
            markdown_path.read_text(encoding="ascii") + "hand edit\n",
            encoding="ascii",
        )
        self.assertEqual(
            "FAIL",
            self._verify(index_path, secret_file=self.marker_path)[0],
        )

    def test_output_directory_must_be_empty_and_contained(self) -> None:
        nonempty = self._new_output()
        nonempty.mkdir()
        sentinel = nonempty / "existing.txt"
        sentinel.write_text("keep\n", encoding="ascii")
        code, output = self._cli(
            self._arguments("build", output=nonempty, secret_file=self.marker_path)
        )
        self.assertNotEqual(0, code)
        self.assertIn("out_dir_not_empty", output)
        self.assertEqual("keep\n", sentinel.read_text(encoding="ascii"))

        escaping = self.base / "outside-output"
        code, output = self._cli(
            self._arguments("build", output=escaping, secret_file=self.marker_path)
        )
        self.assertNotEqual(0, code)
        self.assertIn("out_dir_invalid", output)
        self.assertFalse(escaping.exists())

        target = self._new_output()
        target.mkdir()
        linked = self.output_root / "linked-output"
        linked.symlink_to(target, target_is_directory=True)
        code, output = self._cli(
            self._arguments("build", output=linked, secret_file=self.marker_path)
        )
        self.assertNotEqual(0, code)
        self.assertIn("out_dir_invalid", output)
        self.assertFalse((target / "release-index.json").exists())

    def test_symlink_input_is_rejected(self) -> None:
        symlink_path = self.base / "record-link.json"
        symlink_path.symlink_to(self.n3_macos_path)
        result = release_index.build_release_index(
            n3_macos=symlink_path,
            n3_linux=self.n3_linux_path,
            n4=self.n4_path,
            manifest_path=self.manifest_path,
            run_bundle=self.bundle,
            tag_name=_TAG_NAME,
            tag_sha=self.source_sha,
            docs_root=self.docs_root,
            secret_file=self.marker_path,
        )
        self.assertFalse(result["tester_ready"])
        self.assertIn("input_path_unsafe", result["reasons"])

    def test_n3_digest_constants_and_evidence_location_are_mirrored(self) -> None:
        self.assertEqual(_N3_LIVE_DIGEST, release_index.N3_LIVE_MANIFEST_SHA256)
        self.assertEqual(_N3_PREFLIGHT_DIGEST, release_index.N3_PREFLIGHT_SHA256)
        index_path, index, _code, _output = self._build(secret_file=self.marker_path)
        del index_path
        self.assertTrue(index["n3"][0]["evidence_path"].startswith(
            "tmp/router-rollout/v2-network/n3/"
        ))
        self.assertFalse(
            (self.base / "tmp" / index["n3"][0]["run_id"]).exists()
        )

    def test_release_index_module_has_no_process_or_tag_side_effects(self) -> None:
        source_path = _REPOSITORY_ROOT / "scripts" / "n4_gate" / "release_index.py"
        source = source_path.read_text(encoding="ascii")
        tree = ast.parse(source)
        forbidden_imports = {
            "git",
            "httpx",
            "requests",
            "socket",
            "socketio",
            "subprocess",
            "urllib",
            "websocket",
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertFalse(
                    forbidden_imports
                    & {alias.name.split(".", 1)[0] for alias in node.names}
                )
            elif isinstance(node, ast.ImportFrom):
                imported_root = (node.module or "").split(".", 1)[0]
                self.assertNotIn(imported_root, forbidden_imports)
            elif isinstance(node, ast.Call):
                function = node.func
                if isinstance(function, ast.Attribute):
                    self.assertFalse(
                        isinstance(function.value, ast.Name)
                        and function.value.id == "os"
                        and function.attr == "system"
                    )
        function_names = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertFalse(
            any(
                re.search(r"(?:create|push).*tag", name, re.IGNORECASE)
                for name in function_names
            )
        )

    def test_tool_status_never_uses_pass_as_its_own_verdict(self) -> None:
        index_path, index, _code, build_output = self._build(
            secret_file=self.marker_path,
        )
        status, reasons = self._verify(index_path, secret_file=self.marker_path)
        self.assertEqual("TESTER_READY", index["status"])
        self.assertEqual("OK", status)
        self.assertEqual((), reasons)
        self.assertNotIn("PASS", build_output.splitlines())
        self.assertNotEqual("PASS", status)
        self.assertNotEqual("PASS", index["status"])
        verify_code, verify_output = self._cli(
            self._arguments(
                "verify",
                index_path=index_path,
                secret_file=self.marker_path,
            )
        )
        self.assertEqual(0, verify_code)
        self.assertEqual("OK\n", verify_output)


def _parser_surface(parser: object) -> dict[str, set[str]]:
    commands = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    return {
        name: {
            option
            for action in child._actions
            for option in action.option_strings
        }
        for name, child in commands.choices.items()
    }


def _check_release_docs(text: str) -> None:
    if not text.isascii():
        raise AssertionError("release-index documentation must be ASCII")
    if len(text.splitlines()) > 140:
        raise AssertionError("release-index documentation exceeds 140 lines")
    required_phrases = (
        "The owner creates an annotated tag that resolves to the tested SHA",
        "never create or push tags",
        "peeled commit SHA",
        "v2-network-packaging-release",
        "does not re-verify the N3",
        "n4_row_missing",
    )
    normalized_text = " ".join(text.split())
    for phrase in required_phrases:
        if phrase not in normalized_text:
            raise AssertionError("release-index documentation omits a required statement")
    for name in release_index.REQUIRED_DOCS:
        if f"[{name}]({name})" not in normalized_text:
            raise AssertionError("release-index documentation omits a required document")

    surface = _parser_surface(release_index._build_parser())
    expected_build_flags = {
        "--n3-macos",
        "--n3-linux",
        "--n4",
        "--manifest",
        "--run-bundle",
        "--tag-name",
        "--tag-sha",
        "--docs-root",
        "--secret-file",
        "--out-dir",
    }
    expected_verify_flags = (expected_build_flags - {"--out-dir"}) | {"--index"}
    for command, expected in (
        ("build", expected_build_flags),
        ("verify", expected_verify_flags),
    ):
        if command not in surface or not expected <= surface[command]:
            raise AssertionError("documented release-index command is not supported")
        section = text[text.find("```sh") :]
        command_sections = re.findall(
            rf"python -m scripts\.n4_gate\.release_index {command}.*?(?=```)",
            section,
            re.DOTALL,
        )
        if not command_sections:
            raise AssertionError("release-index command example is missing")
        used_flags = set(re.findall(r"--[a-z][a-z0-9-]*", command_sections[0]))
        if not expected <= used_flags:
            raise AssertionError("release-index command example omits a CLI flag")


class N4ReleaseIndexDocsTests(unittest.TestCase):
    def test_docs_sync_commands_owner_tag_docs_and_limits(self) -> None:
        raw = _INDEX_DOC.read_bytes()
        self.assertTrue(raw.isascii())
        text = raw.decode("ascii")
        _check_release_docs(text)

    def test_docs_sync_mutation_self_test(self) -> None:
        original = _INDEX_DOC.read_text(encoding="ascii")
        stale_flag = original.replace("--tag-sha", "--tag-invalid", 1)
        with self.assertRaises(AssertionError):
            _check_release_docs(stale_flag)
        without_tag_rule = original.replace(
            "annotated tag that resolves to the tested SHA",
            "tag supplied separately",
            1,
        )
        with self.assertRaises(AssertionError):
            _check_release_docs(without_tag_rule)
        without_doc = original.replace(
            "n4-external-client-owner-sheet.md",
            "n4-external-client-sheet.md",
            1,
        )
        with self.assertRaises(AssertionError):
            _check_release_docs(without_doc)
        non_ascii = original + "caf\u00e9\n"
        with self.assertRaises(AssertionError):
            _check_release_docs(non_ascii)
        too_long = original + ("extra line\n" * 150)
        with self.assertRaises(AssertionError):
            _check_release_docs(too_long)

    def test_manifest_registry_classifies_release_index_test(self) -> None:
        registry = json.loads(
            (_REPOSITORY_ROOT / "scripts" / "test_manifest.json").read_text(
                encoding="ascii",
            )
        )
        entries = [
            item
            for item in registry["tests"]
            if item.get("path") == "scripts/test_n4_release_index.py"
        ]
        self.assertEqual(1, len(entries))
        self.assertEqual(
            {
                "path": "scripts/test_n4_release_index.py",
                "kind": "unittest",
                "tier": "core",
                "tripwire_helpers": [],
                "provider_network_markers": [],
                "browser_markers": [],
                "needs_config": False,
            },
            entries[0],
        )


if __name__ == "__main__":
    unittest.main()
