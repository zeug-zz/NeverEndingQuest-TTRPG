# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Narrow N4 wrappers over the N3 evidence and leak-scanning helpers."""

from __future__ import annotations

import os
from pathlib import Path

from scripts.n3_linux_leg import evidence_tools, leak_check


_N3_REASON_MAP = {
    "checksums_invalid": "checksums_invalid",
    "checksums_exist": "run_bundle_sealed",
    "checksums_write_failed": "run_bundle_seal_failed",
    "evidence_directory_unsafe": "bundle_directory_unsafe",
    "evidence_file_missing": "bundle_file_missing",
    "evidence_file_unsafe": "bundle_file_unsafe",
    "evidence_filename_invalid": "bundle_filename_invalid",
    "empty_scan": "bundle_scan_empty",
    "needle_found": "bundle_marker_found",
    "scan_changed": "bundle_changed",
    "scan_io_error": "bundle_scan_failed",
    "scan_target_missing": "bundle_directory_missing",
    "secret_file_invalid": "marker_file_invalid",
    "unsafe_entry": "bundle_file_unsafe",
}
_LOCAL_REASONS = frozenset(
    {"checksums_missing", "run_bundle_sealed", "run_bundle_seal_failed"}
)


class EvidenceApiError(ValueError):
    """A translated N3 failure containing only closed N4 reason codes."""

    def __init__(self, reason: str, *, reasons: tuple[str, ...] | None = None) -> None:
        codes = tuple(sorted(set(reasons or (reason,))))
        allowed = set(_N3_REASON_MAP.values()) | _LOCAL_REASONS
        if reason not in codes or any(code not in allowed for code in codes):
            raise ValueError("EvidenceApiError requires translated closed reasons")
        self.reason = reason
        self.reasons = codes
        super().__init__(self.reason)


def _translated(reason: str) -> str:
    return _N3_REASON_MAP.get(reason, "bundle_scan_failed")


def _translate_failure(error: evidence_tools._Failure) -> EvidenceApiError:
    reason = _translated(error.reason)
    return EvidenceApiError(reason)


def verify_checksums(directory: str | Path) -> None:
    """Verify N3 SHA256SUMS coverage and content for a bundle directory."""

    root = Path(directory)
    try:
        (root / "SHA256SUMS").lstat()
    except FileNotFoundError:
        raise EvidenceApiError("checksums_missing") from None
    except OSError:
        raise EvidenceApiError("bundle_directory_unsafe") from None
    try:
        evidence_tools._verify_sums(root)
    except evidence_tools._Failure as error:
        if error.reason == "evidence_file_missing":
            raise EvidenceApiError("checksums_missing") from None
        raise _translate_failure(error) from None


def write_sums(directory: str | Path) -> None:
    """Write N3's two-space, LF-terminated SHA256SUMS for a run bundle."""

    try:
        evidence_tools.write_top_level_sums(Path(directory))
    except evidence_tools._Failure as error:
        raise _translate_failure(error) from None


def safe_regular_file(path: str | Path) -> os.stat_result:
    """Return N3-validated metadata for a non-symlink regular file."""

    try:
        return evidence_tools._safe_regular(Path(path))
    except evidence_tools._Failure as error:
        raise _translate_failure(error) from None


def hash_regular_file(path: str | Path) -> str:
    """Hash one N3-validated regular file with N3 race checks."""

    try:
        return evidence_tools._hash_regular_file(Path(path))
    except evidence_tools._Failure as error:
        raise _translate_failure(error) from None


def scan_for_marker(root: str | Path, marker_file: str | Path) -> None:
    """Fail closed if N3's streaming scanner finds a marker or scan error."""

    try:
        report, status, _needles = leak_check.run_check(
            str(marker_file), [str(root)]
        )
    except (OSError, TypeError, ValueError):
        raise EvidenceApiError("bundle_scan_failed") from None

    raw_reasons = report.get("closed_reasons")
    if not isinstance(raw_reasons, list) or any(
        type(reason) is not str for reason in raw_reasons
    ):
        raise EvidenceApiError("bundle_scan_failed")

    translated = tuple(sorted({_translated(reason) for reason in raw_reasons}))
    if translated:
        raise EvidenceApiError(translated[0], reasons=translated)
    if status != 0:
        raise EvidenceApiError("bundle_scan_failed")
