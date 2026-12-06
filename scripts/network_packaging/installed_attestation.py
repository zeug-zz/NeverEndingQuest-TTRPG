# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Read-only attestation of an installed NEQ tree and its pinned packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scripts.network_packaging.manifest import ManifestError, load_pinned_manifest
from scripts.n3_linux_leg.install_player_bundle_offline import player_identity
from web.extensions.opentunnel_sharing.companion import (
    resolve_companion,
)
from web.extensions.opentunnel_sharing.service import load_companion_manifest
from web.extensions.player.assets import PlayerClientAssetsError

ATTESTATION_SCHEMA = "neq.network-packaging.installed-attestation.v1"
_SHA_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_PLAYER_VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
_PLAYER_BUILD_ID_RE = re.compile(r"[0-9a-f]{32}\Z")
_RUNTIME_MANIFEST = "runtime/opentunnel/v0.6.2/manifest.json"
_COMPANION_MANIFEST = "packaging/opentunnel-v0.6.2.manifest.json"


class AttestationError(ValueError):
    """Bounded, path-free attestation failure."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _platform_key(system: str | None = None, machine: str | None = None) -> str:
    selected_system = platform.system() if system is None else system
    selected_machine = platform.machine() if machine is None else machine
    if not isinstance(selected_system, str) or not isinstance(
        selected_machine, str
    ):
        raise AttestationError("unsupported_platform")
    normalized_system = selected_system.casefold()
    normalized_machine = selected_machine.casefold()
    if normalized_machine == "aarch64":
        normalized_machine = "arm64"
    if normalized_system in {"darwin", "macos"} and normalized_machine == "arm64":
        return "darwin-arm64"
    if normalized_system == "linux" and normalized_machine == "arm64":
        return "linux-arm64"
    raise AttestationError("unsupported_platform")


def _git_output(root: Path, *arguments: str) -> str:
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        raise AttestationError("git_attestation_failed") from None
    if result.returncode != 0:
        raise AttestationError("git_attestation_failed")
    return result.stdout.strip()


def _verify_git_identity(root: Path, expected_sha: str) -> None:
    if not isinstance(expected_sha, str) or _SHA_RE.fullmatch(expected_sha) is None:
        raise AttestationError("expected_sha_invalid")
    top_level = _git_output(root, "rev-parse", "--show-toplevel")
    try:
        if Path(top_level).resolve(strict=True) != root:
            raise AttestationError("install_root_not_repository")
    except (OSError, RuntimeError, ValueError):
        raise AttestationError("install_root_not_repository") from None
    head = _git_output(root, "rev-parse", "--verify", "HEAD^{commit}")
    if head != expected_sha:
        raise AttestationError("sha_mismatch")
    status = _git_output(root, "status", "--porcelain=v1", "--untracked-files=all")
    if status:
        raise AttestationError("tracked_tree_dirty")


def _safe_directory_chain(root: Path, relative: tuple[str, ...]) -> Path:
    current = root
    for component in relative:
        current = current / component
        try:
            metadata = current.lstat()
        except OSError:
            raise AttestationError("package_path_invalid") from None
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise AttestationError("package_path_invalid")
        try:
            current.resolve(strict=True).relative_to(root)
        except (OSError, RuntimeError, ValueError):
            raise AttestationError("package_path_invalid") from None
    return current


def _hash_regular_file(path: Path, *, max_bytes: int) -> str:
    try:
        before = path.lstat()
        if (
            stat.S_ISLNK(before.st_mode)
            or not stat.S_ISREG(before.st_mode)
            or before.st_size <= 0
            or before.st_size > max_bytes
        ):
            raise AttestationError("package_file_invalid")
        descriptor = os.open(
            path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
        )
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or not stat.S_ISREG(opened.st_mode)
                or opened.st_size != before.st_size
            ):
                raise AttestationError("package_file_invalid")
            total = 0
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                total += len(block)
                if total > max_bytes:
                    raise AttestationError("package_file_invalid")
                digest.update(block)
            after = os.fstat(stream.fileno())
        if (
            total != before.st_size
            or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
            or after.st_mtime_ns != opened.st_mtime_ns
            or after.st_ctime_ns != opened.st_ctime_ns
        ):
            raise AttestationError("package_file_invalid")
        current = path.lstat()
        if (
            (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
            or not stat.S_ISREG(current.st_mode)
            or current.st_size != after.st_size
            or current.st_mtime_ns != after.st_mtime_ns
            or current.st_ctime_ns != after.st_ctime_ns
        ):
            raise AttestationError("package_file_invalid")
        return digest.hexdigest()
    except AttestationError:
        raise
    except OSError:
        raise AttestationError("package_file_invalid") from None


def _validate_runtime_manifest(
    root: Path,
    platform_key: str,
    pinned_sha256: str,
) -> tuple[str, str]:
    version_directory = _safe_directory_chain(
        root, ("runtime", "opentunnel", "v0.6.2")
    )
    manifest_path = version_directory / "manifest.json"
    manifest_sha256 = _hash_regular_file(manifest_path, max_bytes=8 * 1024)
    try:
        runtime_manifest = load_companion_manifest(root)
    except (OSError, RuntimeError, TypeError, ValueError):
        raise AttestationError("runtime_manifest_invalid") from None
    entry = runtime_manifest.get(platform_key)
    if (
        not isinstance(entry, Mapping)
        or set(entry) != {"asset_stem", "sha256"}
        or entry.get("sha256") != pinned_sha256
    ):
        raise AttestationError("runtime_manifest_mismatch")
    return manifest_sha256, str(entry["asset_stem"])


def _verify_companion(
    root: Path,
    platform_key: str,
    pinned_manifest_path: Path,
) -> dict[str, str]:
    packaging = _safe_directory_chain(root, ("packaging",))
    if pinned_manifest_path != packaging / "opentunnel-v0.6.2.manifest.json":
        raise AttestationError("companion_pin_invalid")
    try:
        pin_info = pinned_manifest_path.lstat()
    except OSError:
        raise AttestationError("companion_pin_invalid") from None
    if (
        stat.S_ISLNK(pin_info.st_mode)
        or not stat.S_ISREG(pin_info.st_mode)
        or pin_info.st_size > 64 * 1024
    ):
        raise AttestationError("companion_pin_invalid")
    try:
        pinned_manifest = load_pinned_manifest(pinned_manifest_path)
    except (ManifestError, OSError, RuntimeError, TypeError, ValueError):
        raise AttestationError("companion_pin_invalid") from None
    pin = pinned_manifest.platforms.get(platform_key)
    if pin is None:
        raise AttestationError("companion_pin_missing")
    runtime_manifest_sha256, runtime_asset_stem = _validate_runtime_manifest(
        root, platform_key, pin.sha256
    )
    if runtime_asset_stem != pin.asset_stem:
        raise AttestationError("runtime_manifest_mismatch")
    try:
        loaded_manifest = load_companion_manifest(root)
        resolution = resolve_companion(
            root,
            loaded_manifest,
            system="Darwin" if platform_key == "darwin-arm64" else "Linux",
            machine="arm64",
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        raise AttestationError("companion_invalid") from None
    if resolution.state != "resolved" or resolution.path is None:
        raise AttestationError("companion_mismatch")
    try:
        relative_path = resolution.path.relative_to(root).as_posix()
        companion_digest = _hash_regular_file(
            resolution.path, max_bytes=pin.executable_size_bytes
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        raise AttestationError("companion_mismatch") from None
    if (
        resolution.expected_sha256 != pin.sha256
        or relative_path != pin.runtime_path
        or companion_digest != pin.sha256
    ):
        raise AttestationError("companion_mismatch")
    try:
        metadata = resolution.path.lstat()
    except OSError:
        raise AttestationError("companion_mismatch") from None
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) != 0o755
    ):
        raise AttestationError("companion_mismatch")
    return {
        "relative_path": pin.runtime_path,
        "sha256": pin.sha256,
        "runtime_manifest_path": _RUNTIME_MANIFEST,
        "runtime_manifest_sha256": runtime_manifest_sha256,
    }


def attest_install(
    install_root: Path,
    expected_sha: str,
    *,
    system: str | None = None,
    machine: str | None = None,
) -> dict[str, Any]:
    """Verify the source tree and installed package identities without mutation."""
    root_arg = Path(install_root)
    try:
        root_metadata = root_arg.lstat()
        if stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode):
            raise AttestationError("install_root_invalid")
        root = root_arg.resolve(strict=True)
    except AttestationError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError):
        raise AttestationError("install_root_invalid") from None

    _verify_git_identity(root, expected_sha)
    platform_key = _platform_key(system, machine)
    companion = _verify_companion(
        root, platform_key, root / _COMPANION_MANIFEST
    )
    try:
        packaging = _safe_directory_chain(root, ("packaging",))
        player = player_identity(root, packaging / "player-assets.manifest.json")
    except (OSError, PlayerClientAssetsError, RuntimeError, TypeError, ValueError):
        raise AttestationError("player_bundle_unavailable") from None
    if not isinstance(player, dict) or not {
        "version",
        "build_id",
        "bundle_sha256",
        "manifest_sha256",
        "relative_path",
    }.issubset(player):
        raise AttestationError("player_bundle_unavailable")
    if _SHA256_RE.fullmatch(player["bundle_sha256"]) is None:
        raise AttestationError("player_bundle_unavailable")

    _verify_git_identity(root, expected_sha)
    return {
        "schema": ATTESTATION_SCHEMA,
        "sha": expected_sha,
        "worktree": "clean",
        "platform": platform_key,
        "runtime_manifest_path": companion["runtime_manifest_path"],
        "runtime_manifest_sha256": companion["runtime_manifest_sha256"],
        "companion": {
            "relative_path": companion["relative_path"],
            "sha256": companion["sha256"],
        },
        "player": player,
    }


def validate_attestation_document(
    value: object,
    *,
    expected_platform: str | None = None,
) -> dict[str, Any]:
    """Validate the exact path-free document produced by :func:`attest_install`."""
    if expected_platform is not None and not isinstance(expected_platform, str):
        raise AttestationError("install_attestation_invalid")
    top_keys = {
        "schema",
        "sha",
        "worktree",
        "platform",
        "runtime_manifest_path",
        "runtime_manifest_sha256",
        "companion",
        "player",
    }
    companion_keys = {"relative_path", "sha256"}
    player_keys = {
        "version",
        "build_id",
        "bundle_sha256",
        "manifest_sha256",
        "relative_path",
    }
    if not isinstance(value, dict) or set(value) != top_keys:
        raise AttestationError("install_attestation_invalid")
    companion = value.get("companion")
    player = value.get("player")
    platform_key = value.get("platform")
    if expected_platform is None and isinstance(platform_key, str):
        expected_platform = (
            platform_key
            if platform_key in {"darwin-arm64", "linux-arm64"}
            else None
        )
    companion_path = {
        "darwin-arm64": (
            "runtime/opentunnel/v0.6.2/"
            "opentunnel-darwin-arm64/opentunnel"
        ),
        "linux-arm64": (
            "runtime/opentunnel/v0.6.2/"
            "opentunnel-linux-arm64/opentunnel"
        ),
    }.get(expected_platform)
    if (
        value.get("schema") != ATTESTATION_SCHEMA
        or not isinstance(value.get("sha"), str)
        or _SHA_RE.fullmatch(value["sha"]) is None
        or value.get("worktree") != "clean"
        or platform_key != expected_platform
        or expected_platform not in {"darwin-arm64", "linux-arm64"}
        or value.get("runtime_manifest_path") != _RUNTIME_MANIFEST
        or not isinstance(value.get("runtime_manifest_sha256"), str)
        or _SHA256_RE.fullmatch(value["runtime_manifest_sha256"]) is None
        or not isinstance(companion, dict)
        or set(companion) != companion_keys
        or companion.get("relative_path") != companion_path
        or not isinstance(companion.get("sha256"), str)
        or _SHA256_RE.fullmatch(companion["sha256"]) is None
        or not isinstance(player, dict)
        or set(player) != player_keys
        or player.get("relative_path") != "web/frontend/dist"
        or not isinstance(player.get("version"), str)
        or not isinstance(player.get("build_id"), str)
        or _PLAYER_VERSION_RE.fullmatch(player.get("version", "")) is None
        or _PLAYER_BUILD_ID_RE.fullmatch(player.get("build_id", "")) is None
        or not isinstance(player.get("bundle_sha256"), str)
        or not isinstance(player.get("manifest_sha256"), str)
        or _SHA256_RE.fullmatch(player["bundle_sha256"]) is None
        or _SHA256_RE.fullmatch(player["manifest_sha256"]) is None
    ):
        raise AttestationError("install_attestation_invalid")
    return value


def write_attestation(
    output_path: Path,
    document: dict[str, Any],
) -> None:
    """Create a sorted ASCII JSON file exclusively with private permissions."""
    validated = validate_attestation_document(document)
    encoded = (
        json.dumps(validated, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("ascii")
    descriptor: int | None = None
    created = False
    try:
        descriptor = os.open(
            output_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        created = True
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        if created:
            try:
                Path(output_path).unlink()
            except OSError:
                pass
        raise AttestationError("attestation_output_invalid") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    attest = commands.add_parser("attest")
    attest.add_argument("--install-root", required=True, type=Path)
    attest.add_argument("--expected-sha", required=True)
    attest.add_argument("--out", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.command != "attest":
            raise AttestationError("arguments_invalid")
        document = attest_install(args.install_root, args.expected_sha)
        write_attestation(args.out, document)
    except SystemExit:
        raise
    except AttestationError as exc:
        print("installed_attestation: FAIL " + exc.reason)
        return 1
    except Exception:
        print("installed_attestation: FAIL attestation_failed")
        return 1
    print("installed_attestation: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
