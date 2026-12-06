# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Install and attest the pinned player bundle from owner-supplied local files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from scripts.network_packaging import player_assets_installer
from scripts.network_packaging.player_assets_manifest import (
    MAX_PLAYER_BUNDLE_BYTES,
    MAX_PLAYER_BUNDLE_METADATA_BYTES,
    PlayerAssetsManifest,
    PlayerAssetsManifestError,
    load_player_assets_manifest,
    parse_player_bundle_metadata,
    release_asset_url,
)
from web.extensions.player.assets import (
    MAX_MANIFEST_BYTES,
    PlayerClientAssetsError,
    load_player_client_assets,
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_IDENTITY_SCHEMA = "neq.n3.player-identity.v1"


@dataclass(frozen=True, slots=True)
class OfflineInstallResult:
    """Bounded result for local release-file installation."""

    reason: str
    version: str | None = None


def _read_private_source(path: Path, max_bytes: int) -> bytes:
    try:
        before = path.lstat()
        if (
            stat.S_ISLNK(before.st_mode)
            or not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_size <= 0
            or before.st_size > max_bytes
        ):
            raise ValueError("source_invalid")
        descriptor = os.open(
            path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or opened.st_uid != os.getuid()
                or not stat.S_ISREG(opened.st_mode)
                or stat.S_IMODE(opened.st_mode) != 0o600
                or opened.st_size != before.st_size
                or opened.st_mtime_ns != before.st_mtime_ns
                or opened.st_ctime_ns != before.st_ctime_ns
            ):
                raise ValueError("source_invalid")
            payload = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
        current = path.lstat()
        if (
            len(payload) != before.st_size
            or len(payload) > max_bytes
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
            raise ValueError("source_invalid")
        return payload
    except (OSError, ValueError):
        raise ValueError("source_invalid") from None


def _copy_local_asset(source: Path, destination: Path, max_bytes: int) -> None:
    payload = _read_private_source(source, max_bytes)
    descriptor: int | None = None
    try:
        descriptor = os.open(
            destination,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        raise ValueError("destination_invalid") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def install_offline(
    install_root: Path,
    registry_path: Path,
    bundle_path: Path,
    sidecar_path: Path,
) -> OfflineInstallResult:
    """Install one registry-pinned bundle without network access."""
    try:
        registry = _load_registry(registry_path)
    except (OSError, PlayerAssetsManifestError, RuntimeError, TypeError, ValueError):
        return OfflineInstallResult("player_bundle_unavailable")
    if not registry.versions:
        return OfflineInstallResult("player_bundle_unavailable")

    try:
        sidecar_bytes = _read_private_source(
            sidecar_path, MAX_PLAYER_BUNDLE_METADATA_BYTES
        )
        sidecar = parse_player_bundle_metadata(sidecar_bytes)
    except (PlayerAssetsManifestError, ValueError):
        return OfflineInstallResult("metadata_mismatch")
    pin = registry.versions.get(sidecar.version)
    if pin is None:
        return OfflineInstallResult("unknown_version", sidecar.version)

    try:
        expected_bundle_url = release_asset_url(pin, pin.release_asset_name)
        expected_sidecar_url = release_asset_url(pin, pin.metadata_asset_name)
    except PlayerAssetsManifestError:
        return OfflineInstallResult("install_failed", pin.version)

    def local_downloader(
        url: str,
        destination: Path,
        *,
        timeout_seconds: float,
        max_bytes: int,
    ) -> None:
        del timeout_seconds
        if url == expected_bundle_url:
            source = bundle_path
            source_limit = MAX_PLAYER_BUNDLE_BYTES
        elif url == expected_sidecar_url:
            source = sidecar_path
            source_limit = MAX_PLAYER_BUNDLE_METADATA_BYTES
        else:
            raise ValueError("unapproved_asset")
        if type(max_bytes) is not int or not 0 < max_bytes <= source_limit:
            raise ValueError("unapproved_size")
        _copy_local_asset(source, destination, min(max_bytes, source_limit))

    try:
        result = player_assets_installer.install_player_assets(
            install_root,
            pin.version,
            registry,
            downloader=local_downloader,
        )
    except Exception:
        return OfflineInstallResult("install_failed", pin.version)
    return OfflineInstallResult(result.reason, result.version)


def _load_registry(registry_path: Path) -> PlayerAssetsManifest:
    selected = Path(registry_path)
    metadata = selected.lstat()
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size > 1024 * 1024
    ):
        raise ValueError("registry_invalid")
    return load_player_assets_manifest(selected)


def _safe_directory_chain(root: Path, relative: tuple[str, ...]) -> Path:
    current = root
    for component in relative:
        current = current / component
        metadata = current.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("path_invalid")
        current.resolve(strict=True).relative_to(root)
    return current


def _safe_read_file(path: Path, max_bytes: int) -> bytes:
    before = path.lstat()
    if (
        stat.S_ISLNK(before.st_mode)
        or not stat.S_ISREG(before.st_mode)
        or before.st_size < 0
        or before.st_size > max_bytes
    ):
        raise ValueError("file_invalid")
    descriptor = os.open(
        path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    )
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (
            (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_size != before.st_size
            or opened.st_mtime_ns != before.st_mtime_ns
            or opened.st_ctime_ns != before.st_ctime_ns
        ):
            raise ValueError("file_invalid")
        payload = stream.read(max_bytes + 1)
        after = os.fstat(stream.fileno())
    current = path.lstat()
    if (
        len(payload) != before.st_size
        or len(payload) > max_bytes
        or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
        or after.st_size != opened.st_size
        or after.st_mtime_ns != opened.st_mtime_ns
        or after.st_ctime_ns != opened.st_ctime_ns
        or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
        or not stat.S_ISREG(current.st_mode)
        or current.st_size != after.st_size
        or current.st_mtime_ns != after.st_mtime_ns
        or current.st_ctime_ns != after.st_ctime_ns
    ):
        raise ValueError("file_invalid")
    return payload


def player_identity(
    install_root: Path,
    registry_path: Path,
) -> dict[str, str]:
    """Verify the installed tree against the tracked registry and return identity."""
    root_arg = Path(install_root)
    root_metadata = root_arg.lstat()
    if stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode):
        raise ValueError("install_root_invalid")
    root = root_arg.resolve(strict=True)
    frontend = _safe_directory_chain(root, ("web", "frontend"))
    dist = frontend / "dist"
    dist_metadata = dist.lstat()
    if stat.S_ISLNK(dist_metadata.st_mode) or not stat.S_ISDIR(dist_metadata.st_mode):
        raise ValueError("player_bundle_unavailable")
    dist_root = dist.resolve(strict=True)
    dist_root.relative_to(root)
    verified = load_player_client_assets(dist_root)
    inspected = player_assets_installer._inspect_tree_or_missing(dist_root)
    if inspected is None:
        raise ValueError("player_bundle_unavailable")
    manifest_bytes = _safe_read_file(
        dist_root / "player-manifest.json", MAX_MANIFEST_BYTES
    )
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    try:
        registry = _load_registry(registry_path)
    except (OSError, PlayerAssetsManifestError, RuntimeError, TypeError, ValueError):
        raise ValueError("player_bundle_unavailable") from None
    matches = [
        pin
        for pin in registry.versions.values()
        if pin.player_manifest_sha256 == manifest_sha256
        and pin.client_build_id == verified.client_build_id
        and inspected.manifest_sha256 == pin.player_manifest_sha256
        and inspected.client_build_id == pin.client_build_id
    ]
    if len(matches) != 1:
        raise ValueError("player_bundle_unavailable")
    pin = matches[0]
    return {
        "version": pin.version,
        "build_id": verified.client_build_id,
        "bundle_sha256": pin.outer_sha256,
        "manifest_sha256": manifest_sha256,
        "relative_path": "web/frontend/dist",
    }


def write_player_identity(
    install_root: Path,
    registry_path: Path,
    output_path: Path,
) -> dict[str, str]:
    """Write a private identity record only after the installed tree is verified."""
    identity = player_identity(install_root, registry_path)
    document: dict[str, object] = {
        "schema": _IDENTITY_SCHEMA,
        **identity,
    }
    encoded = (
        json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("ascii")
    descriptor: int | None = None
    try:
        descriptor = os.open(
            output_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        raise ValueError("identity_write_failed") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return identity


def validate_player_identity_document(value: object) -> dict[str, str]:
    """Validate the exact privacy-safe schema emitted by ``write_player_identity``."""
    expected_keys = {
        "schema",
        "version",
        "build_id",
        "bundle_sha256",
        "manifest_sha256",
        "relative_path",
    }
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise ValueError("player_identity_invalid")
    if (
        value.get("schema") != _IDENTITY_SCHEMA
        or not isinstance(value.get("version"), str)
        or not isinstance(value.get("build_id"), str)
        or not isinstance(value.get("bundle_sha256"), str)
        or not isinstance(value.get("manifest_sha256"), str)
        or value.get("relative_path") != "web/frontend/dist"
    ):
        raise ValueError("player_identity_invalid")
    if (
        not value["version"]
        or not value["build_id"]
        or _SHA256_RE.fullmatch(value["bundle_sha256"]) is None
        or _SHA256_RE.fullmatch(value["manifest_sha256"]) is None
    ):
        raise ValueError("player_identity_invalid")
    return {key: str(value[key]) for key in expected_keys if key != "schema"}


def _write_identity_from_cli(args: argparse.Namespace) -> int:
    try:
        write_player_identity(
            Path(args.install_root),
            Path(args.registry),
            Path(args.identity_out),
        )
    except (OSError, PlayerClientAssetsError, RuntimeError, TypeError, ValueError):
        print("Player bundle identity: player_bundle_unavailable")
        return 1
    print("Player bundle identity: verified")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="operation", required=True)
    install = subparsers.add_parser("install")
    install.add_argument("--install-root", required=True, type=Path)
    install.add_argument("--registry", required=True, type=Path)
    install.add_argument("--bundle", required=True, type=Path)
    install.add_argument("--sidecar", required=True, type=Path)
    verify = subparsers.add_parser("verify-identity")
    verify.add_argument("--install-root", required=True, type=Path)
    verify.add_argument("--registry", required=True, type=Path)
    verify.add_argument("--identity-out", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.operation == "verify-identity":
            return _write_identity_from_cli(args)
        result = install_offline(
            args.install_root,
            args.registry,
            args.bundle,
            args.sidecar,
        )
    except SystemExit:
        raise
    except Exception:
        print("Player bundle installation: install_failed")
        return 1
    print("Player bundle installation: " + result.reason)
    return 0 if result.reason in {"installed", "already_installed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
