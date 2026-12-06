# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free macOS network-sharing installer integration tests."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from unittest import mock

from scripts.network_packaging import (
    build_player_bundle,
    network_sharing_installer,
    opentunnel_installer,
    player_assets_installer,
)
from scripts.network_packaging.manifest import (
    PinnedManifest,
    load_pinned_manifest,
)
from scripts.network_packaging.player_assets_manifest import (
    PlayerAssetPin,
    PlayerAssetsManifest,
    parse_player_assets_manifest,
    release_asset_url,
)
from web.extensions.opentunnel_sharing.runtime_manifest import (
    load_companion_manifest,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_MANIFEST = PROJECT_ROOT / "packaging/opentunnel-v0.6.2.manifest.json"
MACOS_INSTALLER = PROJECT_ROOT / "install_neverendingquest_macos.sh"
LINUX_INSTALLER = PROJECT_ROOT / "install_neverendingquest_linux.sh"
MAX_SHELL_SANDBOX_PATH_BYTES = 80
SOURCE_COMMIT_PREFIX = "0123456789abcdef0123456789abcdef01234567"
JS_ASSET_NAME = "player-AbCdEfGh.js"
CSS_ASSET_NAME = "player-Style1234.css"
CSRF_PLACEHOLDER = "__NEQ_PRELOGIN_CSRF_NONCE__"


class FakeDownloader:
    """Local byte map implementing the installer downloader contract."""

    def __init__(self, files: dict[str, bytes | BaseException]) -> None:
        self.files = files
        self.calls: list[str] = []

    def __call__(
        self,
        url: str,
        destination: Path,
        *,
        timeout_seconds: int,
        max_bytes: int,
    ) -> None:
        self.calls.append(url)
        if timeout_seconds < 1 or max_bytes < 1:
            raise AssertionError("installer must pass positive download bounds")
        result = self.files.get(url)
        if isinstance(result, BaseException):
            raise result
        if result is None:
            raise AssertionError("unexpected download URL: " + url)
        if len(result) > max_bytes:
            raise AssertionError("fake response exceeds supplied size cap")
        destination.write_bytes(result)


class NetworkInstallerUpdateTests(unittest.TestCase):
    """Exercise both installers and combined component rollback offline."""

    def setUp(self) -> None:
        Path("tmp").mkdir(exist_ok=True)
        self._temporary = tempfile.TemporaryDirectory(
            prefix="network-installer-update-", dir="tmp"
        )
        self.addCleanup(self._temporary.cleanup)
        self.scratch = Path(self._temporary.name)
        self.manifest = load_pinned_manifest(SOURCE_MANIFEST)

    def test_empty_release_registry_fails_closed_before_root_mutation(self) -> None:
        root = self.scratch / "empty-registry-root"
        root.mkdir()
        registry = parse_player_assets_manifest({"versions": {}})
        downloader = FakeDownloader({})

        result = network_sharing_installer.install_network_sharing(
            root,
            downloader=downloader,
            pinned_manifest=self.manifest,
            player_registry=registry,
            system="Darwin",
            machine="arm64",
        )

        self.assertEqual(result.reason, "player_bundle_unavailable")
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(downloader.calls, [])

    def test_unsupported_platform_refuses_before_root_mutation(self) -> None:
        root = self.scratch / "unsupported-root"
        root.mkdir()
        _player_pin, registry, _player_files = self._player_release(
            "1.2.3", b"player-v1\n"
        )
        downloader = FakeDownloader({})

        result = network_sharing_installer.install_network_sharing(
            root,
            downloader=downloader,
            pinned_manifest=self.manifest,
            player_registry=registry,
            system="Linux",
            machine="x86_64",
        )

        self.assertEqual(result.reason, "unsupported_platform")
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(downloader.calls, [])

    def test_successful_install_preserves_campaign_and_profile_state(self) -> None:
        root = self._root_with_user_state("successful-install")
        user_state_before = _snapshot_user_state_hashes(root)
        _player_pin, registry, player_files = self._player_release(
            "1.2.3", b"player-v1\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel v1 fixture\n"
        )
        downloader = FakeDownloader({**player_files, **companion_files})

        with self._network_guards():
            result = network_sharing_installer.install_network_sharing(
                root,
                downloader=downloader,
                pinned_manifest=manifest,
                player_registry=registry,
                system="Darwin",
                machine="arm64",
            )

        self.assertEqual(result.reason, "installed")
        self.assertEqual(len(downloader.calls), 4)
        self.assertEqual(
            _read_sentinels(root),
            (
                b"campaign remains",
                b"character remains",
                b'{"party":"unchanged"}',
                b"other profile remains",
            ),
        )
        self.assertEqual(_snapshot_user_state_hashes(root), user_state_before)
        installed_player = root / "web/frontend/dist"
        self.assertTrue((installed_player / "player-manifest.json").is_file())
        installed_companion = root / manifest.platforms["darwin-arm64"].runtime_path
        self.assertEqual(
            installed_companion.read_bytes(), b"OpenTunnel v1 fixture\n"
        )
        runtime_manifest = root / "runtime/opentunnel/v0.6.2/manifest.json"
        self.assertTrue(runtime_manifest.is_file())
        staging_root = root / "runtime/.network-sharing-staging"
        self.assertFalse(staging_root.exists())

    def test_failed_update_restores_both_payloads_manifest_and_user_state(self) -> None:
        root = self._root_with_user_state("failed-update")
        old_pin, old_registry, old_player_files = self._player_release(
            "1.2.3", b"player-old\n"
        )
        old_manifest, old_companion_files = self._companion_release(
            b"OpenTunnel old fixture\n"
        )
        first_downloader = FakeDownloader(
            {**old_player_files, **old_companion_files}
        )
        first_result = network_sharing_installer.install_network_sharing(
            root,
            downloader=first_downloader,
            pinned_manifest=old_manifest,
            player_registry=old_registry,
            system="Darwin",
            machine="arm64",
        )
        self.assertEqual(first_result.reason, "installed")

        old_player_tree = _snapshot_tree(root / "web/frontend/dist")
        old_companion_path = (
            root / old_manifest.platforms["darwin-arm64"].runtime_path
        )
        old_companion_bytes = old_companion_path.read_bytes()
        runtime_manifest_path = root / "runtime/opentunnel/v0.6.2/manifest.json"
        old_runtime_manifest = runtime_manifest_path.read_bytes()
        old_sentinels = _read_sentinels(root)

        new_pin, new_registry, new_player_files = self._player_release(
            "1.2.4", b"player-new\n"
        )
        new_manifest, new_companion_files = self._companion_release(
            b"OpenTunnel new fixture\n"
        )
        new_files = {**new_player_files, **new_companion_files}
        new_downloader = FakeDownloader(new_files)

        with self._network_guards():
            with mock.patch.object(
                network_sharing_installer,
                "write_runtime_manifest",
                side_effect=OSError("simulated final activation failure"),
            ):
                update_result = network_sharing_installer.install_network_sharing(
                    root,
                    downloader=new_downloader,
                    pinned_manifest=new_manifest,
                    player_registry=new_registry,
                    system="Darwin",
                    machine="arm64",
                )

        self.assertEqual(update_result.reason, "install_failed")
        self.assertEqual(_snapshot_tree(root / "web/frontend/dist"), old_player_tree)
        self.assertEqual(old_companion_path.read_bytes(), old_companion_bytes)
        self.assertEqual(runtime_manifest_path.read_bytes(), old_runtime_manifest)
        self.assertEqual(_read_sentinels(root), old_sentinels)
        self.assertEqual(len(new_downloader.calls), 4)
        self.assertNotEqual(old_pin.version, new_pin.version)

    def test_tampered_companion_archive_keeps_prior_install_byte_identical(self) -> None:
        root, prior_files = self._install_good_baseline(
            "tampered-companion-archive"
        )
        new_pin, new_registry, player_files = self._player_release(
            "1.2.4", b"player-new\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel new fixture\n"
        )
        companion_pin = manifest.platforms["darwin-arm64"]
        tampered_executable = b"OpenTunnel v2 fixture\n"
        tampered_archive = _tar_bytes("opentunnel", tampered_executable)
        self.assertLessEqual(len(tampered_archive), companion_pin.archive_size_bytes)
        self.assertNotEqual(
            hashlib.sha256(tampered_archive).hexdigest(),
            companion_pin.archive_sha256,
        )
        self.assertNotEqual(
            hashlib.sha256(tampered_executable).hexdigest(), companion_pin.sha256
        )
        archive_url = manifest.release_url + "/" + companion_pin.asset_name
        companion_files[archive_url] = tampered_archive
        expected_calls = self._expected_player_calls(new_pin) + [
            manifest.sha256sums_provenance.url,
            archive_url,
        ]

        self._assert_rejected_update(
            root,
            prior_files,
            new_registry,
            manifest,
            {**player_files, **companion_files},
            expected_reason="companion_checksum_mismatch",
            expected_calls=expected_calls,
        )

    def test_tampered_player_bundle_size_and_digest_keeps_prior_install(self) -> None:
        root, prior_files = self._install_good_baseline("tampered-player-bundle")
        new_pin, new_registry, player_files = self._player_release(
            "1.2.4", b"player-new\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel new fixture\n"
        )
        archive_url = release_asset_url(new_pin, new_pin.release_asset_name)
        bundle = player_files[archive_url]
        player_files[archive_url] = bundle[:-1]
        self.assertNotEqual(
            len(player_files[archive_url]), new_pin.size
        )
        self.assertNotEqual(
            hashlib.sha256(player_files[archive_url]).hexdigest(),
            new_pin.outer_sha256,
        )

        self._assert_rejected_update(
            root,
            prior_files,
            new_registry,
            manifest,
            {**player_files, **companion_files},
            expected_reason="player_bundle_checksum_mismatch",
            expected_calls=self._expected_player_calls(new_pin),
        )

    def test_tampered_player_sidecar_keeps_prior_install_byte_identical(self) -> None:
        root, prior_files = self._install_good_baseline(
            "tampered-player-sidecar"
        )
        new_pin, new_registry, player_files = self._player_release(
            "1.2.4", b"player-new\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel new fixture\n"
        )
        sidecar_url = release_asset_url(new_pin, new_pin.metadata_asset_name)
        sidecar = json.loads(player_files[sidecar_url].decode("ascii"))
        sidecar["outer_size"] += 1
        player_files[sidecar_url] = (
            json.dumps(sidecar, sort_keys=True) + "\n"
        ).encode("ascii")

        self._assert_rejected_update(
            root,
            prior_files,
            new_registry,
            manifest,
            {**player_files, **companion_files},
            expected_reason="player_bundle_metadata_mismatch",
            expected_calls=[sidecar_url],
        )

    def test_tampered_sha256sums_entry_keeps_prior_install_byte_identical(self) -> None:
        root, prior_files = self._install_good_baseline(
            "tampered-companion-sums-entry"
        )
        new_pin, new_registry, player_files = self._player_release(
            "1.2.4", b"player-new\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel new fixture\n"
        )
        companion_pin = manifest.platforms["darwin-arm64"]
        wrong_digest = "0" * 64
        if wrong_digest == companion_pin.archive_sha256:
            wrong_digest = "1" * 64
        tampered_sums = (
            wrong_digest + "  " + companion_pin.asset_name + "\n"
        ).encode("ascii")
        sums_url = manifest.sha256sums_provenance.url
        companion_files[sums_url] = tampered_sums
        manifest = replace(
            manifest,
            sha256sums_provenance=replace(
                manifest.sha256sums_provenance,
                sha256=hashlib.sha256(tampered_sums).hexdigest(),
                size_bytes=len(tampered_sums),
            ),
        )
        archive_url = manifest.release_url + "/" + companion_pin.asset_name
        self.assertNotEqual(wrong_digest, companion_pin.archive_sha256)

        self._assert_rejected_update(
            root,
            prior_files,
            new_registry,
            manifest,
            {**player_files, **companion_files},
            expected_reason="companion_sums_mismatch",
            expected_calls=self._expected_player_calls(new_pin)
            + [sums_url, archive_url],
        )

    def test_shell_rejects_hostile_arguments_before_any_install_mutation(self) -> None:
        harness = self._create_shell_harness()
        for arguments in (
            ["--install-network-sharing", "--install-network-sharing"],
            ["--app-dir"],
            ["--app-dir", str(self.scratch / "app-dir")],
            [
                "--app-dir=" + str(self.scratch / "first-app-dir"),
                "--app-dir=" + str(self.scratch / "second-app-dir"),
            ],
            ["--unknown"],
            ["unexpected-position"],
            ["--help"],
        ):
            with self.subTest(arguments=arguments):
                completed = harness.run(*arguments)
                self.assertEqual(completed.returncode, 2)
                self.assertFalse((harness.install_root / ".venv").exists())
                self.assertFalse((harness.install_root / "config.py").exists())
                self.assertFalse(
                    (harness.install_root / "launch_game.command").exists()
                )
                self.assertFalse((harness.install_root / "party_tracker.json").exists())
                self.assertFalse(harness.helper_log.exists())
                self.assertFalse(harness.git_log.exists())

    def test_macos_app_dir_defaults_to_applications(self) -> None:
        harness = self._create_shell_harness()

        completed = harness.run()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(
            "Launcher app: /Applications/NeverEndingQuest Server.app",
            completed.stdout,
        )
        self.assertNotIn("App directory override:", completed.stdout)

    def test_macos_app_dir_override_success_and_network_flag_orders(self) -> None:
        for network_flag_first in (False, True):
            with self.subTest(network_flag_first=network_flag_first):
                harness = self._create_shell_harness()
                self._seed_shell_user_state(harness)
                icon_source = harness.install_root / "dm_logo.png"
                icon_source.write_bytes(b"fake icon input")
                app_dir = harness.scratch / "sandbox app directory"
                app_path = app_dir / "NeverEndingQuest Server.app"
                user_state_before = _snapshot_user_state_hashes(
                    harness.install_root
                )
                app_dir_argument = "--app-dir=" + str(app_dir)
                arguments = (
                    ["--install-network-sharing", app_dir_argument]
                    if network_flag_first
                    else [app_dir_argument, "--install-network-sharing"]
                )

                completed = harness.run(*arguments, input_text="y\n")

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertTrue(
                    (app_path / "Contents/Resources/neq-launcher.marker").is_file()
                )
                override_line = (
                    "App directory override: %s "
                    "(sandbox install; /Applications not used)" % app_dir
                )
                self.assertEqual(completed.stdout.count(override_line), 2)
                self.assertIn(str(app_path), completed.stdout)
                self.assertTrue(
                    (harness.home / "NeverEndingQuest-TTRPG" / "launch_game.command")
                    .is_file()
                )
                self.assertFalse(harness.sudo_log.exists())
                self.assertFalse(harness.open_log.exists())
                self.assertEqual(
                    harness.helper_log.read_text(encoding="ascii").strip(),
                    "-m scripts.network_packaging.network_sharing_installer "
                    "--install-root "
                    + str(harness.install_root)
                    + " --install",
                )
                self.assertEqual(
                    _snapshot_user_state_hashes(harness.install_root),
                    user_state_before,
                )
                for log_path in (
                    harness.cp_log,
                    harness.rm_log,
                    harness.sudo_log,
                    harness.open_log,
                ):
                    if log_path.exists():
                        self.assertNotRegex(
                            log_path.read_text(encoding="ascii"),
                            r"(^|[\s])/?Applications(?:/|\s|$)",
                        )

    def test_macos_app_dir_override_rejects_invalid_values_before_mutation(self) -> None:
        invalid_values = (
            "relative/path",
            "",
            "/sandbox/../unsafe",
            "/sandbox/line\nbreak",
            "/sandbox/control\x01char",
            "/",
            "/" + ("a" * 1024),
            "/sandbox/multiple-slashes//",
        )
        for value in invalid_values:
            with self.subTest(value=repr(value)):
                harness = self._create_shell_harness()
                self._seed_shell_user_state(harness)
                user_state_before = _snapshot_user_state_hashes(
                    harness.install_root
                )
                completed = harness.run("--app-dir=" + value)

                self.assertEqual(completed.returncode, 2)
                if value:
                    self.assertNotIn(value, completed.stderr)
                self.assertFalse(harness.git_log.exists())
                self.assertFalse(harness.python_log.exists())
                self.assertFalse(harness.mktemp_log.exists())
                self.assertFalse(harness.sudo_log.exists())
                self.assertEqual(
                    _snapshot_user_state_hashes(harness.install_root),
                    user_state_before,
                )
                self.assertFalse((harness.install_root / ".venv").exists())

    def test_macos_app_dir_override_trailing_slash_is_normalized(self) -> None:
        harness = self._create_shell_harness()
        app_dir = harness.scratch / "normalized app directory"

        completed = harness.run("--app-dir=" + str(app_dir) + "/")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((app_dir / "NeverEndingQuest Server.app").is_dir())
        self.assertIn(
            "App directory override: %s (sandbox install; /Applications not used)"
            % app_dir,
            completed.stdout,
        )

    def test_macos_app_dir_override_treats_shell_metacharacters_as_literal(self) -> None:
        harness = self._create_shell_harness()
        self._seed_shell_user_state(harness)
        sentinel = harness.scratch / "pwned"
        app_dir = harness.scratch / "$(touch pwned);'quoted\"`backtick`"
        user_state_before = _snapshot_user_state_hashes(harness.install_root)

        completed = harness.run(
            "--app-dir=" + str(app_dir),
            input_text="y\n",
            cwd=harness.scratch,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((app_dir / "NeverEndingQuest Server.app").is_dir())
        self.assertFalse(sentinel.exists())
        self.assertFalse(harness.open_log.exists())
        self.assertFalse(harness.sudo_log.exists())
        self.assertEqual(
            _snapshot_user_state_hashes(harness.install_root), user_state_before
        )

    def test_macos_app_dir_override_refuses_symlinked_directory(self) -> None:
        harness = self._create_shell_harness()
        target_dir = harness.scratch / "real app directory"
        target_dir.mkdir()
        app_dir = harness.scratch / "symlink app directory"
        app_dir.symlink_to(target_dir, target_is_directory=True)
        self._seed_shell_user_state(harness)
        user_state_before = _snapshot_user_state_hashes(harness.install_root)

        completed = harness.run("--app-dir=" + str(app_dir))

        self.assertEqual(completed.returncode, 1)
        self.assertIn("must not be a symbolic link", completed.stderr)
        self.assertFalse(harness.git_log.exists())
        self.assertFalse(harness.mktemp_log.exists())
        self.assertFalse(harness.sudo_log.exists())
        self.assertEqual(
            _snapshot_user_state_hashes(harness.install_root), user_state_before
        )
        self.assertEqual(list(target_dir.iterdir()), [])

    def test_macos_app_dir_override_refuses_non_neq_bundle_byte_identically(
        self,
    ) -> None:
        harness = self._create_shell_harness()
        app_dir = harness.scratch / "existing app directory"
        app_path = app_dir / "NeverEndingQuest Server.app"
        resources = app_path / "Contents/Resources"
        resources.mkdir(parents=True)
        prior_bundle = resources / "user-data.bin"
        prior_bundle.write_bytes(b"not an NEQ launcher")
        prior_bytes = _snapshot_files(app_path)
        self._seed_shell_user_state(harness)
        user_state_before = _snapshot_user_state_hashes(harness.install_root)

        completed = harness.run("--app-dir=" + str(app_dir))

        self.assertEqual(completed.returncode, 1)
        self.assertIn("Refusing to replace", completed.stderr)
        self.assertEqual(_snapshot_files(app_path), prior_bytes)
        self.assertFalse(harness.git_log.exists())
        self.assertFalse(harness.mktemp_log.exists())
        self.assertFalse(harness.sudo_log.exists())
        self.assertEqual(
            _snapshot_user_state_hashes(harness.install_root), user_state_before
        )

    def test_macos_app_dir_override_refuses_bundle_file_or_symlink(self) -> None:
        for bundle_kind in ("file", "symlink"):
            with self.subTest(bundle_kind=bundle_kind):
                harness = self._create_shell_harness()
                app_dir = harness.scratch / "invalid bundle app directory"
                app_dir.mkdir()
                app_path = app_dir / "NeverEndingQuest Server.app"
                target = harness.scratch / "unrelated bundle target"
                if bundle_kind == "file":
                    app_path.write_bytes(b"not a bundle")
                    prior_bytes = app_path.read_bytes()
                else:
                    target.mkdir()
                    (target / "keep.bin").write_bytes(b"unrelated bundle")
                    prior_bytes = (target / "keep.bin").read_bytes()
                    app_path.symlink_to(target, target_is_directory=True)
                self._seed_shell_user_state(harness)
                user_state_before = _snapshot_user_state_hashes(
                    harness.install_root
                )

                completed = harness.run("--app-dir=" + str(app_dir))

                self.assertEqual(completed.returncode, 1)
                self.assertIn("Refusing to replace", completed.stderr)
                self.assertFalse(harness.git_log.exists())
                self.assertFalse(harness.sudo_log.exists())
                if bundle_kind == "file":
                    self.assertEqual(app_path.read_bytes(), prior_bytes)
                else:
                    self.assertTrue(app_path.is_symlink())
                    self.assertEqual((target / "keep.bin").read_bytes(), prior_bytes)
                self.assertEqual(
                    _snapshot_user_state_hashes(harness.install_root),
                    user_state_before,
                )

    def test_macos_app_dir_override_replaces_marked_neq_bundle(self) -> None:
        harness = self._create_shell_harness()
        app_dir = harness.scratch / "existing NEQ app directory"
        app_path = app_dir / "NeverEndingQuest Server.app"
        marker = app_path / "Contents/Resources/neq-launcher.marker"
        marker.parent.mkdir(parents=True)
        marker.write_text(
            "NEQ macOS launcher bundle marker v1\n", encoding="ascii"
        )
        (marker.parent / "old-launcher-data").write_bytes(b"old bundle")

        completed = harness.run("--app-dir=" + str(app_dir))

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(marker.is_file())
        self.assertFalse((marker.parent / "old-launcher-data").exists())
        self.assertFalse(harness.sudo_log.exists())

    def test_macos_app_dir_override_unwritable_directory_fails_without_sudo(
        self,
    ) -> None:
        harness = self._create_shell_harness()
        app_dir = harness.scratch / "unwritable app directory"
        app_dir.mkdir()
        app_dir.chmod(0o555)
        self._seed_shell_user_state(harness)
        user_state_before = _snapshot_user_state_hashes(harness.install_root)

        completed = harness.run("--app-dir=" + str(app_dir))

        self.assertEqual(completed.returncode, 1)
        self.assertIn("not writable by the current user", completed.stderr)
        self.assertFalse(harness.git_log.exists())
        self.assertFalse(harness.mktemp_log.exists())
        self.assertFalse(harness.sudo_log.exists())
        self.assertEqual(
            _snapshot_user_state_hashes(harness.install_root), user_state_before
        )

    def test_shell_defaults_off_and_explicit_opt_in_calls_verified_helper(self) -> None:
        default_harness = self._create_shell_harness()
        default_result = default_harness.run()
        self.assertEqual(default_result.returncode, 0, default_result.stderr)
        self.assertFalse(default_harness.helper_log.exists())
        self.assertFalse((default_harness.install_root / "runtime").exists())
        self.assertFalse(
            (default_harness.install_root / "web/frontend/dist").exists()
        )

        opted_harness = self._create_shell_harness()
        opted_result = opted_harness.run("--install-network-sharing")
        self.assertEqual(opted_result.returncode, 0, opted_result.stderr)
        self.assertEqual(
            opted_harness.helper_log.read_text(encoding="ascii").strip(),
            "-m scripts.network_packaging.network_sharing_installer --install-root "
            + str(opted_harness.install_root)
            + " --install",
        )

    def test_shell_opt_in_refuses_unsupported_host_before_mutation(self) -> None:
        harness = self._create_shell_harness()
        environment = {"UNAME_S": "Linux", "UNAME_M": "x86_64"}

        completed = harness.run("--install-network-sharing", extra_env=environment)

        self.assertEqual(completed.returncode, 1)
        self.assertFalse((harness.install_root / ".venv").exists())
        self.assertFalse((harness.install_root / "config.py").exists())
        self.assertFalse((harness.install_root / "launch_game.command").exists())
        self.assertFalse((harness.install_root / "party_tracker.json").exists())
        self.assertFalse(harness.helper_log.exists())
        self.assertFalse(harness.git_log.exists())

    def test_linux_install_preserves_linux_payload_manifest_and_user_state(self) -> None:
        root = self._root_with_user_state("linux-successful-install")
        user_state_before = _snapshot_user_state_hashes(root)
        _player_pin, registry, player_files = self._player_release(
            "1.2.3", b"linux-player-v1\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel Linux fixture\n", platform_key="linux-arm64"
        )
        downloader = FakeDownloader({**player_files, **companion_files})

        with self._network_guards():
            result = network_sharing_installer.install_network_sharing(
                root,
                downloader=downloader,
                pinned_manifest=manifest,
                player_registry=registry,
                system="Linux",
                machine="aarch64",
            )

        self.assertEqual(result.reason, "installed")
        self.assertEqual(result.platform_key, "linux-arm64")
        self.assertEqual(len(downloader.calls), 4)
        companion_pin = manifest.platforms["linux-arm64"]
        companion_path = root / companion_pin.runtime_path
        self.assertEqual(companion_path.read_bytes(), b"OpenTunnel Linux fixture\n")
        self.assertEqual(stat.S_IMODE(companion_path.stat().st_mode), 0o755)
        self.assertEqual(
            dict(load_companion_manifest(root)),
            {
                "linux-arm64": {
                    "asset_stem": companion_pin.asset_stem,
                    "sha256": companion_pin.sha256,
                }
            },
        )
        self.assertEqual(_snapshot_user_state_hashes(root), user_state_before)
        self._assert_no_installer_artifacts(root)

    def test_linux_failed_update_restores_both_payloads_manifest_and_user_state(
        self,
    ) -> None:
        root = self._root_with_user_state("linux-failed-update")
        _old_pin, old_registry, old_player_files = self._player_release(
            "1.2.3", b"linux-player-old\n"
        )
        old_manifest, old_companion_files = self._companion_release(
            b"OpenTunnel Linux old fixture\n", platform_key="linux-arm64"
        )
        first_downloader = FakeDownloader(
            {**old_player_files, **old_companion_files}
        )
        with self._network_guards():
            first_result = network_sharing_installer.install_network_sharing(
                root,
                downloader=first_downloader,
                pinned_manifest=old_manifest,
                player_registry=old_registry,
                system="Linux",
                machine="arm64",
            )
        self.assertEqual(first_result.reason, "installed")

        prior_files = _snapshot_files(root)
        prior_user_state = _snapshot_user_state_hashes(root)
        new_pin, new_registry, new_player_files = self._player_release(
            "1.2.4", b"linux-player-new\n"
        )
        new_manifest, new_companion_files = self._companion_release(
            b"OpenTunnel Linux new fixture\n", platform_key="linux-arm64"
        )
        new_downloader = FakeDownloader(
            {**new_player_files, **new_companion_files}
        )

        with self._network_guards():
            with mock.patch.object(
                network_sharing_installer,
                "write_runtime_manifest",
                side_effect=OSError("simulated final activation failure"),
            ):
                update_result = network_sharing_installer.install_network_sharing(
                    root,
                    downloader=new_downloader,
                    pinned_manifest=new_manifest,
                    player_registry=new_registry,
                    system="Linux",
                    machine="arm64",
                )

        self.assertEqual(update_result.reason, "install_failed")
        self.assertEqual(_snapshot_files(root), prior_files)
        self.assertEqual(_snapshot_user_state_hashes(root), prior_user_state)
        self.assertEqual(len(new_downloader.calls), 4)
        self.assertNotEqual(new_pin.version, "1.2.3")
        self._assert_no_installer_artifacts(root)

    def test_linux_digest_mismatches_reject_without_changing_prior_install(self) -> None:
        mismatch_kinds = (
            "companion_archive",
            "companion_executable",
            "sha256sums_entry",
            "player_bundle",
        )
        for mismatch_kind in mismatch_kinds:
            with self.subTest(mismatch_kind=mismatch_kind):
                root, prior_files = self._install_good_baseline(
                    "linux-tampered-" + mismatch_kind,
                    platform_key="linux-arm64",
                )
                new_pin, new_registry, player_files = self._player_release(
                    "1.2.4", b"linux-player-next\n"
                )
                manifest, companion_files = self._companion_release(
                    b"OpenTunnel Linux next fixture\n",
                    platform_key="linux-arm64",
                )
                companion_pin = manifest.platforms["linux-arm64"]
                expected_calls = self._expected_player_calls(new_pin)

                if mismatch_kind == "companion_archive":
                    tampered_archive = _tar_bytes(
                        "opentunnel", b"OpenTunnel Linux altered\n"
                    )
                    archive_url = manifest.release_url + "/" + companion_pin.asset_name
                    companion_files[archive_url] = tampered_archive
                    expected_calls += [
                        manifest.sha256sums_provenance.url,
                        archive_url,
                    ]
                    expected_reason = "companion_checksum_mismatch"
                elif mismatch_kind == "companion_executable":
                    tampered_executable = b"X" + b"OpenTunnel Linux next fixture\n"[1:]
                    tampered_archive = _tar_bytes("opentunnel", tampered_executable)
                    archive_digest = hashlib.sha256(tampered_archive).hexdigest()
                    sums = (
                        "%s  %s\n" % (archive_digest, companion_pin.asset_name)
                    ).encode("ascii")
                    platforms = dict(manifest.platforms)
                    platforms["linux-arm64"] = replace(
                        companion_pin,
                        archive_size_bytes=len(tampered_archive),
                        archive_sha256=archive_digest,
                    )
                    provenance = replace(
                        manifest.sha256sums_provenance,
                        sha256=hashlib.sha256(sums).hexdigest(),
                        size_bytes=len(sums),
                    )
                    manifest = replace(
                        manifest,
                        sha256sums_provenance=provenance,
                        platforms=MappingProxyType(platforms),
                    )
                    sums_url = provenance.url
                    archive_url = manifest.release_url + "/" + companion_pin.asset_name
                    companion_files[sums_url] = sums
                    companion_files[archive_url] = tampered_archive
                    expected_calls += [sums_url, archive_url]
                    expected_reason = "companion_executable_mismatch"
                elif mismatch_kind == "sha256sums_entry":
                    wrong_digest = "0" * 64
                    if wrong_digest == companion_pin.archive_sha256:
                        wrong_digest = "1" * 64
                    sums = (
                        "%s  %s\n" % (wrong_digest, companion_pin.asset_name)
                    ).encode("ascii")
                    provenance = replace(
                        manifest.sha256sums_provenance,
                        sha256=hashlib.sha256(sums).hexdigest(),
                        size_bytes=len(sums),
                    )
                    manifest = replace(manifest, sha256sums_provenance=provenance)
                    sums_url = provenance.url
                    archive_url = manifest.release_url + "/" + companion_pin.asset_name
                    companion_files[sums_url] = sums
                    expected_calls += [sums_url, archive_url]
                    expected_reason = "companion_sums_mismatch"
                else:
                    archive_url = release_asset_url(new_pin, new_pin.release_asset_name)
                    player_files[archive_url] = player_files[archive_url][:-1]
                    expected_reason = "player_bundle_checksum_mismatch"

                self._assert_rejected_update(
                    root,
                    prior_files,
                    new_registry,
                    manifest,
                    {**player_files, **companion_files},
                    expected_reason=expected_reason,
                    expected_calls=expected_calls,
                    platform_key="linux-arm64",
                )

    def test_linux_shell_defaults_off_and_preserves_runtime_tree(self) -> None:
        harness = self._create_shell_harness(installer=LINUX_INSTALLER)
        self._seed_shell_user_state(harness)
        runtime_before = _snapshot_tree_hashes(harness.install_root / "runtime")
        user_state_before = _snapshot_user_state_hashes(harness.install_root)

        completed = harness.run(unset_tmpdir=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(harness.helper_log.exists())
        self.assertNotIn(
            "network_sharing_installer",
            harness.python_log.read_text(encoding="ascii"),
        )
        self.assertEqual(
            _snapshot_tree_hashes(harness.install_root / "runtime"), runtime_before
        )
        self.assertEqual(
            _snapshot_user_state_hashes(harness.install_root), user_state_before
        )
        self.assertTrue(harness.mktemp_log.is_file())
        self.assertIn(
            str(harness.home / ".cache"),
            harness.mktemp_log.read_text(encoding="ascii"),
        )
        git_log = harness.git_log.read_text(encoding="ascii")
        self.assertIn("fetch origin main", git_log)
        self.assertIn("pull --ff-only origin main", git_log)

    def test_linux_shell_opt_in_calls_helper_and_sharing_failure_keeps_local_play(
        self,
    ) -> None:
        success = self._create_shell_harness(installer=LINUX_INSTALLER)
        success_result = success.run(
            "--install-network-sharing",
            extra_env={"UNAME_S": "Linux", "UNAME_M": "aarch64"},
        )
        self.assertEqual(success_result.returncode, 0, success_result.stderr)
        self.assertEqual(
            success.uname_log.read_text(encoding="ascii").splitlines(),
            ["-s", "-m"],
        )
        self.assertEqual(
            success.helper_log.read_text(encoding="ascii").strip(),
            "-m scripts.network_packaging.network_sharing_installer --install-root "
            + str(success.install_root)
            + " --install",
        )

        failure = self._create_shell_harness(installer=LINUX_INSTALLER)
        self._seed_shell_user_state(failure)
        user_state_before = _snapshot_user_state_hashes(failure.install_root)
        failure_result = failure.run(
            "--install-network-sharing",
            extra_env={
                "UNAME_S": "Linux",
                "UNAME_M": "arm64",
                "SHARING_EXIT": "1",
            },
        )
        self.assertEqual(failure_result.returncode, 1)
        self.assertIn("Network sharing NOT installed", failure_result.stderr)
        self.assertIn("local play remains available", failure_result.stderr)
        self.assertEqual(
            _snapshot_user_state_hashes(failure.install_root), user_state_before
        )
        self.assertTrue((failure.install_root / "config.py").is_file())
        self.assertTrue((failure.install_root / "party_tracker.json").is_file())

    def test_linux_shell_hostile_arguments_are_inert(self) -> None:
        harness = self._create_shell_harness(installer=LINUX_INSTALLER)
        sentinel = harness.scratch / "hostile-argument-sentinel"
        hostile = "--install-network-sharing; touch " + str(sentinel)
        before = _snapshot_tree_hashes(harness.install_root)
        for arguments in (
            ["--install-network-sharing", "--install-network-sharing"],
            ["--unknown"],
            ["unexpected-position"],
            ["--help"],
            [hostile],
            ["$(touch " + str(sentinel) + ")"],
        ):
            with self.subTest(arguments=arguments):
                completed = harness.run(*arguments)
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(_snapshot_tree_hashes(harness.install_root), before)
                self.assertFalse(sentinel.exists())
                self.assertFalse(harness.helper_log.exists())
                self.assertFalse(harness.git_log.exists())
                self.assertFalse(harness.mktemp_log.exists())
                self.assertFalse(harness.uname_log.exists())

    def test_linux_installer_refuses_unsupported_hosts_before_mutation(self) -> None:
        unsupported_hosts = (
            ("Linux", "x86_64"),
            ("Darwin", "arm64"),
            ("FreeBSD", "aarch64"),
        )
        for system, machine in unsupported_hosts:
            with self.subTest(system=system, machine=machine):
                harness = self._create_shell_harness(installer=LINUX_INSTALLER)
                before = _snapshot_tree_hashes(harness.install_root)
                completed = harness.run(
                    "--install-network-sharing",
                    extra_env={"UNAME_S": system, "UNAME_M": machine},
                )
                self.assertEqual(completed.returncode, 1)
                self.assertIn("Linux arm64", completed.stderr)
                self.assertEqual(_snapshot_tree_hashes(harness.install_root), before)
                self.assertFalse(harness.helper_log.exists())
                self.assertFalse(harness.git_log.exists())
                self.assertFalse(harness.mktemp_log.exists())
                self.assertEqual(
                    harness.uname_log.read_text(encoding="ascii").splitlines(),
                    ["-s", "-m"],
                )

    def test_macos_installer_refuses_linux_arm64_before_mutation(self) -> None:
        harness = self._create_shell_harness(installer=MACOS_INSTALLER)
        before = _snapshot_tree_hashes(harness.install_root)

        completed = harness.run(
            "--install-network-sharing",
            extra_env={"UNAME_S": "Linux", "UNAME_M": "aarch64"},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn("macOS arm64", completed.stderr)
        self.assertEqual(_snapshot_tree_hashes(harness.install_root), before)
        self.assertFalse(harness.helper_log.exists())
        self.assertFalse(harness.git_log.exists())
        self.assertFalse(harness.mktemp_log.exists())
        self.assertEqual(
            harness.uname_log.read_text(encoding="ascii").splitlines(),
            ["-s", "-m"],
        )

    def test_linux_shell_dirty_tree_skips_git_update(self) -> None:
        harness = self._create_shell_harness(installer=LINUX_INSTALLER)

        completed = harness.run(
            extra_env={"GIT_DIRTY": "1", "UNAME_S": "Linux", "UNAME_M": "arm64"}
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        git_log = harness.git_log.read_text(encoding="ascii")
        self.assertIn("status --porcelain", git_log)
        self.assertNotIn("fetch origin main", git_log)
        self.assertNotIn("pull --ff-only origin main", git_log)

    def _create_shell_harness(
        self, *, installer: Path = MACOS_INSTALLER
    ) -> "_ShellHarness":
        sandbox = Path(
            tempfile.mkdtemp(
                prefix="neq-inst-",
                dir=tempfile.gettempdir(),
            )
        )
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        sandbox_path_bytes = len(os.fsencode(sandbox))
        self.assertLessEqual(
            sandbox_path_bytes,
            MAX_SHELL_SANDBOX_PATH_BYTES,
            "short shell sandbox path exceeds the safe byte limit: "
            + str(sandbox),
        )
        return _ShellHarness(sandbox, sandbox, installer)

    def _seed_shell_user_state(self, harness: "_ShellHarness") -> None:
        root = harness.install_root
        (root / "modules").mkdir()
        (root / "characters").mkdir()
        (root / "runtime/opentunnel/profiles").mkdir(parents=True)
        (root / "modules/campaign-sentinel.json").write_bytes(
            b"campaign remains"
        )
        (root / "characters/character-sentinel.json").write_bytes(
            b"character remains"
        )
        (root / "party_tracker.json").write_bytes(b'{"party":"unchanged"}')
        (root / "runtime/opentunnel/profiles/other-profile.json").write_bytes(
            b"other profile remains"
        )
        (root / "config.py").write_bytes(b"# existing config remains\n")

    def _root_with_user_state(self, name: str) -> Path:
        root = self.scratch / name
        (root / "modules").mkdir(parents=True)
        (root / "characters").mkdir()
        (root / "runtime/opentunnel/profiles").mkdir(parents=True)
        (root / "modules/campaign-sentinel.json").write_bytes(
            b"campaign remains"
        )
        (root / "characters/character-sentinel.json").write_bytes(
            b"character remains"
        )
        (root / "party_tracker.json").write_bytes(b'{"party":"unchanged"}')
        (root / "runtime/opentunnel/profiles/other-profile.json").write_bytes(
            b"other profile remains"
        )
        return root

    def _player_release(
        self,
        version: str,
        js_body: bytes,
    ) -> tuple[PlayerAssetPin, PlayerAssetsManifest, dict[str, bytes]]:
        dist = self.scratch / ("player-dist-" + version)
        _make_player_tree(dist, js_body)
        output = self.scratch / ("player-output-" + version)
        built = build_player_bundle.build_bundle(
            dist,
            output,
            git_tag="v" + version,
            source_commit=hashlib.sha256(version.encode("ascii")).hexdigest()[:40],
        )
        metadata = built.metadata
        document = {
            "versions": {
                version: {
                    "tag": metadata["git_tag"],
                    "source_commit": metadata["source_commit"],
                    "outer_sha256": metadata["outer_sha256"],
                    "size": metadata["outer_size"],
                    "player_manifest_sha256": metadata[
                        "player_manifest_sha256"
                    ],
                    "client_build_id": metadata["client_build_id"],
                    "release_asset_name": (
                        "neq-player-bundle-" + version + ".tar.gz"
                    ),
                    "metadata_asset_name": (
                        "neq-player-bundle-" + version + ".metadata.json"
                    ),
                }
            }
        }
        registry = parse_player_assets_manifest(document)
        pin = registry.versions[version]
        files = {
            release_asset_url(pin, pin.metadata_asset_name): (
                built.metadata_path.read_bytes()
            ),
            release_asset_url(pin, pin.release_asset_name): (
                built.tarball_path.read_bytes()
            ),
        }
        return pin, registry, files

    def _install_good_baseline(
        self,
        name: str,
        *,
        platform_key: str = "darwin-arm64",
    ) -> tuple[Path, dict[str, bytes]]:
        root = self._root_with_user_state(name)
        _pin, registry, player_files = self._player_release(
            "1.2.3", b"player-prior\n"
        )
        manifest, companion_files = self._companion_release(
            b"OpenTunnel prior fixture\n", platform_key=platform_key
        )
        downloader = FakeDownloader({**player_files, **companion_files})
        system, machine = _host_for_platform_key(platform_key)

        with self._network_guards():
            result = network_sharing_installer.install_network_sharing(
                root,
                downloader=downloader,
                pinned_manifest=manifest,
                player_registry=registry,
                system=system,
                machine=machine,
            )

        self.assertEqual(result.reason, "installed")
        self.assertEqual(len(downloader.calls), 4)
        self._assert_no_installer_artifacts(root)
        return root, _snapshot_files(root)

    def _assert_rejected_update(
        self,
        root: Path,
        prior_files: dict[str, bytes],
        registry: PlayerAssetsManifest,
        manifest: PinnedManifest,
        files: dict[str, bytes],
        *,
        expected_reason: str,
        expected_calls: list[str],
        platform_key: str = "darwin-arm64",
    ) -> None:
        downloader = FakeDownloader(files)
        system, machine = _host_for_platform_key(platform_key)
        user_state_before = _snapshot_user_state_hashes(root)
        with self._network_guards():
            result = network_sharing_installer.install_network_sharing(
                root,
                downloader=downloader,
                pinned_manifest=manifest,
                player_registry=registry,
                system=system,
                machine=machine,
            )

        self.assertEqual(result.reason, expected_reason)
        self.assertNotEqual(result.reason, "installed")
        self.assertEqual(len(downloader.calls), len(expected_calls))
        self.assertEqual(downloader.calls, expected_calls)
        after_files = _snapshot_files(root)
        self.assertEqual(after_files, prior_files)
        runtime_manifest = "runtime/opentunnel/v0.6.2/manifest.json"
        self.assertIn(runtime_manifest, prior_files)
        self.assertEqual(after_files[runtime_manifest], prior_files[runtime_manifest])
        self.assertEqual(
            _read_sentinels(root),
            (
                b"campaign remains",
                b"character remains",
                b'{"party":"unchanged"}',
                b"other profile remains",
            ),
        )
        self.assertEqual(_snapshot_user_state_hashes(root), user_state_before)
        self._assert_no_installer_artifacts(root)

    @staticmethod
    def _expected_player_calls(pin: PlayerAssetPin) -> list[str]:
        return [
            release_asset_url(pin, pin.metadata_asset_name),
            release_asset_url(pin, pin.release_asset_name),
        ]

    def _assert_no_installer_artifacts(self, root: Path) -> None:
        transient_names = {
            ".network-sharing-staging",
            ".network-sharing-install.lock",
            ".player-assets-staging",
            ".player-assets-install.lock",
            ".staging",
            "dist.previous",
            "opentunnel.previous",
        }
        leftovers = [
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if (
                path.name in transient_names
                or path.name.endswith((".lock", ".part"))
                or path.name.startswith(("transaction-", "install-"))
            )
        ]
        self.assertEqual(leftovers, [])

    def _companion_release(
        self,
        executable: bytes,
        *,
        platform_key: str = "darwin-arm64",
    ) -> tuple[PinnedManifest, dict[str, bytes]]:
        source_pin = self.manifest.platforms[platform_key]
        archive = _tar_bytes("opentunnel", executable)
        archive_digest = hashlib.sha256(archive).hexdigest()
        sums = ("%s  %s\n" % (archive_digest, source_pin.asset_name)).encode(
            "ascii"
        )
        platforms = dict(self.manifest.platforms)
        platforms[platform_key] = replace(
            source_pin,
            archive_size_bytes=len(archive),
            archive_sha256=archive_digest,
            executable_size_bytes=len(executable),
            sha256=hashlib.sha256(executable).hexdigest(),
        )
        provenance = replace(
            self.manifest.sha256sums_provenance,
            sha256=hashlib.sha256(sums).hexdigest(),
            size_bytes=len(sums),
        )
        manifest = replace(
            self.manifest,
            sha256sums_provenance=provenance,
            platforms=MappingProxyType(platforms),
        )
        files = {
            provenance.url: sums,
            manifest.release_url + "/" + source_pin.asset_name: archive,
        }
        return manifest, files

    def _network_guards(self):
        stack = ExitStack()
        network_failure = AssertionError("tests must not perform network I/O")
        stack.enter_context(
            mock.patch.object(
                player_assets_installer,
                "download_player_release_asset",
                side_effect=AssertionError("tests must use their fake downloader"),
            )
        )
        stack.enter_context(
            mock.patch.object(
                opentunnel_installer,
                "download_release_asset",
                side_effect=AssertionError("tests must use their fake downloader"),
            )
        )
        stack.enter_context(
            mock.patch.object(
                opentunnel_installer.urllib.request,
                "build_opener",
                side_effect=network_failure,
            )
        )
        stack.enter_context(
            mock.patch.object(
                opentunnel_installer.urllib.request,
                "urlopen",
                side_effect=network_failure,
            )
        )
        stack.enter_context(
            mock.patch.object(socket, "socket", side_effect=network_failure)
        )
        stack.enter_context(
            mock.patch.object(
                socket, "create_connection", side_effect=network_failure
            )
        )
        return stack


class _ShellHarness:
    """Run an installer with an isolated HOME and command stubs."""

    def __init__(self, scratch: Path, home: Path, installer: Path) -> None:
        self.scratch = scratch
        self.home = home
        self.installer = installer
        self.shell_tmpdir = scratch
        self.install_root = home / "NeverEndingQuest-TTRPG"
        self.install_root.mkdir()
        (self.install_root / ".git").mkdir()
        (self.install_root / "config_template.py").write_text(
            "# isolated test template\n", encoding="ascii"
        )
        self.bin_dir = scratch / "fake-bin"
        self.bin_dir.mkdir()
        self.helper_log = scratch / "helper.log"
        self.git_log = scratch / "git.log"
        self.python_log = scratch / "python.log"
        self.mktemp_log = scratch / "mktemp.log"
        self.uname_log = scratch / "uname.log"
        self.cp_log = scratch / "cp.log"
        self.rm_log = scratch / "rm.log"
        self.sudo_log = scratch / "sudo.log"
        self.open_log = scratch / "open.log"
        self._write_stubs()

    def _write_stubs(self) -> None:
        self._write(
            "git",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$GIT_LOG"
if [ "$1" = "-C" ] && [ "$3" = "status" ] && [ "${GIT_DIRTY:-0}" = "1" ]; then
    printf '%s\\n' ' M local-game-state'
fi
exit 0
""",
        )
        self._write(
            "uname",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$UNAME_LOG"
if [ "$1" = "-s" ]; then
    printf '%s\\n' "${UNAME_S:-Darwin}"
else
    printf '%s\\n' "${UNAME_M:-arm64}"
fi
""",
        )
        self._write(
            "python3",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$PYTHON_LOG"
if [ "$1" = "-c" ]; then
    exit 0
fi
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
    mkdir -p "$3/bin"
    cat > "$3/bin/python" <<'INNER'
#!/bin/sh
printf '%s\\n' "$*" >> "$PYTHON_LOG"
if [ "$1" = "-m" ] && [ "$2" = "scripts.network_packaging.network_sharing_installer" ]; then
    printf '%s\\n' "$*" >> "$SHARING_LOG"
    exit "${SHARING_EXIT:-0}"
fi
exit 0
INNER
    chmod +x "$3/bin/python"
fi
exit 0
""",
        )
        self._write(
            "mktemp",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$MKTEMP_LOG"
if [ "$1" != "-d" ]; then
    exit 2
fi
template=$2
case "$template" in
    */neq-*-installer.XXXXXX) ;;
    *) exit 2 ;;
esac
base=${template%/*}
name=${template##*/}
prefix=${name%XXXXXX}
directory="${base}/${prefix}$$"
mkdir "$directory" || exit 1
printf '%s\\n' "$directory"
""",
        )
        self._write(
            "osacompile",
            """#!/bin/sh
mkdir -p "$2/Contents/Resources"
exit 0
""",
        )
        self._write(
            "cp",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$CP_LOG"
for argument in "$@"; do
    case "$argument" in
        /Applications|/Applications/*) exit 0 ;;
    esac
done
exec /bin/cp "$@"
""",
        )
        self._write(
            "rm",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$RM_LOG"
for argument in "$@"; do
    case "$argument" in
        /Applications|/Applications/*) exit 0 ;;
    esac
done
exec /bin/rm "$@"
            """,
        )
        self._write(
            "sudo",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$SUDO_LOG"
exit 0
""",
        )
        self._write(
            "open",
            """#!/bin/sh
printf '%s\\n' "$*" >> "$OPEN_LOG"
exit 0
""",
        )
        self._write(
            "sips",
            """#!/bin/sh
output=""
while [ "$#" -gt 0 ]; do
    if [ "$1" = "--out" ]; then
        output=$2
        shift 2
    else
        shift
    fi
done
[ -n "$output" ] || exit 2
printf '%s\\n' 'fake image' > "$output"
""",
        )
        self._write(
            "iconutil",
            """#!/bin/sh
output=""
while [ "$#" -gt 0 ]; do
    if [ "$1" = "-o" ]; then
        output=$2
        shift 2
    else
        shift
    fi
done
[ -n "$output" ] || exit 2
printf '%s\\n' 'fake icon' > "$output"
""",
        )

    def _write(self, name: str, body: str) -> None:
        path = self.bin_dir / name
        path.write_text(body, encoding="ascii")
        path.chmod(0o755)

    def run(
        self,
        *arguments: str,
        extra_env: dict[str, str] | None = None,
        unset_tmpdir: bool = False,
        input_text: str = "n\n",
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(
            {
                "HOME": str(self.home),
                "TMPDIR": str(self.shell_tmpdir),
                "PATH": str(self.bin_dir) + ":/usr/bin:/bin",
                "GIT_LOG": str(self.git_log),
                "SHARING_LOG": str(self.helper_log),
                "PYTHON_LOG": str(self.python_log),
                "MKTEMP_LOG": str(self.mktemp_log),
                "UNAME_LOG": str(self.uname_log),
                "CP_LOG": str(self.cp_log),
                "RM_LOG": str(self.rm_log),
                "SUDO_LOG": str(self.sudo_log),
                "OPEN_LOG": str(self.open_log),
            }
        )
        if extra_env:
            environment.update(extra_env)
        if unset_tmpdir:
            environment.pop("TMPDIR", None)
        return subprocess.run(
            ["bash", str(self.installer), *arguments],
            cwd=PROJECT_ROOT if cwd is None else cwd,
            env=environment,
            input=input_text,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )


def _make_player_tree(root: Path, js_body: bytes) -> None:
    root.mkdir(parents=True, exist_ok=True)
    asset_bodies = {
        JS_ASSET_NAME: js_body,
        CSS_ASSET_NAME: b"body{font-family:system-ui,sans-serif}\n",
    }
    records: dict[str, dict[str, object]] = {}
    for name, body in asset_bodies.items():
        content_type = (
            "text/javascript; charset=utf-8"
            if name.endswith(".js")
            else "text/css; charset=utf-8"
        )
        (root / name).write_bytes(body)
        records[name] = {
            "file": name,
            "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": len(body),
            "content_type": content_type,
        }
    rows = "".join(
        "%s\t%s\n" % (name, records[name]["sha256"])
        for name in sorted(records)
    )
    build_id = hashlib.sha256(rows.encode("ascii")).hexdigest()[:32]
    shell = (
        "<!doctype html>\n"
        "<html lang=\"en\"><head>"
        '<meta name="neq-client-build" content="%s">' % build_id
        + '<meta name="neq-protocol-version" content="1">'
        + '<link rel="stylesheet" href="/static/player/%s">' % CSS_ASSET_NAME
        + '<script type="module" src="/static/player/%s"></script>' % JS_ASSET_NAME
        + "</head><body><main><h1>Player login</h1>"
        + '<form method="post" action="/api/player/login">'
        + '<input type="hidden" name="csrf_token" value="%s">' % CSRF_PLACEHOLDER
        + "<label>Password <input type=\"password\" name=\"password\" required></label>"
        + "<button type=\"submit\">Log in</button></form></main>"
        + '<div id="root"></div></body></html>'
    ).encode("ascii")
    (root / "index.html").write_bytes(shell)
    document = {
        "manifest_version": 1,
        "protocol_version": 1,
        "client_build_id": build_id,
        "shell": {
            "file": "index.html",
            "sha256": hashlib.sha256(shell).hexdigest(),
            "bytes": len(shell),
            "content_type": "text/html; charset=utf-8",
        },
        "assets": records,
    }
    (root / "player-manifest.json").write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n",
        encoding="ascii",
    )


def _tar_bytes(member_name: str, body: bytes) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo(member_name)
        member.size = len(body)
        archive.addfile(member, io.BytesIO(body))
    return buffer.getvalue()


def _read_sentinels(root: Path) -> tuple[bytes, bytes, bytes, bytes]:
    return (
        (root / "modules/campaign-sentinel.json").read_bytes(),
        (root / "characters/character-sentinel.json").read_bytes(),
        (root / "party_tracker.json").read_bytes(),
        (root / "runtime/opentunnel/profiles/other-profile.json").read_bytes(),
    )


def _host_for_platform_key(platform_key: str) -> tuple[str, str]:
    if platform_key == "darwin-arm64":
        return "Darwin", "arm64"
    if platform_key == "linux-arm64":
        return "Linux", "aarch64"
    raise AssertionError("unexpected platform key: " + platform_key)


def _snapshot_user_state_hashes(root: Path) -> dict[str, str]:
    paths = (
        root / "modules",
        root / "characters",
        root / "party_tracker.json",
        root / "runtime" / "opentunnel" / "profiles",
    )
    result: dict[str, str] = {}
    for path in paths:
        if path.is_file():
            entries = (path,)
        elif path.is_dir():
            entries = (path, *sorted(path.rglob("*")))
        else:
            entries = ()
        for entry in entries:
            relative = entry.relative_to(root).as_posix()
            if entry.is_dir():
                result[relative + "/"] = hashlib.sha256(b"directory").hexdigest()
            elif entry.is_file():
                result[relative] = hashlib.sha256(entry.read_bytes()).hexdigest()
    return result


def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    result: dict[str, str] = {}
    entries = (root, *sorted(root.rglob("*")))
    for entry in entries:
        relative = "." if entry == root else entry.relative_to(root).as_posix()
        if entry.is_dir():
            result[relative + "/"] = hashlib.sha256(b"directory").hexdigest()
        elif entry.is_file():
            result[relative] = hashlib.sha256(entry.read_bytes()).hexdigest()
    return result


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        entry.relative_to(root).as_posix(): entry.read_bytes()
        for entry in root.iterdir()
        if entry.is_file()
    }


def _snapshot_files(root: Path) -> dict[str, bytes]:
    return {
        entry.relative_to(root).as_posix(): entry.read_bytes()
        for entry in root.rglob("*")
        if entry.is_file()
    }


if __name__ == "__main__":
    unittest.main()
