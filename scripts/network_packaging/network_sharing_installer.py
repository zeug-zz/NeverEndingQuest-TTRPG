# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Explicit coordinator for the pinned companion and player bundle installers."""

from __future__ import annotations

import argparse
import fcntl
import os
import platform
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from scripts.network_packaging import opentunnel_installer, player_assets_installer
from scripts.network_packaging.manifest import (
    ManifestError,
    PinnedManifest,
    load_pinned_manifest,
)
from scripts.network_packaging.player_assets_manifest import (
    PlayerAssetPin,
    PlayerAssetsManifest,
    PlayerAssetsManifestError,
    load_player_assets_manifest,
    release_asset_url,
)
from web.extensions.opentunnel_sharing.companion import (
    resolve_companion,
    verify_companion_digest,
)
from web.extensions.opentunnel_sharing.runtime_manifest import (
    ManifestError as RuntimeManifestError,
    RuntimeManifestSnapshot,
    load_companion_manifest,
    restore_runtime_manifest,
    snapshot_runtime_manifest,
    write_runtime_manifest,
)
from web.extensions.player.assets import PlayerClientAssetsError


@dataclass(frozen=True, slots=True)
class NetworkInstallResult:
    """Bounded result for one all-or-rollback network-sharing installation."""

    reason: str
    platform_key: str | None = None


def install_network_sharing(
    install_root: Path,
    *,
    downloader: Callable[..., object] | None = None,
    pinned_manifest: PinnedManifest | None = None,
    player_registry: PlayerAssetsManifest | None = None,
    system: str | None = None,
    machine: str | None = None,
) -> NetworkInstallResult:
    """Stage, verify, and activate both network-sharing components together.

    ``downloader`` is an in-process injection point for offline tests only. The
    production CLI binds the pinned GitHub transports directly and reads no
    download override from the environment.
    """
    selected_system = platform.system() if system is None else system
    selected_machine = platform.machine() if machine is None else machine
    platform_key = opentunnel_installer._platform_key(
        selected_system, selected_machine
    )
    if platform_key not in opentunnel_installer._SUPPORTED_PLATFORM_KEYS:
        return NetworkInstallResult("unsupported_platform", platform_key)

    repository_root = Path(__file__).resolve().parents[2]
    try:
        manifest = pinned_manifest or load_pinned_manifest(
            repository_root / "packaging/opentunnel-v0.6.2.manifest.json"
        )
        registry = player_registry or load_player_assets_manifest(
            repository_root / "packaging/player-assets.manifest.json"
        )
    except (ManifestError, PlayerAssetsManifestError):
        return NetworkInstallResult("manifest_invalid", platform_key)

    version = _latest_version(registry)
    if version is None:
        # The tracked player registry intentionally starts empty. Fail closed
        # before creating directories or touching either installed component.
        return NetworkInstallResult("player_bundle_unavailable", platform_key)
    pin = registry.versions[version]

    try:
        root = opentunnel_installer._validate_install_root(install_root)
        prior_manifest = snapshot_runtime_manifest(root)
        prior_player_identity = player_assets_installer._inspect_tree_or_missing(
            root / "web" / "frontend" / "dist"
        )
        companion_target = _companion_target(root, manifest, platform_key)
        prior_companion_digest = (
            opentunnel_installer._inspect_existing_asset(companion_target)
        )
        _validate_prior_component_metadata(
            root,
            manifest,
            prior_manifest,
            prior_companion_digest,
            platform_key,
        )
    except (
        OSError,
        PlayerClientAssetsError,
        RuntimeManifestError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        return NetworkInstallResult("install_failed", platform_key)

    if _components_match(
        root,
        manifest,
        pin,
        platform_key,
        selected_system,
        selected_machine,
    ):
        return NetworkInstallResult("already_installed", platform_key)

    lock_descriptor: int | None = None
    transaction_dir: Path | None = None
    prior_player_identity = None
    prior_companion_digest = None
    prior_manifest = None
    try:
        lock_descriptor = _acquire_transaction_lock(root)
        if lock_descriptor is None:
            return NetworkInstallResult("install_failed", platform_key)

        # Re-snapshot under the transaction lock so concurrent installer runs
        # cannot make the rollback identity stale.
        prior_manifest = snapshot_runtime_manifest(root)
        prior_player_identity = player_assets_installer._inspect_tree_or_missing(
            root / "web" / "frontend" / "dist"
        )
        companion_target = _companion_target(root, manifest, platform_key)
        prior_companion_digest = (
            opentunnel_installer._inspect_existing_asset(companion_target)
        )
        _validate_prior_component_metadata(
            root,
            manifest,
            prior_manifest,
            prior_companion_digest,
            platform_key,
        )
        if _components_match(
            root,
            manifest,
            pin,
            platform_key,
            selected_system,
            selected_machine,
        ):
            return NetworkInstallResult("already_installed", platform_key)

        transaction_dir = _create_transaction_directory(root)
        staging_root = transaction_dir / "candidate-root"
        staging_root.mkdir(mode=0o700)

        if downloader is None:
            player_downloader, companion_downloader = _production_downloaders(
                manifest, pin
            )
        else:
            player_downloader = downloader
            companion_downloader = downloader

        player_result = player_assets_installer.install_player_assets(
            staging_root,
            version,
            registry,
            downloader=player_downloader,
        )
        if player_result.reason not in {"installed", "already_installed"}:
            return NetworkInstallResult(
                "player_bundle_" + player_result.reason, platform_key
            )

        companion_result = opentunnel_installer.install_companion(
            staging_root,
            manifest,
            platform_key=platform_key,
            downloader=companion_downloader,
            system=selected_system,
            machine=selected_machine,
        )
        if companion_result.reason not in {"installed", "already_installed"}:
            return NetworkInstallResult(
                "companion_" + companion_result.reason, platform_key
            )

        staged_player = staging_root / "web" / "frontend" / "dist"
        staged_player_identity = player_assets_installer._inspect_tree_or_missing(
            staged_player
        )
        if (
            staged_player_identity is None
            or not player_assets_installer._matches_pin(staged_player_identity, pin)
        ):
            return NetworkInstallResult("player_bundle_asset_mismatch", platform_key)

        staged_companion = _companion_target(staging_root, manifest, platform_key)
        staged_companion_digest = opentunnel_installer._inspect_existing_asset(
            staged_companion
        )
        if staged_companion_digest != manifest.platforms[platform_key].sha256:
            return NetworkInstallResult("companion_asset_mismatch", platform_key)
        if not _staged_manifest_matches(
            staging_root,
            manifest,
            platform_key,
            selected_system,
            selected_machine,
        ):
            return NetworkInstallResult("companion_manifest_mismatch", platform_key)

        activation_result = _activate_candidates(
            root,
            staging_root,
            manifest,
            pin,
            platform_key,
            selected_system,
            selected_machine,
            prior_player_identity,
            prior_companion_digest,
            prior_manifest,
        )
        return NetworkInstallResult(activation_result, platform_key)
    except KeyboardInterrupt:
        raise
    except (
        OSError,
        PlayerClientAssetsError,
        RuntimeManifestError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        return NetworkInstallResult("install_failed", platform_key)
    finally:
        if transaction_dir is not None:
            _cleanup_transaction_directory(transaction_dir)
        if lock_descriptor is not None:
            _release_transaction_lock(lock_descriptor)


def _latest_version(registry: PlayerAssetsManifest) -> str | None:
    """Choose the numerically greatest version from the strict pin registry."""
    if not isinstance(registry, PlayerAssetsManifest) or not registry.versions:
        return None
    try:
        return max(
            registry.versions,
            key=lambda value: tuple(int(part) for part in value.split(".")),
        )
    except (AttributeError, TypeError, ValueError):
        return None


def _production_downloaders(
    manifest: PinnedManifest,
    pin: PlayerAssetPin,
) -> tuple[Callable[..., object], Callable[..., object]]:
    """Bind production download calls to the committed release identities."""
    player_asset_names = frozenset(
        {pin.release_asset_name, pin.metadata_asset_name}
    )

    def download_player(
        url: str,
        destination: Path,
        *,
        timeout_seconds: int,
        max_bytes: int,
    ) -> None:
        expected_urls = {
            release_asset_url(pin, pin.release_asset_name),
            release_asset_url(pin, pin.metadata_asset_name),
        }
        if url not in expected_urls:
            raise opentunnel_installer.DownloadSecurityError(
                "download URL is not an approved player asset"
            )
        player_assets_installer.download_player_release_asset(
            url,
            destination,
            release_url=player_assets_installer.PLAYER_RELEASE_BASE + pin.tag,
            asset_names=player_asset_names,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
        )

    def download_companion(
        url: str,
        destination: Path,
        *,
        timeout_seconds: int,
        max_bytes: int,
    ) -> None:
        allowed_urls = {
            manifest.sha256sums_provenance.url,
            *(
                manifest.release_url + "/" + item.asset_name
                for item in manifest.platforms.values()
            ),
        }
        if url not in allowed_urls:
            raise opentunnel_installer.DownloadSecurityError(
                "download URL is not an approved companion asset"
            )
        opentunnel_installer.download_release_asset(
            url,
            destination,
            release_url=manifest.release_url,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
        )

    return download_player, download_companion


def _components_match(
    root: Path,
    manifest: PinnedManifest,
    pin: PlayerAssetPin,
    platform_key: str,
    system: str,
    machine: str,
) -> bool:
    try:
        player_identity = player_assets_installer._inspect_tree_or_missing(
            root / "web" / "frontend" / "dist"
        )
        if (
            player_identity is None
            or not player_assets_installer._matches_pin(player_identity, pin)
        ):
            return False
        installed_manifest = load_companion_manifest(root)
        expected = {
            "asset_stem": manifest.platforms[platform_key].asset_stem,
            "sha256": manifest.platforms[platform_key].sha256,
        }
        if installed_manifest.get(platform_key) != expected:
            return False
        resolution = resolve_companion(
            root,
            installed_manifest,
            system=system,
            machine=machine,
        )
        return bool(
            resolution.state == "resolved"
            and resolution.path
            == (
                _companion_target(root, manifest, platform_key) / "opentunnel"
            ).resolve(
                strict=True
            )
            and resolution.expected_sha256 == expected["sha256"]
            and opentunnel_installer._is_mode_0755_regular(resolution.path)
            and verify_companion_digest(resolution.path, expected["sha256"])
        )
    except (
        OSError,
        PlayerClientAssetsError,
        RuntimeManifestError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        return False


def _validate_prior_component_metadata(
    root: Path,
    manifest: PinnedManifest,
    prior_manifest: RuntimeManifestSnapshot | None,
    prior_companion_digest: str | None,
    platform_key: str,
) -> None:
    if prior_manifest is None:
        return
    installed_manifest = load_companion_manifest(root)
    entry = installed_manifest.get(platform_key)
    if entry is None:
        return
    pin = manifest.platforms[platform_key]
    if (
        entry["asset_stem"] != pin.asset_stem
        or prior_companion_digest is None
        or entry["sha256"] != prior_companion_digest
    ):
        raise RuntimeError("installed companion metadata does not match its payload")


def _staged_manifest_matches(
    staging_root: Path,
    manifest: PinnedManifest,
    platform_key: str,
    system: str,
    machine: str,
) -> bool:
    try:
        installed_manifest = load_companion_manifest(staging_root)
        expected = {
            "asset_stem": manifest.platforms[platform_key].asset_stem,
            "sha256": manifest.platforms[platform_key].sha256,
        }
        return bool(
            installed_manifest.get(platform_key) == expected
            and opentunnel_installer._verify_promoted_asset(
                staging_root,
                opentunnel_installer._resolver_manifest(manifest),
                manifest.platforms[platform_key],
                platform_key,
                system,
                machine,
            )
        )
    except (
        OSError,
        RuntimeManifestError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        return False


def _companion_target(
    root: Path,
    manifest: PinnedManifest,
    platform_key: str,
) -> Path:
    pin = manifest.platforms[platform_key]
    return root / "runtime" / "opentunnel" / "v0.6.2" / pin.asset_stem


def _acquire_transaction_lock(root: Path) -> int | None:
    descriptor = os.open(
        root,
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0),
    )
    metadata = os.fstat(descriptor)
    path_metadata = root.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or (
        metadata.st_dev,
        metadata.st_ino,
    ) != (path_metadata.st_dev, path_metadata.st_ino):
        os.close(descriptor)
        raise ValueError("install root changed before acquiring its lock")
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    return descriptor


def _release_transaction_lock(descriptor: int) -> None:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _create_transaction_directory(root: Path) -> Path:
    runtime_root = opentunnel_installer._ensure_directory_chain(root, ("runtime",))
    staging_root = runtime_root / ".network-sharing-staging"
    opentunnel_installer._ensure_private_staging_root(staging_root)
    transaction_dir = Path(
        tempfile.mkdtemp(prefix="transaction-", dir=str(staging_root))
    )
    opentunnel_installer._verify_private_directory(transaction_dir)
    return transaction_dir


def _activate_candidates(
    root: Path,
    staging_root: Path,
    manifest: PinnedManifest,
    player_pin: PlayerAssetPin,
    platform_key: str,
    system: str,
    machine: str,
    prior_player_identity: player_assets_installer._TreeIdentity | None,
    prior_companion_digest: str | None,
    prior_manifest: RuntimeManifestSnapshot | None,
) -> str:
    player_parent = opentunnel_installer._ensure_directory_chain(
        root, ("web", "frontend")
    )
    opentunnel_installer._ensure_directory_chain(
        root, ("runtime", "opentunnel", "v0.6.2")
    )
    player_target = player_parent / "dist"
    companion_target = _companion_target(root, manifest, platform_key)
    staged_player = staging_root / "web" / "frontend" / "dist"
    staged_companion = _companion_target(
        staging_root, manifest, platform_key
    )
    # Backups live in this transaction directory, alongside candidate-root.
    transaction_dir = staging_root.parent
    backup_root = transaction_dir / "backups"
    backup_root.mkdir(mode=0o700)
    player_backup = backup_root / "player-dist"
    companion_backup = backup_root / "opentunnel"

    staged_player_identity = player_assets_installer._inspect_tree_or_missing(
        staged_player
    )
    staged_companion_digest = opentunnel_installer._inspect_existing_asset(
        staged_companion
    )
    if (
        staged_player_identity is None
        or staged_companion_digest != manifest.platforms[platform_key].sha256
    ):
        return "install_failed"

    if (
        snapshot_runtime_manifest(root) != prior_manifest
        or player_assets_installer._inspect_tree_or_missing(player_target)
        != prior_player_identity
        or opentunnel_installer._inspect_existing_asset(companion_target)
        != prior_companion_digest
    ):
        return "install_failed"

    try:
        if prior_player_identity is not None:
            os.replace(player_target, player_backup)
        if prior_companion_digest is not None:
            os.replace(companion_target, companion_backup)
        os.replace(staged_player, player_target)
        os.replace(staged_companion, companion_target)

        promoted_player = player_assets_installer._inspect_tree_or_missing(
            player_target
        )
        if (
            promoted_player is None
            or not player_assets_installer._matches_pin(promoted_player, player_pin)
            or not opentunnel_installer._verify_promoted_asset(
                root,
                opentunnel_installer._resolver_manifest(manifest),
                manifest.platforms[platform_key],
                platform_key,
                system,
                machine,
            )
        ):
            raise RuntimeError("promoted components did not validate")

        write_runtime_manifest(root, manifest, platform_key)
        if not _components_match(
            root, manifest, player_pin, platform_key, system, machine
        ):
            raise RuntimeError("activated components did not validate")
    except (
        OSError,
        PlayerClientAssetsError,
        RuntimeManifestError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        restored = _restore_payloads(
            player_target,
            companion_target,
            player_backup,
            companion_backup,
            prior_player_identity,
            prior_companion_digest,
            staged_player_identity,
            staged_companion_digest,
        )
        manifest_restored = restore_runtime_manifest(root, prior_manifest)
        if not restored or not manifest_restored:
            return "rollback_failed"
        return "install_failed"
    except KeyboardInterrupt:
        restored = _restore_payloads(
            player_target,
            companion_target,
            player_backup,
            companion_backup,
            prior_player_identity,
            prior_companion_digest,
            staged_player_identity,
            staged_companion_digest,
        )
        manifest_restored = restore_runtime_manifest(root, prior_manifest)
        if not restored or not manifest_restored:
            raise RuntimeError("network sharing rollback failed") from None
        raise

    # Only now, after both payloads and the final runtime manifest validate,
    # may the retained old payloads be removed by transaction cleanup.
    return "installed"


def _restore_payloads(
    player_target: Path,
    companion_target: Path,
    player_backup: Path,
    companion_backup: Path,
    prior_player_identity: player_assets_installer._TreeIdentity | None,
    prior_companion_digest: str | None,
    staged_player_identity: player_assets_installer._TreeIdentity | None,
    staged_companion_digest: str | None,
) -> bool:
    try:
        player_ok = _restore_one_payload(
            player_target,
            player_backup,
            prior_player_identity,
            lambda path: player_assets_installer._inspect_tree_or_missing(path),
            player_assets_installer._remove_real_directory,
            staged_player_identity,
        )
        companion_ok = _restore_one_payload(
            companion_target,
            companion_backup,
            prior_companion_digest,
            opentunnel_installer._inspect_existing_asset,
            opentunnel_installer._remove_real_directory,
            staged_companion_digest,
        )
        return player_ok and companion_ok
    except (OSError, PlayerClientAssetsError, RuntimeError, TypeError, ValueError):
        return False


def _restore_one_payload(
    target: Path,
    backup: Path,
    prior_identity: object,
    inspect: Callable[[Path], object],
    remove_directory: Callable[[Path, Path], None],
    candidate_identity: object,
) -> bool:
    backup_exists = opentunnel_installer._path_exists(backup)
    current_identity = inspect(target)
    if backup_exists:
        if current_identity is not None:
            if current_identity == prior_identity:
                return False
            if current_identity != candidate_identity:
                return False
            remove_directory(target, target.parent)
        os.replace(backup, target)
        return inspect(target) == prior_identity
    if current_identity == prior_identity:
        return True
    if prior_identity is not None or current_identity is None:
        return False
    remove_directory(target, target.parent)
    return inspect(target) is None


def _cleanup_transaction_directory(transaction_dir: Path) -> None:
    try:
        metadata = transaction_dir.lstat()
        if (
            stat.S_ISLNK(metadata.st_mode)
            or not stat.S_ISDIR(metadata.st_mode)
            or metadata.st_uid != os.getuid()
        ):
            return
        shutil.rmtree(transaction_dir)
        staging_root = transaction_dir.parent
        staging_metadata = staging_root.lstat()
        if (
            not stat.S_ISLNK(staging_metadata.st_mode)
            and stat.S_ISDIR(staging_metadata.st_mode)
            and staging_metadata.st_uid == os.getuid()
        ):
            staging_root.rmdir()
            runtime_root = staging_root.parent
            try:
                runtime_metadata = runtime_root.lstat()
            except FileNotFoundError:
                return
            if (
                not stat.S_ISLNK(runtime_metadata.st_mode)
                and stat.S_ISDIR(runtime_metadata.st_mode)
                and runtime_metadata.st_uid == os.getuid()
            ):
                runtime_root.rmdir()
    except OSError:
        return


def main(argv: list[str] | None = None) -> int:
    """Run the explicit, provider-free-by-default installation action."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-root", required=True)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args(argv)
    if not args.install:
        print("Network sharing installation: refused (explicit --install required)")
        return 2

    result = install_network_sharing(Path(args.install_root))
    print("Network sharing installation: " + result.reason)
    return 0 if result.reason in {"installed", "already_installed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
