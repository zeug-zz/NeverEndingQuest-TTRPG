# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free tests for the N4 manifest schema and raw-byte digest binding."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Callable

from scripts.n4_gate.manifest import (
    REASON_CODES,
    ManifestError,
    bind_check,
    inspect_sensitive_content,
    manifest_digest,
    validate_manifest,
)


_REPO_ROOT = Path(__file__).resolve().parents[1]
_DRAFT_PATH = (
    _REPO_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-live-manifest.draft.json"
)


def _load_draft() -> dict[str, object]:
    return json.loads(_DRAFT_PATH.read_text(encoding="ascii"))


def _frozen_fixture() -> dict[str, object]:
    fixture = _load_draft()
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


def _cli(
    *arguments: str,
    cwd: Path = _REPO_ROOT,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(_REPO_ROOT), child_env.get("PYTHONPATH", "")) if item
    )
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "scripts.n4_gate.manifest", *arguments],
        cwd=cwd,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


class N4ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.draft = _load_draft()

    def assert_manifest_reason(
        self,
        expected_reason: str,
        manifest: object,
        *,
        require_freeze_ready: bool = False,
    ) -> ManifestError:
        with self.assertRaises(ManifestError) as captured:
            validate_manifest(manifest, require_freeze_ready=require_freeze_ready)
        error = captured.exception
        self.assertEqual(expected_reason, error.reason)
        self.assertTrue(set(error.reasons).issubset(REASON_CODES))
        return error

    def test_draft_manifest_passes_structural_validation(self) -> None:
        result = validate_manifest(self.draft)
        self.assertEqual("n4-live-manifest-v1", result.manifest_id)
        self.assertEqual("1.0.0", result.manifest_version)
        self.assertEqual("draft", result.status)
        self.assertFalse(result.freeze_ready)

    def test_draft_manifest_fails_freeze_ready_for_all_open_decisions(self) -> None:
        error = self.assert_manifest_reason(
            "manifest_not_frozen", self.draft, require_freeze_ready=True
        )
        self.assertEqual(
            {
                "manifest_not_frozen",
                "manifest_cell_unapproved",
                "manifest_route_undecided",
            },
            set(error.reasons),
        )

    def test_approved_frozen_fixture_passes_freeze_ready(self) -> None:
        result = validate_manifest(_frozen_fixture(), require_freeze_ready=True)
        self.assertEqual("frozen", result.status)
        self.assertTrue(result.freeze_ready)

    def test_non_object_manifest_is_malformed(self) -> None:
        self.assert_manifest_reason("manifest_malformed", None)
        self.assert_manifest_reason("manifest_malformed", {"status": "draft"})

    def test_missing_cap_is_rejected_as_unbounded(self) -> None:
        malformed = copy.deepcopy(self.draft)
        caps = malformed["caps"]
        assert isinstance(caps, dict)
        attempts = caps["provider_attempts"]
        assert isinstance(attempts, dict)
        scenario_cap = attempts["per_scenario_per_host_run"]
        assert isinstance(scenario_cap, dict)
        del scenario_cap["attempts"]
        self.assert_manifest_reason("manifest_unbounded_cap", malformed)

    def test_unbounded_negative_float_and_boolean_caps_are_rejected(self) -> None:
        mutations: tuple[tuple[str, object], ...] = (
            ("unbounded", "unbounded"),
            ("negative", -1),
            ("float", 0.25),
            ("infinite", float("inf")),
            ("boolean", True),
        )
        for label, value in mutations:
            with self.subTest(label=label):
                malformed = copy.deepcopy(self.draft)
                caps = malformed["caps"]
                assert isinstance(caps, dict)
                provider_caps = caps["provider_attempts"]
                assert isinstance(provider_caps, dict)
                scenario_cap = provider_caps["per_scenario_per_host_run"]
                assert isinstance(scenario_cap, dict)
                scenario_cap["attempts"] = value
                self.assert_manifest_reason("manifest_unbounded_cap", malformed)

    def test_usd_cap_requires_integer_cents(self) -> None:
        malformed = copy.deepcopy(self.draft)
        caps = malformed["caps"]
        assert isinstance(caps, dict)
        cost_caps = caps["provider_cost_usd_cents"]
        assert isinstance(cost_caps, dict)
        scenario_cost = cost_caps["per_scenario_per_host_run"]
        assert isinstance(scenario_cost, dict)
        scenario_cost["usd_cents"] = "0.25"
        self.assert_manifest_reason("manifest_unbounded_cap", malformed)

    def test_attempt_and_cost_caps_must_be_monotonic(self) -> None:
        mutations: tuple[Callable[[dict[str, object]], None], ...] = (
            lambda manifest: _set_attempt_cap(manifest, 33),
            lambda manifest: _set_cost_cap(manifest, 201),
            lambda manifest: _set_tunnel_cap(manifest, 5),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                malformed = copy.deepcopy(self.draft)
                mutate(malformed)
                self.assert_manifest_reason("manifest_cap_inconsistent", malformed)

    def test_missing_matrix_cell_is_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        matrix = malformed["matrix"]
        assert isinstance(matrix, dict)
        cells = matrix["cells"]
        assert isinstance(cells, list)
        cells.pop()
        self.assert_manifest_reason("manifest_matrix_incomplete", malformed)

    def test_unknown_scenario_is_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        matrix = malformed["matrix"]
        assert isinstance(matrix, dict)
        cells = matrix["cells"]
        assert isinstance(cells, list)
        first_cell = cells[0]
        assert isinstance(first_cell, dict)
        scenarios = first_cell["scenarios"]
        assert isinstance(scenarios, list)
        scenarios[0] = "S9"
        self.assert_manifest_reason("manifest_scenario_unknown", malformed)

    def test_duplicate_matrix_cell_is_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        matrix = malformed["matrix"]
        assert isinstance(matrix, dict)
        cells = matrix["cells"]
        assert isinstance(cells, list)
        cells[-1] = copy.deepcopy(cells[0])
        self.assert_manifest_reason("manifest_matrix_duplicate", malformed)

    def test_windows_cell_must_cover_every_scenario(self) -> None:
        malformed = copy.deepcopy(self.draft)
        matrix = malformed["matrix"]
        assert isinstance(matrix, dict)
        cells = matrix["cells"]
        assert isinstance(cells, list)
        windows_cell = next(
            cell
            for cell in cells
            if isinstance(cell, dict) and cell["client"] == "windows-chrome"
        )
        scenarios = windows_cell["scenarios"]
        assert isinstance(scenarios, list)
        scenarios.remove("S8")
        self.assert_manifest_reason(
            "manifest_cell_scenarios_incomplete", malformed
        )

    def test_party_shapes_and_assertions_are_required(self) -> None:
        malformed = copy.deepcopy(self.draft)
        scenarios = malformed["scenarios"]
        assert isinstance(scenarios, list)
        party_floor = next(item for item in scenarios if item["id"] == "S3")
        party_floor["party_shapes"] = ["1pc"]
        self.assert_manifest_reason(
            "manifest_party_shape_incomplete", malformed
        )

        malformed = copy.deepcopy(self.draft)
        scenarios = malformed["scenarios"]
        assert isinstance(scenarios, list)
        scenarios[0]["assertion_ids"] = []
        self.assert_manifest_reason("manifest_assertions_missing", malformed)

    def test_port_8357_and_wrong_ports_are_rejected(self) -> None:
        mutations: tuple[Callable[[dict[str, object]], None], ...] = (
            lambda manifest: _set_port(manifest, "host", 8357),
            lambda manifest: _set_port(manifest, "player", 8361),
            lambda manifest: _set_forbidden_ports(manifest, [8357, 8358]),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                malformed = copy.deepcopy(self.draft)
                mutate(malformed)
                self.assert_manifest_reason("manifest_port_unsafe", malformed)

    def test_unsafe_public_target_hosts_are_rejected(self) -> None:
        unsafe_hosts = (
            "localhost",
            "127.0.0.1",
            "10.1.2.3",
            "192.168.1.4",
            "172.16.0.1",
            "169.254.1.2",
            "host.local",
            "::1",
            "[::1]",
            "fe80::1",
        )
        for target_host in unsafe_hosts:
            with self.subTest(target_host=target_host):
                malformed = copy.deepcopy(self.draft)
                policy = malformed["target_policy"]
                assert isinstance(policy, dict)
                policy["host"] = target_host
                self.assert_manifest_reason("manifest_target_unsafe", malformed)

    def test_direct_lan_target_kind_is_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        policy = malformed["target_policy"]
        assert isinstance(policy, dict)
        policy["kind"] = "direct-LAN"
        self.assert_manifest_reason("manifest_target_unsafe", malformed)

    def test_public_dns_target_is_allowed(self) -> None:
        manifest = copy.deepcopy(self.draft)
        policy = manifest["target_policy"]
        assert isinstance(policy, dict)
        policy["host"] = "game.n4.example.com"
        validate_manifest(manifest)

    def test_secret_looking_field_and_value_are_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        malformed["access_token"] = "planted_marker"
        self.assert_manifest_reason("manifest_secret_field", malformed)

        malformed = copy.deepcopy(self.draft)
        malformed["description"] = (
            "DRAFT only; planted_marker invitation "
            "https://example.invalid/join/planted-marker."
        )
        self.assert_manifest_reason("manifest_secret_value", malformed)

    def test_evidence_content_accessor_uses_closed_manifest_detectors(self) -> None:
        reasons = inspect_sensitive_content(
            {
                "authorization": "Bearer planted_marker",
                "label": "https://public.example.test/join/planted_marker",
                "display": "caf\N{LATIN SMALL LETTER E WITH ACUTE}",
            }
        )
        self.assertEqual(
            (
                "manifest_non_ascii",
                "manifest_secret_field",
                "manifest_secret_value",
            ),
            reasons,
        )

    def test_non_ascii_values_are_rejected(self) -> None:
        malformed = copy.deepcopy(self.draft)
        malformed["description"] = "DRAFT only; cafe \N{LATIN SMALL LETTER E WITH ACUTE}."
        self.assert_manifest_reason("manifest_non_ascii", malformed)

    def test_non_ascii_manifest_bytes_are_rejected_by_cli_without_echo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            invalid_path = Path(directory) / "non-ascii.json"
            invalid_path.write_bytes(b'{"marker":"caf\xc3\xa9"}')
            result = _cli("validate", str(invalid_path))
        self.assertEqual(2, result.returncode)
        self.assertEqual("manifest_malformed\n", result.stdout)
        self.assertNotIn("caf", result.stdout + result.stderr)

    def test_byte_change_changes_digest_and_fails_binding(self) -> None:
        original_bytes = _DRAFT_PATH.read_bytes()
        original_digest = manifest_digest(original_bytes)
        replacement = b" " if original_bytes[-1:] != b" " else b"\t"
        changed_bytes = original_bytes[:-1] + replacement
        self.assertEqual(len(original_bytes), len(changed_bytes))
        changed_digest = manifest_digest(changed_bytes)
        self.assertNotEqual(original_digest, changed_digest)
        with self.assertRaises(ManifestError) as captured:
            bind_check(
                changed_bytes,
                booking_digest=original_digest,
                preflight_digest=original_digest,
            )
        self.assertEqual("manifest_digest_mismatch", captured.exception.reason)

    def test_booking_only_or_preflight_only_mismatch_fails(self) -> None:
        manifest_bytes = _DRAFT_PATH.read_bytes()
        computed_digest = manifest_digest(manifest_bytes)
        wrong_digest = "0" * 64
        for booking_digest, preflight_digest in (
            (wrong_digest, computed_digest),
            (computed_digest, wrong_digest),
        ):
            with self.subTest(
                booking_matches=booking_digest == computed_digest,
                preflight_matches=preflight_digest == computed_digest,
            ):
                with self.assertRaises(ManifestError) as captured:
                    bind_check(
                        manifest_bytes,
                        booking_digest=booking_digest,
                        preflight_digest=preflight_digest,
                    )
                self.assertEqual(
                    "manifest_digest_mismatch", captured.exception.reason
                )

    def test_uppercase_short_and_whitespace_digests_are_rejected(self) -> None:
        manifest_bytes = _DRAFT_PATH.read_bytes()
        computed_digest = manifest_digest(manifest_bytes)
        invalid_digests = (
            "A" * 64,
            computed_digest[:63],
            f" {computed_digest}",
        )
        for invalid_digest in invalid_digests:
            with self.subTest(length=len(invalid_digest)):
                with self.assertRaises(ManifestError) as captured:
                    bind_check(
                        manifest_bytes,
                        booking_digest=invalid_digest,
                        preflight_digest=computed_digest,
                    )
                self.assertEqual(
                    "manifest_digest_mismatch", captured.exception.reason
                )

    def test_exact_raw_byte_digest_is_accepted(self) -> None:
        manifest_bytes = _DRAFT_PATH.read_bytes()
        expected_digest = hashlib.sha256(manifest_bytes).hexdigest()
        self.assertEqual(expected_digest, manifest_digest(_DRAFT_PATH))
        self.assertEqual(
            expected_digest,
            bind_check(
                manifest_bytes,
                booking_digest=expected_digest,
                preflight_digest=expected_digest,
            ),
        )

    def test_frozen_route_must_not_be_the_unapproved_n3_route(self) -> None:
        fixture = _frozen_fixture()
        fixture["model_provider_route"] = "n3-luna"
        error = self.assert_manifest_reason(
            "manifest_route_undecided", fixture, require_freeze_ready=True
        )
        self.assertEqual(("manifest_route_undecided",), error.reasons)

    def test_cli_validate_freeze_digest_bind_and_no_content_echo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            draft_path = Path(directory) / "manifest.json"
            draft_path.write_bytes(_DRAFT_PATH.read_bytes())

            valid = _cli("validate", str(draft_path))
            self.assertEqual(0, valid.returncode)
            self.assertEqual("valid\n", valid.stdout)

            freeze = _cli("validate", str(draft_path), "--freeze-ready")
            self.assertEqual(2, freeze.returncode)
            self.assertIn("manifest_not_frozen", freeze.stdout)
            self.assertNotIn("manifest_not_frozen", freeze.stderr)

            digest = _cli("digest", str(draft_path))
            self.assertEqual(0, digest.returncode)
            self.assertRegex(digest.stdout.strip(), re.compile(r"[0-9a-f]{64}\Z"))
            self.assertEqual("", digest.stderr)
            exact_digest = digest.stdout.strip()

            bound = _cli(
                "bind",
                str(draft_path),
                "--booking-digest",
                exact_digest,
                "--preflight-digest",
                exact_digest,
            )
            self.assertEqual(0, bound.returncode)
            self.assertEqual("bound\n", bound.stdout)

            refused = _cli(
                "bind",
                str(draft_path),
                "--booking-digest",
                exact_digest,
                "--preflight-digest",
                "0" * 64,
            )
            self.assertEqual(2, refused.returncode)
            self.assertEqual("manifest_digest_mismatch\n", refused.stdout)

            planted_marker = "planted_marker_918"
            bad_manifest = copy.deepcopy(self.draft)
            bad_manifest["description"] = (
                "DRAFT only; " + planted_marker + " https://example.invalid/join/value."
            )
            bad_path = Path(directory) / "bad.json"
            bad_path.write_text(
                json.dumps(bad_manifest, ensure_ascii=True), encoding="ascii"
            )
            no_echo = _cli("validate", str(bad_path))
            self.assertEqual(2, no_echo.returncode)
            self.assertIn("manifest_secret_value", no_echo.stdout)
            self.assertNotIn(planted_marker, no_echo.stdout + no_echo.stderr)
            self.assertNotIn("example.invalid", no_echo.stdout + no_echo.stderr)


def _set_attempt_cap(manifest: dict[str, object], value: object) -> None:
    caps = manifest["caps"]
    assert isinstance(caps, dict)
    provider_caps = caps["provider_attempts"]
    assert isinstance(provider_caps, dict)
    scenario_cap = provider_caps["per_scenario_per_host_run"]
    assert isinstance(scenario_cap, dict)
    scenario_cap["attempts"] = value


def _set_cost_cap(manifest: dict[str, object], value: object) -> None:
    caps = manifest["caps"]
    assert isinstance(caps, dict)
    cost_caps = caps["provider_cost_usd_cents"]
    assert isinstance(cost_caps, dict)
    scenario_cap = cost_caps["per_scenario_per_host_run"]
    assert isinstance(scenario_cap, dict)
    scenario_cap["usd_cents"] = value


def _set_tunnel_cap(manifest: dict[str, object], value: object) -> None:
    caps = manifest["caps"]
    assert isinstance(caps, dict)
    caps["tunnel_creations_per_host_run"] = value


def _set_port(manifest: dict[str, object], field: str, value: object) -> None:
    ports = manifest["ports"]
    assert isinstance(ports, dict)
    ports[field] = value


def _set_forbidden_ports(manifest: dict[str, object], value: object) -> None:
    ports = manifest["ports"]
    assert isinstance(ports, dict)
    ports["forbidden"] = value


if __name__ == "__main__":
    unittest.main()
