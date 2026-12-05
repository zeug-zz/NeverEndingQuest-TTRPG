# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Build and verify a tester handoff index from primary-judged N4 evidence.

The only authority for PASS is a human-authored primary verdict record with
schema ``n4-primary-verdict-1``. Its required JSON fields are ``schema``,
``gate``, ``verdict``, ``judged_by``, ``judged_utc``, ``run_id``, ``source_sha``,
``manifest_sha256``, ``booking_digest``, ``preflight_digest``,
``evidence_sums_sha256``, and ``rationale_ref``. For gate ``N4``, it also
requires ``rows``, an array of exact ``{cell, scenario, party_shape, verdict}``
records. The generator never writes a primary verdict record; it validates,
copies, and displays those records.

The N3 records bind the v6 live-manifest and OD-6 preflight digests. Their
judged evidence remains under
``tmp/router-rollout/v2-network/n3/<run-id>/``. This tool checks the recorded
N3 digest values and record identities, but does not reopen or re-verify either
N3 evidence directory. For N4, it verifies the sealed bundle, its checksum
file, manifest, booking/preflight identities, and leak scan when a marker file
is supplied. Without that file, the index is explicitly not leak-checked and
cannot be tester-ready.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import NoReturn

from scripts.n4_gate import collector, manifest
from scripts.n4_gate.evidence_api import EvidenceApiError
from scripts.n4_gate.evidence_api import hash_regular_file
from scripts.n4_gate.evidence_api import safe_regular_file


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
INDEX_SCHEMA = "n4-release-index-1"
PRIMARY_SCHEMA = "n4-primary-verdict-1"
N3_LIVE_MANIFEST_SHA256 = (
    "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
)
N3_PREFLIGHT_SHA256 = (
    "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
)

N3_GATES = (
    ("N3-macos-arm64", "n3-macos-arm64"),
    ("N3-linux-arm64", "n3-linux-arm64"),
)
GATES = (*N3_GATES, ("N4", "n4"))
PACKAGING_DOCS = (
    "facilitator-quickstart.md",
    "player-join-reconnect.md",
    "supported-platforms.md",
    "network-privacy.md",
    "failure-recovery.md",
    "private-issue-reporting.md",
)
N4_DOCS = (
    "n4-external-client-protocol.md",
    "n4-external-client-owner-sheet.md",
)
REQUIRED_DOCS = (*PACKAGING_DOCS, *N4_DOCS)
KNOWN_LIMITATIONS = (
    "Windows hosting is not supported; Windows is a client lane only.",
    "LAN, direct-LAN, and localhost client fallback are not supported.",
    "Host-only and administrative surfaces are not exposed to clients.",
    "Narration text and host-local captures do not substitute for external gameplay evidence.",
)
TAG_NAME_PATTERN = re.compile(
    r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.]+)?\Z"
)
_SHA1_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_N3_RUN_ID_PATTERN = re.compile(r"n3-[a-z0-9][a-z0-9-]{0,62}\Z")
_N4_RUN_ID_PATTERN = re.compile(
    r"n4-20[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])"
    r"T(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]Z-"
    r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?\Z"
)
_MAX_PRIMARY_RECORD_BYTES = 1024 * 1024
_MAX_N4_ROWS = (
    len(manifest.HOSTS)
    * len(manifest.CLIENTS)
    * len(manifest.SCENARIOS)
    * len(manifest.PARTY_SHAPES)
)
_UTC_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_CELL_PATTERN = re.compile(r"[a-z0-9-]+__[a-z0-9-]+\Z")
_SCENARIO_PATTERN = re.compile(r"S[0-9]+\Z")
_SHAPE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,15}\Z")
_RATIONALE_PATH_PATTERN = re.compile(r"[A-Za-z0-9._/-]+\Z")

_RECORD_FIELDS = frozenset(
    {
        "schema",
        "gate",
        "verdict",
        "judged_by",
        "judged_utc",
        "run_id",
        "source_sha",
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "evidence_sums_sha256",
        "rationale_ref",
    }
)
_N4_RECORD_FIELDS = frozenset(set(_RECORD_FIELDS) | {"rows"})
_ROW_FIELDS = frozenset({"cell", "scenario", "party_shape", "verdict"})
_PRIMARY_VERDICTS = frozenset({"PASS", "FAIL", "BLOCKED"})
_LOCAL_REASON_CODES = frozenset(
    {
        "bundle_identity_mismatch",
        "bundle_not_ready",
        "bundle_sums_mismatch",
        "bundle_verification_failed",
        "doc_path_unsafe",
        "docs_root_unsafe",
        "index_drift",
        "index_invalid",
        "index_missing",
        "input_file_missing",
        "input_file_too_large",
        "input_non_ascii",
        "input_path_unsafe",
        "manifest_unavailable",
        "n3_live_manifest_digest_mismatch",
        "n3_preflight_digest_mismatch",
        "n4_manifest_digest_mismatch",
        "n4_row_blocked",
        "n4_row_duplicate",
        "n4_row_extra",
        "n4_row_failed",
        "n4_row_invalid",
        "n4_row_missing",
        "out_dir_invalid",
        "out_dir_not_empty",
        "primary_verdict_blocked:n3-linux-arm64",
        "primary_verdict_blocked:n3-macos-arm64",
        "primary_verdict_blocked:n4",
        "primary_verdict_failed:n3-linux-arm64",
        "primary_verdict_failed:n3-macos-arm64",
        "primary_verdict_failed:n4",
        "rationale_missing",
        "rationale_path_invalid",
        "record_incomplete:n3-linux-arm64",
        "record_incomplete:n3-macos-arm64",
        "record_incomplete:n4",
        "record_invalid:n3-linux-arm64",
        "record_invalid:n3-macos-arm64",
        "record_invalid:n4",
        "record_malformed:n3-linux-arm64",
        "record_malformed:n3-macos-arm64",
        "record_malformed:n4",
        "record_missing:n3-linux-arm64",
        "record_missing:n3-macos-arm64",
        "record_missing:n4",
        "secret_scan_not_run",
        "source_sha_mismatch",
        "tag_name_unsafe",
        "tag_sha_invalid",
        "tag_sha_mismatch",
        "usage_error",
        "write_failed",
    }
)
REASON_CODES = frozenset(
    set(manifest.REASON_CODES)
    | set(collector.REASON_CODES)
    | set(_LOCAL_REASON_CODES)
    | {f"doc_missing:{name}" for name in REQUIRED_DOCS}
)
_BLOCKED_REASONS = frozenset(
    set(collector._BLOCKED_REASONS)
    | {
        "bundle_not_ready",
        "index_missing",
        "input_file_missing",
        "manifest_cell_unapproved",
        "manifest_cell_scenarios_incomplete",
        "manifest_matrix_incomplete",
        "manifest_not_frozen",
        "manifest_party_shape_incomplete",
        "manifest_route_undecided",
        "manifest_unavailable",
        "n4_row_blocked",
        "n4_row_missing",
        "rationale_missing",
        "record_incomplete:n3-linux-arm64",
        "record_incomplete:n3-macos-arm64",
        "record_incomplete:n4",
        "record_missing:n3-linux-arm64",
        "record_missing:n3-macos-arm64",
        "record_missing:n4",
        "secret_scan_not_run",
        "tunnel_counts_incomplete",
    }
    | {f"doc_missing:{name}" for name in REQUIRED_DOCS}
)


class ReleaseIndexError(ValueError):
    """A release-index failure containing a closed reason code."""

    def __init__(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("ReleaseIndexError requires a closed reason code")
        self.reason = reason
        super().__init__(reason)


@dataclass
class _State:
    failures: set[str] = field(default_factory=set)
    blockers: set[str] = field(default_factory=set)

    def fail(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown release-index reason")
        self.failures.add(reason)

    def block(self, reason: str) -> None:
        if reason not in REASON_CODES:
            raise ValueError("unknown release-index reason")
        self.blockers.add(reason)

    def add(self, reason: str) -> None:
        if reason in _BLOCKED_REASONS:
            self.block(reason)
        else:
            self.fail(reason)

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(sorted(self.failures | self.blockers))


@dataclass(frozen=True)
class _Record:
    gate: str
    key: str
    verdict: str | None
    judged_utc: str
    run_id: str
    source_sha: str
    manifest_sha256: str
    booking_digest: str
    preflight_digest: str
    evidence_sums_sha256: str
    rationale_ref: str
    rows: tuple[dict[str, str], ...]


def _reject_json_constant(_: str) -> NoReturn:
    raise ValueError("non-standard JSON constant")


def _reject_duplicate_fields(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate JSON field")
        result[name] = value
    return result


def _parse_ascii_json(raw: bytes) -> object:
    return json.loads(
        raw.decode("ascii"),
        parse_constant=_reject_json_constant,
        object_pairs_hook=_reject_duplicate_fields,
    )


def _safe_text(value: object, *, limit: int = 512) -> bool:
    return bool(
        type(value) is str
        and value
        and len(value) <= limit
        and value.isascii()
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
    )


def _is_within(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _path_text(value: str | Path) -> str | None:
    if not isinstance(value, (str, Path)):
        return None
    try:
        raw = os.fspath(value)
    except (TypeError, ValueError):
        return None
    if (
        type(raw) is not str
        or not raw.isascii()
        or "\\" in raw
        or any(ord(character) < 32 or ord(character) == 127 for character in raw)
        or ".." in raw.split("/")
    ):
        return None
    return raw


def _absolute_path(value: str | Path) -> Path | None:
    raw = _path_text(value)
    if raw is None:
        return None
    try:
        return Path(os.path.abspath(raw))
    except (OSError, TypeError, ValueError):
        return None


def _existing_path_is_lexically_safe(path: Path) -> bool:
    try:
        return path.resolve(strict=True) == path
    except (OSError, RuntimeError, ValueError):
        return False


def _safe_file_path(
    value: str | Path,
    state: _State,
    *,
    missing_reason: str = "input_file_missing",
) -> Path | None:
    absolute = _absolute_path(value)
    if absolute is None:
        state.fail("input_path_unsafe")
        return None
    try:
        absolute.lstat()
    except FileNotFoundError:
        state.add(missing_reason)
        return None
    except OSError:
        state.fail("input_path_unsafe")
        return None
    if not _existing_path_is_lexically_safe(absolute):
        state.fail("input_path_unsafe")
        return None
    try:
        safe_regular_file(absolute)
    except EvidenceApiError:
        state.fail("input_path_unsafe")
        return None
    return absolute


def _safe_directory_path(
    value: str | Path,
    state: _State,
    *,
    reason: str = "input_path_unsafe",
) -> Path | None:
    absolute = _absolute_path(value)
    if absolute is None:
        state.fail(reason)
        return None
    try:
        metadata = absolute.lstat()
    except OSError:
        state.fail(reason)
        return None
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or not _existing_path_is_lexically_safe(absolute)
    ):
        state.fail(reason)
        return None
    return absolute


def _read_file(
    path: Path,
    state: _State,
    *,
    max_bytes: int = 8 * 1024 * 1024,
) -> bytes | None:
    try:
        metadata = safe_regular_file(path)
        if metadata.st_size > max_bytes:
            state.fail("input_file_too_large")
            return None
        descriptor = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0),
        )
    except EvidenceApiError:
        state.fail("input_path_unsafe")
        return None
    except OSError:
        state.fail("input_path_unsafe")
        return None
    try:
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or (opened.st_dev, opened.st_ino)
                != (metadata.st_dev, metadata.st_ino)
            ):
                state.fail("input_path_unsafe")
                return None
            raw = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
            if (
                len(raw) > max_bytes
                or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                or after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
            ):
                state.fail("input_path_unsafe")
                return None
            if not raw.isascii():
                state.fail("input_non_ascii")
                return None
            return raw
    except OSError:
        state.fail("input_path_unsafe")
        return None


def _hash_file(path: Path, state: _State) -> str | None:
    try:
        return hash_regular_file(path)
    except EvidenceApiError:
        state.fail("input_path_unsafe")
        return None


def _valid_utc(value: object) -> bool:
    if type(value) is not str or _UTC_PATTERN.fullmatch(value) is None:
        return False
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _validate_rationale(
    value: object,
    state: _State,
) -> str:
    if (
        not _safe_text(value)
        or type(value) is not str
        or _RATIONALE_PATH_PATTERN.fullmatch(value) is None
        or value.startswith("/")
        or "\\" in value
        or ":" in value
    ):
        state.fail("rationale_path_invalid")
        return "unknown"
    relative = PurePosixPath(value)
    if (
        relative.is_absolute()
        or value.endswith("/")
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or relative.suffix.lower() not in {".md", ".txt", ".rst"}
    ):
        state.fail("rationale_path_invalid")
        return "unknown"
    candidate = REPOSITORY_ROOT.joinpath(*relative.parts)
    if not _is_within(REPOSITORY_ROOT, candidate) or not _existing_path_is_lexically_safe(candidate):
        try:
            candidate.lstat()
        except FileNotFoundError:
            state.block("rationale_missing")
        except OSError:
            state.fail("rationale_path_invalid")
        else:
            state.fail("rationale_path_invalid")
        return value
    try:
        safe_regular_file(candidate)
    except EvidenceApiError:
        state.fail("rationale_path_invalid")
        return value
    raw = _read_file(candidate, state)
    if raw is None:
        return value
    return value


def _record_reason(kind: str, key: str, state: _State) -> None:
    reason = f"{kind}:{key}"
    if reason not in REASON_CODES:
        state.fail("record_invalid:" + key)
        return
    state.add(reason)


def _validate_record(
    raw_value: object,
    *,
    gate: str,
    key: str,
    state: _State,
) -> _Record | None:
    fields = _N4_RECORD_FIELDS if gate == "N4" else _RECORD_FIELDS
    value = raw_value
    if not isinstance(value, Mapping) or any(type(name) is not str for name in value):
        state.fail(f"record_malformed:{key}")
        return None
    missing = fields - set(value)
    extra = set(value) - fields
    if missing:
        _record_reason("record_incomplete", key, state)
    if extra:
        _record_reason("record_malformed", key, state)
    if value.get("schema") != PRIMARY_SCHEMA or value.get("gate") != gate:
        _record_reason("record_invalid", key, state)

    verdict_value = value.get("verdict")
    if type(verdict_value) is not str or verdict_value not in _PRIMARY_VERDICTS:
        _record_reason("record_invalid", key, state)
        verdict = None
    else:
        verdict = str(verdict_value)

    judged_utc_value = value.get("judged_utc")
    if not _valid_utc(judged_utc_value):
        _record_reason("record_invalid", key, state)
        judged_utc = "unknown"
    else:
        judged_utc = str(judged_utc_value)

    run_id_value = value.get("run_id")
    run_pattern = _N4_RUN_ID_PATTERN if gate == "N4" else _N3_RUN_ID_PATTERN
    if (
        not _safe_text(run_id_value, limit=128)
        or run_pattern.fullmatch(str(run_id_value)) is None
    ):
        _record_reason("record_invalid", key, state)
        run_id = "unknown"
    else:
        run_id = str(run_id_value)

    source_sha_value = value.get("source_sha")
    if (
        type(source_sha_value) is not str
        or _SHA1_PATTERN.fullmatch(source_sha_value) is None
    ):
        _record_reason("record_invalid", key, state)
        source_sha = "unknown"
    else:
        source_sha = source_sha_value

    digest_values: dict[str, str] = {}
    for field_name in (
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "evidence_sums_sha256",
    ):
        field_value = value.get(field_name)
        if type(field_value) is not str or _SHA256_PATTERN.fullmatch(field_value) is None:
            _record_reason("record_invalid", key, state)
            digest_values[field_name] = "unknown"
        else:
            digest_values[field_name] = field_value

    judged_by = value.get("judged_by")
    if judged_by != "primary-orchestrator":
        _record_reason("record_invalid", key, state)
    rationale_ref = _validate_rationale(value.get("rationale_ref"), state)

    if gate in {"N3-macos-arm64", "N3-linux-arm64"}:
        if digest_values["manifest_sha256"] != N3_LIVE_MANIFEST_SHA256:
            state.fail("n3_live_manifest_digest_mismatch")
        if digest_values["preflight_digest"] != N3_PREFLIGHT_SHA256:
            state.fail("n3_preflight_digest_mismatch")

    rows: list[dict[str, str]] = []
    if gate == "N4":
        rows_value = value.get("rows")
        if not isinstance(rows_value, list):
            _record_reason("record_incomplete", key, state)
        else:
            if len(rows_value) > _MAX_N4_ROWS:
                state.fail("n4_row_invalid")
            for row_value in rows_value[:_MAX_N4_ROWS]:
                if (
                    not isinstance(row_value, Mapping)
                    or any(type(name) is not str for name in row_value)
                    or set(row_value) != _ROW_FIELDS
                ):
                    state.fail("n4_row_invalid")
                    continue
                cell = row_value.get("cell")
                scenario = row_value.get("scenario")
                shape = row_value.get("party_shape")
                row_verdict = row_value.get("verdict")
                if (
                    not _safe_text(cell, limit=128)
                    or _CELL_PATTERN.fullmatch(str(cell)) is None
                    or not _safe_text(scenario, limit=16)
                    or _SCENARIO_PATTERN.fullmatch(str(scenario)) is None
                    or not _safe_text(shape, limit=16)
                    or _SHAPE_PATTERN.fullmatch(str(shape)) is None
                    or type(row_verdict) is not str
                    or row_verdict not in _PRIMARY_VERDICTS
                ):
                    state.fail("n4_row_invalid")
                    continue
                rows.append(
                    {
                        "cell": str(cell),
                        "scenario": str(scenario),
                        "party_shape": str(shape),
                        "verdict": str(row_verdict),
                    }
                )

    return _Record(
        gate=gate,
        key=key,
        verdict=verdict,
        judged_utc=judged_utc,
        run_id=run_id,
        source_sha=source_sha,
        manifest_sha256=digest_values["manifest_sha256"],
        booking_digest=digest_values["booking_digest"],
        preflight_digest=digest_values["preflight_digest"],
        evidence_sums_sha256=digest_values["evidence_sums_sha256"],
        rationale_ref=rationale_ref,
        rows=tuple(rows),
    )


def _load_record(
    path_value: str | Path,
    *,
    gate: str,
    key: str,
    state: _State,
) -> _Record | None:
    missing_reason = f"record_missing:{key}"
    path = _safe_file_path(path_value, state, missing_reason=missing_reason)
    if path is None:
        return None
    raw = _read_file(path, state, max_bytes=_MAX_PRIMARY_RECORD_BYTES)
    if raw is None:
        return None
    try:
        value = _parse_ascii_json(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        _record_reason("record_malformed", key, state)
        return None
    return _validate_record(value, gate=gate, key=key, state=state)


def _record_json(record: _Record | None, gate: str, key: str) -> dict[str, object]:
    if record is None:
        return {
            "gate": gate,
            "verdict": None,
            "record_status": "missing",
            "judged_utc": "unknown",
            "run_id": "unknown",
            "source_sha": "unknown",
            "manifest_sha256": "unknown",
            "booking_digest": "unknown",
            "preflight_digest": "unknown",
            "evidence_sums_sha256": "unknown",
            "rationale_ref": None,
            "evidence_path": (
                f"tmp/router-rollout/v2-network/n3/<run-id>/"
                if gate.startswith("N3-")
                else "run-bundle/"
            ),
        }
    evidence_path = (
        f"tmp/router-rollout/v2-network/n3/{record.run_id}/"
        if gate.startswith("N3-")
        else "run-bundle/"
    )
    return {
        "gate": gate,
        "verdict": record.verdict,
        "record_status": "present",
        "judged_utc": record.judged_utc,
        "run_id": record.run_id,
        "source_sha": record.source_sha,
        "manifest_sha256": record.manifest_sha256,
        "booking_digest": record.booking_digest,
        "preflight_digest": record.preflight_digest,
        "evidence_sums_sha256": record.evidence_sums_sha256,
        "rationale_ref": record.rationale_ref,
        "evidence_path": evidence_path,
    }


def _doc_checksums(
    docs_root_value: str | Path,
    state: _State,
) -> dict[str, dict[str, str]]:
    root = _safe_directory_path(
        docs_root_value,
        state,
        reason="docs_root_unsafe",
    )
    result: dict[str, dict[str, str]] = {}
    for name in REQUIRED_DOCS:
        if root is None:
            state.block(f"doc_missing:{name}")
            result[name] = {"status": "missing", "sha256": "unknown"}
            continue
        path = root / name
        checked = _safe_file_path(
            path,
            state,
            missing_reason=f"doc_missing:{name}",
        )
        if checked is None:
            if f"doc_missing:{name}" not in state.blockers:
                state.fail("doc_path_unsafe")
            result[name] = {"status": "missing", "sha256": "unknown"}
            continue
        raw = _read_file(checked, state, max_bytes=1024 * 1024)
        if raw is None:
            result[name] = {"status": "invalid", "sha256": "unknown"}
            continue
        result[name] = {
            "status": "present",
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    return result


def _manifest_rows(
    document: Mapping[str, object] | None,
) -> tuple[set[tuple[str, str, str]], set[tuple[str, str, str]]]:
    if document is None:
        return set(), set()
    try:
        required, _cells = collector._expected_result_rows(document)
    except (TypeError, ValueError):
        required = set()
    declared: set[tuple[str, str, str]] = set()
    matrix = document.get("matrix")
    cells = matrix.get("cells") if isinstance(matrix, Mapping) else None
    scenarios_value = document.get("scenarios")
    scenarios = {
        item.get("id"): item
        for item in scenarios_value
        if isinstance(item, Mapping) and type(item.get("id")) is str
    } if isinstance(scenarios_value, list) else {}
    if not isinstance(cells, list):
        return required, declared
    for cell in cells:
        if not isinstance(cell, Mapping):
            continue
        host = cell.get("host")
        client = cell.get("client")
        cell_scenarios = cell.get("scenarios")
        if (
            type(host) is not str
            or type(client) is not str
            or not isinstance(cell_scenarios, list)
        ):
            continue
        cell_id = host + "__" + client
        for scenario_id in cell_scenarios:
            if type(scenario_id) is not str:
                continue
            scenario = scenarios.get(scenario_id)
            shapes = (
                scenario.get("party_shapes")
                if isinstance(scenario, Mapping)
                else None
            )
            if not isinstance(shapes, list):
                continue
            for shape in shapes:
                if type(shape) is str:
                    declared.add((cell_id, scenario_id, shape))
    return required, declared


def _row_sort_key(row: tuple[str, str, str]) -> tuple[int, int, int, int]:
    cell, scenario, shape = row
    host, _, client = cell.partition("__")
    hosts = {"macos-arm64": 0, "linux-arm64": 1}
    clients = {
        name: index
        for index, name in enumerate(manifest.CLIENTS)
    }
    scenario_number = int(scenario[1:]) if scenario.startswith("S") and scenario[1:].isdigit() else 99
    shapes = {"1pc": 0, "4pc": 1}
    return (
        hosts.get(host, 99),
        clients.get(client, 99),
        scenario_number,
        shapes.get(shape, 99),
    )


def _safe_bundle_root(value: str | Path, state: _State) -> Path | None:
    return _safe_directory_path(value, state)


def _bundle_relpath(bundle_root: Path | None, relative: str) -> str:
    if bundle_root is None:
        return "run-bundle/" + relative
    try:
        project_relative = bundle_root.relative_to(REPOSITORY_ROOT)
    except ValueError:
        return "run-bundle/" + relative
    return (project_relative / relative).as_posix()


def _row_evidence_present(
    bundle_root: Path | None,
    row: tuple[str, str, str],
    state: _State,
) -> bool:
    if bundle_root is None:
        return False
    path = (
        bundle_root
        / "cells"
        / row[0]
        / row[1]
        / row[2]
        / "result.json"
    )
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        state.block("result_missing")
        return False
    except OSError:
        state.fail("input_path_unsafe")
        return False
    if stat.S_ISLNK(metadata.st_mode) or not _existing_path_is_lexically_safe(path):
        state.fail("input_path_unsafe")
        return False
    try:
        safe_regular_file(path)
        return True
    except EvidenceApiError:
        state.fail("input_path_unsafe")
        return False


def _n4_rows(
    record: _Record | None,
    required: set[tuple[str, str, str]],
    declared: set[tuple[str, str, str]],
    bundle_root: Path | None,
    state: _State,
) -> list[dict[str, object]]:
    record_rows: dict[tuple[str, str, str], str] = {}
    extras: list[dict[str, object]] = []
    if record is not None:
        for row in record.rows:
            identity = (row["cell"], row["scenario"], row["party_shape"])
            if identity in record_rows:
                state.fail("n4_row_duplicate")
                continue
            record_rows[identity] = row["verdict"]
            if identity not in required:
                state.fail("n4_row_extra")
                extras.append(
                    {
                        "cell": identity[0],
                        "scenario": identity[1],
                        "party_shape": identity[2],
                        "verdict": row["verdict"],
                        "evidence_path": None,
                        "evidence_present": False,
                        "reason": "n4_row_extra",
                    }
                )

    output: list[dict[str, object]] = []
    for identity in sorted(declared, key=_row_sort_key):
        is_approved_cell = identity in required or any(
            item[0] == identity[0] for item in required
        )
        if not is_approved_cell:
            row_verdict = "BLOCKED"
            state.block("manifest_cell_unapproved")
            reason = "manifest_cell_unapproved"
        elif identity not in record_rows:
            row_verdict = "BLOCKED"
            state.block("n4_row_missing")
            reason = "n4_row_missing"
        else:
            row_verdict = record_rows[identity]
            if row_verdict == "FAIL":
                state.fail("n4_row_failed")
                reason = "n4_row_failed"
            elif row_verdict == "BLOCKED":
                state.block("n4_row_blocked")
                reason = "n4_row_blocked"
            else:
                reason = None
        relative = (
            "cells/"
            + identity[0]
            + "/"
            + identity[1]
            + "/"
            + identity[2]
            + "/result.json"
        )
        present = _row_evidence_present(bundle_root, identity, state)
        row_reason = reason
        if row_reason is None and not present:
            row_reason = (
                "result_missing"
                if "result_missing" in state.blockers
                else "bundle_directory_missing"
                if bundle_root is None
                else "input_path_unsafe"
            )
        output.append(
            {
                "cell": identity[0],
                "scenario": identity[1],
                "party_shape": identity[2],
                "verdict": row_verdict,
                "evidence_path": _bundle_relpath(bundle_root, relative),
                "evidence_present": present,
                "reason": row_reason,
            }
        )
    output.extend(extras)
    return output


def _ledger_totals(
    bundle_root: Path | None,
    state: _State,
) -> dict[str, object]:
    totals: dict[str, object] = {
        "attempts": "unknown",
        "cost_usd_cents": "unknown",
        "by_host": {
            "macos-arm64": {"attempts": "unknown", "cost_usd_cents": "unknown"},
            "linux-arm64": {"attempts": "unknown", "cost_usd_cents": "unknown"},
        },
    }
    if bundle_root is None:
        return totals
    path = bundle_root / "provider" / "ledger.json"
    checked = _safe_file_path(path, state)
    if checked is None:
        return totals
    raw = _read_file(checked, state)
    if raw is None:
        return totals
    try:
        ledger = _parse_ascii_json(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        return totals
    if not isinstance(ledger, Mapping) or not isinstance(ledger.get("attempts"), list):
        return totals

    attempts = ledger["attempts"]
    host_attempts = {host: 0 for host in manifest.HOSTS}
    host_costs = {host: 0 for host in manifest.HOSTS}
    host_unknown_costs: set[str] = set()
    total_cost = 0
    unknown_total_cost = False
    for item in attempts:
        if not isinstance(item, Mapping):
            unknown_total_cost = True
            continue
        host = item.get("host")
        if type(host) is str and host in host_attempts:
            host_attempts[host] += 1
        cost = item.get("cost_cents")
        if type(cost) is int and cost >= 0:
            total_cost += cost
            if type(host) is str and host in host_costs:
                host_costs[host] += cost
        else:
            unknown_total_cost = True
            if type(host) is str and host in host_unknown_costs.union(host_costs):
                host_unknown_costs.add(host)

    totals["attempts"] = len(attempts)
    totals["cost_usd_cents"] = "unknown" if unknown_total_cost else total_cost
    totals["by_host"] = {
        host: {
            "attempts": host_attempts[host],
            "cost_usd_cents": (
                "unknown" if host in host_unknown_costs else host_costs[host]
            ),
        }
        for host in manifest.HOSTS
    }
    return totals


def _load_manifest(
    path_value: str | Path,
    state: _State,
) -> tuple[
    Path | None,
    bytes | None,
    Mapping[str, object] | None,
    str | None,
    str,
    str,
    bool,
]:
    path = _safe_file_path(path_value, state)
    if path is None:
        state.block("manifest_unavailable")
        return None, None, None, None, "unknown", "unknown", False
    raw = _read_file(path, state)
    if raw is None:
        state.block("manifest_unavailable")
        return path, None, None, None, "unknown", "unknown", False
    digest = manifest.manifest_digest(raw)
    try:
        parsed = manifest._parse_manifest(raw)
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add(reason)
        return path, raw, None, digest, "unknown", "unknown", False
    except (TypeError, ValueError, RecursionError):
        state.fail("manifest_malformed")
        return path, raw, None, digest, "unknown", "unknown", False
    if not isinstance(parsed, Mapping) or any(type(key) is not str for key in parsed):
        state.fail("manifest_malformed")
        return path, raw, None, digest, "unknown", "unknown", False
    document = parsed
    manifest_id = "unknown"
    manifest_version = "unknown"
    try:
        validation = manifest.validate_manifest(document)
        manifest_id = validation.manifest_id
        manifest_version = validation.manifest_version
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add(reason)
    freeze_ready = False
    try:
        freeze_validation = manifest.validate_manifest(
            document,
            require_freeze_ready=True,
        )
        freeze_ready = freeze_validation.freeze_ready
    except manifest.ManifestError as error:
        for reason in error.reasons:
            state.add(reason)
    return path, raw, document, digest, manifest_id, manifest_version, freeze_ready


def _primary_verdict_reason(record: _Record | None, key: str, state: _State) -> None:
    if record is None or record.verdict not in {"FAIL", "BLOCKED"}:
        return
    reason = f"primary_verdict_{'failed' if record.verdict == 'FAIL' else 'blocked'}:{key}"
    if record.verdict == "FAIL":
        state.fail(reason)
    else:
        state.block(reason)


def _build_assessment(
    *,
    n3_macos: str | Path,
    n3_linux: str | Path,
    n4: str | Path,
    manifest_path: str | Path,
    run_bundle: str | Path,
    tag_name: str,
    tag_sha: str,
    docs_root: str | Path,
    secret_file: str | Path | None,
) -> tuple[dict[str, object], _State, str]:
    state = _State()
    records: dict[str, _Record | None] = {}
    records["n3-macos-arm64"] = _load_record(
        n3_macos,
        gate="N3-macos-arm64",
        key="n3-macos-arm64",
        state=state,
    )
    records["n3-linux-arm64"] = _load_record(
        n3_linux,
        gate="N3-linux-arm64",
        key="n3-linux-arm64",
        state=state,
    )
    records["n4"] = _load_record(n4, gate="N4", key="n4", state=state)
    macos_record = records["n3-macos-arm64"]
    linux_record = records["n3-linux-arm64"]
    n4_record = records["n4"]

    for key, record in records.items():
        _primary_verdict_reason(record, key, state)

    source_candidates = [
        record.source_sha
        for record in (macos_record, linux_record, n4_record)
        if record is not None and record.source_sha != "unknown"
    ]
    source_sha = (
        n4_record.source_sha
        if n4_record is not None and n4_record.source_sha != "unknown"
        else source_candidates[0] if source_candidates else "unknown"
    )
    if len(set(source_candidates)) > 1:
        state.fail("source_sha_mismatch")

    if not _safe_text(tag_name, limit=128) or TAG_NAME_PATTERN.fullmatch(tag_name) is None:
        state.fail("tag_name_unsafe")
        safe_tag_name = "invalid"
    else:
        safe_tag_name = tag_name
    if type(tag_sha) is not str or _SHA1_PATTERN.fullmatch(tag_sha) is None:
        state.fail("tag_sha_invalid")
        safe_tag_sha = "unknown"
    else:
        safe_tag_sha = tag_sha
    tag_matches_sha = (
        safe_tag_sha == source_sha
        and source_sha != "unknown"
    )
    if source_sha != "unknown" and safe_tag_sha != "unknown" and not tag_matches_sha:
        state.fail("tag_sha_mismatch")

    (
        manifest_file,
        manifest_bytes,
        manifest_document,
        manifest_sha256,
        manifest_id,
        manifest_version,
        manifest_freeze_ready,
    ) = _load_manifest(manifest_path, state)
    if (
        n4_record is not None
        and manifest_sha256 != "unknown"
        and n4_record.manifest_sha256 != manifest_sha256
    ):
        state.fail("n4_manifest_digest_mismatch")

    bundle_root = _safe_bundle_root(run_bundle, state)
    if bundle_root is None:
        state.block("bundle_directory_missing")
    elif n4_record is not None and n4_record.evidence_sums_sha256 != "unknown":
        sums_path = _safe_file_path(
            bundle_root / "SHA256SUMS",
            state,
            missing_reason="input_file_missing",
        )
        if sums_path is not None:
            sums_digest = _hash_file(sums_path, state)
            if (
                sums_digest is not None
                and sums_digest != n4_record.evidence_sums_sha256
            ):
                state.fail("bundle_sums_mismatch")

    collector_verdict = "BLOCKED"
    collector_reasons: tuple[str, ...] = ()
    if (
        manifest_file is not None
        and n4_record is not None
        and n4_record.booking_digest != "unknown"
        and n4_record.preflight_digest != "unknown"
    ):
        try:
            verification = collector.verify_bundle(
                run_bundle,
                manifest_path=manifest_file,
                booking_digest=n4_record.booking_digest,
                preflight_digest=n4_record.preflight_digest,
                marker_file=secret_file,
            )
            collector_verdict = verification.verdict
            collector_reasons = verification.reasons
            for reason in verification.reasons:
                state.add(reason)
        except (OSError, TypeError, ValueError, RecursionError):
            collector_verdict = "FAIL"
            collector_reasons = ("bundle_verification_failed",)
            state.fail("bundle_verification_failed")
    else:
        state.block("bundle_not_ready")

    if secret_file is None:
        leak_check_status = "not leak-checked"
        state.block("secret_scan_not_run")
    elif collector_verdict == "READY_FOR_PRIMARY_REVIEW":
        leak_check_status = "checked"
    else:
        leak_check_status = "failed"

    if manifest_document is not None:
        required_rows, declared_rows = _manifest_rows(manifest_document)
    else:
        required_rows, declared_rows = set(), set()
    matrix_rows = _n4_rows(
        n4_record,
        required_rows,
        declared_rows,
        bundle_root,
        state,
    )

    n4_run_id = n4_record.run_id if n4_record is not None else "unknown"
    if (
        bundle_root is not None
        and n4_record is not None
        and n4_record.source_sha != "unknown"
    ):
        run_path = _safe_file_path(bundle_root / "run.json", state)
        if run_path is not None:
            run_raw = _read_file(run_path, state)
            try:
                run_document = _parse_ascii_json(run_raw) if run_raw is not None else None
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
                run_document = None
                state.fail("bundle_identity_mismatch")
            if not isinstance(run_document, Mapping) or any(
                run_document.get(field_name) != expected
                for field_name, expected in (
                    ("run_id", n4_record.run_id),
                    ("source_sha", n4_record.source_sha),
                    ("manifest_sha256", n4_record.manifest_sha256),
                    ("booking_digest", n4_record.booking_digest),
                    ("preflight_digest", n4_record.preflight_digest),
                )
            ):
                state.fail("bundle_identity_mismatch")

    docs = _doc_checksums(docs_root, state)
    reasons = list(state.reasons)
    tester_ready = not reasons and all(
        record is not None and record.verdict == "PASS"
        for record in records.values()
    )
    index: dict[str, object] = {
        "schema": INDEX_SCHEMA,
        "build_identity": {
            "source_sha": source_sha,
            "tag_name": safe_tag_name,
            "tag_sha": safe_tag_sha,
            "tag_matches_sha": tag_matches_sha,
        },
        "manifest": {
            "sha256": manifest_sha256,
            "id": manifest_id,
            "version": manifest_version,
            "freeze_ready": manifest_freeze_ready,
        },
        "n3": [
            _record_json(macos_record, "N3-macos-arm64", "n3-macos-arm64"),
            _record_json(linux_record, "N3-linux-arm64", "n3-linux-arm64"),
        ],
        "n4": {
            "verdict": n4_record.verdict if n4_record is not None else None,
            "record_status": "present" if n4_record is not None else "missing",
            "run_id": n4_run_id,
            "source_sha": (
                n4_record.source_sha if n4_record is not None else "unknown"
            ),
            "manifest_sha256": (
                n4_record.manifest_sha256 if n4_record is not None else "unknown"
            ),
            "booking_digest": (
                n4_record.booking_digest if n4_record is not None else "unknown"
            ),
            "preflight_digest": (
                n4_record.preflight_digest if n4_record is not None else "unknown"
            ),
            "evidence_sums_sha256": (
                n4_record.evidence_sums_sha256 if n4_record is not None else "unknown"
            ),
            "evidence_path": (
                _bundle_relpath(bundle_root, "")
                if bundle_root is not None
                else "run-bundle/"
            ),
            "bundle_verification": {
                "verdict": collector_verdict,
                "reasons": list(collector_reasons),
            },
            "rows": matrix_rows,
            "provider_totals": _ledger_totals(bundle_root, state),
            "leak_check": leak_check_status,
        },
        "documents": docs,
        "known_limitations": list(KNOWN_LIMITATIONS),
        "recovery_pointer": "docs/network/failure-recovery.md",
        "private_issue_reporting_pointer": "docs/network/private-issue-reporting.md",
        "tester_ready": tester_ready,
        "status": "TESTER_READY" if tester_ready else "INCOMPLETE",
        "reasons": reasons,
    }
    index["tester_ready"] = not state.reasons and tester_ready
    index["status"] = "TESTER_READY" if index["tester_ready"] else "INCOMPLETE"
    index["reasons"] = list(state.reasons)
    return index, state, _render_markdown(index)


def _markdown_cell(value: object) -> str:
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def _markdown_record_cell(record: Mapping[str, object], field_name: str) -> str:
    value = record.get(field_name, "unknown")
    if field_name == "verdict" and value is None:
        value = "not judged"
    return _markdown_cell(value)


def _render_markdown(index: Mapping[str, object]) -> str:
    identity = index.get("build_identity", {})
    manifest_value = index.get("manifest", {})
    n3_values = index.get("n3", [])
    n4_value = index.get("n4", {})
    docs_value = index.get("documents", {})
    if not isinstance(identity, Mapping):
        identity = {}
    if not isinstance(manifest_value, Mapping):
        manifest_value = {}
    if not isinstance(n4_value, Mapping):
        n4_value = {}
    lines = [
        "# N4 release evidence index",
        "",
        f"Status: **{index.get('status', 'INCOMPLETE')}**",
        f"Tester-ready: **{str(index.get('tester_ready') is True).lower()}**",
        "",
        "## Build identity",
        "",
        f"- Tested source SHA: `{identity.get('source_sha', 'unknown')}`",
        f"- Owner-supplied tag: `{identity.get('tag_name', 'unknown')}`",
        f"- Owner-supplied tag SHA: `{identity.get('tag_sha', 'unknown')}`",
        f"- Tag SHA matches tested source: `{str(identity.get('tag_matches_sha') is True).lower()}`",
        f"- Manifest: `{manifest_value.get('id', 'unknown')}` version "
        f"`{manifest_value.get('version', 'unknown')}` "
        f"SHA-256 `{manifest_value.get('sha256', 'unknown')}`",
        "",
        "The owner creates an annotated tag that resolves to the tested SHA. "
        "This tool only compares the supplied tag name/SHA strings; it never "
        "creates or pushes tags.",
        "",
        "## N3 primary judgments",
        "",
        "| Gate | Primary verdict | Record status | Run | Source SHA | Live manifest SHA-256 | Preflight SHA-256 | Evidence sums SHA-256 | Evidence path | Rationale |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if isinstance(n3_values, list):
        for row in n3_values:
            if not isinstance(row, Mapping):
                continue
            lines.append(
                "| "
                + " | ".join(
                    _markdown_record_cell(row, field_name)
                    for field_name in (
                        "gate",
                        "verdict",
                        "record_status",
                        "run_id",
                        "source_sha",
                        "manifest_sha256",
                        "preflight_digest",
                        "evidence_sums_sha256",
                        "evidence_path",
                        "rationale_ref",
                    )
                )
                + " |"
            )
    lines.extend(
        [
            "",
            "N3 evidence is expected under "
            "`tmp/router-rollout/v2-network/n3/<run-id>/`. This index checks "
            "the N3 record digests but does not re-verify those N3 evidence directories.",
            "",
            "## N4 judgment and matrix",
            "",
            f"- Primary N4 verdict: `{n4_value.get('verdict') or 'not judged'}`",
            f"- Primary record status: `{n4_value.get('record_status', 'missing')}`",
            f"- Run: `{n4_value.get('run_id', 'unknown')}`",
            f"- Tested source SHA: `{n4_value.get('source_sha', 'unknown')}`",
            f"- Manifest SHA-256: `{n4_value.get('manifest_sha256', 'unknown')}`",
            f"- Booking digest: `{n4_value.get('booking_digest', 'unknown')}`",
            f"- Preflight digest: `{n4_value.get('preflight_digest', 'unknown')}`",
            f"- Evidence sums SHA-256: `{n4_value.get('evidence_sums_sha256', 'unknown')}`",
            f"- Bundle evidence: `{n4_value.get('evidence_path', 'run-bundle/')}`",
            f"- Bundle verifier: `{n4_value.get('bundle_verification', {}).get('verdict', 'BLOCKED') if isinstance(n4_value.get('bundle_verification'), Mapping) else 'BLOCKED'}`",
            f"- Leak check: `{n4_value.get('leak_check', 'not leak-checked')}`",
            "",
            "| Cell | Scenario | Party shape | Primary verdict | Evidence path | Present | Row note |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    matrix_rows = n4_value.get("rows", [])
    if isinstance(matrix_rows, list):
        for row in matrix_rows:
            if not isinstance(row, Mapping):
                continue
            lines.append(
                "| "
                + " | ".join(
                    _markdown_cell(row.get(field_name, "unknown"))
                    for field_name in (
                        "cell",
                        "scenario",
                        "party_shape",
                        "verdict",
                        "evidence_path",
                        "evidence_present",
                        "reason",
                    )
                )
                + " |"
            )
    totals = n4_value.get("provider_totals", {})
    if not isinstance(totals, Mapping):
        totals = {}
    lines.extend(
        [
            "",
            "## Provider and cost totals",
            "",
            "- Attempts: `{}`".format(totals.get("attempts", "unknown")),
            "- Cost (USD cents): `{}`".format(totals.get("cost_usd_cents", "unknown")),
        ]
    )
    by_host = totals.get("by_host", {})
    if isinstance(by_host, Mapping):
        for host in manifest.HOSTS:
            host_totals = by_host.get(host, {})
            if not isinstance(host_totals, Mapping):
                host_totals = {}
            lines.append(
                "- {}: {} attempts; {} USD cents".format(
                    host,
                    host_totals.get("attempts", "unknown"),
                    host_totals.get("cost_usd_cents", "unknown"),
                )
            )
    lines.extend(
        [
            "",
            "Totals are summarized from the sealed bundle ledger; any recorded "
            "`unknown` cost remains `unknown`.",
            "",
            "## Tester handoff documents",
            "",
            "| Document | SHA-256 | Status |",
            "| --- | --- | --- |",
        ]
    )
    if isinstance(docs_value, Mapping):
        for name in REQUIRED_DOCS:
            item = docs_value.get(name, {})
            if not isinstance(item, Mapping):
                item = {}
            lines.append(
                f"| [`{name}`](docs/network/{name}) | "
                f"`{item.get('sha256', 'unknown')}` | `{item.get('status', 'missing')}` |"
            )
    lines.extend(
        [
            "",
            "The packaging-owned documents are maintained by the "
            "`v2-network-packaging-release` change. The index is INCOMPLETE "
            "until those files exist and their checksums are recorded; owners "
            "remain responsible for review.",
            "",
            "## Known limitations",
            "",
        ]
    )
    for limitation in KNOWN_LIMITATIONS:
        lines.append(f"- {limitation}")
    lines.extend(
        [
            "",
            "Recovery guidance: [`failure-recovery.md`](docs/network/failure-recovery.md).",
            "Private issue reporting: [`private-issue-reporting.md`](docs/network/private-issue-reporting.md).",
            "",
            "## Missing or failing reasons",
            "",
        ]
    )
    reasons = index.get("reasons", [])
    if isinstance(reasons, list) and reasons:
        lines.extend(f"- `{reason}`" for reason in reasons)
    else:
        lines.append("- None.")
    lines.append("")
    return "\n".join(lines)


def build_release_index(
    *,
    n3_macos: str | Path,
    n3_linux: str | Path,
    n4: str | Path,
    manifest_path: str | Path,
    run_bundle: str | Path,
    tag_name: str,
    tag_sha: str,
    docs_root: str | Path,
    secret_file: str | Path | None = None,
) -> dict[str, object]:
    """Return the deterministic index document without writing judgment records."""

    index, _state, _markdown = _build_assessment(
        n3_macos=n3_macos,
        n3_linux=n3_linux,
        n4=n4,
        manifest_path=manifest_path,
        run_bundle=run_bundle,
        tag_name=tag_name,
        tag_sha=tag_sha,
        docs_root=docs_root,
        secret_file=secret_file,
    )
    return index


def _safe_output_directory(value: str | Path, state: _State) -> tuple[Path | None, bool]:
    absolute = _absolute_path(value)
    root = REPOSITORY_ROOT.resolve(strict=True)
    if absolute is None or absolute == root or not _is_within(root, absolute):
        state.fail("out_dir_invalid")
        return None, False
    relative = absolute.relative_to(root)
    current = root
    parts = relative.parts
    for index, part in enumerate(parts):
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if index != len(parts) - 1:
                state.fail("out_dir_invalid")
                return None, False
            try:
                current.mkdir(mode=0o700)
            except OSError:
                state.fail("out_dir_invalid")
                return None, False
            return current, True
        except OSError:
            state.fail("out_dir_invalid")
            return None, False
        if stat.S_ISLNK(metadata.st_mode):
            state.fail("out_dir_invalid")
            return None, False
        if index != len(parts) - 1 and not stat.S_ISDIR(metadata.st_mode):
            state.fail("out_dir_invalid")
            return None, False
        if index == len(parts) - 1 and not stat.S_ISDIR(metadata.st_mode):
            state.fail("out_dir_invalid")
            return None, False
    if not _existing_path_is_lexically_safe(current):
        state.fail("out_dir_invalid")
        return None, False
    try:
        if next(current.iterdir(), None) is not None:
            state.fail("out_dir_not_empty")
            return None, False
    except OSError:
        state.fail("out_dir_invalid")
        return None, False
    return current, False


def _atomic_write_index(
    out_dir: Path,
    index: Mapping[str, object],
    markdown: str,
) -> None:
    json_bytes = (
        json.dumps(index, sort_keys=True, ensure_ascii=True, indent=2) + "\n"
    ).encode("ascii")
    markdown_bytes = markdown.encode("ascii")
    temporary_paths: list[Path] = []
    published_paths: list[Path] = []
    try:
        for filename, content in (
            ("release-index.json", json_bytes),
            ("release-index.md", markdown_bytes),
        ):
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".release-index-",
                dir=out_dir,
            )
            temporary_path = Path(temporary_name)
            temporary_paths.append(temporary_path)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            target = out_dir / filename
            if target.exists() or target.is_symlink():
                raise OSError("output appeared during write")
            os.link(temporary_path, target)
            published_paths.append(target)
            temporary_path.unlink()
        directory_fd = os.open(out_dir, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as error:
        for path in (*published_paths, *temporary_paths):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass
        raise ReleaseIndexError("write_failed") from error


def _read_index_pair(
    index_value: str | Path,
    state: _State,
) -> tuple[Path | None, bytes | None, bytes | None]:
    index_path = _safe_file_path(index_value, state, missing_reason="index_missing")
    if index_path is None:
        return None, None, None
    try:
        index_path.relative_to(REPOSITORY_ROOT)
    except ValueError:
        state.fail("index_invalid")
        return None, None, None
    if index_path.name != "release-index.json":
        state.fail("index_invalid")
        return None, None, None
    markdown_path = index_path.with_name("release-index.md")
    markdown_path = _safe_file_path(
        markdown_path,
        state,
        missing_reason="index_missing",
    )
    if markdown_path is None:
        return index_path, _read_file(index_path, state), None
    return (
        index_path,
        _read_file(index_path, state),
        _read_file(markdown_path, state, max_bytes=4 * 1024 * 1024),
    )


def verify_release_index(
    *,
    index_path: str | Path,
    n3_macos: str | Path,
    n3_linux: str | Path,
    n4: str | Path,
    manifest_path: str | Path,
    run_bundle: str | Path,
    tag_name: str,
    tag_sha: str,
    docs_root: str | Path,
    secret_file: str | Path | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Recompute all bound inputs and compare both generated index files."""

    state = _State()
    saved_path, saved_json, saved_markdown = _read_index_pair(index_path, state)
    expected_index, assessment, expected_markdown = _build_assessment(
        n3_macos=n3_macos,
        n3_linux=n3_linux,
        n4=n4,
        manifest_path=manifest_path,
        run_bundle=run_bundle,
        tag_name=tag_name,
        tag_sha=tag_sha,
        docs_root=docs_root,
        secret_file=secret_file,
    )
    if saved_path is None or saved_json is None or saved_markdown is None:
        status = "FAIL" if state.failures else "BLOCKED"
        return status, tuple(sorted(state.failures | state.blockers))
    try:
        actual_index = _parse_ascii_json(saved_json)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        state.fail("index_invalid")
        actual_index = None
    expected_json = (
        json.dumps(expected_index, sort_keys=True, ensure_ascii=True, indent=2) + "\n"
    ).encode("ascii")
    if actual_index != expected_index or saved_json != expected_json or saved_markdown.decode("ascii") != expected_markdown:
        state.fail("index_drift")
    state.failures.update(assessment.failures)
    state.blockers.update(assessment.blockers)
    if state.failures:
        return "FAIL", state.reasons
    if state.blockers:
        return "BLOCKED", state.reasons
    return "OK", ()


class _QuietArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        raise ValueError("usage_error")


def _add_evidence_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--n3-macos", required=True)
    parser.add_argument("--n3-linux", required=True)
    parser.add_argument("--n4", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--run-bundle", required=True)
    parser.add_argument("--tag-name", required=True)
    parser.add_argument("--tag-sha", required=True)
    parser.add_argument("--docs-root", required=True)
    parser.add_argument("--secret-file")


def _build_parser() -> argparse.ArgumentParser:
    parser = _QuietArgumentParser(
        description="Build or verify a primary-judged N4 release index."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build")
    _add_evidence_arguments(build_parser)
    build_parser.add_argument("--out-dir", required=True)
    verify_parser = commands.add_parser("verify")
    _add_evidence_arguments(verify_parser)
    verify_parser.add_argument("--index", required=True)
    return parser


def _emit(status: str, reasons: tuple[str, ...]) -> None:
    print(status)
    for reason in reasons:
        print(reason)


def main(argv: list[str] | None = None) -> int:
    try:
        arguments = _build_parser().parse_args(argv)
    except ValueError:
        _emit("BLOCKED", ("usage_error",))
        return 1

    common = {
        "n3_macos": arguments.n3_macos,
        "n3_linux": arguments.n3_linux,
        "n4": arguments.n4,
        "manifest_path": arguments.manifest,
        "run_bundle": arguments.run_bundle,
        "tag_name": arguments.tag_name,
        "tag_sha": arguments.tag_sha,
        "docs_root": arguments.docs_root,
        "secret_file": arguments.secret_file,
    }
    if arguments.command == "build":
        index, state, markdown = _build_assessment(**common)
        output_state = _State()
        out_dir, created = _safe_output_directory(arguments.out_dir, output_state)
        if out_dir is None:
            _emit("INCOMPLETE", output_state.reasons)
            return 1
        try:
            _atomic_write_index(out_dir, index, markdown)
        except ReleaseIndexError as error:
            if created:
                try:
                    out_dir.rmdir()
                except OSError:
                    pass
            _emit("INCOMPLETE", (error.reason,))
            return 1
        _emit(str(index["status"]), state.reasons)
        return 0

    status, reasons = verify_release_index(
        index_path=arguments.index,
        **common,
    )
    _emit(status, reasons)
    return 0 if status == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
