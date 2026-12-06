# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Create bounded runner metadata and verify returned N3 Linux evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

if __package__ == "scripts.n3_linux_leg":
    from scripts.n3_linux_leg import (
        install_player_bundle_offline,
        leak_check,
        runner_protocol,
    )
else:
    import install_player_bundle_offline
    import leak_check
    import runner_protocol

from scripts.network_packaging.player_assets_manifest import (
    PlayerAssetPin,
    PlayerAssetsManifestError,
    load_player_assets_manifest,
)
from scripts.network_packaging import installed_attestation


REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_MANIFEST_ID = "n3-live-lifecycle-v6"
LIVE_MANIFEST_SHA256 = "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
LINUX_COMPANION_SHA256 = "7876ca698377c11b56781e5577258aa6b73ae763a062fbcdebfa14df2d9edac1"
EXPECTED_ROWS = ("L01", "L02", "L03", "L04", "L05", "L06", "L07", "L09", "L08", "L10")
_SHA_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)\Z")
_SUM_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9._/-]+)\Z")
_MAX_JSON_BYTES = 8 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 8 * 1024 * 1024 * 1024
_MAX_INSTALL_ATTESTATION_BYTES = 64 * 1024
_FULL_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")


class _Failure(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate_key")
        value[key] = item
    return value


def _safe_regular(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise _Failure("evidence_file_missing") from None
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise _Failure("evidence_file_unsafe")
    return metadata


def _hash_regular_file(path: Path, expected: os.stat_result | None = None) -> str:
    try:
        before = path.lstat() if expected is None else expected
        if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
            raise OSError("not_regular")
        descriptor = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0),
        )
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or not stat.S_ISREG(opened.st_mode)
            ):
                raise OSError("changed")
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            after = os.fstat(stream.fileno())
        if (
            (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
            or after.st_mtime_ns != opened.st_mtime_ns
            or after.st_ctime_ns != opened.st_ctime_ns
        ):
            raise OSError("changed")
        return digest.hexdigest()
    except OSError:
        raise _Failure("checksums_invalid") from None


def _safe_checksum_name(value: str) -> bool:
    parts = value.split("/")
    return bool(
        value
        and not value.startswith("/")
        and "\\" not in value
        and all(part not in {"", ".", ".."} for part in parts)
        and all(re.fullmatch(r"[A-Za-z0-9._-]+", part) is not None for part in parts)
    )


def _read_json(path: Path) -> dict[str, Any]:
    metadata = _safe_regular(path)
    if metadata.st_size > _MAX_JSON_BYTES:
        raise _Failure("evidence_json_too_large")
    try:
        raw = path.read_bytes()
        document = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_json_object
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise _Failure("evidence_json_invalid") from None
    if not isinstance(document, dict):
        raise _Failure("evidence_json_invalid")
    return document


def _verify_sums(directory: Path) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise _Failure("evidence_directory_unsafe")
    manifest = directory / "SHA256SUMS"
    metadata = _safe_regular(manifest)
    if metadata.st_size > 1024 * 1024:
        raise _Failure("checksums_invalid")
    try:
        lines = manifest.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeError):
        raise _Failure("checksums_invalid") from None
    checksums: dict[str, str] = {}
    for line in lines:
        match = _SUM_LINE.fullmatch(line)
        if match is None:
            raise _Failure("checksums_invalid")
        digest, name = match.groups()
        if (
            not _safe_checksum_name(name)
            or name == "SHA256SUMS"
            or name in checksums
        ):
            raise _Failure("checksums_invalid")
        checksums[name] = digest
    actual_names: set[str] = set()
    for current, child_dirs, filenames in os.walk(directory, followlinks=False):
        current_path = Path(current)
        for child_name in child_dirs:
            child = current_path / child_name
            metadata = child.lstat()
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise _Failure("evidence_file_unsafe")
        for filename in filenames:
            path = current_path / filename
            relative = path.relative_to(directory).as_posix()
            if relative == "SHA256SUMS":
                continue
            if not _safe_checksum_name(relative):
                raise _Failure("evidence_filename_invalid")
            metadata = path.lstat()
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                raise _Failure("evidence_file_unsafe")
            actual_names.add(relative)
    if set(checksums) != actual_names:
        raise _Failure("checksums_invalid")
    for name, expected in checksums.items():
        target = directory.joinpath(*PurePosixPath(name).parts)
        actual = _hash_regular_file(target)
        if actual != expected:
            raise _Failure("checksums_invalid")


def _read_docker_inspect(path: Path) -> dict[str, Any]:
    metadata = _safe_regular(path)
    if metadata.st_size > 4 * 1024 * 1024:
        raise _Failure("docker_inspect_invalid")
    try:
        documents = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise _Failure("docker_inspect_invalid") from None
    if (
        not isinstance(documents, list)
        or len(documents) != 1
        or not isinstance(documents[0], dict)
    ):
        raise _Failure("docker_inspect_invalid")
    return documents[0]


def _verify_leak_report(path: Path) -> None:
    report = _read_json(path)
    if report.get("result") != "PASS" or report.get("closed_reasons") != []:
        raise _Failure("leak_check_evidence_invalid")


def _verify_handoffs(root: Path, run_record: dict[str, Any]) -> None:
    run_id = run_record.get("run_id")
    sha = run_record.get("sha")
    booking_id = run_record.get("booking_id")
    if (
        not isinstance(run_id, str)
        or not isinstance(sha, str)
        or not isinstance(booking_id, str)
    ):
        raise _Failure("runner_handoff_invalid")
    preflight_report = root / "preflight" / "preflight.json"
    try:
        for phase in ("prebooking-ready", "prebooking-approved"):
            runner_protocol.verify_signal(
                root,
                phase,
                run_id,
                sha,
                preflight_report=preflight_report,
            )
        for phase in ("network-ready", "network-attached"):
            runner_protocol.verify_signal(root, phase, run_id, sha, booking_id)
    except runner_protocol.ProtocolError:
        raise _Failure("runner_handoff_invalid") from None


def _verify_network_boundary(root: Path, run_id: str) -> None:
    for path in (
        root / "host-captures" / "image-inspect-before.json",
        root / "host-captures" / "image-history.txt",
        root / "host-captures" / "image-inspect-after.json",
        root / "host-captures" / "image-history-after.txt",
    ):
        _safe_regular(path)
    try:
        offline_record = _read_docker_inspect(
            root / "host-captures" / "network-inspect-offline.json"
        )
        online_record = _read_docker_inspect(
            root / "host-captures" / "network-inspect-online.json"
        )
        offline_id = offline_record.get("Id")
        online_id = online_record.get("Id")
        if (
            not isinstance(offline_id, str)
            or not isinstance(online_id, str)
            or not runner_protocol.verify_run_network_inspect(
                root / "host-captures" / "network-inspect-offline.json",
                run_id,
                "offline",
                offline_id,
            )
            or not runner_protocol.verify_run_network_inspect(
                root / "host-captures" / "network-inspect-online.json",
                run_id,
                "online",
                online_id,
            )
        ):
            raise _Failure("network_evidence_invalid")
        runner_protocol.verify_network_inspect(
            root / "host-captures" / "container-inspect.json",
            "initial",
            run_id,
            offline_id,
            online_id,
        )
        runner_protocol.verify_network_inspect(
            root / "host-captures" / "container-inspect-with-both-networks.json",
            "connected",
            run_id,
            offline_id,
            online_id,
        )
        runner_protocol.verify_network_inspect(
            root / "host-captures" / "container-inspect-online-only.json",
            "online-only",
            run_id,
            offline_id,
            online_id,
        )
        for role, network_id in (
            ("offline", offline_id),
            ("online", online_id),
        ):
            before_remove = (
                root
                / "host-captures"
                / f"network-inspect-{role}-before-remove.json"
            )
            runner_protocol.verify_run_network_inspect(
                before_remove, run_id, role, network_id
            )
            _safe_regular(
                root / "host-captures" / f"network-remove-{role}.txt"
            )
        for name in (
            "networks-by-run-label-after-remove.txt",
            "network-ls-offline-after-remove.txt",
            "network-ls-online-after-remove.txt",
        ):
            absent = _safe_regular(root / "host-captures" / name)
            if absent.st_size != 0:
                raise _Failure("network_evidence_invalid")
    except (runner_protocol.ProtocolError, _Failure):
        raise _Failure("network_evidence_invalid") from None


def write_top_level_sums(directory: Path) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise _Failure("evidence_directory_unsafe")
    entries: list[str] = []
    try:
        files: list[tuple[str, Path, os.stat_result]] = []
        for current, child_dirs, filenames in os.walk(directory, followlinks=False):
            current_path = Path(current)
            for child_name in child_dirs:
                child = current_path / child_name
                child_info = child.lstat()
                if stat.S_ISLNK(child_info.st_mode) or not stat.S_ISDIR(child_info.st_mode):
                    raise _Failure("evidence_file_unsafe")
            for filename in filenames:
                path = current_path / filename
                relative = path.relative_to(directory).as_posix()
                if relative == "SHA256SUMS":
                    continue
                if not _safe_checksum_name(relative):
                    raise _Failure("evidence_filename_invalid")
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                    raise _Failure("evidence_file_unsafe")
                files.append((relative, path, info))
        for relative, path, info in sorted(files, key=lambda item: item[0]):
            entries.append(
                _hash_regular_file(path, info) + "  " + relative
            )
        content = ("\n".join(entries) + "\n").encode("ascii")
        descriptor = os.open(
            directory / "SHA256SUMS",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise _Failure("checksums_exist") from None
    except _Failure:
        raise
    except (OSError, UnicodeError, ValueError):
        raise _Failure("checksums_write_failed") from None


def write_rehearsal_record(
    path: Path,
    *,
    host_uname_m: str,
    docker_architecture: str,
    docker_operating_system: str,
    image_id: str,
) -> None:
    fields = (
        host_uname_m,
        docker_architecture,
        docker_operating_system,
        image_id,
    )
    if any(
        not isinstance(value, str)
        or not value
        or len(value) > 256
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        for value in fields
    ):
        raise _Failure("rehearsal_metadata_invalid")
    document = {
        "counts_for_gate": False,
        "host_uname_m": host_uname_m,
        "docker_architecture": docker_architecture,
        "docker_operating_system": docker_operating_system,
        "image_id": image_id,
    }
    raw = (json.dumps(document, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
    try:
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise _Failure("rehearsal_metadata_exists") from None
    except OSError:
        raise _Failure("rehearsal_metadata_write_failed") from None


def _safe_extract(archive: Path, destination: Path) -> Path:
    metadata = _safe_regular(archive)
    if metadata.st_size > _MAX_ARCHIVE_BYTES:
        raise _Failure("archive_too_large")
    try:
        with tarfile.open(archive, mode="r:*") as tar:
            members = tar.getmembers()
            if not members:
                raise _Failure("archive_invalid")
            top_levels: set[str] = set()
            total_size = 0
            seen: set[str] = set()
            for member in members:
                name = member.name
                path = PurePosixPath(name)
                if (
                    path.is_absolute()
                    or not path.parts
                    or any(part in {"", ".", ".."} for part in path.parts)
                    or "\\" in name
                    or not (member.isdir() or member.isfile())
                    or member.issym()
                    or member.islnk()
                    or member.isdev()
                    or name in seen
                ):
                    raise _Failure("archive_unsafe")
                seen.add(name)
                top_levels.add(path.parts[0])
                if member.isfile():
                    total_size += member.size
                    if total_size > _MAX_ARCHIVE_BYTES:
                        raise _Failure("archive_too_large")
            if len(top_levels) != 1:
                raise _Failure("archive_invalid")
            top_name = next(iter(top_levels))
            if not re.fullmatch(r"n3-[a-z0-9][a-z0-9-]{0,36}", top_name):
                raise _Failure("archive_invalid")
            root = destination / top_name
            for member in members:
                target = destination.joinpath(*PurePosixPath(member.name).parts)
                if not target.resolve(strict=False).is_relative_to(destination.resolve()):
                    raise _Failure("archive_unsafe")
                if member.isdir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise _Failure("archive_invalid")
                descriptor = os.open(
                    target,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
                with os.fdopen(descriptor, "wb") as output, source:
                    shutil.copyfileobj(source, output)
                    output.flush()
                    os.fsync(output.fileno())
            return root
    except _Failure:
        raise
    except (OSError, tarfile.TarError, ValueError, RuntimeError):
        raise _Failure("archive_invalid") from None


def _verify_live_evidence(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    _verify_sums(root)
    capture = root / "capture"
    _verify_sums(capture)
    run_record = _read_json(capture / "run.json")
    summary = _read_json(capture / "summary.json")
    for record in (run_record, summary):
        if (
            record.get("platform") != "linux-arm64"
            or record.get("manifest_id") != LIVE_MANIFEST_ID
            or record.get("manifest_sha256") != LIVE_MANIFEST_SHA256
        ):
            raise _Failure("manifest_or_platform_mismatch")
    rows = summary.get("rows")
    if not isinstance(rows, list) or len(rows) != len(EXPECTED_ROWS):
        raise _Failure("row_coverage_invalid")
    observed: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("row_id"), str):
            raise _Failure("row_coverage_invalid")
        observed.append(row["row_id"])
    if tuple(observed) != EXPECTED_ROWS:
        raise _Failure("row_coverage_invalid")
    runtime_identity = _read_json(root / "runtime-identity.json")
    companion_identity = _read_json(root / "companion-identity.json")
    player_identity, player_pin = _verified_player_identity(
        root / "player-identity.json"
    )
    image_identity = _read_json(root / "image-identity.json")
    requirements_lock = REPO_ROOT / "requirements-lock.txt"
    _safe_regular(requirements_lock)
    requirements_lock_sha256 = _hash_regular_file(requirements_lock)
    if (
        set(image_identity) != {"requirements_lock_sha256", "pip_freeze_sha256"}
        or not isinstance(image_identity.get("requirements_lock_sha256"), str)
        or image_identity.get("requirements_lock_sha256") != requirements_lock_sha256
        or not isinstance(image_identity.get("pip_freeze_sha256"), str)
        or re.fullmatch(
            r"[0-9a-f]{64}", image_identity["pip_freeze_sha256"]
        )
        is None
    ):
        raise _Failure("image_identity_invalid")
    postcheck_info = _safe_regular(root / "host-postcheck.txt")
    if postcheck_info.st_size > 16 * 1024:
        raise _Failure("host_postcheck_invalid")
    try:
        postcheck_lines = (root / "host-postcheck.txt").read_text(
            encoding="ascii"
        ).splitlines()
    except (OSError, UnicodeError):
        raise _Failure("host_postcheck_invalid") from None
    postcheck: dict[str, str] = {}
    for line in postcheck_lines:
        key, separator, value = line.partition("=")
        if not separator or not key or key in postcheck:
            raise _Failure("host_postcheck_invalid")
        postcheck[key] = value
    expected_companion_path = (
        "runtime/opentunnel/v0.6.2/"
        "opentunnel-linux-arm64/opentunnel"
    )
    if (
        runtime_identity.get("container_system") != "Linux"
        or runtime_identity.get("container_machine") not in {"aarch64", "arm64"}
        or runtime_identity.get("container_uname_machine")
        not in {"aarch64", "arm64"}
        or not isinstance(runtime_identity.get("python_version"), str)
        or re.fullmatch(
            r"[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:[A-Za-z0-9.+-]*)",
            runtime_identity["python_version"],
        )
        is None
        or companion_identity.get("platform") != "linux-arm64"
        or companion_identity.get("relative_path") != expected_companion_path
        or companion_identity.get("sha256") != LINUX_COMPANION_SHA256
        or set(companion_identity)
        != {
            "platform",
            "relative_path",
            "sha256",
            "runtime_manifest_sha256",
        }
        or not isinstance(
            companion_identity.get("runtime_manifest_sha256"), str
        )
        or re.fullmatch(
            r"[0-9a-f]{64}",
            companion_identity.get("runtime_manifest_sha256", ""),
        )
        is None
        or player_identity.get("version") != player_pin.version
        or player_identity.get("build_id") != player_pin.client_build_id
        or player_identity.get("bundle_sha256") != player_pin.outer_sha256
        or player_identity.get("manifest_sha256")
        != player_pin.player_manifest_sha256
        or player_identity.get("relative_path") != "web/frontend/dist"
        or postcheck.get("host_uname_s") != "Linux"
        or postcheck.get("host_uname_m") not in {"aarch64", "arm64"}
        or postcheck.get("container_platform") != "linux/arm64"
        or postcheck.get("docker_architecture") not in {"aarch64", "arm64"}
        or not postcheck.get("docker_operating_system")
        or re.fullmatch(r"sha256:[0-9a-f]{64}", postcheck.get("image_id", ""))
        is None
        or postcheck.get("image_id_unchanged") != "1"
        or postcheck.get("container_removed") != "1"
        or postcheck.get("owner_lock_cleared") != "1"
        or postcheck.get("pre_start_leak_scan") != "1"
        or postcheck.get("prebooking_leak_scan") != "1"
        or postcheck.get("pre_live_leak_scan") != "1"
        or postcheck.get("live_network_attached_after_lock") != "1"
        or postcheck.get("network_handoff_paused") != "1"
        or postcheck.get("offline_network_removed") != "1"
        or postcheck.get("online_network_removed") != "1"
        or postcheck.get("run_networks_removed") != "1"
        or postcheck.get("secret_input_removed") != "1"
        or postcheck.get("watchdog_hit") != "0"
        or postcheck.get("postcheck_reason") != "clean"
        or not re.fullmatch(r"[0-9]{1,3}", postcheck.get("container_exit_status", ""))
        or postcheck.get("docker_wait_status") != "0"
    ):
        raise _Failure("runner_identity_invalid")
    _verify_handoffs(root, run_record)
    _verify_network_boundary(root, str(run_record["run_id"]))
    for report_path in (
        root / "leak-check.json",
        root / "host-captures" / "pre-start-leak-check.json",
        root / "host-captures" / "prebooking-leak-check.json",
        root / "host-captures" / "pre-live-leak-check.json",
    ):
        _verify_leak_report(report_path)
    return run_record, summary


def _verified_player_identity(
    identity_path: Path,
) -> tuple[dict[str, str], PlayerAssetPin]:
    identity_document = _read_json(identity_path)
    try:
        identity = install_player_bundle_offline.validate_player_identity_document(
            identity_document
        )
    except (TypeError, ValueError):
        raise _Failure("player_identity_invalid") from None

    registry_path = REPO_ROOT / "packaging" / "player-assets.manifest.json"
    try:
        registry_info = _safe_regular(registry_path)
        if registry_info.st_size > 1024 * 1024:
            raise _Failure("player_registry_invalid")
        registry = load_player_assets_manifest(registry_path)
    except _Failure:
        raise
    except (OSError, PlayerAssetsManifestError, RuntimeError, TypeError, ValueError):
        raise _Failure("player_registry_invalid") from None
    if not registry.versions:
        raise _Failure("player_bundle_unavailable")
    pin = registry.versions.get(identity["version"])
    if pin is None:
        raise _Failure("player_identity_mismatch")
    if (
        identity["build_id"] != pin.client_build_id
        or identity["bundle_sha256"] != pin.outer_sha256
        or identity["manifest_sha256"] != pin.player_manifest_sha256
        or identity["relative_path"] != "web/frontend/dist"
    ):
        raise _Failure("player_identity_mismatch")
    return identity, pin


def _verify_install_attestation(
    path: Path,
    run_record: dict[str, Any],
    companion_identity: dict[str, Any],
    player_identity: dict[str, str],
) -> None:
    try:
        raw = runner_protocol._read_private_file(
            path, _MAX_INSTALL_ATTESTATION_BYTES
        )
        document = json.loads(
            raw.decode("ascii"), object_pairs_hook=_unique_json_object
        )
        validated = installed_attestation.validate_attestation_document(
            document, expected_platform="linux-arm64"
        )
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        runner_protocol.ProtocolError,
        installed_attestation.AttestationError,
        TypeError,
        ValueError,
    ):
        raise _Failure("install_attestation_invalid") from None
    expected_sha = run_record.get("sha")
    companion = validated["companion"]
    if validated.get("sha") != expected_sha:
        raise _Failure("install_attestation_sha_mismatch")
    if (
        companion.get("sha256") != companion_identity.get("sha256")
        or companion.get("relative_path") != companion_identity.get("relative_path")
        or validated.get("runtime_manifest_path")
        != installed_attestation._RUNTIME_MANIFEST
        or validated.get("runtime_manifest_sha256")
        != companion_identity.get("runtime_manifest_sha256")
    ):
        raise _Failure("install_attestation_companion_mismatch")
    if validated.get("player") != player_identity:
        raise _Failure("install_attestation_player_mismatch")


def _validate_optional_secret(secret_file: str | None) -> None:
    if secret_file is None:
        return
    try:
        leak_check._read_secret_once(Path(secret_file))
    except ValueError:
        raise _Failure("secret_file_invalid") from None


def _verify_evidence(
    evidence_argument: str,
    secret_file: str | None,
    install_attestation_path: str | None = None,
) -> int:
    _validate_optional_secret(secret_file)
    if install_attestation_path == "":
        raise _Failure("install_attestation_invalid")
    evidence = Path(evidence_argument)
    if evidence.is_symlink():
        raise _Failure("evidence_file_unsafe")
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if evidence.is_file():
        digest_path = Path(str(evidence) + ".sha256")
        digest_info = _safe_regular(digest_path)
        if digest_info.st_size > 1024:
            raise _Failure("archive_checksum_invalid")
        try:
            line = digest_path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            raise _Failure("archive_checksum_invalid") from None
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)", line)
        if match is None or match.group(2) != evidence.name:
            raise _Failure("archive_checksum_invalid")
        if _hash_regular_file(evidence, evidence.lstat()) != match.group(1):
            raise _Failure("archive_checksum_invalid")
        scratch_parent = REPO_ROOT / "tmp" / "n3-linux-leg"
        try:
            scratch_info = scratch_parent.lstat()
        except OSError:
            raise _Failure("verification_scratch_unavailable") from None
        if (
            stat.S_ISLNK(scratch_info.st_mode)
            or not stat.S_ISDIR(scratch_info.st_mode)
            or scratch_info.st_uid != os.getuid()
            or stat.S_IMODE(scratch_info.st_mode) != 0o700
        ):
            raise _Failure("verification_scratch_unavailable")
        temporary = tempfile.TemporaryDirectory(prefix="verify-", dir=scratch_parent)
        os.chmod(temporary.name, 0o700)
        root = _safe_extract(evidence, Path(temporary.name))
    elif evidence.is_dir():
        root = evidence
    else:
        raise _Failure("evidence_missing")
    try:
        run_record, summary = _verify_live_evidence(root)
        companion_identity = _read_json(root / "companion-identity.json")
        player_identity, _pin = _verified_player_identity(
            root / "player-identity.json"
        )
        if install_attestation_path is not None:
            _verify_install_attestation(
                Path(install_attestation_path),
                run_record,
                companion_identity,
                player_identity,
            )
        if secret_file is not None:
            report, status, _needles = leak_check.run_check(secret_file, [str(root)])
            if status != 0 or report.get("result") != "PASS":
                raise _Failure("leak_check_failed")
        rows = summary["rows"]
        print("ROW VERDICT")
        for row in rows:
            verdict = row.get("verdict", "UNKNOWN")
            if verdict not in {"PASS", "FAIL", "BLOCKED"}:
                verdict = "UNKNOWN"
            print("%s %s" % (row["row_id"], verdict))
        attestation_state = (
            "checked" if install_attestation_path is not None else "absent"
        )
        checked = install_attestation_path is not None
        if not checked:
            print(
                "WARNING: install attestation absent; primary judgement requires it"
            )
        print(
            json.dumps(
                {
                    "install_attestation": attestation_state,
                    "install_attestation_checked": checked,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        print("EVIDENCE VERIFIED")
        return 0
    finally:
        if temporary is not None:
            temporary.cleanup()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="operation", required=True)
    rehearsal = subparsers.add_parser("write-rehearsal")
    rehearsal.add_argument("--out", required=True)
    rehearsal.add_argument("--host-uname-m", required=True)
    rehearsal.add_argument("--docker-architecture", required=True)
    rehearsal.add_argument("--docker-operating-system", required=True)
    rehearsal.add_argument("--image-id", required=True)
    sums = subparsers.add_parser("write-sums")
    sums.add_argument("--directory", required=True)
    verification = subparsers.add_parser("verify-evidence")
    verification.add_argument("--evidence", required=True)
    verification.add_argument("--secret-file")
    verification.add_argument("--install-attestation")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.operation == "write-rehearsal":
            write_rehearsal_record(
                Path(args.out),
                host_uname_m=args.host_uname_m,
                docker_architecture=args.docker_architecture,
                docker_operating_system=args.docker_operating_system,
                image_id=args.image_id,
            )
            return 0
        if args.operation == "write-sums":
            write_top_level_sums(Path(args.directory))
            return 0
        return _verify_evidence(
            args.evidence, args.secret_file, args.install_attestation
        )
    except _Failure as exc:
        print("FAIL " + exc.reason)
        return 1
    except SystemExit:
        raise
    except BaseException:
        print("FAIL internal_error")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
