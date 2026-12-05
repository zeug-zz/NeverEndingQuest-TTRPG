# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Private runner inputs and host/container handoff records for N3 Linux."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import time
from pathlib import Path
from typing import Any


OD6_PREFLIGHT_MANIFEST_SHA256 = (
    "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
)
_RUN_ID = re.compile(r"n3-[a-z0-9][a-z0-9-]{0,36}\Z")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_BOOKING_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_SECRET_MIN_BYTES = 16
_SECRET_MAX_BYTES = 512
_MAX_SIGNAL_BYTES = 4096
_MAX_INSPECT_BYTES = 4 * 1024 * 1024
_MAX_COPY_BYTES = 32 * 1024 * 1024
_MAX_PREFLIGHT_BYTES = 32 * 1024 * 1024
_OD6_ROWS = (
    (
        "sharing-off-local-play",
        "Sharing stays off while the isolated local host remains available.",
    ),
    (
        "identity-bootstrap-once",
        "Facilitator-confirmed identity initialization is performed once per profile.",
    ),
    (
        "start-authenticated-entry",
        "An explicit start reaches ready and the local player security boundary accepts a session.",
    ),
    (
        "duplicate-start-idempotent",
        "A duplicate start keeps the generation and owned resource counts unchanged.",
    ),
    (
        "relay-loss-bounded-recovery",
        "A stubbed relay loss withdraws the invitation and recovers within one bounded recovery action.",
    ),
    (
        "credential-rotation-revocation",
        "Credential rotation invalidates old sessions before readiness is rebound.",
    ),
    (
        "explicit-stop",
        "Explicit stop clears the origin and stops only the fixture-owned listener and companion.",
    ),
    (
        "route-session-revocation",
        "Access revocation removes the owned route and invalidates active player sessions.",
    ),
    (
        "host-exit-restart-sharing-off",
        "A restarted host does not implicitly restart sharing or revive the prior generation.",
    ),
    (
        "clean-teardown",
        "Lifecycle resources are absent before the host harness and live-window lock are released.",
    ),
)
_OD6_ROW_IDS = tuple(row_id for row_id, _expected in _OD6_ROWS)
_OD6_CAPS = {
    "max_rows": 10,
    "max_attempts": 10,
    "max_attempts_per_row": 1,
    "max_row_seconds": 300,
    "max_run_seconds": 3600,
    "automatic_retries": 0,
    "provider_attempts": 0,
    "relay_connections": 0,
}
_PHASES = {
    "prebooking-ready",
    "prebooking-approved",
    "network-ready",
    "network-attached",
}


class ProtocolError(ValueError):
    """A bounded runner protocol or private input validation failure."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(value)


def _validate_ids(run_id: str, sha: str, booking_id: str | None) -> None:
    if _RUN_ID.fullmatch(run_id) is None or _SHA.fullmatch(sha) is None:
        raise ProtocolError("signal_identity_invalid")
    if booking_id is not None and _BOOKING_ID.fullmatch(booking_id) is None:
        raise ProtocolError("signal_booking_invalid")


def signal_record(
    phase: str,
    run_id: str,
    sha: str,
    booking_id: str | None = None,
    preflight_report_sha256: str | None = None,
) -> dict[str, Any]:
    _validate_ids(run_id, sha, booking_id)
    if phase not in _PHASES:
        raise ProtocolError("signal_phase_invalid")
    record: dict[str, Any] = {"phase": phase, "run_id": run_id, "sha": sha}
    if phase == "prebooking-ready":
        if (
            booking_id is not None
            or not isinstance(preflight_report_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", preflight_report_sha256) is None
        ):
            raise ProtocolError("signal_preflight_invalid")
        record.update(
            {
                "preflight_manifest_sha256": OD6_PREFLIGHT_MANIFEST_SHA256,
                "preflight_report_sha256": preflight_report_sha256,
                "preflight_verdict": "READY_FOR_PRIMARY_REVIEW",
                "infrastructure_failures": [],
                "is_gate_pass": False,
                "leak_check": "PASS",
            }
        )
    elif phase == "prebooking-approved":
        if (
            booking_id is not None
            or not isinstance(preflight_report_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", preflight_report_sha256) is None
        ):
            raise ProtocolError("signal_preflight_invalid")
        record.update(
            {
                "preflight_manifest_sha256": OD6_PREFLIGHT_MANIFEST_SHA256,
                "preflight_report_sha256": preflight_report_sha256,
                "host_leak_check": "PASS",
                "live_lock_absent": True,
            }
        )
    elif phase == "network-ready":
        if booking_id is None or preflight_report_sha256 is not None:
            raise ProtocolError("signal_booking_invalid")
        record.update(
            {
                "booking_id": booking_id,
                "preflight_manifest_sha256": OD6_PREFLIGHT_MANIFEST_SHA256,
                "lock_verified": True,
            }
        )
    else:
        if booking_id is None or preflight_report_sha256 is not None:
            raise ProtocolError("signal_booking_invalid")
        record.update(
            {
                "booking_id": booking_id,
                "network": "bridge",
                "published_ports": False,
            }
        )
    return record


def _private_directory(path: Path) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError:
        raise ProtocolError("signal_directory_invalid") from None
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ProtocolError("signal_directory_invalid")
    return info


def write_signal(
    out_dir: Path,
    phase: str,
    run_id: str,
    sha: str,
    booking_id: str | None = None,
    preflight_report: Path | None = None,
) -> Path:
    _private_directory(out_dir)
    report_sha256 = (
        verify_preflight_report(preflight_report, run_id, sha)
        if preflight_report is not None
        else None
    )
    record = signal_record(phase, run_id, sha, booking_id, report_sha256)
    target = out_dir / (phase + ".json")
    descriptor: int | None = None
    try:
        descriptor = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(
                (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
                .encode("ascii")
            )
            stream.flush()
            os.fsync(stream.fileno())
        return target
    except FileExistsError:
        raise ProtocolError("signal_already_exists") from None
    except (OSError, UnicodeError, TypeError, ValueError):
        raise ProtocolError("signal_write_failed") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _read_private_file(path: Path, max_bytes: int) -> bytes:
    try:
        before = path.lstat()
        if (
            stat.S_ISLNK(before.st_mode)
            or not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_size > max_bytes
        ):
            raise ProtocolError("private_file_invalid")
        descriptor = os.open(
            path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_uid != os.getuid()
                or stat.S_IMODE(opened.st_mode) != 0o600
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or opened.st_size != before.st_size
                or opened.st_mtime_ns != before.st_mtime_ns
                or opened.st_ctime_ns != before.st_ctime_ns
            ):
                raise ProtocolError("private_file_invalid")
            data = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
        current = path.lstat()
        if (
            len(data) != before.st_size
            or len(data) > max_bytes
            or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
            or after.st_mtime_ns != opened.st_mtime_ns
            or after.st_ctime_ns != opened.st_ctime_ns
            or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
            or not stat.S_ISREG(current.st_mode)
            or current.st_uid != os.getuid()
            or stat.S_IMODE(current.st_mode) != 0o600
            or current.st_size != after.st_size
            or current.st_mtime_ns != after.st_mtime_ns
            or current.st_ctime_ns != after.st_ctime_ns
        ):
            raise ProtocolError("private_file_invalid")
        return data
    except ProtocolError:
        raise
    except (OSError, TypeError, ValueError):
        raise ProtocolError("private_file_invalid") from None


def verify_signal(
    out_dir: Path,
    phase: str,
    run_id: str,
    sha: str,
    booking_id: str | None = None,
    preflight_report: Path | None = None,
) -> bool:
    _private_directory(out_dir)
    report_sha256 = (
        verify_preflight_report(preflight_report, run_id, sha)
        if preflight_report is not None
        else None
    )
    expected = signal_record(phase, run_id, sha, booking_id, report_sha256)
    data = _read_private_file(out_dir / (phase + ".json"), _MAX_SIGNAL_BYTES)
    expected_bytes = (
        json.dumps(expected, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("ascii")
    if data != expected_bytes:
        raise ProtocolError("signal_mismatch")
    return True


def copy_private_file(source: Path, destination: Path) -> Path:
    data = _read_private_file(source, _MAX_COPY_BYTES)
    _private_directory(destination.parent)
    descriptor: int | None = None
    try:
        descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        return destination
    except FileExistsError:
        raise ProtocolError("private_copy_destination_exists") from None
    except OSError:
        raise ProtocolError("private_copy_failed") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def wait_for_signal(
    out_dir: Path,
    phase: str,
    run_id: str,
    sha: str,
    booking_id: str | None,
    timeout_seconds: int,
    preflight_report: Path | None = None,
) -> bool:
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 3600:
        raise ProtocolError("signal_timeout_invalid")
    _private_directory(out_dir)
    deadline = time.monotonic() + timeout_seconds
    signal_path = out_dir / (phase + ".json")
    while time.monotonic() < deadline:
        if signal_path.exists() or signal_path.is_symlink():
            return verify_signal(
                out_dir, phase, run_id, sha, booking_id, preflight_report
            )
        time.sleep(0.1)
    raise ProtocolError("signal_timeout")


def verify_preflight_report(path: Path | None, run_id: str, sha: str) -> str:
    if path is None:
        raise ProtocolError("preflight_report_invalid")
    _validate_ids(run_id, sha, None)
    raw = _read_private_file(path, _MAX_PREFLIGHT_BYTES)
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
        raise ProtocolError("preflight_report_invalid") from None
    identity = document.get("identity") if isinstance(document, dict) else None
    invocation = document.get("invocation") if isinstance(document, dict) else None
    manifest = document.get("manifest") if isinstance(document, dict) else None
    rows = document.get("rows") if isinstance(document, dict) else None
    teardown = document.get("teardown") if isinstance(document, dict) else None
    fault_checks = document.get("fault_checks") if isinstance(document, dict) else None
    invocation_command = (
        invocation.get("command") if isinstance(invocation, dict) else None
    )
    row_records_valid = isinstance(rows, list) and len(rows) == len(_OD6_ROWS)
    row_elapsed_total = 0.0
    if row_records_valid:
        for (expected_row_id, expected_text), record in zip(_OD6_ROWS, rows):
            elapsed = record.get("elapsed_seconds") if isinstance(record, dict) else None
            try:
                elapsed_seconds = float(elapsed)
            except (OverflowError, TypeError, ValueError):
                elapsed_seconds = math.inf
            if (
                not isinstance(record, dict)
                or set(record)
                != {"row_id", "expected", "observed", "elapsed_seconds", "verdict"}
                or record.get("row_id") != expected_row_id
                or record.get("expected") != expected_text
                or not isinstance(record.get("observed"), dict)
                or record["observed"].get("ok") is not True
                or record.get("verdict") != "PASS"
                or type(elapsed) not in {int, float}
                or not math.isfinite(elapsed_seconds)
                or not 0 <= elapsed_seconds <= _OD6_CAPS["max_row_seconds"]
            ):
                row_records_valid = False
                break
            row_elapsed_total += elapsed_seconds
    expected_fault_checks = {
        "missing_row_fail_fast",
        "attempt_cap_fail_fast",
        "time_cap_fail_fast",
        "teardown_failure_retains_lock",
    }
    expected_fault_results = {
        "missing_row_fail_fast": (
            "BLOCKED before row dispatch",
            "BLOCKED",
        ),
        "attempt_cap_fail_fast": (
            "stop before attempt 10",
            "stopped at attempt 9",
        ),
        "time_cap_fail_fast": (
            "stop after run cap and block remaining rows",
            "remaining rows BLOCKED",
        ),
        "teardown_failure_retains_lock": (
            "do not release lock while ports are occupied or unknown",
            "retained",
        ),
    }
    command_expected = [
        "/work/repo/.venv/bin/python",
        "scripts/n3_lifecycle_gate.py",
        "preflight",
        "--run-id",
        run_id,
        "--sha",
        sha,
    ]
    try:
        elapsed_total = float(document.get("elapsed_seconds"))
    except (AttributeError, OverflowError, TypeError, ValueError):
        elapsed_total = math.inf
    if (
        not isinstance(document, dict)
        or document.get("schema_version") != 1
        or document.get("gate") != "N3-provider-free-preflight"
        or document.get("run_id") != run_id
        or document.get("preflight_mode") != "provider-free"
        or document.get("preflight_verdict") != "READY_FOR_PRIMARY_REVIEW"
        or document.get("gate_verdict") != "PENDING"
        or document.get("is_gate_pass") is not False
        or document.get("infrastructure_failures") != []
        or document.get("semantic_failures") != []
        or document.get("row_coverage_complete") is not True
        or type(document.get("attempts")) is not int
        or document.get("attempts") != len(_OD6_ROWS)
        or type(document.get("elapsed_seconds")) not in {int, float}
        or not math.isfinite(elapsed_total)
        or not 0 <= elapsed_total <= _OD6_CAPS["max_run_seconds"]
        or row_elapsed_total > _OD6_CAPS["max_run_seconds"]
        or document.get("caps_match_manifest") is not True
        or document.get("effective_caps") != _OD6_CAPS
        or document.get("ports") != {"host": 8360, "player": 8370}
        or not isinstance(identity, dict)
        or identity.get("git_sha") != sha
        or identity.get("worktree") != "clean"
        or identity.get("platform") != "linux-arm64"
        or any(
            not isinstance(identity.get(field_name), str)
            or re.fullmatch(r"[0-9a-f]{64}", identity[field_name]) is None
            for field_name in (
                "source_files_sha256",
                "dependency_lock_sha256",
                "route_contract_sha256",
                "identity_freeze_sha256",
            )
        )
        or not isinstance(invocation, dict)
        or invocation.get("command") != command_expected
        or invocation.get("expected_sha") != sha
        or invocation.get("cwd") != "/work/repo"
        or invocation.get("pythonpath") != "."
        or invocation.get("python_dont_write_bytecode") != "1"
        or not isinstance(invocation_command, list)
        or not isinstance(manifest, dict)
        or manifest.get("sha256") != OD6_PREFLIGHT_MANIFEST_SHA256
        or manifest.get("row_ids") != list(_OD6_ROW_IDS)
        or manifest.get("frozen_caps") != _OD6_CAPS
        or manifest.get("approved_platforms") != ["darwin-arm64", "linux-arm64"]
        or not row_records_valid
        or not isinstance(teardown, dict)
        or teardown.get("complete") is not True
        or any(
            teardown.get(field_name) is not True
            for field_name in (
                "service_stopped",
                "host_stopped",
                "capture_copy_removed",
                "ports_free",
                "lock_released",
            )
        )
        or not isinstance(fault_checks, dict)
        or set(fault_checks) != expected_fault_checks
        or any(
            not isinstance(fault_checks.get(check_name), dict)
            or set(fault_checks[check_name]) != {"expected", "observed", "passed"}
            or fault_checks[check_name].get("expected") != expected_values[0]
            or fault_checks[check_name].get("observed") != expected_values[1]
            or fault_checks[check_name].get("passed") is not True
            for check_name, expected_values in expected_fault_results.items()
        )
        or any(
            type(document.get(field_name)) is not int
            or document.get(field_name) != 0
            for field_name in (
                "providers_called",
                "relay_connections",
                "provider_attempt_budget_used",
                "relay_attempt_budget_used",
            )
        )
        or ("head" in document and document.get("head") != sha)
    ):
        raise ProtocolError("preflight_report_invalid")
    return hashlib.sha256(raw).hexdigest()


def stage_secret(source: Path, destination: Path) -> Path:
    try:
        source_before = source.lstat()
        if (
            stat.S_ISLNK(source_before.st_mode)
            or not stat.S_ISREG(source_before.st_mode)
            or source_before.st_uid != os.getuid()
            or stat.S_IMODE(source_before.st_mode) != 0o600
            or not _SECRET_MIN_BYTES <= source_before.st_size <= _SECRET_MAX_BYTES
        ):
            raise ProtocolError("secret_file_invalid")
        parent = destination.parent
        parent_info = _private_directory(parent)
        del parent_info
        descriptor = os.open(
            source, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_uid != os.getuid()
                or stat.S_IMODE(opened.st_mode) != 0o600
                or (opened.st_dev, opened.st_ino)
                != (source_before.st_dev, source_before.st_ino)
                or opened.st_size != source_before.st_size
            ):
                raise ProtocolError("secret_file_invalid")
            value = stream.read(_SECRET_MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
        if (
            len(value) != source_before.st_size
            or not _SECRET_MIN_BYTES <= len(value) <= _SECRET_MAX_BYTES
            or any(byte < 33 or byte > 126 for byte in value)
            or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
            or after.st_mtime_ns != opened.st_mtime_ns
            or after.st_ctime_ns != opened.st_ctime_ns
        ):
            raise ProtocolError("secret_file_invalid")
        out_fd = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(out_fd, "wb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
        return destination
    except ProtocolError:
        raise
    except FileExistsError:
        raise ProtocolError("secret_destination_exists") from None
    except (OSError, TypeError, ValueError):
        raise ProtocolError("secret_file_invalid") from None


def _run_network_names(run_id: str) -> tuple[str, str]:
    if _RUN_ID.fullmatch(run_id) is None:
        raise ProtocolError("network_identity_invalid")
    return "neq-n3-" + run_id + "-offline", "neq-n3-" + run_id + "-online"


def verify_run_network_inspect(
    path: Path, run_id: str, role: str, expected_id: str
) -> bool:
    if role not in {"offline", "online"}:
        raise ProtocolError("network_identity_invalid")
    offline_name, online_name = _run_network_names(run_id)
    expected_name = offline_name if role == "offline" else online_name
    if re.fullmatch(r"[0-9a-f]{64}", expected_id) is None:
        raise ProtocolError("network_identity_invalid")
    data = _read_private_file(path, _MAX_INSPECT_BYTES)
    try:
        documents = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
        raise ProtocolError("network_inspect_invalid") from None
    if not isinstance(documents, list) or len(documents) != 1:
        raise ProtocolError("network_inspect_invalid")
    document = documents[0]
    labels = document.get("Labels") if isinstance(document, dict) else None
    internal = role == "offline"
    if (
        not isinstance(document, dict)
        or document.get("Id") != expected_id
        or document.get("Name") != expected_name
        or document.get("Driver") != "bridge"
        or document.get("Scope") != "local"
        or document.get("Internal") is not internal
        or not isinstance(labels, dict)
        or labels
        != {"neq.n3.run": run_id, "neq.n3.role": role}
        or document.get("Containers") != {}
    ):
        raise ProtocolError("network_attachment_invalid")
    return True


def verify_network_inspect(
    path: Path,
    phase: str,
    run_id: str | None = None,
    offline_id: str | None = None,
    online_id: str | None = None,
) -> bool:
    data = _read_private_file(path, _MAX_INSPECT_BYTES)
    try:
        documents = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
        raise ProtocolError("network_inspect_invalid") from None
    if not isinstance(documents, list) or len(documents) != 1:
        raise ProtocolError("network_inspect_invalid")
    document = documents[0]
    if not isinstance(document, dict):
        raise ProtocolError("network_inspect_invalid")
    host_config = document.get("HostConfig")
    network_settings = document.get("NetworkSettings")
    if not isinstance(host_config, dict) or not isinstance(network_settings, dict):
        raise ProtocolError("network_inspect_invalid")
    mode = host_config.get("NetworkMode")
    networks = network_settings.get("Networks")
    bindings = host_config.get("PortBindings")
    published_ports = network_settings.get("Ports")
    state = document.get("State")
    paused = state.get("Paused") if isinstance(state, dict) else None
    if phase == "rehearse-none":
        expected_networks = {"none": None}
        valid_mode = mode == "none"
        valid_paused = paused is False
    else:
        if phase not in {"initial", "connected", "online-only"} or run_id is None:
            raise ProtocolError("network_identity_invalid")
        offline_name, online_name = _run_network_names(run_id)
        if (
            re.fullmatch(r"[0-9a-f]{64}", offline_id or "") is None
            or re.fullmatch(r"[0-9a-f]{64}", online_id or "") is None
        ):
            raise ProtocolError("network_identity_invalid")
        if phase == "initial":
            expected_networks = {offline_name: offline_id}
            valid_mode = mode == offline_name
            valid_paused = paused is False
        elif phase == "connected":
            expected_networks = {
                offline_name: offline_id,
                online_name: online_id,
            }
            valid_mode = mode in {offline_name, online_name}
            valid_paused = paused is True
        else:
            expected_networks = {online_name: online_id}
            valid_mode = mode in {offline_name, online_name}
            valid_paused = paused is True
    if (
        not valid_mode
        or not isinstance(networks, dict)
        or set(networks) != set(expected_networks)
        or any(
            not isinstance(networks.get(name), dict)
            or (
                expected_id is not None
                and networks[name].get("NetworkID") != expected_id
            )
            for name, expected_id in expected_networks.items()
        )
        or bindings not in (None, {})
        or host_config.get("PublishAllPorts") is not False
        or not _no_published_ports(published_ports)
        or not valid_paused
    ):
        raise ProtocolError("network_attachment_invalid")
    return True


def _no_published_ports(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict):
        return False
    for host_bindings in value.values():
        if host_bindings is None:
            continue
        if not isinstance(host_bindings, list):
            return False
        for binding in host_bindings:
            if not isinstance(binding, dict) or binding.get("HostPort", ""):
                return False
    return True


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("stage-secret")
    stage.add_argument("--source", required=True, type=Path)
    stage.add_argument("--destination", required=True, type=Path)
    for name in ("write-signal", "verify-signal", "wait-signal"):
        command = commands.add_parser(name)
        command.add_argument("--out-dir", required=True, type=Path)
        command.add_argument("--phase", required=True, choices=sorted(_PHASES))
        command.add_argument("--run-id", required=True)
        command.add_argument("--sha", required=True)
        command.add_argument("--booking-id")
        command.add_argument("--preflight-report", type=Path)
        if name == "wait-signal":
            command.add_argument("--timeout-seconds", required=True, type=int)
    inspect = commands.add_parser("verify-network-inspect")
    inspect.add_argument("--path", required=True, type=Path)
    inspect.add_argument(
        "--phase",
        required=True,
        choices=("initial", "connected", "online-only", "rehearse-none"),
    )
    inspect.add_argument("--run-id")
    inspect.add_argument("--offline-id")
    inspect.add_argument("--online-id")
    network = commands.add_parser("verify-run-network-inspect")
    network.add_argument("--path", required=True, type=Path)
    network.add_argument("--run-id", required=True)
    network.add_argument("--role", required=True, choices=("offline", "online"))
    network.add_argument("--network-id", required=True)
    copy_file = commands.add_parser("copy-private")
    copy_file.add_argument("--source", required=True, type=Path)
    copy_file.add_argument("--destination", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.command == "stage-secret":
            stage_secret(args.source, args.destination)
        elif args.command == "write-signal":
            write_signal(
                args.out_dir,
                args.phase,
                args.run_id,
                args.sha,
                args.booking_id,
                args.preflight_report,
            )
        elif args.command == "verify-signal":
            verify_signal(
                args.out_dir,
                args.phase,
                args.run_id,
                args.sha,
                args.booking_id,
                args.preflight_report,
            )
        elif args.command == "wait-signal":
            wait_for_signal(
                args.out_dir,
                args.phase,
                args.run_id,
                args.sha,
                args.booking_id,
                args.timeout_seconds,
                args.preflight_report,
            )
        elif args.command == "verify-network-inspect":
            verify_network_inspect(
                args.path,
                args.phase,
                args.run_id,
                args.offline_id,
                args.online_id,
            )
        elif args.command == "verify-run-network-inspect":
            verify_run_network_inspect(
                args.path, args.run_id, args.role, args.network_id
            )
        elif args.command == "copy-private":
            copy_private_file(args.source, args.destination)
        else:
            raise ProtocolError("arguments_invalid")
        print("runner_protocol: PASS")
        return 0
    except ProtocolError as exc:
        print("runner_protocol: FAIL " + str(exc))
        return 1
    except Exception:
        print("runner_protocol: FAIL internal_error")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
