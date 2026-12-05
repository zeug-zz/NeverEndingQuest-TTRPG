# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Verify and import remote-client evidence without external activity.

Client bundle layout::

    client.json
    results/<scenario>/<party_shape>/result.json
    artifacts/<scenario>/<party_shape>/<artifact path>  (optional)
    SHA256SUMS

``client.json`` binds run_id, source_sha, manifest_sha256, booking_digest,
preflight_digest, the host/client cell, attempted scenario/party_shape rows,
client OS/browser names and versions, UTC start/end times, and a bounded
operator_label. The result documents use the host collector schema exactly.
Artifacts are associated with one attempted row by their first two path
components, are limited to .png, .jpg, .txt, .log, or .json, and are capped at
8 MiB per file and 32 MiB total. Symlinks and non-regular files are refused.

The primary verifies each returned bundle before importing its results and
row-scoped artifacts into ``cells/<host>__<client>/<scenario>/<party_shape>/``.
After importing all returned clients, the primary seals the run bundle, then
runs the host collector's ``verify`` command. Import never writes run-level
SHA256SUMS; ``seal`` delegates that operation to the N3 evidence helper.
"""

from __future__ import annotations

import argparse
import datetime as datetime_module
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import NoReturn

from scripts.n4_gate import collector, manifest
from scripts.n4_gate.evidence_api import EvidenceApiError
from scripts.n4_gate.evidence_api import hash_regular_file
from scripts.n4_gate.evidence_api import safe_regular_file
from scripts.n4_gate.evidence_api import scan_for_marker
from scripts.n4_gate.evidence_api import verify_checksums
from scripts.n4_gate.evidence_api import write_sums


VERDICTS = frozenset({"READY_FOR_PRIMARY_REVIEW", "FAIL", "BLOCKED"})
_LOCAL_REASON_CODES = frozenset(
    {
        "client_artifact_extension_invalid",
        "client_artifact_path_invalid",
        "client_artifact_too_large",
        "client_artifacts_too_large",
        "client_attempt_duplicate",
        "client_attempt_invalid",
        "client_attempt_missing",
        "client_attempt_not_required",
        "client_bundle_changed",
        "client_bundle_json_invalid",
        "client_bundle_layout_invalid",
        "client_bundle_non_ascii",
        "client_import_failed",
        "client_cell_mismatch",
        "client_cell_unapproved",
        "client_identity_incomplete",
        "client_identity_invalid",
        "client_json_missing",
        "client_manifest_digest_mismatch",
        "client_preflight_digest_mismatch",
        "client_booking_digest_mismatch",
        "client_result_extra",
        "client_result_identity_mismatch",
        "client_result_missing",
        "client_run_id_mismatch",
        "client_source_sha_mismatch",
        "client_sums_format_invalid",
        "client_sums_invalid",
        "client_sums_missing",
        "import_destination_exists",
        "run_bundle_missing",
        "run_bundle_seal_failed",
        "run_bundle_sealed",
        "run_bundle_unsafe",
        "usage_error",
    }
)
REASON_CODES = frozenset(
    set(collector.REASON_CODES) | set(manifest.REASON_CODES) | set(_LOCAL_REASON_CODES)
)
_BLOCKED_REASONS = frozenset(
    {
        "assertion_incomplete",
        "assertions_missing",
        "bundle_directory_missing",
        "bundle_file_missing",
        "bundle_scan_empty",
        "bundle_scan_failed",
        "checksums_missing",
        "client_attempt_missing",
        "client_json_missing",
        "client_result_missing",
        "client_sums_missing",
        "external_proof_incomplete",
        "ledger_incomplete",
        "ledger_record_incomplete",
        "manifest_cell_scenarios_incomplete",
        "manifest_cell_unapproved",
        "manifest_matrix_incomplete",
        "manifest_not_frozen",
        "manifest_party_shape_incomplete",
        "manifest_route_undecided",
        "manifest_unavailable",
        "marker_file_invalid",
        "preflight_incomplete",
        "preflight_missing",
        "provider_cost_unknown",
        "result_incomplete",
        "result_missing",
        "run_missing",
        "run_metadata_incomplete",
        "run_bundle_missing",
        "teardown_incomplete",
        "teardown_missing",
        "tunnel_counts_incomplete",
        "usage_error",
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
_REQUIRED_CLIENT_FIELDS = frozenset(
    {
        "run_id",
        "source_sha",
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "cell",
        "attempted",
        "client",
        "started_utc",
        "ended_utc",
        "operator_label",
    }
)
_REQUIRED_CLIENT_METADATA_FIELDS = frozenset(
    {"os", "os_version", "browser", "browser_version"}
)
_ALLOWED_ARTIFACT_EXTENSIONS = frozenset({".png", ".jpg", ".txt", ".log", ".json"})
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_SOURCE_SHA_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
_UTC_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_SUM_LINE_PATTERN = re.compile(rb"[0-9a-f]{64}  [A-Za-z0-9._/-]+\Z")
_MAX_SUMS_BYTES = 1024 * 1024
_MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
_MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
_MAX_TOTAL_ARTIFACT_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class ClientVerificationResult:
    """A client-bundle outcome with sorted, closed reasons only."""

    verdict: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError("ClientVerificationResult requires a closed verdict")
        if self.reasons != tuple(sorted(set(self.reasons))):
            raise ValueError("ClientVerificationResult reasons must be unique and sorted")
        if any(reason not in REASON_CODES for reason in self.reasons):
            raise ValueError("ClientVerificationResult requires closed reason codes")


@dataclass
class _ReasonState:
    failures: set[str]
    blockers: set[str]

    @classmethod
    def create(cls) -> _ReasonState:
        return cls(failures=set(), blockers=set())

    def fail(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown client-bundle reason code")
        self.failures.add(reason)

    def block(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown client-bundle reason code")
        self.blockers.add(reason)

    def add(self, reason: str) -> None:
        if reason in _BLOCKED_REASONS:
            self.block(reason)
        else:
            self.fail(reason)

    def add_manifest(self, reason: str) -> None:
        if reason in _BLOCKED_MANIFEST_REASONS:
            self.block(reason)
        else:
            self.fail(reason)

    def add_api_error(self, error: EvidenceApiError) -> None:
        for reason in error.reasons:
            self.add(reason)

    def result(self) -> ClientVerificationResult:
        reasons = tuple(sorted(self.failures | self.blockers))
        if self.failures:
            return ClientVerificationResult("FAIL", reasons)
        if self.blockers:
            return ClientVerificationResult("BLOCKED", reasons)
        return ClientVerificationResult("READY_FOR_PRIMARY_REVIEW", reasons)


@dataclass(frozen=True)
class _ClientInspection:
    root: Path
    files: tuple[tuple[str, Path], ...]
    client_document: Mapping[str, object]
    manifest_document: Mapping[str, object]
    manifest_digest: str
    expected_rows: frozenset[tuple[str, str]]
    attempted_rows: frozenset[tuple[str, str]]
    result_paths: Mapping[tuple[str, str], Path]
    artifact_paths: tuple[tuple[str, Path], ...]
    sums_digest: str


def _mapping(value: object) -> Mapping[str, object] | None:
    if isinstance(value, Mapping) and all(type(key) is str for key in value):
        return value
    return None


def _nonempty_text(value: object, *, limit: int = 256) -> bool:
    return bool(
        type(value) is str
        and value
        and len(value) <= limit
        and value.isascii()
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
    )


def _valid_utc(value: object) -> datetime_module.datetime | None:
    if type(value) is not str or _UTC_PATTERN.fullmatch(value) is None:
        return None
    try:
        return datetime_module.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _reject_json_constant(_: str) -> NoReturn:
    raise ValueError("non-standard JSON constant")


def _reject_duplicate_fields(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for field_name, field_value in pairs:
        if field_name in result:
            raise ValueError("duplicate JSON field")
        result[field_name] = field_value
    return result


def _parse_json(raw: bytes) -> object:
    return json.loads(
        raw.decode("ascii"),
        parse_constant=_reject_json_constant,
        object_pairs_hook=_reject_duplicate_fields,
    )


def _resolve_directory(
    path_value: str | Path,
    state: _ReasonState,
    *,
    missing_reason: str,
    unsafe_reason: str,
) -> Path | None:
    try:
        absolute = Path(os.path.abspath(os.fspath(path_value)))
        resolved = absolute.resolve(strict=True)
        metadata = absolute.lstat()
    except FileNotFoundError:
        state.block(missing_reason)
        return None
    except (OSError, TypeError, ValueError):
        state.fail(unsafe_reason)
        return None
    if (
        resolved != absolute
        or stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
    ):
        state.fail(unsafe_reason)
        return None
    return absolute


def _is_contained(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve(strict=True).relative_to(root.resolve(strict=True))
        return True
    except (OSError, ValueError):
        return False


def _walk_error(error: OSError) -> NoReturn:
    raise error


def _list_bundle_files(root: Path, state: _ReasonState) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    resolved_root = root.resolve(strict=True)
    try:
        for current, child_dirs, filenames in os.walk(
            root, topdown=True, followlinks=False, onerror=_walk_error
        ):
            current_path = Path(current)
            child_dirs.sort()
            filenames.sort()
            for child_name in child_dirs:
                child = current_path / child_name
                metadata = child.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                    state.fail("bundle_file_unsafe")
                    continue
                relative = child.relative_to(root).as_posix()
                if not relative.isascii():
                    state.fail("client_bundle_non_ascii")
                elif (
                    "\\" in relative
                    or any(
                        part in {"", ".", ".."}
                        for part in PurePosixPath(relative).parts
                    )
                ):
                    state.fail("bundle_path_unsafe")
                if not _is_contained(resolved_root, child):
                    state.fail("bundle_path_unsafe")
            for filename in filenames:
                path = current_path / filename
                try:
                    safe_regular_file(path)
                    relative = path.relative_to(root).as_posix()
                    resolved_path = path.resolve(strict=True)
                except EvidenceApiError as error:
                    state.add_api_error(error)
                    continue
                except (OSError, ValueError):
                    state.fail("bundle_path_unsafe")
                    continue
                if not relative.isascii():
                    state.fail("client_bundle_non_ascii")
                    continue
                if (
                    not relative
                    or "\\" in relative
                    or any(part in {"", ".", ".."} for part in PurePosixPath(relative).parts)
                    or not _is_contained(resolved_root, resolved_path)
                ):
                    state.fail("bundle_path_unsafe")
                    continue
                files.append((relative, path))
    except OSError:
        state.fail("bundle_directory_unsafe")
    return files


def _read_regular(path: Path, *, max_bytes: int) -> bytes:
    try:
        metadata = safe_regular_file(path)
        if metadata.st_size > max_bytes:
            raise EvidenceApiError("bundle_file_unsafe")
        descriptor = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0),
        )
    except EvidenceApiError:
        raise
    except FileNotFoundError:
        raise EvidenceApiError("bundle_file_missing") from None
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
            raw = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
            if (
                len(raw) > max_bytes
                or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                or after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
            ):
                raise EvidenceApiError("bundle_changed")
            return raw
    except EvidenceApiError:
        raise
    except OSError:
        raise EvidenceApiError("bundle_changed") from None


def _check_sums_format(root: Path, state: _ReasonState) -> None:
    sums_path = root / "SHA256SUMS"
    try:
        raw = _read_regular(sums_path, max_bytes=_MAX_SUMS_BYTES)
    except EvidenceApiError as error:
        if error.reason == "bundle_file_missing":
            state.block("client_sums_missing")
        elif error.reason == "bundle_file_unsafe":
            state.fail("client_sums_format_invalid")
        else:
            state.add_api_error(error)
        return
    if not raw.endswith(b"\n") or b"\r" in raw or not raw.isascii():
        state.fail("client_sums_format_invalid")
        return
    lines = raw[:-1].split(b"\n")
    if not lines:
        state.fail("client_sums_format_invalid")
        return
    for line in lines:
        match = _SUM_LINE_PATTERN.fullmatch(line)
        if match is None:
            state.fail("client_sums_format_invalid")
            continue
        relative = line[66:].decode("ascii")
        if (
            relative == "SHA256SUMS"
            or relative.startswith("/")
            or "\\" in relative
            or any(part in {"", ".", ".."} for part in relative.split("/"))
        ):
            state.fail("client_sums_format_invalid")


def _validate_sums(root: Path, state: _ReasonState) -> None:
    _check_sums_format(root, state)
    try:
        verify_checksums(root)
    except EvidenceApiError as error:
        if error.reason == "checksums_missing":
            state.block("client_sums_missing")
        elif error.reason in {"bundle_file_unsafe", "bundle_path_unsafe"}:
            state.add_api_error(error)
        else:
            state.fail("client_sums_invalid")


def _record_sensitive(value: object, state: _ReasonState) -> None:
    for reason in manifest.inspect_sensitive_content(value):
        state.fail(reason)


def _load_manifest(
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    state: _ReasonState,
) -> tuple[Mapping[str, object] | None, str | None]:
    try:
        raw = _read_regular(Path(manifest_path), max_bytes=8 * 1024 * 1024)
    except EvidenceApiError as error:
        if error.reason == "bundle_file_missing":
            state.block("manifest_unavailable")
        else:
            state.add_api_error(error)
        return None, None
    except (OSError, TypeError, ValueError):
        state.block("manifest_unavailable")
        return None, None

    digest = manifest.manifest_digest(raw)
    try:
        manifest.bind_check(
            raw,
            booking_digest=booking_digest,
            preflight_digest=preflight_digest,
        )
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.fail(reason)
    try:
        value = _parse_json(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        state.fail("manifest_malformed")
        return None, digest
    document = _mapping(value)
    if document is None:
        state.fail("manifest_malformed")
        return None, digest
    _record_sensitive(document, state)
    try:
        manifest.validate_manifest(document, require_freeze_ready=True)
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add_manifest(reason)
    except (TypeError, ValueError, RecursionError):
        state.fail("manifest_malformed")
    return document, digest


def _expected_rows(
    manifest_document: Mapping[str, object] | None,
    cell_id: str,
    state: _ReasonState,
) -> tuple[set[tuple[str, str]], bool]:
    if manifest_document is None:
        return set(), False
    matrix = _mapping(manifest_document.get("matrix"))
    cells = matrix.get("cells") if matrix is not None else None
    if not isinstance(cells, list):
        return set(), False
    matching_cell: Mapping[str, object] | None = None
    for value in cells:
        cell = _mapping(value)
        if (
            cell is not None
            and type(cell.get("host")) is str
            and type(cell.get("client")) is str
            and str(cell["host"]) + "__" + str(cell["client"]) == cell_id
        ):
            matching_cell = cell
            break
    if matching_cell is None:
        state.fail("client_cell_unapproved")
        return set(), False
    if matching_cell.get("owner_approved") is not True:
        state.block("manifest_cell_unapproved")

    scenarios_by_id: dict[str, Mapping[str, object]] = {}
    raw_scenarios = manifest_document.get("scenarios")
    if isinstance(raw_scenarios, list):
        for value in raw_scenarios:
            scenario = _mapping(value)
            if scenario is not None and type(scenario.get("id")) is str:
                scenarios_by_id[str(scenario["id"])] = scenario
    required: set[tuple[str, str]] = set()
    cell_scenarios = matching_cell.get("scenarios")
    if not isinstance(cell_scenarios, list):
        state.block("manifest_cell_scenarios_incomplete")
        return required, matching_cell.get("owner_approved") is True
    for scenario_id in cell_scenarios:
        scenario = scenarios_by_id.get(str(scenario_id))
        shapes = scenario.get("party_shapes") if scenario is not None else None
        if not isinstance(shapes, list):
            state.block("manifest_party_shape_incomplete")
            continue
        for shape in shapes:
            if type(scenario_id) is str and type(shape) is str:
                required.add((scenario_id, shape))
    return required, matching_cell.get("owner_approved") is True


def _validate_bundle_layout(
    files: list[tuple[str, Path]],
    state: _ReasonState,
) -> tuple[dict[tuple[str, str], Path], list[tuple[str, Path]]]:
    result_paths: dict[tuple[str, str], Path] = {}
    artifact_paths: list[tuple[str, Path]] = []
    for relative, path in files:
        parts = PurePosixPath(relative).parts
        if relative in {"client.json", "SHA256SUMS"}:
            continue
        if parts and parts[0] == "results":
            if len(parts) != 4 or parts[3] != "result.json":
                state.fail("client_bundle_layout_invalid")
                continue
            identity = (parts[1], parts[2])
            if identity in result_paths:
                state.fail("client_result_extra")
            else:
                result_paths[identity] = path
            continue
        if parts and parts[0] == "artifacts":
            if len(parts) < 4:
                state.fail("client_artifact_path_invalid")
                continue
            if path.suffix.lower() not in _ALLOWED_ARTIFACT_EXTENSIONS:
                state.fail("client_artifact_extension_invalid")
                continue
            artifact_paths.append((relative, path))
            continue
        state.fail("client_bundle_layout_invalid")
    return result_paths, artifact_paths


def _validate_artifacts(
    artifact_paths: list[tuple[str, Path]],
    expected_rows: set[tuple[str, str]],
    state: _ReasonState,
) -> None:
    total_size = 0
    for relative, path in artifact_paths:
        parts = PurePosixPath(relative).parts
        if (parts[1], parts[2]) not in expected_rows:
            state.fail("client_artifact_path_invalid")
        try:
            metadata = safe_regular_file(path)
        except EvidenceApiError as error:
            state.add_api_error(error)
            continue
        if metadata.st_size > _MAX_ARTIFACT_BYTES:
            state.fail("client_artifact_too_large")
            continue
        total_size += metadata.st_size
    if total_size > _MAX_TOTAL_ARTIFACT_BYTES:
        state.fail("client_artifacts_too_large")


def _read_content_documents(
    root: Path,
    files: list[tuple[str, Path]],
    state: _ReasonState,
) -> dict[str, object]:
    documents: dict[str, object] = {}
    for relative, path in files:
        suffix = path.suffix.lower()
        if relative == "SHA256SUMS":
            continue
        if suffix not in {".json", ".txt", ".log"}:
            continue
        max_bytes = (
            _MAX_DOCUMENT_BYTES
            if relative == "client.json" or relative.startswith("results/")
            else _MAX_ARTIFACT_BYTES
        )
        try:
            raw = _read_regular(path, max_bytes=max_bytes)
        except EvidenceApiError as error:
            if error.reason == "bundle_file_unsafe":
                if relative.startswith("artifacts/"):
                    state.fail("client_artifact_too_large")
                else:
                    state.add_api_error(error)
            else:
                state.add_api_error(error)
            continue
        if not raw.isascii():
            state.fail("bundle_non_ascii")
            continue
        if suffix == ".json":
            try:
                document = _parse_json(raw)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
                state.fail("client_bundle_json_invalid")
                continue
            documents[relative] = document
            _record_sensitive(document, state)
        else:
            try:
                text = raw.decode("ascii")
            except UnicodeDecodeError:
                state.fail("bundle_non_ascii")
                continue
            _record_sensitive(text, state)
    return documents


def _validate_client_document(
    client_value: object,
    *,
    expected_run_id: str,
    expected_source_sha: str,
    expected_manifest_digest: str | None,
    expected_booking_digest: str,
    expected_preflight_digest: str,
    expected_cell: str,
    state: _ReasonState,
) -> tuple[Mapping[str, object] | None, Mapping[str, object] | None]:
    client_document = _mapping(client_value)
    if client_document is None:
        state.fail("client_bundle_json_invalid")
        return None, None
    missing = _REQUIRED_CLIENT_FIELDS - set(client_document)
    if missing:
        state.block("client_identity_incomplete")
    if set(client_document) - _REQUIRED_CLIENT_FIELDS:
        state.fail("client_identity_invalid")

    run_id = client_document.get("run_id")
    if "run_id" in client_document:
        if not _nonempty_text(run_id, limit=128):
            state.fail("client_identity_invalid")
        elif run_id != expected_run_id:
            state.fail("client_run_id_mismatch")
    source_sha = client_document.get("source_sha")
    if "source_sha" in client_document:
        if type(source_sha) is not str or _SOURCE_SHA_PATTERN.fullmatch(source_sha) is None:
            state.fail("client_identity_invalid")
        elif source_sha != expected_source_sha:
            state.fail("client_source_sha_mismatch")
    for field_name, expected, reason in (
        ("manifest_sha256", expected_manifest_digest, "client_manifest_digest_mismatch"),
        ("booking_digest", expected_booking_digest, "client_booking_digest_mismatch"),
        ("preflight_digest", expected_preflight_digest, "client_preflight_digest_mismatch"),
    ):
        value = client_document.get(field_name)
        if field_name in client_document and (
            type(value) is not str or _DIGEST_PATTERN.fullmatch(value) is None
        ):
            state.fail("client_identity_invalid")
        elif field_name in client_document and expected is not None and value != expected:
            state.fail(reason)

    cell_document = _mapping(client_document.get("cell"))
    if cell_document is None or set(cell_document) != {"host", "client"}:
        if "cell" in client_document:
            state.fail("client_identity_invalid")
    else:
        host = cell_document.get("host")
        client_name = cell_document.get("client")
        if not _nonempty_text(host) or not _nonempty_text(client_name):
            state.fail("client_identity_invalid")
        elif str(host) + "__" + str(client_name) != expected_cell:
            state.fail("client_cell_mismatch")

    client_metadata = _mapping(client_document.get("client"))
    if client_metadata is None:
        state.block("client_identity_incomplete")
    else:
        if _REQUIRED_CLIENT_METADATA_FIELDS - set(client_metadata):
            state.block("client_identity_incomplete")
        if set(client_metadata) - _REQUIRED_CLIENT_METADATA_FIELDS:
            state.fail("client_identity_invalid")
        if any(
            not _nonempty_text(client_metadata.get(field_name))
            for field_name in _REQUIRED_CLIENT_METADATA_FIELDS
            if field_name in client_metadata
        ):
            state.fail("client_identity_invalid")

    for field_name in ("started_utc", "ended_utc"):
        if field_name not in client_document:
            continue
        if _valid_utc(client_document.get(field_name)) is None:
            state.fail("client_identity_invalid")
    started = _valid_utc(client_document.get("started_utc"))
    ended = _valid_utc(client_document.get("ended_utc"))
    if started is not None and ended is not None and ended < started:
        state.fail("client_identity_invalid")
    operator_label = client_document.get("operator_label")
    if "operator_label" in client_document and not _nonempty_text(
        operator_label, limit=128
    ):
        state.fail("client_identity_invalid")

    return client_document, client_metadata


def _validate_attempts(
    attempted_value: object,
    expected_rows: set[tuple[str, str]],
    state: _ReasonState,
) -> set[tuple[str, str]]:
    if not isinstance(attempted_value, list):
        state.block("client_identity_incomplete")
        return set()
    attempted_rows: set[tuple[str, str]] = set()
    for value in attempted_value:
        row = _mapping(value)
        if row is None or set(row) != {"scenario", "party_shape"}:
            state.fail("client_attempt_invalid")
            continue
        scenario = row.get("scenario")
        party_shape = row.get("party_shape")
        if not _nonempty_text(scenario) or not _nonempty_text(party_shape):
            state.fail("client_attempt_invalid")
            continue
        identity = (str(scenario), str(party_shape))
        if identity in attempted_rows:
            state.fail("client_attempt_duplicate")
        attempted_rows.add(identity)
        if identity not in expected_rows:
            state.fail("client_attempt_not_required")
    if expected_rows - attempted_rows:
        state.block("client_attempt_missing")
    return attempted_rows


def _validate_results(
    result_paths: Mapping[tuple[str, str], Path],
    documents: Mapping[str, object],
    *,
    manifest_document: Mapping[str, object] | None,
    expected_cell: str,
    expected_rows: set[tuple[str, str]],
    attempted_rows: set[tuple[str, str]],
    client_metadata: Mapping[str, object] | None,
    state: _ReasonState,
) -> None:
    for identity, path in sorted(result_paths.items()):
        if identity not in attempted_rows:
            state.fail("client_result_extra")
        if identity not in expected_rows:
            state.fail("client_result_extra")
        document_value = documents.get(
            "results/" + identity[0] + "/" + identity[1] + "/result.json"
        )
        if manifest_document is None:
            continue
        result = collector.validate_result_document(
            document_value,
            manifest_document=manifest_document,
            cell_id=expected_cell,
            scenario_id=identity[0],
            party_shape=identity[1],
        )
        for reason in result.reasons:
            if result.verdict == "BLOCKED":
                state.block(reason)
            else:
                state.fail(reason)
        result_mapping = _mapping(document_value)
        if result_mapping is None:
            continue
        if (
            result_mapping.get("cell") != expected_cell
            or result_mapping.get("scenario") != identity[0]
            or result_mapping.get("party_shape") != identity[1]
            or result_mapping.get("client") != client_metadata
        ):
            state.fail("client_result_identity_mismatch")

    for identity in attempted_rows:
        if identity not in result_paths:
            state.block("client_result_missing")


def _inspect_client_bundle(
    bundle_dir: str | Path,
    *,
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    run_id: str,
    cell: str,
    source_sha: str,
    secret_file: str | Path | None,
) -> tuple[ClientVerificationResult, _ClientInspection | None]:
    state = _ReasonState.create()
    manifest_document, manifest_digest = _load_manifest(
        manifest_path, booking_digest, preflight_digest, state
    )
    root = _resolve_directory(
        bundle_dir,
        state,
        missing_reason="bundle_directory_missing",
        unsafe_reason="bundle_path_unsafe",
    )
    if root is None:
        return state.result(), None

    files = _list_bundle_files(root, state)
    _validate_sums(root, state)
    result_paths, artifact_paths = _validate_bundle_layout(files, state)
    client_json_present = any(relative == "client.json" for relative, _path in files)
    if not client_json_present:
        state.block("client_json_missing")
    documents = _read_content_documents(root, files, state)
    if client_json_present:
        client_document, client_metadata = _validate_client_document(
            documents.get("client.json"),
            expected_run_id=run_id,
            expected_source_sha=source_sha,
            expected_manifest_digest=manifest_digest,
            expected_booking_digest=booking_digest,
            expected_preflight_digest=preflight_digest,
            expected_cell=cell,
            state=state,
        )
    else:
        client_document, client_metadata = None, None
    cell_rows, cell_approved = _expected_rows(manifest_document, cell, state)
    expected_rows = cell_rows if manifest_document is not None else set()
    if client_document is None:
        attempted_rows: set[tuple[str, str]] = set()
    else:
        attempted_rows = _validate_attempts(
            client_document.get("attempted"),
            expected_rows,
            state,
        )
    _validate_artifacts(artifact_paths, expected_rows, state)
    if client_document is not None:
        if cell_approved:
            _validate_results(
                result_paths,
                documents,
                manifest_document=manifest_document,
                expected_cell=cell,
                expected_rows=expected_rows,
                attempted_rows=attempted_rows,
                client_metadata=client_metadata,
                state=state,
            )
        else:
            for identity in attempted_rows:
                if identity not in result_paths:
                    state.block("client_result_missing")

    if secret_file is not None:
        try:
            scan_for_marker(root, secret_file)
        except EvidenceApiError as error:
            state.add_api_error(error)

    try:
        verify_checksums(root)
    except EvidenceApiError as error:
        if error.reason == "checksums_missing":
            state.block("client_sums_missing")
        elif error.reason in {"bundle_file_unsafe", "bundle_path_unsafe"}:
            state.add_api_error(error)
        else:
            state.fail("client_sums_invalid")

    result = state.result()
    if (
        result.verdict != "READY_FOR_PRIMARY_REVIEW"
        or client_document is None
        or manifest_document is None
        or manifest_digest is None
    ):
        return result, None
    try:
        sums_digest = hash_regular_file(root / "SHA256SUMS")
    except EvidenceApiError as error:
        state.add_api_error(error)
        return state.result(), None
    inspection = _ClientInspection(
        root=root,
        files=tuple(files),
        client_document=client_document,
        manifest_document=manifest_document,
        manifest_digest=manifest_digest,
        expected_rows=frozenset(expected_rows),
        attempted_rows=frozenset(attempted_rows),
        result_paths=dict(result_paths),
        artifact_paths=tuple(artifact_paths),
        sums_digest=sums_digest,
    )
    return result, inspection


def verify_client_bundle(
    bundle_dir: str | Path,
    *,
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    run_id: str,
    cell: str,
    source_sha: str,
    secret_file: str | Path | None = None,
) -> ClientVerificationResult:
    """Verify one returned remote-client bundle without external activity."""

    try:
        result, _inspection = _inspect_client_bundle(
            bundle_dir,
            manifest_path=manifest_path,
            booking_digest=booking_digest,
            preflight_digest=preflight_digest,
            run_id=run_id,
            cell=cell,
            source_sha=source_sha,
            secret_file=secret_file,
        )
        return result
    except (OSError, TypeError, ValueError, RecursionError):
        return ClientVerificationResult("FAIL", ("client_bundle_layout_invalid",))


def _check_run_bundle(
    run_bundle_dir: str | Path,
) -> tuple[Path | None, ClientVerificationResult | None]:
    state = _ReasonState.create()
    root = _resolve_directory(
        run_bundle_dir,
        state,
        missing_reason="run_bundle_missing",
        unsafe_reason="run_bundle_unsafe",
    )
    if root is None:
        return None, state.result()
    try:
        (root / "SHA256SUMS").lstat()
    except FileNotFoundError:
        pass
    except OSError:
        state.fail("run_bundle_unsafe")
        return None, state.result()
    else:
        state.fail("run_bundle_sealed")
        return None, state.result()
    return root, None


def _validate_target_run(
    run_root: Path,
    *,
    manifest_document: Mapping[str, object],
    manifest_digest: str,
    booking_digest: str,
    preflight_digest: str,
    run_id: str,
    source_sha: str,
) -> ClientVerificationResult | None:
    state = _ReasonState.create()
    try:
        raw = _read_regular(run_root / "run.json", max_bytes=_MAX_DOCUMENT_BYTES)
    except EvidenceApiError as error:
        if error.reason == "bundle_file_missing":
            state.block("run_missing")
        else:
            state.add_api_error(error)
        return state.result()

    try:
        run_document = _parse_json(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        state.fail("bundle_json_invalid")
        return state.result()
    result = collector.validate_run_document(
        run_document,
        manifest_document=manifest_document,
        manifest_digest=manifest_digest,
        booking_digest=booking_digest,
        preflight_digest=preflight_digest,
        expected_run_id=run_id,
        expected_source_sha=source_sha,
    )
    for reason in result.reasons:
        if result.verdict == "BLOCKED":
            state.block(reason)
        else:
            state.fail(reason)
    return state.result() if result.verdict != "READY_FOR_PRIMARY_REVIEW" else None


def _check_destination_parents(
    root: Path,
    row: tuple[str, str],
    cell: str,
) -> tuple[Path, list[Path]] | ClientVerificationResult:
    state = _ReasonState.create()
    cell_root = root / "cells" / cell
    scenario_root = cell_root / row[0]
    row_root = scenario_root / row[1]
    for directory in (root / "cells", cell_root, scenario_root):
        try:
            metadata = directory.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            state.fail("run_bundle_unsafe")
            return state.result()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            state.fail("run_bundle_unsafe")
            return state.result()
        if not _is_contained(root, directory):
            state.fail("run_bundle_unsafe")
            return state.result()
    try:
        row_root.lstat()
    except FileNotFoundError:
        pass
    except OSError:
        state.fail("run_bundle_unsafe")
        return state.result()
    else:
        state.fail("import_destination_exists")
        return state.result()
    return row_root, []


def _copy_regular_file(
    source: Path,
    destination: Path,
    *,
    max_bytes: int,
) -> None:
    try:
        metadata = safe_regular_file(source)
        if metadata.st_size > max_bytes:
            raise EvidenceApiError("bundle_file_unsafe")
        source_digest_before = hash_regular_file(source)
        source_fd = os.open(
            source,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0),
        )
    except EvidenceApiError:
        raise
    except OSError:
        raise EvidenceApiError("bundle_file_unsafe") from None
    try:
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        os.close(source_fd)
        raise
    destination_fd: int | None = None
    destination_created = False
    try:
        destination_fd = os.open(
            destination,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        destination_created = True
        with os.fdopen(source_fd, "rb") as source_stream, os.fdopen(
            destination_fd, "wb"
        ) as destination_stream:
            source_fd = -1
            destination_fd = None
            opened = os.fstat(source_stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or (opened.st_dev, opened.st_ino)
                != (metadata.st_dev, metadata.st_ino)
            ):
                raise EvidenceApiError("bundle_changed")
            copied = 0
            while True:
                block = source_stream.read(1024 * 1024)
                if not block:
                    break
                copied += len(block)
                if copied > max_bytes:
                    raise EvidenceApiError("bundle_file_unsafe")
                destination_stream.write(block)
            destination_stream.flush()
            os.fsync(destination_stream.fileno())
            after = os.fstat(source_stream.fileno())
            if (
                after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
            ):
                raise EvidenceApiError("bundle_changed")
    except BaseException:
        if source_fd >= 0:
            os.close(source_fd)
        if destination_fd is not None:
            os.close(destination_fd)
        if destination_created:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass
        raise
    source_digest_after = hash_regular_file(source)
    destination_digest = hash_regular_file(destination)
    if source_digest_before != source_digest_after or source_digest_after != destination_digest:
        destination.unlink()
        raise EvidenceApiError("bundle_changed")


def _rename_staged_row(source: Path, destination: Path) -> None:
    os.rename(source, destination)


def _remove_empty_directories(directories: list[Path]) -> None:
    for directory in reversed(directories):
        try:
            directory.rmdir()
        except OSError:
            continue


def _copy_to_stage(
    inspection: _ClientInspection,
    stage_root: Path,
    *,
    cell: str,
) -> dict[tuple[str, str], Path]:
    staged_rows: dict[tuple[str, str], Path] = {}
    for scenario, party_shape in sorted(inspection.attempted_rows):
        row = (scenario, party_shape)
        staged_row = stage_root / "cells" / cell / scenario / party_shape
        staged_row.mkdir(mode=0o700, parents=True, exist_ok=False)
        source_result = inspection.result_paths[row]
        _copy_regular_file(
            source_result,
            staged_row / "result.json",
            max_bytes=_MAX_DOCUMENT_BYTES,
        )
        staged_rows[row] = staged_row
    for relative, source in inspection.artifact_paths:
        parts = PurePosixPath(relative).parts
        row = (parts[1], parts[2])
        artifact_relative = PurePosixPath(*parts[3:])
        destination = staged_rows[row] / "client" / Path(*artifact_relative.parts)
        _copy_regular_file(source, destination, max_bytes=_MAX_ARTIFACT_BYTES)
    return staged_rows


def _ensure_safe_directory(
    root: Path,
    directory: Path,
    created_directories: list[Path],
) -> None:
    try:
        metadata = directory.lstat()
    except FileNotFoundError:
        created = False
        try:
            directory.mkdir(mode=0o700)
            created = True
        except FileExistsError:
            pass
        metadata = directory.lstat()
        if (
            created
            and stat.S_ISDIR(metadata.st_mode)
            and not stat.S_ISLNK(metadata.st_mode)
        ):
            created_directories.append(directory)
    except OSError as error:
        raise EvidenceApiError("run_bundle_unsafe") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or not _is_contained(root, directory)
    ):
        raise EvidenceApiError("run_bundle_unsafe")


def import_client_bundle(
    bundle_dir: str | Path,
    *,
    into: str | Path,
    manifest_path: str | Path,
    booking_digest: str,
    preflight_digest: str,
    run_id: str,
    cell: str,
    source_sha: str,
    secret_file: str | Path | None = None,
) -> ClientVerificationResult:
    """Verify, then atomically-ish add all rows from one client bundle."""

    try:
        result, inspection = _inspect_client_bundle(
            bundle_dir,
            manifest_path=manifest_path,
            booking_digest=booking_digest,
            preflight_digest=preflight_digest,
            run_id=run_id,
            cell=cell,
            source_sha=source_sha,
            secret_file=secret_file,
        )
    except (OSError, TypeError, ValueError, RecursionError):
        return ClientVerificationResult("FAIL", ("client_bundle_layout_invalid",))
    if result.verdict != "READY_FOR_PRIMARY_REVIEW" or inspection is None:
        return result

    run_root, run_error = _check_run_bundle(into)
    if run_error is not None or run_root is None:
        return run_error or ClientVerificationResult("FAIL", ("run_bundle_unsafe",))

    destinations: dict[tuple[str, str], Path] = {}
    for row in sorted(inspection.attempted_rows):
        checked = _check_destination_parents(run_root, row, cell)
        if isinstance(checked, ClientVerificationResult):
            return checked
        destinations[row] = checked[0]
    run_identity_result = _validate_target_run(
        run_root,
        manifest_document=inspection.manifest_document,
        manifest_digest=inspection.manifest_digest,
        booking_digest=booking_digest,
        preflight_digest=preflight_digest,
        run_id=run_id,
        source_sha=source_sha,
    )
    if run_identity_result is not None:
        return run_identity_result

    stage_root: Path | None = None
    created_directories: list[Path] = []
    committed: list[tuple[Path, Path]] = []
    try:
        stage_root = Path(
            tempfile.mkdtemp(prefix=".client-import-stage-", dir=run_root)
        )
        staged_rows = _copy_to_stage(inspection, stage_root, cell=cell)
        second_result, second_inspection = _inspect_client_bundle(
            bundle_dir,
            manifest_path=manifest_path,
            booking_digest=booking_digest,
            preflight_digest=preflight_digest,
            run_id=run_id,
            cell=cell,
            source_sha=source_sha,
            secret_file=secret_file,
        )
        if (
            second_result.verdict != "READY_FOR_PRIMARY_REVIEW"
            or second_inspection is None
            or second_inspection.sums_digest != inspection.sums_digest
            or second_inspection.result_paths.keys() != inspection.result_paths.keys()
            or second_inspection.artifact_paths != inspection.artifact_paths
        ):
            try:
                shutil.rmtree(stage_root)
                stage_root = None
            except OSError:
                return ClientVerificationResult("FAIL", ("client_import_failed",))
            return ClientVerificationResult("FAIL", ("client_bundle_changed",))

        for row, destination in destinations.items():
            current_root, run_error = _check_run_bundle(run_root)
            if run_error is not None or current_root != run_root:
                raise EvidenceApiError("run_bundle_unsafe")
            for directory in (
                run_root / "cells",
                destination.parent.parent,
                destination.parent,
            ):
                _ensure_safe_directory(run_root, directory, created_directories)
            staged_row = staged_rows[row]
            try:
                destination.lstat()
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError("destination appeared during import")
            _rename_staged_row(staged_row, destination)
            committed.append((destination, staged_row))
        shutil.rmtree(stage_root)
        stage_root = None
        return ClientVerificationResult("READY_FOR_PRIMARY_REVIEW", ())
    except (OSError, EvidenceApiError, ValueError, TypeError):
        for destination, staged_row in reversed(committed):
            try:
                staged_row.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.rename(destination, staged_row)
            except OSError:
                try:
                    shutil.rmtree(destination)
                except OSError:
                    pass
        _remove_empty_directories(created_directories)
        if stage_root is not None:
            try:
                shutil.rmtree(stage_root)
            except OSError:
                pass
        return ClientVerificationResult("FAIL", ("client_import_failed",))


def seal_run_bundle(run_bundle_dir: str | Path) -> ClientVerificationResult:
    """Write N3-format SHA256SUMS after refusing sealed or unsafe run trees."""

    run_root, error = _check_run_bundle(run_bundle_dir)
    if error is not None or run_root is None:
        return error or ClientVerificationResult("FAIL", ("run_bundle_unsafe",))
    try:
        write_sums(run_root)
    except EvidenceApiError as caught:
        state = _ReasonState.create()
        for reason in caught.reasons:
            if reason == "run_bundle_sealed":
                state.fail(reason)
            elif reason == "run_bundle_seal_failed":
                state.fail(reason)
            else:
                state.add_api_error(caught)
                break
        return state.result()
    return ClientVerificationResult("READY_FOR_PRIMARY_REVIEW", ())


class _QuietArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        raise ValueError("usage_error")


def _add_identity_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--booking-digest", required=True)
    parser.add_argument("--preflight-digest", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--cell", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--secret-file")


def _build_parser() -> argparse.ArgumentParser:
    parser = _QuietArgumentParser(
        description="Verify and import remote N4 client bundles without external activity."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("client_bundle")
    _add_identity_arguments(verify_parser)
    import_parser = commands.add_parser("import")
    import_parser.add_argument("client_bundle")
    import_parser.add_argument("--into", required=True)
    _add_identity_arguments(import_parser)
    seal_parser = commands.add_parser("seal")
    seal_parser.add_argument("run_bundle_dir")
    return parser


def _emit(result: ClientVerificationResult) -> None:
    print(result.verdict)
    for reason in result.reasons:
        print(reason)


def main(argv: list[str] | None = None) -> int:
    try:
        arguments = _build_parser().parse_args(argv)
    except ValueError:
        _emit(ClientVerificationResult("BLOCKED", ("usage_error",)))
        return 1
    try:
        if arguments.command == "seal":
            result = seal_run_bundle(arguments.run_bundle_dir)
            _emit(result)
            return 0 if result.verdict == "READY_FOR_PRIMARY_REVIEW" else 1
        parameters = {
            "manifest_path": arguments.manifest,
            "booking_digest": arguments.booking_digest,
            "preflight_digest": arguments.preflight_digest,
            "run_id": arguments.run_id,
            "cell": arguments.cell,
            "source_sha": arguments.sha,
            "secret_file": arguments.secret_file,
        }
        if arguments.command == "verify":
            result = verify_client_bundle(
                arguments.client_bundle,
                **parameters,
            )
        elif arguments.command == "import":
            result = import_client_bundle(
                arguments.client_bundle,
                into=arguments.into,
                **parameters,
            )
        else:
            result = ClientVerificationResult("BLOCKED", ("usage_error",))
    except (OSError, TypeError, ValueError, RecursionError):
        result = ClientVerificationResult("FAIL", ("client_bundle_layout_invalid",))
    _emit(result)
    return 0 if result.verdict == "READY_FOR_PRIMARY_REVIEW" else 1


if __name__ == "__main__":
    sys.exit(main())
