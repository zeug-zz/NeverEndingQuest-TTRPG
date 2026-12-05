# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Verify immutable, provider-free N4 client evidence bundles.

Bundle layout is rooted at one run directory. It contains ``run.json``,
``SHA256SUMS`` (N3 format, covering every file other than itself),
``preflight/n4-preflight-report.json``,
``cells/<host>__<client>/<scenario>/<party_shape>/result.json``,
``provider/ledger.json``, and ``teardown.json``. Run identity records a
40-hex source SHA, a clean-tree flag, manifest/booking/preflight digests,
UTC start/end, and host lanes. Each result records its cell, scenario, one
party shape, seed identity, client OS/browser versions, D8 external-network
proof, and expected/observed assertions. Every manifest-declared shape has a
separate result identity. Ledger attempts include host, scenario, task,
attempt, model, provider, retry/fallback state, and integer cost cents or the
literal ``unknown``. Teardown records owned-process stop, ports 8360/8370
free, public-target-unreachable proof, and no port-8357 touch.

Automated outcomes are limited to READY_FOR_PRIMARY_REVIEW, FAIL, and BLOCKED.
The CLI emits only an outcome and closed reason codes.
"""

from __future__ import annotations

import argparse
import datetime as datetime_module
import hashlib
import ipaddress
import json
import os
import re
import stat
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import NoReturn

from scripts.n4_gate import manifest
from scripts.n4_gate.evidence_api import EvidenceApiError
from scripts.n4_gate.evidence_api import safe_regular_file
from scripts.n4_gate.evidence_api import scan_for_marker
from scripts.n4_gate.evidence_api import verify_checksums


VERDICTS = frozenset(
    {"READY_FOR_PRIMARY_REVIEW", "FAIL", "BLOCKED"}
)
_LOCAL_REASON_CODES = frozenset(
    {
        "assertion_duplicate",
        "assertion_failed",
        "assertion_incomplete",
        "assertion_unknown",
        "assertions_missing",
        "booking_digest_mismatch",
        "bundle_changed",
        "bundle_content_invalid",
        "bundle_directory_missing",
        "bundle_directory_unsafe",
        "bundle_file_missing",
        "bundle_file_unsafe",
        "bundle_filename_invalid",
        "bundle_json_invalid",
        "bundle_marker_found",
        "bundle_non_ascii",
        "bundle_path_unsafe",
        "bundle_scan_empty",
        "bundle_scan_failed",
        "bundle_verification_failed",
        "checksums_invalid",
        "checksums_missing",
        "client_identity_incomplete",
        "client_identity_invalid",
        "client_target_unsafe",
        "duplicate_result",
        "external_proof_incomplete",
        "external_proof_invalid",
        "host_lanes_invalid",
        "ledger_duplicate_attempt",
        "ledger_incomplete",
        "ledger_missing",
        "ledger_record_incomplete",
        "ledger_record_invalid",
        "manifest_unavailable",
        "marker_file_invalid",
        "party_shape_invalid",
        "preflight_activity_detected",
        "preflight_incomplete",
        "preflight_identity_mismatch",
        "preflight_missing",
        "preflight_not_ready",
        "preflight_digest_mismatch",
        "provider_cap_exceeded",
        "provider_cost_unknown",
        "report_path_unsafe",
        "report_write_failed",
        "result_incomplete",
        "result_identity_mismatch",
        "result_missing",
        "result_path_invalid",
        "run_identity_invalid",
        "run_manifest_digest_mismatch",
        "run_metadata_incomplete",
        "run_missing",
        "run_time_invalid",
        "scenario_not_approved",
        "seed_identity_invalid",
        "source_identity_invalid",
        "teardown_failed",
        "teardown_incomplete",
        "teardown_missing",
        "tunnel_counts_incomplete",
        "tunnel_cap_exceeded",
        "usage_error",
    }
)
REASON_CODES = frozenset(set(manifest.REASON_CODES) | set(_LOCAL_REASON_CODES))

_BLOCKED_REASONS = frozenset(
    {
        "assertion_incomplete",
        "bundle_directory_missing",
        "bundle_file_missing",
        "bundle_scan_empty",
        "bundle_scan_failed",
        "checksums_missing",
        "client_identity_incomplete",
        "external_proof_incomplete",
        "ledger_incomplete",
        "ledger_record_incomplete",
        "manifest_unavailable",
        "manifest_not_frozen",
        "manifest_cell_unapproved",
        "manifest_route_undecided",
        "marker_file_invalid",
        "preflight_incomplete",
        "preflight_missing",
        "provider_cost_unknown",
        "result_incomplete",
        "result_missing",
        "run_metadata_incomplete",
        "run_missing",
        "teardown_incomplete",
        "teardown_missing",
        "tunnel_counts_incomplete",
    }
)
_BLOCKED_MANIFEST_REASONS = frozenset(
    {
        "manifest_not_frozen",
        "manifest_cell_unapproved",
        "manifest_route_undecided",
        "manifest_matrix_incomplete",
        "manifest_cell_scenarios_incomplete",
        "manifest_browser_policy_missing",
        "manifest_seed_missing",
        "manifest_assertions_missing",
        "manifest_party_shape_incomplete",
    }
)
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_SOURCE_SHA_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
_UTC_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_RUN_ID_PATTERN = re.compile(
    r"n4-20[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])"
    r"T(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]Z-"
    r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?\Z"
)
_DNS_LABEL_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_CLIENT_IDENTITY = {
    "windows-chrome": ("windows", "chrome"),
    "windows-edge": ("windows", "edge"),
    "linux-chrome": ("linux", "chrome"),
    "linux-firefox": ("linux", "firefox"),
    "macos-safari": ("macos", "safari"),
    "macos-chrome": ("macos", "chrome"),
}
_CLIENT_ARTIFACT_EXTENSIONS = frozenset(
    {".png", ".jpg", ".txt", ".log", ".json"}
)
_CLIENT_BINARY_ARTIFACT_EXTENSIONS = frozenset({".png", ".jpg"})
_REQUIRED_PROOF_FIELDS = frozenset(
    {
        "client_egress_sha256",
        "host_egress_sha256",
        "host_lan_cidrs",
        "client_routes_avoid_host_lan",
        "route_evidence_sha256",
        "operator_attests_different_network",
        "client_target_hostname",
        "request_scheme",
        "observed_at_utc",
        "dns_a_records",
        "dns_aaaa_records",
        "tls_chain_valid",
        "tls_hostname_match",
        "tls_certificate_valid",
        "certificate_fingerprint_sha256",
        "hosts_file_override_absent",
        "os_proxy_override_absent",
        "browser_proxy_override_absent",
        "request_target_not_local_or_private",
        "no_direct_route_to_host_lan",
        "host_access_only_configured_ingress",
        "host_access_record_sha256",
        "forwarded_client_ip_headers_trusted",
    }
)
_REQUIRED_TEARDOWN_FIELDS = frozenset(
    {
        "owned_processes_stopped",
        "port_8360_free",
        "port_8370_free",
        "public_url_unreachable",
        "public_url_unreachable_proof_sha256",
        "port_8357_touched",
        "gate_identity_revoked_or_deleted",
        "redacted_evidence_retained",
    }
)
_REQUIRED_RUN_FIELDS = frozenset(
    {
        "run_id",
        "source_sha",
        "clean_tree",
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "started_utc",
        "ended_utc",
        "host_lanes",
        "tunnel_creations",
    }
)
_REQUIRED_PREFLIGHT_FIELDS = frozenset(
    {
        "run_id",
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "source_identity",
        "provider_attempts",
        "tunnel_creations",
        "network_contacts",
        "checks",
        "verdict",
    }
)
_REQUIRED_LEDGER_FIELDS = frozenset({"attempts"})
_REQUIRED_PREFLIGHT_CHECK_IDS = frozenset(
    {
        "run-id-format",
        "manifest-digest-binding",
        "manifest-freeze-readiness",
        "evidence-directory",
    }
)
_REQUIRED_LEDGER_ATTEMPT_FIELDS = frozenset(
    {
        "host",
        "scenario",
        "task",
        "attempt",
        "model",
        "provider",
        "retry_or_fallback",
        "cost_cents",
    }
)
_REQUIRED_RESULT_FIELDS = frozenset(
    {
        "cell",
        "scenario",
        "party_shape",
        "seed_identity",
        "client",
        "external_network_proof",
        "assertions",
    }
)


@dataclass(frozen=True)
class VerificationResult:
    """A deterministic outcome and sorted closed reason-code tuple."""

    verdict: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError("VerificationResult requires a closed verdict")
        if self.reasons != tuple(sorted(set(self.reasons))):
            raise ValueError("VerificationResult reasons must be unique and sorted")
        if any(reason not in REASON_CODES for reason in self.reasons):
            raise ValueError("VerificationResult requires closed reason codes")


@dataclass
class _ReasonState:
    failures: set[str]
    blockers: set[str]

    @classmethod
    def create(cls) -> _ReasonState:
        return cls(failures=set(), blockers=set())

    def fail(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown N4 reason code")
        self.failures.add(reason)

    def block(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown N4 reason code")
        self.blockers.add(reason)

    def add_manifest(self, reason: str) -> None:
        if reason in _BLOCKED_MANIFEST_REASONS:
            self.block(reason)
        else:
            self.fail(reason)

    def add_api_error(self, error: EvidenceApiError) -> None:
        for reason in error.reasons:
            if reason in _BLOCKED_REASONS:
                self.block(reason)
            else:
                self.fail(reason)

    def result(self) -> VerificationResult:
        reasons = tuple(sorted(self.failures | self.blockers))
        if self.failures:
            verdict = "FAIL"
        elif self.blockers:
            verdict = "BLOCKED"
        else:
            verdict = "READY_FOR_PRIMARY_REVIEW"
        return VerificationResult(verdict=verdict, reasons=reasons)


def _mapping(value: object) -> Mapping[str, object] | None:
    if isinstance(value, Mapping) and all(type(key) is str for key in value):
        return value
    return None


def _nonempty_text(value: object, *, limit: int = 512) -> bool:
    return bool(
        type(value) is str
        and value
        and len(value) <= limit
        and value.isascii()
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
    )


def _is_digest(value: object) -> bool:
    return type(value) is str and _DIGEST_PATTERN.fullmatch(value) is not None


def _is_within(parent: Path, candidate: Path) -> bool:
    try:
        candidate.resolve(strict=True).relative_to(parent.resolve(strict=True))
        return True
    except (OSError, ValueError):
        return False


def _resolve_bundle_root(bundle_dir: str | Path, state: _ReasonState) -> Path | None:
    try:
        absolute = Path(os.path.abspath(os.fspath(bundle_dir)))
        resolved = absolute.resolve(strict=True)
        if resolved != absolute:
            state.fail("bundle_path_unsafe")
            return None
        metadata = absolute.lstat()
    except FileNotFoundError:
        state.block("bundle_directory_missing")
        return None
    except (OSError, TypeError, ValueError):
        state.fail("bundle_path_unsafe")
        return None
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        state.fail("bundle_directory_unsafe")
        return None
    return absolute


def _read_regular_file(path: Path) -> bytes:
    try:
        metadata = safe_regular_file(path)
        flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
    except EvidenceApiError:
        raise
    except FileNotFoundError:
        raise EvidenceApiError("bundle_changed") from None
    except OSError:
        raise EvidenceApiError("bundle_file_unsafe") from None

    try:
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or (opened.st_dev, opened.st_ino)
                != (metadata.st_dev, metadata.st_ino)
            ):
                raise EvidenceApiError("bundle_changed")
            content = stream.read()
            after = os.fstat(stream.fileno())
            if (
                (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                or after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
            ):
                raise EvidenceApiError("bundle_changed")
            return content
    except EvidenceApiError:
        raise
    except OSError:
        raise EvidenceApiError("bundle_changed") from None


def _walk_error(error: OSError) -> NoReturn:
    raise error


def _list_bundle_files(root: Path) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    root_resolved = root.resolve(strict=True)
    for current, child_dirs, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=_walk_error
    ):
        current_path = Path(current)
        child_dirs.sort()
        filenames.sort()
        for child_name in child_dirs:
            child = current_path / child_name
            try:
                metadata = child.lstat()
            except OSError:
                raise EvidenceApiError("bundle_changed") from None
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise EvidenceApiError("bundle_file_unsafe")
            if not _is_within(root_resolved, child):
                raise EvidenceApiError("bundle_path_unsafe")
        for filename in filenames:
            path = current_path / filename
            try:
                safe_regular_file(path)
                relative = path.relative_to(root).as_posix()
                resolved = path.resolve(strict=True)
            except EvidenceApiError:
                raise
            except (OSError, ValueError):
                raise EvidenceApiError("bundle_path_unsafe") from None
            if (
                not relative
                or not relative.isascii()
                or "\\" in relative
                or any(part in {"", ".", ".."} for part in PurePosixPath(relative).parts)
                or not _is_within(root_resolved, resolved)
            ):
                raise EvidenceApiError("bundle_path_unsafe")
            files.append((relative, path))
    return files


def _parse_ascii_json(raw: bytes) -> object:
    text = raw.decode("ascii")
    return json.loads(
        text,
        parse_constant=manifest._reject_json_constant,
        object_pairs_hook=manifest._reject_duplicate_object_fields,
    )


def _record_content_reasons(state: _ReasonState, value: object) -> None:
    for reason in manifest.inspect_sensitive_content(value):
        if reason in {"manifest_secret_field", "manifest_secret_value", "manifest_non_ascii"}:
            state.fail(reason)
        elif reason == "manifest_malformed":
            state.fail("bundle_content_invalid")


def _load_bundle_documents(
    files: list[tuple[str, Path]], state: _ReasonState
) -> tuple[dict[str, object], set[str]]:
    documents: dict[str, object] = {}
    names = {relative for relative, _path in files}
    for relative, path in files:
        parts = PurePosixPath(relative).parts
        is_client_artifact = (
            len(parts) >= 6
            and parts[0] == "cells"
            and parts[4] == "client"
        )
        if is_client_artifact:
            if path.suffix.lower() not in _CLIENT_ARTIFACT_EXTENSIONS:
                state.fail("bundle_filename_invalid")
                continue
            if path.suffix.lower() in _CLIENT_BINARY_ARTIFACT_EXTENSIONS:
                continue
        try:
            raw = _read_regular_file(path)
        except EvidenceApiError as error:
            if error.reason == "bundle_file_missing":
                state.fail("bundle_changed")
            else:
                state.add_api_error(error)
            continue
        if not raw.isascii():
            state.fail("bundle_non_ascii")
            continue
        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError:
            state.fail("bundle_non_ascii")
            continue
        if path.suffix.lower() == ".json":
            try:
                document = _parse_ascii_json(raw)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
                state.fail("bundle_json_invalid")
                _record_content_reasons(state, text)
                continue
            documents[relative] = document
            _record_content_reasons(state, document)
        _record_content_reasons(state, text)
    return documents, names


def _required_document(
    relative: str,
    missing_reason: str,
    documents: Mapping[str, object],
    names: set[str],
    state: _ReasonState,
) -> Mapping[str, object] | None:
    if relative not in names:
        state.block(missing_reason)
        return None
    value = documents.get(relative)
    result = _mapping(value)
    if result is None:
        if relative in documents:
            state.fail("bundle_json_invalid")
        return None
    return result


def _read_manifest(
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    state: _ReasonState,
) -> tuple[Mapping[str, object] | None, str | None]:
    try:
        raw = _read_regular_file(Path(manifest_path))
    except (EvidenceApiError, OSError, TypeError, ValueError) as error:
        if isinstance(error, EvidenceApiError):
            if error.reason == "bundle_file_missing":
                state.block("manifest_unavailable")
            else:
                state.add_api_error(error)
        else:
            state.block("manifest_unavailable")
        return None, None

    digest = hashlib.sha256(raw).hexdigest()
    try:
        parsed = manifest._parse_manifest(raw)
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add_manifest(reason)
        return None, digest
    except (TypeError, ValueError, RecursionError):
        state.fail("manifest_malformed")
        return None, digest

    document = _mapping(parsed)
    if document is None:
        state.fail("manifest_malformed")
        return None, digest
    _record_content_reasons(state, document)

    try:
        manifest.bind_check(
            raw,
            booking_digest=booking_digest,
            preflight_digest=preflight_digest,
        )
    except manifest.ManifestError:
        state.fail("manifest_digest_mismatch")

    try:
        manifest.validate_manifest(document, require_freeze_ready=True)
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add_manifest(reason)
    except (TypeError, ValueError, RecursionError):
        state.fail("manifest_malformed")
    return document, digest


def _valid_utc(value: object) -> datetime_module.datetime | None:
    if type(value) is not str or _UTC_PATTERN.fullmatch(value) is None:
        return None
    try:
        return datetime_module.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _validate_run(
    run: Mapping[str, object] | None,
    document: Mapping[str, object] | None,
    digest: str | None,
    booking_digest: str,
    preflight_digest: str,
    state: _ReasonState,
) -> tuple[str | None, str | None, set[str]]:
    if run is None:
        return None, None, set()
    missing = _REQUIRED_RUN_FIELDS - set(run)
    if missing:
        state.block("run_metadata_incomplete")

    run_id = run.get("run_id")
    source_sha = run.get("source_sha")
    if "run_id" in run and (
        not _nonempty_text(run_id, limit=128)
        or _RUN_ID_PATTERN.fullmatch(str(run_id)) is None
    ):
        state.fail("run_identity_invalid")
        run_id = None
    elif "run_id" not in run:
        run_id = None
    if "source_sha" in run and (
        type(source_sha) is not str
        or _SOURCE_SHA_PATTERN.fullmatch(source_sha) is None
    ):
        state.fail("source_identity_invalid")
        source_sha = None
    elif "source_sha" not in run:
        source_sha = None
    if "clean_tree" in run and run.get("clean_tree") is not True:
        state.fail("source_identity_invalid")

    expected_digest = digest
    if "manifest_sha256" in run and (
        not _is_digest(run.get("manifest_sha256"))
        or (expected_digest is not None and run.get("manifest_sha256") != expected_digest)
    ):
        state.fail("run_manifest_digest_mismatch")
    if "booking_digest" in run and (
        not _is_digest(run.get("booking_digest"))
        or run.get("booking_digest") != booking_digest
    ):
        state.fail("booking_digest_mismatch")
    if "preflight_digest" in run and (
        not _is_digest(run.get("preflight_digest"))
        or run.get("preflight_digest") != preflight_digest
    ):
        state.fail("preflight_digest_mismatch")

    started = (
        _valid_utc(run.get("started_utc"))
        if "started_utc" in run
        else None
    )
    ended = _valid_utc(run.get("ended_utc")) if "ended_utc" in run else None
    if (
        ("started_utc" in run and started is None)
        or ("ended_utc" in run and ended is None)
        or (started is not None and ended is not None and ended < started)
    ):
        state.fail("run_time_invalid")

    host_lanes: set[str] = set()
    raw_lanes = run.get("host_lanes")
    allowed_hosts = set(manifest.HOSTS)
    if "host_lanes" in run and (
        not isinstance(raw_lanes, list)
        or any(type(host) is not str for host in raw_lanes)
        or len(set(raw_lanes)) != len(raw_lanes)
    ):
        state.fail("host_lanes_invalid")
    elif "host_lanes" in run:
        host_lanes = set(raw_lanes)
        if host_lanes != allowed_hosts:
            state.fail("host_lanes_invalid")

    return (
        run_id if isinstance(run_id, str) else None,
        source_sha if isinstance(source_sha, str) else None,
        host_lanes,
    )


def validate_run_document(
    run_value: object,
    *,
    manifest_document: Mapping[str, object],
    manifest_digest: str,
    booking_digest: str,
    preflight_digest: str,
    expected_run_id: str,
    expected_source_sha: str,
) -> VerificationResult:
    """Validate a target run record against the remote-client identity."""

    state = _ReasonState.create()
    run = _mapping(run_value)
    if run is None:
        state.fail("bundle_json_invalid")
        return state.result()
    run_id, source_sha, _host_lanes = _validate_run(
        run,
        manifest_document,
        manifest_digest,
        booking_digest,
        preflight_digest,
        state,
    )
    if run_id is not None and run_id != expected_run_id:
        state.fail("run_identity_invalid")
    if source_sha is not None and source_sha != expected_source_sha:
        state.fail("source_identity_invalid")
    return state.result()


def _validate_preflight(
    preflight: Mapping[str, object] | None,
    run_id: str | None,
    source_sha: str | None,
    digest: str | None,
    booking_digest: str,
    preflight_digest: str,
    state: _ReasonState,
) -> None:
    if preflight is None:
        return
    if _REQUIRED_PREFLIGHT_FIELDS - set(preflight):
        state.block("preflight_incomplete")

    expected_fields: tuple[tuple[str, object], ...] = (
        ("run_id", run_id),
        ("manifest_sha256", digest),
        ("booking_digest", booking_digest),
        ("preflight_digest", preflight_digest),
    )
    if any(
        name in preflight
        and expected is not None
        and preflight.get(name) != expected
        for name, expected in expected_fields
    ):
        state.fail("preflight_identity_mismatch")
    if (
        "verdict" in preflight
        and preflight.get("verdict") != "READY_FOR_PRIMARY_REVIEW"
    ):
        state.fail("preflight_not_ready")
    for name in ("provider_attempts", "tunnel_creations", "network_contacts"):
        if name in preflight and (
            type(preflight.get(name)) is not int or preflight.get(name) != 0
        ):
            state.fail("preflight_activity_detected")

    source_identity = _mapping(preflight.get("source_identity"))
    if source_identity is None:
        state.block("preflight_incomplete")
    else:
        required_source_fields = {
            "git_sha",
            "git_worktree_state",
            "git_worktree_clean",
        }
        if required_source_fields - set(source_identity):
            state.block("preflight_incomplete")
        if required_source_fields.issubset(set(source_identity)) and (
            (source_sha is not None and source_identity.get("git_sha") != source_sha)
            or source_identity.get("git_worktree_clean") is not True
            or source_identity.get("git_worktree_state") != "clean"
        ):
            state.fail("preflight_identity_mismatch")

    checks = preflight.get("checks")
    if not isinstance(checks, list) or not checks:
        state.block("preflight_incomplete")
    else:
        check_ids: set[str] = set()
        for check_value in checks:
            check = _mapping(check_value)
            if (
                check is None
                or {"id", "expected", "observed", "verdict"} - set(check)
                or not _nonempty_text(check.get("id"))
            ):
                state.block("preflight_incomplete")
                continue
            check_id = str(check["id"])
            if check_id in check_ids:
                state.block("preflight_incomplete")
            check_ids.add(check_id)
            if check.get("verdict") != "READY_FOR_PRIMARY_REVIEW":
                state.fail("preflight_not_ready")
            expected_text = {
                "run-id-format": "n4-<utc yyyymmddThhmmssZ>-<slug>",
                "manifest-digest-binding": (
                    "raw-byte SHA-256 matches booking and preflight digests"
                ),
                "manifest-freeze-readiness": "freeze-ready",
                "evidence-directory": "contained and empty before report write",
            }.get(check_id)
            if expected_text is not None and check.get("expected") != expected_text:
                state.fail("preflight_identity_mismatch")
            if (
                check_id == "run-id-format"
                and run_id is not None
                and check.get("observed") != run_id
            ):
                state.fail("preflight_identity_mismatch")
            elif check_id == "manifest-digest-binding":
                observed = _mapping(check.get("observed"))
                if (
                    observed is None
                    or observed.get("booking_matches") is not True
                    or observed.get("preflight_matches") is not True
                ):
                    state.fail("preflight_identity_mismatch")
            elif check_id == "manifest-freeze-readiness" and (
                check.get("observed") != "freeze-ready"
            ):
                state.fail("preflight_identity_mismatch")
            elif check_id == "evidence-directory" and (
                check.get("observed") != "contained-and-empty"
            ):
                state.fail("preflight_identity_mismatch")
        if _REQUIRED_PREFLIGHT_CHECK_IDS - check_ids:
            state.block("preflight_incomplete")


def _valid_public_hostname(value: object) -> bool:
    if not _nonempty_text(value, limit=253):
        return False
    hostname = str(value).lower()
    if (
        "://" in hostname
        or "/" in hostname
        or "\\" in hostname
        or "@" in hostname
        or "%" in hostname
        or hostname.endswith(".")
        or len(hostname) > 253
    ):
        return False
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        return False
    except ValueError:
        pass
    forbidden_suffixes = (
        ".localhost",
        ".local",
        ".localdomain",
        ".loopback",
        ".internal",
        ".home.arpa",
        ".lan",
        ".test",
        ".example",
        ".invalid",
        ".onion",
    )
    if hostname == "localhost" or hostname.endswith(forbidden_suffixes):
        return False
    labels = hostname.split(".")
    return bool(
        len(labels) >= 2
        and not labels[-1].isdigit()
        and all(_DNS_LABEL_PATTERN.fullmatch(label) for label in labels)
    )


def _public_ip_list(value: object, version: int) -> bool:
    if not isinstance(value, list):
        return False
    for entry in value:
        if type(entry) is not str:
            return False
        try:
            address = ipaddress.ip_address(entry)
        except ValueError:
            return False
        if address.version != version:
            return False
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped is not None:
            address = mapped
        if not address.is_global:
            return False
    return True


def _validate_external_proof(
    proof_value: object, state: _ReasonState
) -> None:
    proof = _mapping(proof_value)
    if proof is None:
        state.block("external_proof_incomplete")
        return
    if _REQUIRED_PROOF_FIELDS - set(proof):
        state.block("external_proof_incomplete")
    if not _REQUIRED_PROOF_FIELDS.issubset(set(proof)):
        return

    hashes = (
        proof.get("client_egress_sha256"),
        proof.get("host_egress_sha256"),
        proof.get("route_evidence_sha256"),
        proof.get("certificate_fingerprint_sha256"),
        proof.get("host_access_record_sha256"),
    )
    if any(not _is_digest(value) for value in hashes):
        state.fail("external_proof_invalid")

    lan_ranges = proof.get("host_lan_cidrs")
    if not isinstance(lan_ranges, list) or not lan_ranges:
        state.fail("external_proof_invalid")
    else:
        for cidr in lan_ranges:
            if type(cidr) is not str:
                state.fail("external_proof_invalid")
                continue
            try:
                ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                state.fail("external_proof_invalid")

    if (
        not _public_ip_list(proof.get("dns_a_records"), 4)
        or not _public_ip_list(proof.get("dns_aaaa_records"), 6)
        or not (proof.get("dns_a_records") or proof.get("dns_aaaa_records"))
    ):
        state.fail("external_proof_invalid")
    if not _valid_public_hostname(proof.get("client_target_hostname")):
        state.fail("client_target_unsafe")
    if proof.get("request_scheme") != "https":
        state.fail("external_proof_invalid")
    if _valid_utc(proof.get("observed_at_utc")) is None:
        state.fail("external_proof_invalid")

    required_true = (
        "client_routes_avoid_host_lan",
        "operator_attests_different_network",
        "tls_chain_valid",
        "tls_hostname_match",
        "tls_certificate_valid",
        "hosts_file_override_absent",
        "os_proxy_override_absent",
        "browser_proxy_override_absent",
        "request_target_not_local_or_private",
        "no_direct_route_to_host_lan",
        "host_access_only_configured_ingress",
    )
    if any(proof.get(field) is not True for field in required_true):
        state.fail("external_proof_invalid")
    if proof.get("forwarded_client_ip_headers_trusted") is not False:
        state.fail("external_proof_invalid")


def _validate_assertions(
    assertions_value: object,
    expected_ids: set[str],
    state: _ReasonState,
) -> None:
    if not isinstance(assertions_value, list):
        state.block("assertions_missing")
        return
    observed_ids: set[str] = set()
    for assertion_value in assertions_value:
        assertion = _mapping(assertion_value)
        if assertion is None:
            state.block("assertion_incomplete")
            continue
        if {"id", "expected", "observed", "verdict"} - set(assertion):
            state.block("assertion_incomplete")
            continue
        assertion_id = assertion.get("id")
        if not _nonempty_text(assertion_id):
            state.fail("assertion_unknown")
            continue
        if assertion_id in observed_ids:
            state.fail("assertion_duplicate")
        observed_ids.add(assertion_id)
        if assertion_id not in expected_ids:
            state.fail("assertion_unknown")
        if assertion.get("verdict") != "ok":
            state.fail("assertion_failed")
    if expected_ids - observed_ids:
        state.block("assertions_missing")


def validate_assertion_rows(
    assertions_value: object,
    expected_ids: Sequence[str],
) -> VerificationResult:
    """Validate only an assertion list against its manifest-declared IDs.

    This public, provider-free wrapper intentionally reuses the same assertion
    rules as ``result.json`` validation without requiring unrelated run,
    client, seed, or external-network fields.
    """

    state = _ReasonState.create()
    if (
        not isinstance(expected_ids, (list, tuple))
        or isinstance(expected_ids, (str, bytes, bytearray))
        or not expected_ids
        or any(not _nonempty_text(value) for value in expected_ids)
        or len(set(expected_ids)) != len(expected_ids)
    ):
        state.fail("assertion_unknown")
        return state.result()
    _validate_assertions(assertions_value, set(expected_ids), state)
    return state.result()


def _expected_result_rows(
    document: Mapping[str, object] | None,
) -> tuple[
    set[tuple[str, str, str]],
    dict[tuple[str, str], Mapping[str, object]],
]:
    expected: set[tuple[str, str, str]] = set()
    cells_by_pair: dict[tuple[str, str], Mapping[str, object]] = {}
    if document is None:
        return expected, cells_by_pair
    matrix = _mapping(document.get("matrix"))
    raw_cells = matrix.get("cells") if matrix is not None else None
    if not isinstance(raw_cells, list):
        return expected, cells_by_pair
    scenarios_by_id = _scenario_metadata(document)
    for raw_cell in raw_cells:
        cell = _mapping(raw_cell)
        if cell is None or cell.get("owner_approved") is not True:
            continue
        host = cell.get("host")
        client = cell.get("client")
        scenarios = cell.get("scenarios")
        if (
            type(host) is not str
            or type(client) is not str
            or not isinstance(scenarios, list)
        ):
            continue
        cell_id = host + "__" + client
        for scenario in scenarios:
            if type(scenario) is str:
                pair = (cell_id, scenario)
                cells_by_pair[pair] = cell
                scenario_metadata = scenarios_by_id.get(scenario)
                party_shapes = (
                    scenario_metadata.get("party_shapes")
                    if scenario_metadata is not None
                    else None
                )
                if isinstance(party_shapes, list):
                    for party_shape in party_shapes:
                        if type(party_shape) is str:
                            expected.add((cell_id, scenario, party_shape))
    return expected, cells_by_pair


def _scenario_metadata(
    document: Mapping[str, object] | None,
) -> dict[str, Mapping[str, object]]:
    result: dict[str, Mapping[str, object]] = {}
    raw_scenarios = document.get("scenarios") if document is not None else None
    if not isinstance(raw_scenarios, list):
        return result
    for value in raw_scenarios:
        scenario = _mapping(value)
        if scenario is not None and type(scenario.get("id")) is str:
            result[str(scenario["id"])] = scenario
    return result


def _validate_result(
    relative: str,
    result_value: object,
    document: Mapping[str, object] | None,
    cells_by_pair: Mapping[tuple[str, str], Mapping[str, object]],
    scenarios: Mapping[str, Mapping[str, object]],
    state: _ReasonState,
) -> tuple[str, str, str] | None:
    parts = PurePosixPath(relative).parts
    if len(parts) != 5 or parts[0] != "cells" or parts[4] != "result.json":
        state.fail("result_path_invalid")
    result = _mapping(result_value)
    if result is None:
        state.fail("bundle_json_invalid")
        return None
    if _REQUIRED_RESULT_FIELDS - set(result):
        state.block("result_incomplete")

    cell_id = result.get("cell")
    scenario_id = result.get("scenario")
    if "cell" not in result or "scenario" not in result:
        state.block("result_incomplete")
        return None
    if not _nonempty_text(cell_id) or not _nonempty_text(scenario_id):
        state.fail("result_identity_mismatch")
        return None
    pair = (str(cell_id), str(scenario_id))
    cell = cells_by_pair.get(pair)
    if cell is None:
        state.fail("scenario_not_approved")
        return None
    scenario = scenarios.get(pair[1])
    if scenario is None:
        state.fail("scenario_not_approved")
        return None

    party_shapes = scenario.get("party_shapes")
    party_shape = result.get("party_shape")
    if "party_shape" not in result:
        state.block("result_incomplete")
        return None
    if not _nonempty_text(party_shape):
        state.fail("party_shape_invalid")
        return None
    identity = (pair[0], pair[1], str(party_shape))
    if len(parts) == 5 and identity != (parts[1], parts[2], parts[3]):
        state.fail("result_identity_mismatch")
    if not isinstance(party_shapes, list) or party_shape not in party_shapes:
        state.fail("party_shape_invalid")

    seed = _mapping(result.get("seed_identity"))
    if seed is None or {"fixture_id", "sha256"} - set(seed):
        state.block("result_incomplete")
    else:
        manifest_seed = (
            _mapping(document.get("seed_identity"))
            if document is not None
            else None
        )
        if (
            manifest_seed is None
            or seed.get("fixture_id") != manifest_seed.get("fixture_id")
            or not _is_digest(seed.get("sha256"))
        ):
            state.fail("seed_identity_invalid")

    client = _mapping(result.get("client"))
    if client is None or {"os", "os_version", "browser", "browser_version"} - set(client):
        state.block("client_identity_incomplete")
    else:
        expected_client = identity[0].split("__", 1)[1]
        expected_os_browser = _CLIENT_IDENTITY.get(expected_client)
        if (
            expected_os_browser is None
            or (client.get("os"), client.get("browser")) != expected_os_browser
            or not _nonempty_text(client.get("os_version"))
            or not _nonempty_text(client.get("browser_version"))
        ):
            state.fail("client_identity_invalid")

    _validate_external_proof(result.get("external_network_proof"), state)

    raw_assertions = result.get("assertions")
    raw_ids = scenario.get("assertion_ids")
    expected_ids = (
        {item for item in raw_ids if type(item) is str}
        if isinstance(raw_ids, list)
        else set()
    )
    _validate_assertions(raw_assertions, expected_ids, state)
    return identity


def validate_result_document(
    result_value: object,
    *,
    manifest_document: Mapping[str, object],
    cell_id: str,
    scenario_id: str,
    party_shape: str,
) -> VerificationResult:
    """Apply the host collector's result contract to one remote result.

    The remote bundle stores results below ``results/<scenario>/<shape>`` and
    binds the cell separately in ``client.json``. Build the collector's
    canonical virtual path from those trusted identity fields so the same
    result/path, proof, assertion, seed, and client checks are used here.
    """

    state = _ReasonState.create()
    relative = PurePosixPath(
        "cells", cell_id, scenario_id, party_shape, "result.json"
    ).as_posix()
    _validate_result(
        relative,
        result_value,
        manifest_document,
        _expected_result_rows(manifest_document)[1],
        _scenario_metadata(manifest_document),
        state,
    )
    return state.result()


def _validate_results(
    files: list[tuple[str, Path]],
    documents_by_path: Mapping[str, object],
    document: Mapping[str, object] | None,
    state: _ReasonState,
) -> None:
    expected, cells_by_pair = _expected_result_rows(document)
    scenarios = _scenario_metadata(document)
    observed: set[tuple[str, str, str]] = set()
    result_files = [
        relative
        for relative, _path in files
        if relative.startswith("cells/") and PurePosixPath(relative).name == "result.json"
    ]
    for relative in sorted(result_files):
        identity = _validate_result(
            relative,
            documents_by_path.get(relative),
            document,
            cells_by_pair,
            scenarios,
            state,
        )
        if identity is None:
            continue
        if identity in observed:
            state.fail("duplicate_result")
        observed.add(identity)
    if expected - observed:
        state.block("result_missing")


def _caps(document: Mapping[str, object] | None) -> Mapping[str, object] | None:
    if document is None:
        return None
    return _mapping(document.get("caps"))


def _number_cap(
    caps: Mapping[str, object], group_name: str, level: str, value_name: str
) -> int | None:
    group = _mapping(caps.get(group_name))
    level_value = _mapping(group.get(level)) if group is not None else None
    value = level_value.get(value_name) if level_value is not None else None
    return value if type(value) is int and value >= 0 else None


def _validate_ledger_attempts(
    attempts_value: object,
    document: Mapping[str, object] | None,
    host_lanes: set[str],
    state: _ReasonState,
) -> None:
    if not isinstance(attempts_value, list):
        state.block("ledger_incomplete")
        return

    allowed_scenarios = set(manifest.SCENARIOS)
    attempt_counts_by_scenario: dict[tuple[str, str], int] = {}
    cost_by_scenario: dict[tuple[str, str], int] = {}
    attempt_counts_by_host: dict[str, int] = {}
    cost_by_host: dict[str, int] = {}
    seen: set[tuple[str, str, str, int]] = set()
    host_scenarios: dict[str, set[str]] = {}
    expected_rows, _cells = _expected_result_rows(document)
    for cell_id, scenario_id, _party_shape in expected_rows:
        host = cell_id.split("__", 1)[0]
        host_scenarios.setdefault(host, set()).add(scenario_id)

    for value in attempts_value:
        attempt = _mapping(value)
        if attempt is None or _REQUIRED_LEDGER_ATTEMPT_FIELDS - set(attempt):
            state.block("ledger_record_incomplete")
            continue
        host = attempt.get("host")
        scenario = attempt.get("scenario")
        task = attempt.get("task")
        attempt_number = attempt.get("attempt")
        model_name = attempt.get("model")
        provider_name = attempt.get("provider")
        retry_or_fallback = attempt.get("retry_or_fallback")
        cost = attempt.get("cost_cents")
        if (
            type(host) is not str
            or host not in manifest.HOSTS
            or host not in host_lanes
            or type(scenario) is not str
            or scenario not in allowed_scenarios
            or scenario not in host_scenarios.get(host, set())
            or not _nonempty_text(task)
            or type(attempt_number) is not int
            or attempt_number < 1
            or not _nonempty_text(model_name)
            or not _nonempty_text(provider_name)
            or type(retry_or_fallback) is not bool
        ):
            state.fail("ledger_record_invalid")
            continue
        key = (host, scenario, str(task), attempt_number)
        if key in seen:
            state.fail("ledger_duplicate_attempt")
        seen.add(key)
        pair = (host, scenario)
        attempt_counts_by_scenario[pair] = attempt_counts_by_scenario.get(pair, 0) + 1
        attempt_counts_by_host[host] = attempt_counts_by_host.get(host, 0) + 1
        if cost == "unknown":
            state.block("provider_cost_unknown")
        elif type(cost) is int and cost >= 0:
            cost_by_scenario[pair] = cost_by_scenario.get(pair, 0) + cost
            cost_by_host[host] = cost_by_host.get(host, 0) + cost
        else:
            state.fail("ledger_record_invalid")

    caps = _caps(document)
    if caps is None:
        return
    scenario_attempt_cap = _number_cap(
        caps, "provider_attempts", "per_scenario_per_host_run", "attempts"
    )
    host_attempt_cap = _number_cap(
        caps, "provider_attempts", "per_host_run", "attempts"
    )
    both_attempt_cap = _number_cap(
        caps, "provider_attempts", "both_host_runs", "attempts"
    )
    scenario_cost_cap = _number_cap(
        caps, "provider_cost_usd_cents", "per_scenario_per_host_run", "usd_cents"
    )
    host_cost_cap = _number_cap(
        caps, "provider_cost_usd_cents", "per_host_run", "usd_cents"
    )
    both_cost_cap = _number_cap(
        caps, "provider_cost_usd_cents", "both_host_runs", "usd_cents"
    )
    if scenario_attempt_cap is not None and any(
        count > scenario_attempt_cap for count in attempt_counts_by_scenario.values()
    ):
        state.fail("provider_cap_exceeded")
    if host_attempt_cap is not None and any(
        count > host_attempt_cap for count in attempt_counts_by_host.values()
    ):
        state.fail("provider_cap_exceeded")
    if both_attempt_cap is not None and sum(attempt_counts_by_host.values()) > both_attempt_cap:
        state.fail("provider_cap_exceeded")
    if scenario_cost_cap is not None and any(
        cost > scenario_cost_cap for cost in cost_by_scenario.values()
    ):
        state.fail("provider_cap_exceeded")
    if host_cost_cap is not None and any(
        cost > host_cost_cap for cost in cost_by_host.values()
    ):
        state.fail("provider_cap_exceeded")
    if both_cost_cap is not None and sum(cost_by_host.values()) > both_cost_cap:
        state.fail("provider_cap_exceeded")


def _validate_ledger(
    ledger: Mapping[str, object] | None,
    document: Mapping[str, object] | None,
    host_lanes: set[str],
    state: _ReasonState,
) -> None:
    if ledger is None:
        return
    if _REQUIRED_LEDGER_FIELDS - set(ledger):
        state.block("ledger_incomplete")
    _validate_ledger_attempts(
        ledger.get("attempts"), document, host_lanes, state
    )


def _validate_tunnel_counts(
    run: Mapping[str, object] | None,
    document: Mapping[str, object] | None,
    host_lanes: set[str],
    state: _ReasonState,
) -> None:
    if run is None:
        return
    if "tunnel_creations" not in run:
        state.block("tunnel_counts_incomplete")
        return
    counts = _mapping(run.get("tunnel_creations"))
    if counts is None or set(counts) != host_lanes:
        state.fail("tunnel_cap_exceeded")
        return
    if any(type(value) is not int or value < 0 for value in counts.values()):
        state.fail("tunnel_cap_exceeded")
        return
    caps = _caps(document)
    if caps is None:
        return
    per_host_cap = caps.get("tunnel_creations_per_host_run")
    both_cap = caps.get("tunnel_creations_both_host_runs")
    if (
        type(per_host_cap) is int
        and any(value > per_host_cap for value in counts.values())
    ) or (
        type(both_cap) is int
        and sum(value for value in counts.values() if type(value) is int) > both_cap
    ):
        state.fail("tunnel_cap_exceeded")


def _validate_teardown(
    teardown: Mapping[str, object] | None, state: _ReasonState
) -> None:
    if teardown is None:
        return
    if _REQUIRED_TEARDOWN_FIELDS - set(teardown):
        state.block("teardown_incomplete")
    expected_states = {
        "owned_processes_stopped": True,
        "port_8360_free": True,
        "port_8370_free": True,
        "public_url_unreachable": True,
        "port_8357_touched": False,
        "gate_identity_revoked_or_deleted": True,
        "redacted_evidence_retained": True,
    }
    if any(
        teardown.get(field) is not expected
        for field, expected in expected_states.items()
        if field in teardown
    ):
        state.fail("teardown_failed")
    proof_digest = teardown.get("public_url_unreachable_proof_sha256")
    if (
        "public_url_unreachable_proof_sha256" in teardown
        and not _is_digest(proof_digest)
    ):
        state.fail("teardown_failed")


def _verify_bundle_files(
    root: Path,
    marker_file: str | Path | None,
    state: _ReasonState,
) -> tuple[list[tuple[str, Path]], dict[str, object], set[str]]:
    try:
        verify_checksums(root)
    except EvidenceApiError as error:
        state.add_api_error(error)

    if marker_file is not None:
        try:
            scan_for_marker(root, marker_file)
        except EvidenceApiError as error:
            state.add_api_error(error)

    try:
        files = _list_bundle_files(root)
    except EvidenceApiError as error:
        state.add_api_error(error)
        files = []
    except OSError:
        state.fail("bundle_directory_unsafe")
        files = []
    documents, names = _load_bundle_documents(files, state)

    try:
        verify_checksums(root)
    except EvidenceApiError as error:
        state.add_api_error(error)
    return files, documents, names


def verify_bundle(
    bundle_dir: str | Path,
    *,
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    marker_file: str | Path | None = None,
) -> VerificationResult:
    """Verify a returned N4 bundle without network or provider activity."""

    state = _ReasonState.create()
    document, digest = _read_manifest(
        manifest_path, booking_digest, preflight_digest, state
    )
    root = _resolve_bundle_root(bundle_dir, state)
    if root is None:
        return state.result()

    files, documents, names = _verify_bundle_files(root, marker_file, state)
    run = _required_document(
        "run.json", "run_missing", documents, names, state
    )
    preflight = _required_document(
        "preflight/n4-preflight-report.json",
        "preflight_missing",
        documents,
        names,
        state,
    )
    ledger = _required_document(
        "provider/ledger.json", "ledger_missing", documents, names, state
    )
    teardown = _required_document(
        "teardown.json", "teardown_missing", documents, names, state
    )

    run_id, source_sha, host_lanes = _validate_run(
        run, document, digest, booking_digest, preflight_digest, state
    )
    _validate_preflight(
        preflight,
        run_id,
        source_sha,
        digest,
        booking_digest,
        preflight_digest,
        state,
    )
    _validate_tunnel_counts(run, document, host_lanes, state)
    ledger_hosts = host_lanes or set(manifest.HOSTS)
    _validate_ledger(ledger, document, ledger_hosts, state)
    _validate_teardown(teardown, state)
    _validate_results(files, documents, document, state)
    return state.result()


class _QuietArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        raise ValueError("usage_error")


def _build_parser() -> argparse.ArgumentParser:
    parser = _QuietArgumentParser(
        description="Verify an N4 evidence bundle without external activity."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("bundle_dir")
    verify_parser.add_argument("--manifest", required=True)
    verify_parser.add_argument("--booking-digest", required=True)
    verify_parser.add_argument("--preflight-digest", required=True)
    verify_parser.add_argument("--secret-file")
    verify_parser.add_argument("--report-out")
    return parser


def _write_report(
    path_value: str, result: VerificationResult, bundle_dir: str | Path
) -> str | None:
    try:
        absolute = Path(os.path.abspath(os.fspath(path_value)))
        parent = absolute.parent
        resolved_parent = parent.resolve(strict=True)
        bundle_root = Path(os.path.abspath(os.fspath(bundle_dir))).resolve(strict=True)
        if (
            resolved_parent != parent
            or resolved_parent == bundle_root
            or bundle_root in resolved_parent.parents
        ):
            return "report_path_unsafe"
        try:
            existing = absolute.lstat()
        except FileNotFoundError:
            existing = None
        if existing is not None and not stat.S_ISREG(existing.st_mode):
            return "report_path_unsafe"
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_TRUNC
            | os.O_NONBLOCK
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(absolute, flags, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return "report_path_unsafe"
            payload = (
                json.dumps(
                    {"verdict": result.verdict, "reasons": list(result.reasons)},
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("ascii")
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        return None
    except (OSError, TypeError, ValueError, UnicodeError):
        return "report_write_failed"


def _emit(result: VerificationResult) -> None:
    print(result.verdict)
    for reason in result.reasons:
        print(reason)


def main(argv: list[str] | None = None) -> int:
    try:
        arguments = _build_parser().parse_args(argv)
    except ValueError:
        result = VerificationResult("BLOCKED", ("usage_error",))
        _emit(result)
        return 1
    if arguments.command != "verify":
        result = VerificationResult("BLOCKED", ("usage_error",))
        _emit(result)
        return 1

    result = verify_bundle(
        arguments.bundle_dir,
        manifest_path=arguments.manifest,
        booking_digest=arguments.booking_digest,
        preflight_digest=arguments.preflight_digest,
        marker_file=arguments.secret_file,
    )
    if arguments.report_out:
        report_reason = _write_report(
            arguments.report_out, result, arguments.bundle_dir
        )
        if report_reason is not None:
            reasons = tuple(sorted(set(result.reasons) | {report_reason}))
            verdict = (
                "FAIL"
                if result.verdict == "FAIL" or report_reason == "report_path_unsafe"
                else "BLOCKED"
            )
            result = VerificationResult(verdict=verdict, reasons=reasons)
    _emit(result)
    return 0 if result.verdict == "READY_FOR_PRIMARY_REVIEW" else 1


if __name__ == "__main__":
    sys.exit(main())
