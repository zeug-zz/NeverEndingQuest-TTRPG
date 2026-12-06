# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free security tests for the N3 Linux runner."""

from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, quote_plus
from unittest.mock import patch

from scripts.n3_linux_leg import (
    evidence_tools,
    install_companion_offline,
    install_player_bundle_offline,
    leak_check,
    make_minimal_config,
    runner_protocol,
    write_owner_lock,
)
from scripts.network_packaging import build_player_bundle, installed_attestation
from scripts.network_packaging.player_assets_manifest import (
    PlayerAssetPin,
    parse_player_assets_manifest,
)
from web.extensions.player.assets import PRELOGIN_CSRF_PLACEHOLDER


_REPO_ROOT = Path(__file__).resolve().parents[1]
_LEG_DIR = _REPO_ROOT / "scripts" / "n3_linux_leg"
_TEMPLATE = _REPO_ROOT / "config_template.py"
_PLANTED_MARKER = "sk-or-v1-" + ("a" * 37) + "+%="


def _plant(path: Path, payload: bytes) -> None:
    path.write_bytes(payload)


class N3LinuxLegTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch_parent = _REPO_ROOT / "tmp"
        if not scratch_parent.is_dir() or scratch_parent.is_symlink():
            raise RuntimeError("project tmp/ must exist as a non-symlink directory")
        self.scratch = Path(
            tempfile.mkdtemp(prefix="n3-linux-leg-test-", dir=scratch_parent)
        )
        self.out_dir = self.scratch / "private-out"
        self.out_dir.mkdir(mode=0o700)
        self.secret_file = self._write_secret(_PLANTED_MARKER.encode("ascii"))

    def tearDown(self) -> None:
        shutil.rmtree(self.scratch, ignore_errors=True)

    def _write_secret(self, data: bytes, name: str = "secret.txt") -> Path:
        path = self.scratch / name
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        return path

    def _make_player_release_fixture(
        self,
        version: str = "0.1.0",
    ) -> tuple[PlayerAssetPin, Path, Path, Path]:
        dist = self.scratch / ("player-dist-" + version)
        dist.mkdir(mode=0o700)
        bodies = {
            "javascript": (
                "window.neqPlayer = true; // %s\n" % version
            ).encode("ascii"),
            "stylesheet": b"body{font-family:system-ui,sans-serif}\n",
        }
        asset_records: dict[str, dict[str, object]] = {}
        for kind, body in bodies.items():
            extension = ".js" if kind == "javascript" else ".css"
            asset_name = "app-" + hashlib.sha256(body).hexdigest() + extension
            (dist / asset_name).write_bytes(body)
            asset_records[asset_name] = {
                "file": asset_name,
                "sha256": hashlib.sha256(body).hexdigest(),
                "bytes": len(body),
                "content_type": (
                    "text/javascript; charset=utf-8"
                    if extension == ".js"
                    else "text/css; charset=utf-8"
                ),
            }
        build_rows = "".join(
            "%s\t%s\n" % (name, asset_records[name]["sha256"])
            for name in sorted(asset_records)
        )
        build_id = hashlib.sha256(build_rows.encode("ascii")).hexdigest()[:32]
        javascript = next(name for name in asset_records if name.endswith(".js"))
        stylesheet = next(name for name in asset_records if name.endswith(".css"))
        shell = (
            "<!doctype html><html lang=\"en\"><head>"
            '<meta name="neq-client-build" content="%s">' % build_id
            + '<meta name="neq-protocol-version" content="1">'
            + '<link rel="stylesheet" href="/static/player/%s">' % stylesheet
            + '<script type="module" src="/static/player/%s"></script>' % javascript
            + "</head><body><form>"
            + '<input type="hidden" name="csrf_token" value="%s">'
            % PRELOGIN_CSRF_PLACEHOLDER.decode("ascii")
            + "</form><div id=\"root\"></div></body></html>"
        ).encode("ascii")
        (dist / "index.html").write_bytes(shell)
        manifest = {
            "manifest_version": 1,
            "protocol_version": 1,
            "client_build_id": build_id,
            "shell": {
                "file": "index.html",
                "sha256": hashlib.sha256(shell).hexdigest(),
                "bytes": len(shell),
                "content_type": "text/html; charset=utf-8",
            },
            "assets": asset_records,
        }
        (dist / "player-manifest.json").write_text(
            json.dumps(manifest, sort_keys=True, indent=2) + "\n",
            encoding="ascii",
        )
        output = self.scratch / ("player-output-" + version)
        built = build_player_bundle.build_bundle(
            dist,
            output,
            git_tag="v" + version,
            source_commit=hashlib.sha256(version.encode("ascii")).hexdigest()[:40],
        )
        metadata = built.metadata
        registry_document = {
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
        registry = parse_player_assets_manifest(registry_document)
        pin = registry.versions[version]
        registry_path = self.scratch / ("player-registry-" + version + ".json")
        registry_path.write_text(
            json.dumps(registry_document, sort_keys=True) + "\n",
            encoding="ascii",
        )
        registry_path.chmod(0o600)
        bundle_path = self._write_secret(
            built.tarball_path.read_bytes(), "player-bundle-" + version + ".tar.gz"
        )
        sidecar_path = self._write_secret(
            built.metadata_path.read_bytes(),
            "player-bundle-" + version + ".metadata.json",
        )
        return pin, registry_path, bundle_path, sidecar_path

    def test_offline_player_bundle_uses_the_pinned_local_release_files(self) -> None:
        pin, registry_path, bundle_path, sidecar_path = (
            self._make_player_release_fixture()
        )
        install_root = self.scratch / "offline-capture"
        install_root.mkdir(mode=0o700)

        result = install_player_bundle_offline.install_offline(
            install_root, registry_path, bundle_path, sidecar_path
        )

        self.assertEqual(result.reason, "installed")
        self.assertEqual(result.version, pin.version)
        identity = install_player_bundle_offline.player_identity(
            install_root, registry_path
        )
        self.assertEqual(identity["version"], pin.version)
        self.assertEqual(identity["build_id"], pin.client_build_id)
        self.assertEqual(identity["bundle_sha256"], pin.outer_sha256)
        self.assertEqual(
            identity["manifest_sha256"], pin.player_manifest_sha256
        )
        identity_path = self.scratch / "player-identity.json"
        written_identity = install_player_bundle_offline.write_player_identity(
            install_root, registry_path, identity_path
        )
        self.assertEqual(written_identity, identity)
        self.assertEqual(stat.S_IMODE(identity_path.stat().st_mode), 0o600)
        self.assertEqual(
            install_player_bundle_offline.validate_player_identity_document(
                json.loads(identity_path.read_text(encoding="ascii"))
            ),
            identity,
        )
        identity_bytes = identity_path.read_bytes()
        with self.assertRaisesRegex(
            ValueError, "identity_write_failed"
        ):
            install_player_bundle_offline.write_player_identity(
                install_root, registry_path, identity_path
            )
        self.assertEqual(identity_path.read_bytes(), identity_bytes)
        identity_target = self.scratch / "identity-target.json"
        identity_target.write_text("leave unchanged\n", encoding="ascii")
        identity_target.chmod(0o600)
        identity_link = self.scratch / "identity-link.json"
        identity_link.symlink_to(identity_target)
        with self.assertRaisesRegex(ValueError, "identity_write_failed"):
            install_player_bundle_offline.write_player_identity(
                install_root, registry_path, identity_link
            )
        self.assertEqual(
            identity_target.read_text(encoding="ascii"), "leave unchanged\n"
        )

        next_pin, next_registry, next_bundle, next_sidecar = (
            self._make_player_release_fixture("0.1.1")
        )
        self.assertNotEqual(next_pin.version, pin.version)
        tampered_bytes = bytearray(next_bundle.read_bytes())
        tampered_bytes[0] ^= 1
        tampered_bundle = self._write_secret(
            bytes(tampered_bytes),
            "player-bundle-tampered.tar.gz",
        )
        failed_update = install_player_bundle_offline.install_offline(
            install_root, next_registry, tampered_bundle, next_sidecar
        )
        self.assertEqual(next_sidecar.stat().st_mode & 0o777, 0o600)
        self.assertEqual(failed_update.reason, "checksum_mismatch")
        self.assertEqual(
            install_player_bundle_offline.player_identity(
                install_root, registry_path
            ),
            identity,
        )

    def test_offline_player_bundle_rejects_bad_sidecar_size_and_url(self) -> None:
        pin, registry_path, bundle_path, sidecar_path = (
            self._make_player_release_fixture()
        )

        mismatched_metadata = json.loads(
            sidecar_path.read_text(encoding="ascii")
        )
        mismatched_metadata["outer_sha256"] = "0" * 64
        bad_sidecar = self._write_secret(
            json.dumps(mismatched_metadata, sort_keys=True).encode("ascii"),
            "player-bundle-bad-sidecar.json",
        )
        install_root = self.scratch / "bad-sidecar-install"
        install_root.mkdir(mode=0o700)
        result = install_player_bundle_offline.install_offline(
            install_root, registry_path, bundle_path, bad_sidecar
        )
        self.assertEqual(result.reason, "metadata_mismatch")
        self.assertFalse((install_root / "web/frontend/dist").exists())

        def exercise_downloader(
            request: str, max_bytes: int, label: str
        ) -> object:
            rejected: list[bool] = []

            def fake_install(
                _install_root: Path,
                version: str,
                _registry: object,
                *,
                downloader: object,
            ) -> object:
                try:
                    downloader(
                        request,
                        self.scratch / (label + ".part"),
                        timeout_seconds=1,
                        max_bytes=max_bytes,
                    )
                except ValueError:
                    rejected.append(True)
                    return SimpleNamespace(reason="download_failed", version=version)
                return SimpleNamespace(reason="installed", version=version)

            with patch.object(
                install_player_bundle_offline.player_assets_installer,
                "install_player_assets",
                side_effect=fake_install,
            ):
                outcome = install_player_bundle_offline.install_offline(
                    self.scratch / (label + "-root"),
                    registry_path,
                    bundle_path,
                    sidecar_path,
                )
            self.assertEqual(outcome.reason, "download_failed")
            self.assertEqual(rejected, [True])
            self.assertFalse((self.scratch / (label + ".part")).exists())

        approved_bundle_url = (
            install_player_bundle_offline.release_asset_url(
                pin, pin.release_asset_name
            )
        )
        exercise_downloader(
            approved_bundle_url,
            install_player_bundle_offline.MAX_PLAYER_BUNDLE_BYTES + 1,
            "oversized-player-request",
        )
        exercise_downloader(
            "https://unapproved.invalid/player-bundle.tar.gz",
            1,
            "unapproved-player-url",
        )

    def test_offline_player_bundle_fails_closed_without_a_registry_pin(self) -> None:
        empty_registry = self.scratch / "empty-player-registry.json"
        empty_registry.write_text('{"versions": {}}\n', encoding="ascii")
        empty_registry.chmod(0o600)
        missing_root = self.scratch / "must-not-be-created"
        result = install_player_bundle_offline.install_offline(
            missing_root,
            empty_registry,
            self.scratch / "missing-bundle.tar.gz",
            self.scratch / "missing-sidecar.json",
        )
        self.assertEqual(result.reason, "player_bundle_unavailable")
        self.assertFalse(missing_root.exists())

    def test_player_identity_rejects_empty_pin_registry_and_symlinked_dist(self) -> None:
        _pin, registry_path, bundle_path, sidecar_path = (
            self._make_player_release_fixture()
        )
        install_root = self.scratch / "identity-capture"
        install_root.mkdir(mode=0o700)
        self.assertEqual(
            install_player_bundle_offline.install_offline(
                install_root, registry_path, bundle_path, sidecar_path
            ).reason,
            "installed",
        )
        empty_registry = self.scratch / "empty-after-install.json"
        empty_registry.write_text('{"versions": {}}\n', encoding="ascii")
        empty_registry.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "player_bundle_unavailable"):
            install_player_bundle_offline.player_identity(
                install_root, empty_registry
            )

        dist = install_root / "web" / "frontend" / "dist"
        outside = self.scratch / "outside-dist"
        outside.mkdir(mode=0o700)
        dist.rename(install_root / "web" / "frontend" / "dist.real")
        dist.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "player_bundle_unavailable"):
            install_player_bundle_offline.player_identity(
                install_root, registry_path
            )

    def test_installed_attestation_is_read_only_sha_and_package_bound(self) -> None:
        _pin, _registry, _bundle, _sidecar = self._make_player_release_fixture()
        install_root = self.scratch / "attested-tree"
        install_root.mkdir(mode=0o700)
        git = ["git", "-C", str(install_root)]
        subprocess.run(
            ["git", "init", "-q", str(install_root)],
            check=True,
            capture_output=True,
            text=True,
        )
        (install_root / "README.md").write_text("fixture\n", encoding="ascii")
        packaging = install_root / "packaging"
        packaging.mkdir(mode=0o700)
        (packaging / "player-assets.manifest.json").write_text(
            '{"versions": {}}\n', encoding="ascii"
        )
        subprocess.run(
            git + ["add", "README.md", "packaging/player-assets.manifest.json"],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            git
            + [
                "-c",
                "user.name=N3 Fixture",
                "-c",
                "user.email=n3@example.invalid",
                "commit",
                "-q",
                "-m",
                "fixture",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        expected_sha = subprocess.run(
            git + ["rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        companion = {
            "relative_path": (
                "runtime/opentunnel/v0.6.2/"
                "opentunnel-linux-arm64/opentunnel"
            ),
            "sha256": "1" * 64,
            "runtime_manifest_path": (
                "runtime/opentunnel/v0.6.2/manifest.json"
            ),
            "runtime_manifest_sha256": "2" * 64,
        }
        player = {
            "version": "0.1.0",
            "build_id": "3" * 32,
            "bundle_sha256": "4" * 64,
            "manifest_sha256": "5" * 64,
            "relative_path": "web/frontend/dist",
        }
        with (
            patch.object(
                installed_attestation,
                "_verify_companion",
                return_value=companion,
            ),
            patch.object(
                installed_attestation,
                "player_identity",
                return_value=player,
            ),
        ):
            document = installed_attestation.attest_install(
                install_root,
                expected_sha,
                system="Linux",
                machine="aarch64",
            )
        self.assertEqual(document["sha"], expected_sha)
        self.assertEqual(document["platform"], "linux-arm64")
        self.assertEqual(document["companion"]["sha256"], "1" * 64)
        self.assertEqual(document["player"], player)
        installed_attestation.validate_attestation_document(
            document, expected_platform="linux-arm64"
        )

        output = self.scratch / "install-attestation.json"
        installed_attestation.write_attestation(output, document)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
        self.assertEqual(
            json.loads(output.read_text(encoding="ascii")), document
        )
        dirty_file = install_root / "untracked.txt"
        dirty_file.write_text("not clean\n", encoding="ascii")
        with self.assertRaisesRegex(
            installed_attestation.AttestationError, "tracked_tree_dirty"
        ):
            installed_attestation.attest_install(
                install_root,
                expected_sha,
                system="Linux",
                machine="arm64",
            )

    def test_attestation_document_rejects_path_and_schema_tampering(self) -> None:
        document = {
            "schema": installed_attestation.ATTESTATION_SCHEMA,
            "sha": "a" * 40,
            "worktree": "clean",
            "platform": "linux-arm64",
            "runtime_manifest_path": (
                "runtime/opentunnel/v0.6.2/manifest.json"
            ),
            "runtime_manifest_sha256": "b" * 64,
            "companion": {
                "relative_path": (
                    "runtime/opentunnel/v0.6.2/"
                    "opentunnel-linux-arm64/opentunnel"
                ),
                "sha256": "c" * 64,
            },
            "player": {
                "version": "0.1.0",
                "build_id": "d" * 32,
                "bundle_sha256": "e" * 64,
                "manifest_sha256": "f" * 64,
                "relative_path": "web/frontend/dist",
            },
        }
        installed_attestation.validate_attestation_document(
            document, expected_platform="linux-arm64"
        )
        unsafe = json.loads(json.dumps(document))
        unsafe["player"]["relative_path"] = "../../outside"
        with self.assertRaisesRegex(
            installed_attestation.AttestationError,
            "install_attestation_invalid",
        ):
            installed_attestation.validate_attestation_document(
                unsafe, expected_platform="linux-arm64"
            )

    def test_installed_attestation_verifies_pinned_companion_and_runtime_manifest(self) -> None:
        install_root = self.scratch / "companion-attestation-tree"
        packaging = install_root / "packaging"
        packaging.mkdir(parents=True, mode=0o700)
        source_manifest = json.loads(
            (
                _REPO_ROOT
                / "packaging"
                / "opentunnel-v0.6.2.manifest.json"
            ).read_text(encoding="ascii")
        )
        binary = b"fixture-only OpenTunnel executable\n"
        digest = hashlib.sha256(binary).hexdigest()
        linux_pin = next(
            item
            for item in source_manifest["platforms"]
            if item["os"] == "linux" and item["arch"] == "arm64"
        )
        linux_pin["executable_size_bytes"] = len(binary)
        linux_pin["sha256"] = digest
        pinned_manifest_path = packaging / "opentunnel-v0.6.2.manifest.json"
        pinned_manifest_path.write_text(
            json.dumps(source_manifest, sort_keys=True) + "\n",
            encoding="ascii",
        )

        version_root = install_root / "runtime" / "opentunnel" / "v0.6.2"
        executable = (
            version_root / "opentunnel-linux-arm64" / "opentunnel"
        )
        executable.parent.mkdir(parents=True, mode=0o700)
        executable.write_bytes(binary)
        executable.chmod(0o755)
        runtime_manifest = version_root / "manifest.json"
        runtime_manifest.write_text(
            json.dumps(
                {
                    "schema": "neq.opentunnel.runtime_manifest.v1",
                    "version": "0.6.2",
                    "platforms": {
                        "linux-arm64": {
                            "asset_stem": "opentunnel-linux-arm64",
                            "sha256": digest,
                        }
                    },
                },
                sort_keys=True,
            )
            + "\n",
            encoding="ascii",
        )
        valid_runtime_manifest = runtime_manifest.read_text(encoding="ascii")

        identity = installed_attestation._verify_companion(
            install_root.resolve(), "linux-arm64", pinned_manifest_path
        )
        self.assertEqual(
            identity["relative_path"],
            "runtime/opentunnel/v0.6.2/"
            "opentunnel-linux-arm64/opentunnel",
        )
        self.assertEqual(identity["sha256"], digest)
        self.assertEqual(
            identity["runtime_manifest_sha256"],
            hashlib.sha256(runtime_manifest.read_bytes()).hexdigest(),
        )

        runtime_manifest.write_text(
            json.dumps(
                {
                    "schema": "neq.opentunnel.runtime_manifest.v1",
                    "version": "0.6.2",
                    "platforms": {
                        "linux-arm64": {
                            "asset_stem": "opentunnel-linux-arm64",
                            "sha256": "0" * 64,
                        }
                    },
                },
                sort_keys=True,
            )
            + "\n",
            encoding="ascii",
        )
        with self.assertRaisesRegex(
            installed_attestation.AttestationError,
            "runtime_manifest_mismatch",
        ):
            installed_attestation._verify_companion(
                install_root.resolve(),
                "linux-arm64",
                pinned_manifest_path,
            )

        runtime_manifest.write_text(valid_runtime_manifest, encoding="ascii")
        executable.write_bytes(b"tampered executable fixture\n")
        with self.assertRaisesRegex(
            installed_attestation.AttestationError, "companion_mismatch"
        ):
            installed_attestation._verify_companion(
                install_root.resolve(),
                "linux-arm64",
                pinned_manifest_path,
            )

    def _minimal_command(
        self,
        secret_file: Path,
        output: Path,
        *extra: str,
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(_LEG_DIR / "make_minimal_config.py"),
            "--template",
            str(_TEMPLATE),
            "--secret-file",
            str(secret_file),
            "--out",
            str(output),
            *extra,
        ]
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )

    def _leak_command(
        self,
        scan: list[Path],
        output: Path,
        secret_file: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(_LEG_DIR / "leak_check.py"),
            "--secret-file",
            str(secret_file or self.secret_file),
            "--out",
            str(output),
        ]
        for path in scan:
            command.extend(("--scan", str(path)))
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )

    def _safe_environment(self) -> dict[str, str]:
        return {
            "HOME": os.environ.get("HOME", str(self.scratch)),
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(_REPO_ROOT),
            "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": str(_REPO_ROOT / "tmp"),
        }

    def _assert_no_planted_marker(self, value: str | bytes) -> None:
        raw = value.encode("utf-8") if isinstance(value, str) else value
        if _PLANTED_MARKER.encode("ascii") in raw:
            self.fail("fake secret appeared in a command result")

    def _assert_no_needles(self, value: bytes) -> None:
        for needle in leak_check._build_needles(_PLANTED_MARKER.encode("ascii")):
            if needle in value:
                self.fail("derived secret material appeared in leak-check output")

    def _read_report(self, path: Path) -> dict[str, object]:
        return json.loads(path.read_text(encoding="ascii"))

    def _write_preflight_report(
        self, path: Path, run_id: str, sha: str
    ) -> Path:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        document = {
            "schema_version": 1,
            "gate": "N3-provider-free-preflight",
            "run_id": run_id,
            "preflight_mode": "provider-free",
            "preflight_verdict": "READY_FOR_PRIMARY_REVIEW",
            "gate_verdict": "PENDING",
            "is_gate_pass": False,
            "head": sha,
            "infrastructure_failures": [],
            "semantic_failures": [],
            "row_coverage_complete": True,
            "attempts": len(runner_protocol._OD6_ROW_IDS),
            "elapsed_seconds": 1.0,
            "caps_match_manifest": True,
            "effective_caps": dict(runner_protocol._OD6_CAPS),
            "ports": {"host": 8360, "player": 8370},
            "identity": {
                "git_sha": sha,
                "worktree": "clean",
                "platform": "linux-arm64",
                "source_files_sha256": "a" * 64,
                "dependency_lock_sha256": "b" * 64,
                "route_contract_sha256": "c" * 64,
                "identity_freeze_sha256": "d" * 64,
            },
            "invocation": {
                "expected_sha": sha,
                "cwd": "/work/repo",
                "pythonpath": ".",
                "python_dont_write_bytecode": "1",
                "command": [
                    "/work/repo/.venv/bin/python",
                    "scripts/n3_lifecycle_gate.py",
                    "preflight",
                    "--run-id",
                    run_id,
                    "--sha",
                    sha,
                ],
            },
            "manifest": {
                "sha256": runner_protocol.OD6_PREFLIGHT_MANIFEST_SHA256,
                "row_ids": list(runner_protocol._OD6_ROW_IDS),
                "frozen_caps": dict(runner_protocol._OD6_CAPS),
                "approved_platforms": ["darwin-arm64", "linux-arm64"],
            },
            "rows": [
                {
                    "row_id": row_id,
                    "expected": expected,
                    "observed": {"ok": True},
                    "verdict": "PASS",
                    "elapsed_seconds": 0.1,
                }
                for row_id, expected in runner_protocol._OD6_ROWS
            ],
            "teardown": {
                "complete": True,
                "service_stopped": True,
                "host_stopped": True,
                "capture_copy_removed": True,
                "ports_free": True,
                "lock_released": True,
            },
            "fault_checks": {
                "missing_row_fail_fast": {
                    "expected": "BLOCKED before row dispatch",
                    "observed": "BLOCKED",
                    "passed": True,
                },
                "attempt_cap_fail_fast": {
                    "expected": "stop before attempt 10",
                    "observed": "stopped at attempt 9",
                    "passed": True,
                },
                "time_cap_fail_fast": {
                    "expected": "stop after run cap and block remaining rows",
                    "observed": "remaining rows BLOCKED",
                    "passed": True,
                },
                "teardown_failure_retains_lock": {
                    "expected": "do not release lock while ports are occupied or unknown",
                    "observed": "retained",
                    "passed": True,
                },
            },
            "providers_called": 0,
            "relay_connections": 0,
            "provider_attempt_budget_used": 0,
            "relay_attempt_budget_used": 0,
        }
        path.write_text(
            json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="ascii",
        )
        path.chmod(0o600)
        return path

    def test_minimal_config_creates_only_openrouter_credential_and_check_only_passes(self) -> None:
        output = self.out_dir / "minimal-config.py"
        result = self._minimal_command(self.secret_file, output)
        self.assertEqual(result.returncode, 0)
        self._assert_no_planted_marker(result.stdout + result.stderr)
        self.assertEqual(
            stat.S_IMODE(output.stat().st_mode),
            0o600,
        )

        template_tree = ast.parse(_TEMPLATE.read_text(encoding="utf-8"))
        output_tree = ast.parse(output.read_text(encoding="utf-8"))
        template_values = make_minimal_config._string_values(
            make_minimal_config._assignment_values(template_tree)
        )
        output_values = make_minimal_config._string_values(
            make_minimal_config._assignment_values(output_tree)
        )
        changed = [
            name for name, value in output_values.items()
            if value != template_values[name]
        ]
        if changed != ["OPENROUTER_API_KEY"]:
            self.fail("minimal config changed an unexpected credential assignment")
        if output_values["OPENROUTER_API_KEY"] != _PLANTED_MARKER:
            self.fail("minimal config did not set the selected provider credential")
        self.assertEqual(
            output_values["OPENAI_API_KEY"],
            template_values["OPENAI_API_KEY"],
        )

        template = _TEMPLATE.read_text(encoding="utf-8")
        invalid_suffixes = (
            "\nOPENROUTER_API_KEY = 'second-value'\n",
            "\nOPENROUTER_API_KEY += 'extra'\n",
            "\ndel OPENAI_API_KEY\n",
            "\nif True:\n    OPENROUTER_API_KEY = 'nested-value'\n",
            "\ndef rebind():\n    OPENROUTER_API_KEY = 'nested-value'\n",
        )
        for suffix in invalid_suffixes:
            with self.subTest(suffix=suffix.strip()):
                with self.assertRaisesRegex(
                    make_minimal_config._Failure, "template_invalid"
                ):
                    make_minimal_config._parse_template(template + suffix)

        check_result = self._minimal_command(
            self.secret_file, output, "--check-only"
        )
        self.assertEqual(check_result.returncode, 0)
        self._assert_no_planted_marker(check_result.stdout + check_result.stderr)
        self.assertEqual(self._read_config_result(check_result.stdout), "checked")

        output.chmod(0o644)
        insecure_check = self._minimal_command(
            self.secret_file, output, "--check-only"
        )
        self.assertEqual(insecure_check.returncode, 8)
        self.assertEqual(json.loads(insecure_check.stdout)["reason"], "output_invalid")
        self._assert_no_planted_marker(insecure_check.stdout + insecure_check.stderr)

    def test_minimal_config_rejects_extra_credential_rebindings(self) -> None:
        template = _TEMPLATE.read_text(encoding="utf-8")
        invalid_suffixes = (
            "\nOPENROUTER_API_KEY = 'second-value'\n",
            "\nOPENROUTER_API_KEY += 'extra'\n",
            "\ndel OPENAI_API_KEY\n",
            "\nif True:\n    OPENROUTER_API_KEY = 'nested-value'\n",
            "\ndef rebind():\n    OPENROUTER_API_KEY = 'nested-value'\n",
        )
        for suffix in invalid_suffixes:
            with self.subTest(suffix=suffix.strip()):
                with self.assertRaisesRegex(
                    make_minimal_config._Failure, "template_invalid"
                ):
                    make_minimal_config._parse_template(template + suffix)

    @staticmethod
    def _read_config_result(stdout: str) -> str:
        return str(json.loads(stdout)["reason"])

    def test_minimal_config_refuses_overwrite_and_keeps_existing_output(self) -> None:
        output = self.out_dir / "existing-config.py"
        first = self._minimal_command(self.secret_file, output)
        self.assertEqual(first.returncode, 0)
        original = output.read_bytes()
        second = self._minimal_command(self.secret_file, output)
        self.assertEqual(second.returncode, 7)
        self.assertEqual(json.loads(second.stdout)["reason"], "output_exists")
        self._assert_no_planted_marker(second.stdout + second.stderr)
        self.assertEqual(output.read_bytes(), original)

        symlink_target = self.out_dir / "symlink-target.py"
        symlink_target.write_text("do not replace\n", encoding="ascii")
        symlink_output = self.out_dir / "symlink-output.py"
        symlink_output.symlink_to(symlink_target)
        symlink_result = self._minimal_command(self.secret_file, symlink_output)
        self.assertEqual(symlink_result.returncode, 7)
        self.assertEqual(
            json.loads(symlink_result.stdout)["reason"], "output_exists"
        )
        self._assert_no_planted_marker(symlink_result.stdout + symlink_result.stderr)
        self.assertEqual(symlink_target.read_text(encoding="ascii"), "do not replace\n")

    def test_minimal_config_reject_matrix_is_closed_and_redacted(self) -> None:
        candidates: list[tuple[str, bytes, int]] = [
            ("wrong-mode", b"sk-or-v1-" + b"a" * 40, 0o644),
            ("read-only-mode", _PLANTED_MARKER.encode("ascii"), 0o400),
            ("too-short", b"a" * 15, 0o600),
            ("too-long", b"a" * 513, 0o600),
            ("multi-line", _PLANTED_MARKER.encode("ascii") + b"\n", 0o600),
            ("non-ascii", b"a" * 16 + b"\xc3\xa9", 0o600),
            ("whitespace", b"a" * 8 + b" " + b"a" * 8, 0o600),
        ]
        for label, data, mode in candidates:
            with self.subTest(case=label):
                candidate = self._write_secret(data, name=label + ".secret")
                candidate.chmod(mode)
                output = self.out_dir / (label + ".py")
                result = self._minimal_command(candidate, output)
                self.assertEqual(result.returncode, 4)
                self.assertEqual(json.loads(result.stdout)["reason"], "secret_file_invalid")
                self._assert_no_planted_marker(result.stdout + result.stderr)
                self.assertFalse(output.exists())

        target = self._write_secret(_PLANTED_MARKER.encode("ascii"), "symlink-target")
        link = self.scratch / "secret-link"
        link.symlink_to(target)
        output = self.out_dir / "symlink-config.py"
        result = self._minimal_command(link, output)
        self.assertEqual(result.returncode, 4)
        self.assertEqual(json.loads(result.stdout)["reason"], "secret_file_invalid")
        self._assert_no_planted_marker(result.stdout + result.stderr)
        self.assertFalse(output.exists())

    def test_minimal_config_sanitizes_unexpected_exception_text(self) -> None:
        arguments = [
            "--template",
            str(_TEMPLATE),
            "--secret-file",
            str(self.secret_file),
            "--out",
            str(self.out_dir / "never-written.py"),
        ]
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(
                make_minimal_config,
                "_read_secret_once",
                side_effect=RuntimeError(_PLANTED_MARKER),
            ),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = make_minimal_config.main(arguments)
        self.assertEqual(result, 11)
        self.assertNotIn("Traceback", stderr.getvalue())
        self._assert_no_planted_marker(stdout.getvalue() + stderr.getvalue())

    def test_leak_check_clean_tree_passes_and_report_is_limited(self) -> None:
        scan_root = self.scratch / "clean-evidence"
        (scan_root / "nested").mkdir(parents=True)
        (scan_root / "nested" / "run.json").write_text(
            '{"result":"PENDING"}\n', encoding="ascii"
        )
        output = self.scratch / "clean-report.json"
        result = self._leak_command([scan_root], output)
        self.assertEqual(result.returncode, 0)
        self._assert_no_planted_marker(result.stdout + result.stderr)
        report_bytes = output.read_bytes()
        self._assert_no_needles(report_bytes)
        report = self._read_report(output)
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["files_scanned"], 1)
        self.assertEqual(report["needle_count"], len(leak_check._build_needles(
            _PLANTED_MARKER.encode("ascii")
        )))
        self.assertEqual(report["scan_targets"][0]["label"], "scan-1")
        self.assertEqual(
            report["relative_file_list_sha256"],
            hashlib.sha256(b"scan-1/nested/run.json").hexdigest(),
        )

    def test_leak_check_detects_full_fragments_and_encoded_forms(self) -> None:
        marker_bytes = _PLANTED_MARKER.encode("ascii")
        marker_b64 = base64.b64encode(marker_bytes)
        marker_b64url = base64.urlsafe_b64encode(marker_bytes)
        marker_quoted = quote(_PLANTED_MARKER, safe="").encode("ascii")
        marker_quoted_plus = quote_plus(_PLANTED_MARKER, safe="").encode("ascii")
        variants = (
            ("full", marker_bytes),
            ("prefix", marker_bytes[:16]),
            ("suffix", marker_bytes[-16:]),
            ("base64-padded", marker_b64),
            ("base64-unpadded", marker_b64.rstrip(b"=")),
            ("base64url-padded", marker_b64url),
            ("base64url-unpadded", marker_b64url.rstrip(b"=")),
            ("hex", marker_bytes.hex().encode("ascii")),
            ("hex-upper", marker_bytes.hex().upper().encode("ascii")),
            ("url-quoted", marker_quoted),
            ("url-quoted-lower", marker_quoted.lower()),
            ("url-plus", marker_quoted_plus),
        )
        for label, payload in variants:
            with self.subTest(variant=label):
                scan_root = self.scratch / ("evidence-" + label)
                scan_root.mkdir()
                _plant(scan_root / "log.txt", b"prefix " + payload + b" suffix")
                output = self.scratch / ("report-" + label + ".json")
                result = self._leak_command([scan_root], output)
                self.assertEqual(result.returncode, 1)
                self._assert_no_planted_marker(result.stdout + result.stderr)
                report_bytes = output.read_bytes()
                self._assert_no_needles(report_bytes)
                report = self._read_report(output)
                self.assertEqual(report["result"], "FAIL")
                self.assertIn("needle_found", report["closed_reasons"])
                self.assertEqual(report["hits"], ["scan-1/log.txt"])

    def test_leak_check_finds_chunk_boundary_nested_log_and_filename_hits(self) -> None:
        scan_root = self.scratch / "boundary-evidence"
        scan_root.mkdir()
        start = leak_check._CHUNK_SIZE - 9
        boundary_file = scan_root / "boundary.bin"
        _plant(boundary_file, b"x" * start + _PLANTED_MARKER.encode("ascii"))
        output = self.scratch / "boundary-report.json"
        result = self._leak_command([scan_root], output)
        self.assertEqual(result.returncode, 1)
        self._assert_no_planted_marker(result.stdout + result.stderr)
        self._assert_no_needles(output.read_bytes())
        self.assertIn("scan-1/boundary.bin", self._read_report(output)["hits"])

        nested_root = self.scratch / "nested-evidence"
        nested_log = nested_root / "one" / "two" / "container.log"
        nested_log.parent.mkdir(parents=True)
        _plant(nested_log, b"private: " + _PLANTED_MARKER.encode("ascii"))
        nested_output = self.scratch / "nested-report.json"
        nested_result = self._leak_command([nested_root], nested_output)
        self.assertEqual(nested_result.returncode, 1)
        self._assert_no_needles(nested_output.read_bytes())
        self.assertIn(
            "scan-1/one/two/container.log",
            self._read_report(nested_output)["hits"],
        )

        image_history = self.scratch / "image-history.txt"
        _plant(image_history, b"layer command: " + _PLANTED_MARKER.encode("ascii"))
        history_output = self.scratch / "history-report.json"
        history_result = self._leak_command([image_history], history_output)
        self.assertEqual(history_result.returncode, 1)
        self._assert_no_planted_marker(history_result.stdout + history_result.stderr)
        self._assert_no_needles(history_output.read_bytes())
        self.assertEqual(
            self._read_report(history_output)["hits"],
            ["scan-1/image-history.txt"],
        )

        name_root = self.scratch / "name-evidence"
        name_root.mkdir()
        (name_root / _PLANTED_MARKER).write_bytes(b"clean content")
        name_output = self.scratch / "name-report.json"
        name_result = self._leak_command([name_root], name_output)
        self.assertEqual(name_result.returncode, 1)
        self._assert_no_planted_marker(name_result.stdout + name_result.stderr)
        self._assert_no_needles(name_output.read_bytes())
        name_report = self._read_report(name_output)
        self.assertIn("needle_found", name_report["closed_reasons"])
        self.assertEqual(name_report["hits"], ["scan-1/<redacted>"])

    def test_leak_check_fails_closed_for_missing_empty_symlink_and_unreadable(self) -> None:
        scan_root = self.scratch / "invalid-secret-evidence"
        scan_root.mkdir()
        (scan_root / "run.json").write_text('{"status":"clean"}\n', encoding="ascii")
        invalid_secrets: list[tuple[str, bytes, int]] = [
            ("read-only", _PLANTED_MARKER.encode("ascii"), 0o400),
            ("too-short", b"a" * 15, 0o600),
            ("too-long", b"a" * 513, 0o600),
            ("multi-line", _PLANTED_MARKER.encode("ascii") + b"\n", 0o600),
            ("non-ascii", b"a" * 16 + b"\xc3\xa9", 0o600),
            ("whitespace", b"a" * 8 + b" " + b"a" * 8, 0o600),
        ]
        for label, secret_bytes, mode in invalid_secrets:
            with self.subTest(invalid_secret=label):
                candidate = self._write_secret(
                    secret_bytes, "leak-" + label + ".secret"
                )
                candidate.chmod(mode)
                invalid_output = self.scratch / ("invalid-" + label + ".json")
                invalid_result = self._leak_command(
                    [scan_root], invalid_output, candidate
                )
                self.assertEqual(invalid_result.returncode, 1)
                invalid_report = self._read_report(invalid_output)
                self.assertIn(
                    "secret_file_invalid", invalid_report["closed_reasons"]
                )
                self.assertEqual(invalid_report["files_scanned"], 0)
                self._assert_no_planted_marker(
                    invalid_result.stdout + invalid_result.stderr
                )
                self._assert_no_needles(invalid_output.read_bytes())

        secret_target = self._write_secret(
            _PLANTED_MARKER.encode("ascii"), "leak-symlink-target.secret"
        )
        secret_link = self.scratch / "leak-secret-link"
        secret_link.symlink_to(secret_target)
        symlink_secret_output = self.scratch / "invalid-symlink-secret.json"
        symlink_secret_result = self._leak_command(
            [scan_root], symlink_secret_output, secret_link
        )
        self.assertEqual(symlink_secret_result.returncode, 1)
        self.assertIn(
            "secret_file_invalid",
            self._read_report(symlink_secret_output)["closed_reasons"],
        )
        self._assert_no_planted_marker(
            symlink_secret_result.stdout + symlink_secret_result.stderr
        )
        self._assert_no_needles(symlink_secret_output.read_bytes())

        missing_output = self.scratch / "missing-report.json"
        missing = self._leak_command([self.scratch / "missing"], missing_output)
        self.assertEqual(missing.returncode, 1)
        self.assertIn(
            "scan_target_missing",
            self._read_report(missing_output)["closed_reasons"],
        )

        empty_root = self.scratch / "empty-evidence"
        empty_root.mkdir()
        empty_output = self.scratch / "empty-report.json"
        empty = self._leak_command([empty_root], empty_output)
        self.assertEqual(empty.returncode, 1)
        self.assertIn("empty_scan", self._read_report(empty_output)["closed_reasons"])

        no_targets_output = self.scratch / "no-target-report.json"
        no_targets = self._leak_command([], no_targets_output)
        self.assertEqual(no_targets.returncode, 1)
        self.assertIn(
            "empty_scan",
            self._read_report(no_targets_output)["closed_reasons"],
        )

        symlink_root = self.scratch / "symlink-evidence"
        symlink_root.mkdir()
        regular = symlink_root / "regular.txt"
        regular.write_text("clean", encoding="ascii")
        link = symlink_root / "linked.txt"
        link.symlink_to(regular)
        symlink_output = self.scratch / "symlink-report.json"
        symlink_result = self._leak_command([symlink_root], symlink_output)
        self.assertEqual(symlink_result.returncode, 1)
        self.assertIn(
            "unsafe_entry",
            self._read_report(symlink_output)["closed_reasons"],
        )
        self._assert_no_needles(symlink_output.read_bytes())

        safe_target = self.scratch / "safe-target"
        safe_target.mkdir()
        safe_target_file = safe_target / "clean.txt"
        safe_target_file.write_text("clean content", encoding="ascii")
        root_link = self.scratch / "root-link"
        root_link.symlink_to(safe_target, target_is_directory=True)
        for label, target in (
            ("symlink-root", root_link),
            ("symlink-parent", root_link / safe_target_file.name),
        ):
            with self.subTest(scan_target=label):
                output = self.scratch / (label + "-report.json")
                result = self._leak_command([target], output)
                self.assertEqual(result.returncode, 1)
                report = self._read_report(output)
                self.assertIn("unsafe_entry", report["closed_reasons"])
                self.assertEqual(report["files_scanned"], 0)
                self._assert_no_needles(output.read_bytes())

        unreadable_root = self.scratch / "unreadable-evidence"
        unreadable_root.mkdir()
        (unreadable_root / "file.bin").write_bytes(b"content")
        unreadable_output = self.scratch / "unreadable-report.json"
        stdout = io.StringIO()
        with (
            patch.object(
                leak_check,
                "_scan_file_descriptor",
                side_effect=PermissionError(_PLANTED_MARKER),
            ),
            contextlib.redirect_stdout(stdout),
        ):
            unreadable_status = leak_check.main(
                [
                    "--secret-file",
                    str(self.secret_file),
                    "--scan",
                    str(unreadable_root),
                    "--out",
                    str(unreadable_output),
                ]
            )
        self.assertEqual(unreadable_status, 1)
        self.assertIn(
            "scan_io_error",
            self._read_report(unreadable_output)["closed_reasons"],
        )
        self._assert_no_planted_marker(stdout.getvalue())
        self._assert_no_needles(unreadable_output.read_bytes())

    def test_offline_companion_installer_uses_only_private_local_inputs(self) -> None:
        archive = self._write_secret(b"offline-archive", "companion.tar.gz")
        sums = self._write_secret(b"offline-sums", "companion.SHA256SUMS")
        manifest = SimpleNamespace(
            platforms={
                "linux-arm64": SimpleNamespace(asset_name="opentunnel-linux-arm64.tar.gz")
            },
            sha256sums_provenance=SimpleNamespace(
                url="https://assets.invalid/SHA256SUMS", size_bytes=12
            ),
            release_url="https://assets.invalid/v0.6.2",
        )
        observed: dict[str, object] = {}

        def fake_installer(
            install_root: Path,
            selected_manifest: object,
            *,
            platform_key: str,
            downloader: object,
            system: str,
            machine: str,
        ) -> SimpleNamespace:
            observed["install_root"] = install_root
            observed["manifest"] = selected_manifest
            observed["platform_key"] = platform_key
            observed["system"] = system
            observed["machine"] = machine
            destination_sums = self.scratch / "copied-sums"
            destination_archive = self.scratch / "copied-archive"
            call_downloader = downloader
            call_downloader(  # type: ignore[operator]
                manifest.sha256sums_provenance.url,
                destination_sums,
                timeout_seconds=1,
                max_bytes=32,
            )
            call_downloader(  # type: ignore[operator]
                manifest.release_url + "/" + manifest.platforms["linux-arm64"].asset_name,
                destination_archive,
                timeout_seconds=1,
                max_bytes=32,
            )
            self.assertEqual(destination_sums.read_bytes(), b"offline-sums")
            self.assertEqual(destination_archive.read_bytes(), b"offline-archive")
            with self.assertRaisesRegex(ValueError, "unapproved_asset"):
                call_downloader(  # type: ignore[operator]
                    "https://unexpected.invalid/asset",
                    self.scratch / "unexpected",
                    timeout_seconds=1,
                    max_bytes=32,
                )
            return SimpleNamespace(reason="installed")

        with (
            patch.object(
                install_companion_offline,
                "load_pinned_manifest",
                return_value=manifest,
            ),
            patch.object(
                install_companion_offline,
                "install_companion",
                side_effect=fake_installer,
            ),
        ):
            result = install_companion_offline.install_offline(
                self.out_dir,
                self.scratch / "manifest.json",
                archive,
                sums,
            )
        self.assertEqual(result.reason, "installed")
        self.assertEqual(observed["platform_key"], "linux-arm64")
        self.assertEqual(observed["system"], "Linux")
        source = (_LEG_DIR / "install_companion_offline.py").read_text(
            encoding="ascii"
        )
        self.assertNotIn("download_release_asset", source)

        archive.chmod(0o644)
        with patch.object(
            install_companion_offline,
            "load_pinned_manifest",
            return_value=manifest,
        ):
            with patch.object(
                install_companion_offline,
                "install_companion",
                side_effect=lambda _root, _manifest, **kwargs: kwargs["downloader"](
                    manifest.release_url + "/" + manifest.platforms["linux-arm64"].asset_name,
                    self.scratch / "bad-copy",
                    timeout_seconds=1,
                    max_bytes=32,
                ),
            ):
                with self.assertRaisesRegex(ValueError, "source_invalid"):
                    install_companion_offline.install_offline(
                        self.out_dir,
                        self.scratch / "manifest.json",
                        archive,
                        sums,
                    )

    def test_owner_lock_writer_preserves_shared_booking_log_and_releases_only_lock(self) -> None:
        coordination = self.scratch / "neq-coordination"
        coordination.mkdir(mode=0o700)
        coordination.chmod(0o700)
        lock_dir = coordination / "live-window.lock"
        now = datetime.now(timezone.utc).replace(microsecond=0)
        start = now - timedelta(minutes=5)
        end = now + timedelta(hours=1)
        sha = "a" * 40
        args = SimpleNamespace(
            operation="create",
            root=str(_REPO_ROOT),
            run_id="n3-linux-lock-test",
            sha=sha,
            booking_id="booking-123",
            authorizing_ruling="approved-linux-ruling",
            window_start=write_owner_lock._iso_utc(start),
            window_end=write_owner_lock._iso_utc(end),
            window_hours=2,
            preflight_report=(
                "tmp/router-rollout/v2-network/n3/n3-linux-lock-test/"
                "preflight/preflight.json"
            ),
            confirm="LINUX-N3-n3-linux-lock-test-" + sha[:12],
        )
        with patch.object(write_owner_lock.live_gate, "verify_lock_record"):
            write_owner_lock._create_lock(args, self.scratch, lock_dir)
        args.operation = "lock_record_only"
        with (
            patch.object(
                write_owner_lock,
                "_validate_arguments",
                return_value=(self.scratch, self.scratch, lock_dir),
            ) as validate_host_arguments,
            patch.object(write_owner_lock.live_gate, "verify_lock_record") as verify_gate,
        ):
            write_owner_lock._verify_host_visible_record(args)
        validate_host_arguments.assert_called_once_with(
            args, validate_preflight=False
        )
        verify_gate.assert_not_called()
        self.assertEqual(stat.S_IMODE(lock_dir.stat().st_mode), 0o700)
        self.assertEqual(
            {item.name for item in lock_dir.iterdir()}, {"holder.json"}
        )
        self.assertEqual(
            stat.S_IMODE((lock_dir / "holder.json").stat().st_mode), 0o600
        )
        booking_log = coordination / "bookings.log"
        self.assertEqual(stat.S_IMODE(booking_log.stat().st_mode), 0o600)
        first_record = json.loads(booking_log.read_text(encoding="ascii").splitlines()[0])
        self.assertEqual(first_record["authorizing_ruling"], "approved-linux-ruling")
        self.assertEqual(first_record["frozen_caps"]["platform"], "linux-arm64")

        args.operation = "release"
        write_owner_lock._release_lock(args, self.scratch, lock_dir)
        self.assertFalse(lock_dir.exists())
        self.assertTrue(booking_log.is_file())
        booking_records = [
            json.loads(line)
            for line in booking_log.read_text(encoding="ascii").splitlines()
        ]
        self.assertEqual(len(booking_records), 2)
        self.assertEqual(booking_records[-1]["event"], "release")

    def test_owner_lock_writer_refuses_symlink_log_and_expired_creation_window(self) -> None:
        coordination = self.scratch / "unsafe-coordination"
        coordination.mkdir(mode=0o700)
        coordination.chmod(0o700)
        target = self.scratch / "log-target"
        target.write_text("", encoding="ascii")
        (coordination / "bookings.log").symlink_to(target)
        with self.assertRaises(write_owner_lock._Failure):
            write_owner_lock._append_booking(coordination, {"event": "test"})
        self.assertEqual(target.read_text(encoding="ascii"), "")

        expired = SimpleNamespace(
            window_start=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
            window_end=(datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
            window_hours=2,
        )
        with self.assertRaises(write_owner_lock._Failure):
            write_owner_lock._validate_window(expired)
        write_owner_lock._validate_window(expired, require_active=False)

    def test_host_lock_validation_binds_active_run_to_container_preflight_report(self) -> None:
        run_id = "n3-linux-host-lock"
        sha = "e" * 40
        now = datetime.now(timezone.utc).replace(microsecond=0)
        common_dir = self.scratch / "common"
        coordination = common_dir / "neq-coordination"
        lock_dir = coordination / "live-window.lock"
        lock_dir.mkdir(mode=0o700, parents=True)
        common_dir.chmod(0o700)
        coordination.chmod(0o700)
        lock_dir.chmod(0o700)
        report_relative = write_owner_lock._preflight_path(run_id)
        report_path = self._write_preflight_report(
            self.scratch / report_relative, run_id, sha
        )
        args = SimpleNamespace(
            operation="lock_record_only",
            root=str(self.scratch),
            run_id=run_id,
            sha=sha,
            booking_id="booking-host-lock",
            authorizing_ruling="approved-linux-ruling",
            window_start=write_owner_lock._iso_utc(now - timedelta(minutes=5)),
            window_end=write_owner_lock._iso_utc(now + timedelta(hours=1)),
            window_hours=2,
            preflight_report=report_relative,
            confirm="LINUX-N3-" + run_id + "-" + sha[:12],
        )
        with (
            patch.object(
                write_owner_lock.live_gate,
                "verify_frozen_manifest",
                return_value=True,
            ),
            patch.object(
                write_owner_lock.live_gate,
                "_valid_authorizing_ruling",
                return_value=True,
            ),
            patch.object(
                write_owner_lock,
                "_validate_workspace",
                return_value=common_dir,
            ),
        ):
            root, _, validated_lock = write_owner_lock._validate_arguments(
                args, validate_preflight=False
            )
            self.assertEqual(root, self.scratch)
            self.assertEqual(validated_lock, lock_dir)

            document = json.loads(report_path.read_text(encoding="ascii"))
            document["rows"][0]["verdict"] = "FAIL"
            report_path.write_text(json.dumps(document), encoding="ascii")
            report_path.chmod(0o600)
            with self.assertRaisesRegex(
                write_owner_lock._Failure, "workspace_invalid"
            ):
                write_owner_lock._validate_arguments(
                    args, validate_preflight=False
                )

    def test_secret_staging_is_private_ephemeral_and_preserves_owner_input(self) -> None:
        secret_dir = self.scratch / "staged-secret"
        secret_dir.mkdir(mode=0o700)
        staged = secret_dir / "provider_key"
        runner_protocol.stage_secret(self.secret_file, staged)
        self.assertTrue(self.secret_file.is_file())
        self.assertEqual(self.secret_file.read_bytes(), _PLANTED_MARKER.encode("ascii"))
        self.assertEqual(staged.read_bytes(), _PLANTED_MARKER.encode("ascii"))
        self.assertEqual(stat.S_IMODE(staged.stat().st_mode), 0o600)
        staged.unlink()
        self.assertFalse(staged.exists())

        symlink = secret_dir / "secret-link"
        symlink.symlink_to(self.secret_file)
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "secret_file_invalid"
        ):
            runner_protocol.stage_secret(symlink, secret_dir / "linked-copy")
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "secret_destination_exists"
        ):
            runner_protocol.stage_secret(self.secret_file, self.secret_file)

    def test_private_host_control_copy_refuses_replacement_and_symlink_targets(self) -> None:
        control_dir = self.scratch / "host-control"
        control_dir.mkdir(mode=0o700)
        source = control_dir / "approved.json"
        source.write_text('{"phase":"approved"}\n', encoding="ascii")
        source.chmod(0o600)
        destination = self.out_dir / "approved.json"
        copied = runner_protocol.copy_private_file(source, destination)
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(stat.S_IMODE(copied.stat().st_mode), 0o600)
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "private_copy_destination_exists"
        ):
            runner_protocol.copy_private_file(source, destination)

        target = self.scratch / "copy-target"
        target.write_text("untouched", encoding="ascii")
        symlink = self.out_dir / "symlink-copy.json"
        symlink.symlink_to(target)
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "private_copy_destination_exists"
        ):
            runner_protocol.copy_private_file(source, symlink)
        self.assertEqual(target.read_text(encoding="ascii"), "untouched")

    def test_host_container_handoff_signals_are_exact_and_fail_closed(self) -> None:
        run_id = "n3-linux-protocol-test"
        sha = "a" * 40
        preflight_report = self._write_preflight_report(
            self.scratch / "preflight" / "preflight.json", run_id, sha
        )
        ready = runner_protocol.write_signal(
            self.out_dir,
            "prebooking-ready",
            run_id,
            sha,
            preflight_report=preflight_report,
        )
        self.assertEqual(stat.S_IMODE(ready.stat().st_mode), 0o600)
        self.assertTrue(
            runner_protocol.verify_signal(
                self.out_dir,
                "prebooking-ready",
                run_id,
                sha,
                preflight_report=preflight_report,
            )
        )
        runner_protocol.write_signal(
            self.out_dir,
            "prebooking-approved",
            run_id,
            sha,
            preflight_report=preflight_report,
        )
        self.assertTrue(
            runner_protocol.verify_signal(
                self.out_dir,
                "prebooking-approved",
                run_id,
                sha,
                preflight_report=preflight_report,
            )
        )
        runner_protocol.write_signal(
            self.out_dir,
            "network-ready",
            run_id,
            sha,
            "booking-protocol-test",
        )
        self.assertTrue(
            runner_protocol.verify_signal(
                self.out_dir,
                "network-ready",
                run_id,
                sha,
                "booking-protocol-test",
            )
        )
        runner_protocol.write_signal(
            self.out_dir,
            "network-attached",
            run_id,
            sha,
            "booking-protocol-test",
        )
        tampered = json.loads(ready.read_text(encoding="ascii"))
        tampered["is_gate_pass"] = True
        ready.write_text(json.dumps(tampered), encoding="ascii")
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "signal_mismatch"
        ):
            runner_protocol.verify_signal(
                self.out_dir,
                "prebooking-ready",
                run_id,
                sha,
                preflight_report=preflight_report,
            )
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "signal_already_exists"
        ):
            runner_protocol.write_signal(
                self.out_dir,
                "prebooking-ready",
                run_id,
                sha,
                preflight_report=preflight_report,
            )

    def test_preflight_report_rejects_incomplete_rows_and_signal_binds_report_hash(self) -> None:
        run_id = "n3-linux-preflight-protocol"
        sha = "b" * 40
        report = self._write_preflight_report(
            self.scratch / "preflight-binding" / "preflight.json",
            run_id,
            sha,
        )
        report_digest = runner_protocol.verify_preflight_report(report, run_id, sha)
        runner_protocol.write_signal(
            self.out_dir,
            "prebooking-ready",
            run_id,
            sha,
            preflight_report=report,
        )
        document = json.loads(report.read_text(encoding="ascii"))
        document["rows"].pop()
        report.write_text(json.dumps(document), encoding="ascii")
        report.chmod(0o600)
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "preflight_report_invalid"
        ):
            runner_protocol.verify_signal(
                self.out_dir,
                "prebooking-ready",
                run_id,
                sha,
                preflight_report=report,
            )
        self.assertEqual(len(report_digest), 64)

    def test_preflight_report_rejects_noncanonical_rows_and_unbounded_time(self) -> None:
        run_id = "n3-linux-preflight-canonical"
        sha = "f" * 40
        report = self._write_preflight_report(
            self.scratch / "preflight-canonical" / "preflight.json",
            run_id,
            sha,
        )
        mutations = (
            (
                "row expectation",
                lambda data: data["rows"][0].update(
                    expected="not the frozen expectation"
                ),
            ),
            ("row observation", lambda data: data["rows"][0]["observed"].update(ok=False)),
            ("row timing", lambda data: data["rows"][0].update(elapsed_seconds=301)),
            ("run timing", lambda data: data.update(elapsed_seconds=3601)),
            (
                "fault check",
                lambda data: data["fault_checks"]["attempt_cap_fail_fast"].update(
                    observed="attempt 10 ran"
                ),
            ),
            (
                "command identity",
                lambda data: data["invocation"]["command"].__setitem__(
                    0, "/usr/bin/python"
                ),
            ),
            (
                "cwd identity",
                lambda data: data["invocation"].update(cwd="/work"),
            ),
            (
                "pythonpath identity",
                lambda data: data["invocation"].update(pythonpath=""),
            ),
            (
                "bytecode identity",
                lambda data: data["invocation"].update(
                    python_dont_write_bytecode="0"
                ),
            ),
        )
        for mutation_name, mutation in mutations:
            with self.subTest(mutation=mutation_name):
                valid = self._write_preflight_report(
                    report, run_id, sha
                )
                document = json.loads(valid.read_text(encoding="ascii"))
                mutation(document)
                valid.write_text(json.dumps(document), encoding="ascii")
                valid.chmod(0o600)
                with self.assertRaisesRegex(
                    runner_protocol.ProtocolError, "preflight_report_invalid"
                ):
                    runner_protocol.verify_preflight_report(valid, run_id, sha)

    def test_network_handoff_requires_the_exact_run_networks_without_published_ports(
        self,
    ) -> None:
        inspect_path = self.scratch / "network-inspect.json"
        run_id = "n3-network-handoff"
        offline_name, online_name = runner_protocol._run_network_names(run_id)
        offline_id = "b" * 64
        online_id = "c" * 64
        document = [
            {
                "HostConfig": {
                    "NetworkMode": offline_name,
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": True},
                "NetworkSettings": {
                    "Networks": {
                        offline_name: {"NetworkID": offline_id},
                        online_name: {"NetworkID": online_id},
                    },
                    "Ports": None,
                },
            }
        ]

        def write_inspect() -> None:
            inspect_path.write_text(json.dumps(document), encoding="ascii")
            inspect_path.chmod(0o600)

        write_inspect()
        self.assertTrue(
            runner_protocol.verify_network_inspect(
                inspect_path,
                "connected",
                run_id,
                offline_id,
                online_id,
            )
        )
        document[0]["HostConfig"]["PortBindings"] = {
            "8360/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8360"}]
        }
        write_inspect()
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_attachment_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )
        document[0]["HostConfig"]["PortBindings"] = None
        document[0]["NetworkSettings"]["Networks"][online_name][
            "NetworkID"
        ] = "not-an-id"
        write_inspect()
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_attachment_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )
        document[0]["NetworkSettings"]["Networks"][online_name][
            "NetworkID"
        ] = online_id
        inspect_path.write_text(
            '[{"HostConfig":{"NetworkMode":"offline","NetworkMode":"online"}}]\n',
            encoding="ascii",
        )
        inspect_path.chmod(0o600)
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_inspect_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )
        document[0]["HostConfig"]["PortBindings"] = None
        document[0]["HostConfig"]["PublishAllPorts"] = True
        write_inspect()
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_attachment_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )
        document[0]["HostConfig"]["PublishAllPorts"] = False
        document[0]["State"]["Paused"] = False
        write_inspect()
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_attachment_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )
        document[0]["State"]["Paused"] = True
        document[0]["NetworkSettings"]["Networks"]["host"] = {}
        write_inspect()
        with self.assertRaisesRegex(
            runner_protocol.ProtocolError, "network_attachment_invalid"
        ):
            runner_protocol.verify_network_inspect(
                inspect_path, "connected", run_id, offline_id, online_id
            )

        del document[0]["NetworkSettings"]["Networks"]["host"]
        del document[0]["NetworkSettings"]["Networks"][offline_name]
        write_inspect()
        self.assertTrue(
            runner_protocol.verify_network_inspect(
                inspect_path,
                "online-only",
                run_id,
                offline_id,
                online_id,
            )
        )

        initial_document = [
            {
                "HostConfig": {
                    "NetworkMode": offline_name,
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": False},
                "NetworkSettings": {
                    "Networks": {offline_name: {"NetworkID": offline_id}},
                    "Ports": None,
                },
            }
        ]
        inspect_path.write_text(json.dumps(initial_document), encoding="ascii")
        inspect_path.chmod(0o600)
        self.assertTrue(
            runner_protocol.verify_network_inspect(
                inspect_path, "initial", run_id, offline_id, online_id
            )
        )

        none_document = [
            {
                "HostConfig": {
                    "NetworkMode": "none",
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": False},
                "NetworkSettings": {"Networks": {"none": {}}, "Ports": None},
            }
        ]
        inspect_path.write_text(json.dumps(none_document), encoding="ascii")
        inspect_path.chmod(0o600)
        self.assertTrue(
            runner_protocol.verify_network_inspect(inspect_path, "rehearse-none")
        )

    def test_run_network_inspect_requires_label_role_driver_and_internal_flag(
        self,
    ) -> None:
        run_id = "n3-network-metadata"
        for role in ("offline", "online"):
            with self.subTest(role=role):
                name = "neq-n3-" + run_id + "-" + role
                network_id = ("d" if role == "offline" else "e") * 64
                path = self.scratch / f"{role}-network.json"
                record = {
                    "Id": network_id,
                    "Name": name,
                    "Driver": "bridge",
                    "Scope": "local",
                    "Internal": role == "offline",
                    "Labels": {"neq.n3.run": run_id, "neq.n3.role": role},
                    "Containers": {},
                }
                path.write_text(json.dumps([record]), encoding="ascii")
                path.chmod(0o600)
                self.assertTrue(
                    runner_protocol.verify_run_network_inspect(
                        path, run_id, role, network_id
                    )
                )
                record["Internal"] = role != "offline"
                path.write_text(json.dumps([record]), encoding="ascii")
                path.chmod(0o600)
                with self.assertRaisesRegex(
                    runner_protocol.ProtocolError, "network_attachment_invalid"
                ):
                    runner_protocol.verify_run_network_inspect(
                        path, run_id, role, network_id
                    )
                record["Internal"] = role == "offline"
                record["Labels"]["neq.n3.role"] = "wrong"
                path.write_text(json.dumps([record]), encoding="ascii")
                path.chmod(0o600)
                with self.assertRaisesRegex(
                    runner_protocol.ProtocolError, "network_attachment_invalid"
                ):
                    runner_protocol.verify_run_network_inspect(
                        path, run_id, role, network_id
                    )
                record["Labels"]["neq.n3.role"] = role
                record["Driver"] = "host"
                path.write_text(json.dumps([record]), encoding="ascii")
                path.chmod(0o600)
                with self.assertRaisesRegex(
                    runner_protocol.ProtocolError, "network_attachment_invalid"
                ):
                    runner_protocol.verify_run_network_inspect(
                        path, run_id, role, network_id
                    )

    def test_fake_docker_network_handoff_is_preflight_gated_and_tears_down(self) -> None:
        runner_text = (_LEG_DIR / "run_n3_linux_leg.sh").read_text(
            encoding="ascii"
        )

        def extract_function(name: str) -> str:
            pattern = re.compile(
                rf"(?ms)^{re.escape(name)}\(\) \{{.*?"
                r"(?=^[A-Za-z_][A-Za-z0-9_]*\(\) \{|\Z)"
            )
            match = pattern.search(runner_text)
            if match is None:
                self.fail(f"missing runner function {name}")
            return match.group(0)

        fake_bin = self.scratch / "fake-bin"
        fake_bin.mkdir(mode=0o700)
        docker_shim = fake_bin / "docker"
        docker_shim.write_text(
            """#!/usr/bin/env python3
import hashlib
import json
import os
import re
import sys
from pathlib import Path

state_path = Path(os.environ["FAKE_DOCKER_STATE"])
log_path = Path(os.environ["FAKE_DOCKER_LOG"])
signal_paths = [
    Path(os.environ[name])
    for name in (
        "FAKE_PREFLIGHT_SIGNAL",
        "FAKE_APPROVAL_SIGNAL",
        "FAKE_NETWORK_READY_SIGNAL",
    )
]
try:
    state = json.loads(state_path.read_text(encoding="ascii"))
except FileNotFoundError:
    state = {"networks": {}, "container": None}
args = sys.argv[1:]
signals_ready = all(path.is_file() for path in signal_paths)
with log_path.open("a", encoding="ascii") as stream:
    stream.write(json.dumps({
        "type": "docker",
        "args": args,
        "signals_ready": signals_ready,
        "container": state["container"],
    }) + chr(10))

def save():
    state_path.write_text(
        json.dumps(state, sort_keys=True), encoding="ascii"
    )

def fail():
    raise SystemExit(1)

if args[:2] == ["network", "create"]:
    driver = args[args.index("--driver") + 1]
    internal = "--internal" in args
    labels = [
        args[index + 1]
        for index, arg in enumerate(args[:-1])
        if arg == "--label"
    ]
    name = args[-1]
    label_map = dict(item.split("=", 1) for item in labels)
    expected_role = name.rsplit("-", 1)[-1]
    if (
        driver != "bridge"
        or expected_role not in {"offline", "online"}
        or label_map.get("neq.n3.role") != expected_role
        or internal != (expected_role == "offline")
        or "neq.n3.run" not in label_map
        or name in state["networks"]
    ):
        fail()
    network_id = hashlib.sha256(name.encode("ascii")).hexdigest()
    state["networks"][name] = {
        "Id": network_id,
        "Name": name,
        "Driver": driver,
        "Scope": "local",
        "Internal": internal,
        "Labels": label_map,
        "Containers": {},
    }
    save()
    print(network_id)
elif args[:2] == ["network", "ls"]:
    filter_index = args.index("--filter") + 1
    filter_value = args[filter_index]
    if filter_value.startswith("label="):
        key, _, value = filter_value.removeprefix("label=").partition("=")
        names = [
            name
            for name, network in state["networks"].items()
            if network["Labels"].get(key) == value
        ]
    elif filter_value.startswith("name="):
        pattern = re.compile(filter_value.removeprefix("name="))
        names = [name for name in state["networks"] if pattern.search(name)]
    else:
        fail()
    if "{{.Name}}" in args:
        print(chr(10).join(names), end=chr(10) if names else "")
elif args[:2] == ["network", "inspect"]:
    name = args[2]
    network = state["networks"].get(name)
    if network is None:
        fail()
    print(json.dumps([network], sort_keys=True))
elif args[:2] == ["network", "connect"]:
    name, container_id = args[2:4]
    container = state["container"]
    if (
        not signals_ready
        or container is None
        or container["Id"] != container_id
        or not container["Paused"]
        or name != "neq-n3-" + os.environ["FAKE_RUN_ID"] + "-online"
        or name not in state["networks"]
    ):
        fail()
    container["Networks"].append(name)
    state["networks"][name]["Containers"]["fake-container"] = {
        "Name": os.environ["FAKE_CONTAINER_NAME"],
    }
    save()
elif args[:2] == ["network", "disconnect"]:
    name, container_id = args[2:4]
    container = state["container"]
    if (
        container is None
        or container["Id"] != container_id
        or not container["Paused"]
        or name != "neq-n3-" + os.environ["FAKE_RUN_ID"] + "-offline"
        or name not in container["Networks"]
    ):
        fail()
    container["Networks"].remove(name)
    state["networks"][name]["Containers"].pop(container_id, None)
    save()
elif args[:2] == ["network", "rm"]:
    name = args[2]
    if os.environ.get("FAKE_DOCKER_FAIL_NETWORK_RM") == "1":
        fail()
    container = state["container"]
    if container is not None and name in container["Networks"]:
        fail()
    if name not in state["networks"]:
        fail()
    del state["networks"][name]
    save()
elif args[0] == "create":
    network_name = args[args.index("--network") + 1]
    if network_name != "none" and network_name not in state["networks"]:
        fail()
    attached_networks = [] if network_name == "none" else [network_name]
    state["container"] = {
        "Id": "fake-container",
        "NetworkMode": network_name,
        "Networks": attached_networks,
        "Paused": False,
    }
    if network_name != "none":
        state["networks"][network_name]["Containers"]["fake-container"] = {
            "Name": os.environ["FAKE_CONTAINER_NAME"],
        }
    save()
    print("fake-container")
elif args[0] == "inspect":
    container = state["container"]
    if container is None or container["Id"] != args[1]:
        fail()
    networks = (
        {"none": {}}
        if container["NetworkMode"] == "none"
        else {
            name: {"NetworkID": state["networks"][name]["Id"]}
            for name in container["Networks"]
        }
    )
    print(
        json.dumps(
            [{
                "HostConfig": {
                    "NetworkMode": container["NetworkMode"],
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": container["Paused"]},
                "NetworkSettings": {"Networks": networks, "Ports": None},
            }],
            sort_keys=True,
        )
    )
elif args[0] == "pause":
    state["container"]["Paused"] = True
    save()
elif args[0] == "unpause":
    state["container"]["Paused"] = False
    save()
elif args[:2] == ["rm", "-v"]:
    container = state["container"]
    if container is not None:
        for name in container["Networks"]:
            state["networks"][name]["Containers"].pop(container["Id"], None)
    state["container"] = None
    save()
else:
    fail()
""",
            encoding="ascii",
        )
        docker_shim.chmod(0o700)

        output_run = self.scratch / "shim-run"
        output_run.mkdir(mode=0o700)
        captures = output_run / "host-captures"
        captures.mkdir(mode=0o700)
        control_dir = self.scratch / "shim-control"
        control_dir.mkdir(mode=0o700)
        run_scratch = self.scratch / "shim-scratch"
        run_scratch.mkdir(mode=0o700)
        host_argv_file = self.scratch / "host-argv.txt"
        host_argv_file.touch(mode=0o600)
        event_log = self.scratch / "shim-events.jsonl"
        state_path = self.scratch / "fake-docker-state.json"
        run_id = "n3-fake-network-handoff"
        sha = "a" * 40
        booking_id = "booking-fake-network"
        offline_name, online_name = runner_protocol._run_network_names(run_id)
        preflight_signal = output_run / "prebooking-ready.json"
        approval_signal = control_dir / "prebooking-approved.json"
        network_ready_signal = output_run / "network-ready.json"
        preflight_report = self._write_preflight_report(
            output_run / "preflight" / "preflight.json", run_id, sha
        )

        environment = self._safe_environment()
        environment.update(
            {
                "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                "FAKE_DOCKER_STATE": str(state_path),
                "FAKE_DOCKER_LOG": str(event_log),
                "FAKE_PREFLIGHT_SIGNAL": str(preflight_signal),
                "FAKE_APPROVAL_SIGNAL": str(approval_signal),
                "FAKE_NETWORK_READY_SIGNAL": str(network_ready_signal),
                "FAKE_RUN_ID": run_id,
                "FAKE_CONTAINER_NAME": "neq-n3-test",
            }
        )
        variables = {
            "operation": "run",
            "run_id": run_id,
            "sha": sha,
            "booking_id": booking_id,
            "container_id": "",
            "container_name": "neq-n3-test",
            "network_connected": "0",
            "container_paused": "0",
            "network_pause_verified": "0",
            "network_setup_started": "0",
            "offline_network_name": "",
            "online_network_name": "",
            "offline_network_id": "",
            "online_network_id": "",
            "offline_network_removed": "0",
            "online_network_removed": "0",
            "run_networks_removed": "0",
            "host_capture_dir": str(captures),
            "script_dir": str(_LEG_DIR),
            "output_run": str(output_run),
            "control_dir": str(control_dir),
            "run_scratch": str(run_scratch),
            "host_argv_file": str(host_argv_file),
            "secret_path": str(self.secret_file),
            "event_log": str(event_log),
        }
        assignments = "\n".join(
            f"{name}={shlex.quote(value)}" for name, value in variables.items()
        )
        function_names = (
            "_n3_record_docker_command",
            "_n3_docker",
            "_n3_protocol",
            "_n3_container_network_name",
            "_n3_create_run_networks",
            "_n3_verify_initial_run_network",
            "_n3_remove_run_networks",
            "_n3_attach_live_network",
        )
        functions = "\n".join(extract_function(name) for name in function_names)
        harness = f"""set -euo pipefail
umask 077
{assignments}
{functions}
_n3_verify_host_owner_lock() {{
    echo '{{"type":"mark","event":"owner-lock"}}' >> "$event_log"
}}
_n3_scan_output() {{
    echo '{{"type":"mark","event":"leak-scan"}}' >> "$event_log"
    return 0
}}
_n3_create_run_networks "$output_run"
initial_network="$(_n3_container_network_name)"
container_id="$(docker create --name "$container_name" --network "$initial_network" fake-image)"
docker inspect "$container_id" > "$host_capture_dir/container-inspect.json"
_n3_verify_initial_run_network "$host_capture_dir/container-inspect.json"
if _n3_attach_live_network "$output_run"; then
    exit 81
fi
python3 "$script_dir/runner_protocol.py" write-signal \\
  --out-dir "$output_run" --phase prebooking-ready --run-id "$run_id" \\
  --sha "$sha" --preflight-report {shlex.quote(str(preflight_report))}
python3 "$script_dir/runner_protocol.py" write-signal \\
  --out-dir "$control_dir" --phase prebooking-approved --run-id "$run_id" \\
  --sha "$sha" --preflight-report {shlex.quote(str(preflight_report))}
python3 "$script_dir/runner_protocol.py" write-signal \\
  --out-dir "$output_run" --phase network-ready --run-id "$run_id" \\
  --sha "$sha" --booking-id "$booking_id"
_n3_attach_live_network "$output_run"
docker rm -v "$container_id"
_n3_remove_run_networks "$host_capture_dir" 1
"""
        result = subprocess.run(
            ["bash", "-c", harness],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

        events = [
            json.loads(line)
            for line in event_log.read_text(encoding="ascii").splitlines()
        ]
        docker_events = [event for event in events if event["type"] == "docker"]
        docker_args = [event["args"] for event in docker_events]
        network_creates = [
            args for args in docker_args if args[:2] == ["network", "create"]
        ]
        self.assertEqual(len(network_creates), 2)
        self.assertIn("--internal", network_creates[0])
        self.assertNotIn("--internal", network_creates[1])
        self.assertIn("neq.n3.run=" + run_id, network_creates[0])
        self.assertIn("neq.n3.run=" + run_id, network_creates[1])

        container_create = next(args for args in docker_args if args[0] == "create")
        self.assertEqual(
            container_create[container_create.index("--network") + 1],
            offline_name,
        )
        self.assertNotIn("none", container_create)
        self.assertNotIn("--publish", container_create)
        connect_events = [
            event
            for event in events
            if event.get("args", [])[:2] == ["network", "connect"]
        ]
        self.assertEqual(len(connect_events), 1)
        self.assertEqual(connect_events[0]["args"][2], online_name)
        self.assertTrue(connect_events[0]["signals_ready"])
        self.assertTrue(connect_events[0]["container"]["Paused"])
        self.assertEqual(connect_events[0]["container"]["Networks"], [offline_name])
        connected_inspect_index = next(
            index
            for index, event in enumerate(events)
            if event.get("type") == "docker"
            and event["args"][0] == "inspect"
            and len(event["args"]) == 2
            and event.get("container") is not None
            and set(event["container"]["Networks"])
            == {offline_name, online_name}
        )
        self.assertTrue(events[connected_inspect_index]["container"]["Paused"])
        disconnect_events = [
            event
            for event in events
            if event.get("args", [])[:2] == ["network", "disconnect"]
        ]
        self.assertEqual(len(disconnect_events), 1)
        self.assertEqual(disconnect_events[0]["args"][2], offline_name)
        self.assertTrue(disconnect_events[0]["container"]["Paused"])
        self.assertEqual(
            set(disconnect_events[0]["container"]["Networks"]),
            {offline_name, online_name},
        )
        self.assertLess(events.index(connect_events[0]), connected_inspect_index)
        self.assertLess(
            connected_inspect_index, events.index(disconnect_events[0])
        )
        self.assertLess(
            docker_args.index(disconnect_events[0]["args"]),
            docker_args.index(["rm", "-v", "fake-container"]),
        )
        for args in docker_args:
            if args[:2] in (
                ["network", "connect"],
                ["network", "disconnect"],
                ["network", "inspect"],
                ["network", "rm"],
            ):
                self.assertNotIn(args[2], {"bridge", "host"})

        online_inspect_index = next(
            index
            for index, event in enumerate(events)
            if event.get("type") == "docker"
            and event["args"][0] == "inspect"
            and len(event["args"]) == 2
            and event.get("container") is not None
            and event["container"]["Networks"] == [online_name]
        )
        leak_scan_index = next(
            index
            for index, event in enumerate(events)
            if event.get("type") == "mark" and event["event"] == "leak-scan"
        )
        unpause_index = next(
            index
            for index, event in enumerate(events)
            if event.get("type") == "docker" and event["args"][0] == "unpause"
        )
        self.assertLess(online_inspect_index, leak_scan_index)
        self.assertLess(leak_scan_index, unpause_index)
        container_rm_index = docker_args.index(["rm", "-v", "fake-container"])
        network_rm_indices = [
            index
            for index, args in enumerate(docker_args)
            if args[:2] == ["network", "rm"]
        ]
        self.assertEqual(len(network_rm_indices), 2)
        self.assertTrue(
            all(index > container_rm_index for index in network_rm_indices)
        )

        state = json.loads(state_path.read_text(encoding="ascii"))
        self.assertIsNone(state["container"])
        self.assertEqual(state["networks"], {})

        state_path.unlink()
        event_log.write_text("", encoding="ascii")
        rehearsal_variables = dict(variables)
        rehearsal_variables.update(
            {
                "operation": "rehearse",
                "offline_network_name": "",
                "online_network_name": "",
                "offline_network_id": "",
                "online_network_id": "",
            }
        )
        rehearsal_assignments = "\n".join(
            f"{name}={shlex.quote(value)}"
            for name, value in rehearsal_variables.items()
        )
        rehearsal_functions = "\n".join(
            extract_function(name)
            for name in (
                "_n3_record_docker_command",
                "_n3_docker",
                "_n3_container_network_name",
                "_n3_create_run_networks",
            )
        )
        rehearsal_inspect = captures / "rehearse-container-inspect.json"
        rehearsal_harness = f"""set -euo pipefail
umask 077
{rehearsal_assignments}
{rehearsal_functions}
_n3_create_run_networks "$output_run"
initial_network="$(_n3_container_network_name)"
container_id="$(docker create --name "$container_name" --network "$initial_network" fake-image)"
docker inspect "$container_id" > {shlex.quote(str(rehearsal_inspect))}
python3 "$script_dir/runner_protocol.py" verify-network-inspect \\
  --path {shlex.quote(str(rehearsal_inspect))} --phase rehearse-none
docker rm -v "$container_id"
"""
        rehearsal_result = subprocess.run(
            ["bash", "-c", rehearsal_harness],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertEqual(
            rehearsal_result.returncode,
            0,
            rehearsal_result.stderr + rehearsal_result.stdout,
        )
        rehearsal_events = [
            json.loads(line)
            for line in event_log.read_text(encoding="ascii").splitlines()
        ]
        rehearsal_docker_args = [
            event["args"] for event in rehearsal_events
        ]
        rehearsal_create = next(
            args for args in rehearsal_docker_args if args[0] == "create"
        )
        self.assertEqual(
            rehearsal_create[rehearsal_create.index("--network") + 1],
            "none",
        )
        self.assertFalse(
            any(
                args[:2]
                in (
                    ["network", "create"],
                    ["network", "connect"],
                    ["network", "disconnect"],
                    ["network", "rm"],
                )
                for args in rehearsal_docker_args
            )
        )
        rehearsal_state = json.loads(state_path.read_text(encoding="ascii"))
        self.assertIsNone(rehearsal_state["container"])
        self.assertEqual(rehearsal_state["networks"], {})

        state_path.unlink()
        event_log.write_text("", encoding="ascii")
        failing_environment = dict(environment)
        failing_environment["FAKE_DOCKER_FAIL_NETWORK_RM"] = "1"
        failure_harness = f"""set -euo pipefail
umask 077
{assignments}
{functions}
_n3_create_run_networks "$output_run"
initial_network="$(_n3_container_network_name)"
container_id="$(docker create --name "$container_name" --network "$initial_network" fake-image)"
docker rm -v "$container_id"
if _n3_remove_run_networks "$host_capture_dir" 1; then
    exit 81
fi
[[ "$offline_network_removed" == "0" ]]
[[ "$online_network_removed" == "0" ]]
[[ "$run_networks_removed" == "0" ]]
"""
        failure_result = subprocess.run(
            ["bash", "-c", failure_harness],
            capture_output=True,
            text=True,
            check=False,
            env=failing_environment,
        )
        self.assertEqual(
            failure_result.returncode,
            0,
            failure_result.stderr + failure_result.stdout,
        )
        failed_cleanup_state = json.loads(
            state_path.read_text(encoding="ascii")
        )
        self.assertIsNone(failed_cleanup_state["container"])
        self.assertEqual(
            set(failed_cleanup_state["networks"]),
            {offline_name, online_name},
        )

    def test_evidence_checksums_cover_nested_files_and_validate_runner_identity(self) -> None:
        root = self.scratch / "returned-evidence"
        root.mkdir(mode=0o700)
        capture = root / "capture"
        capture.mkdir(mode=0o700)
        host_captures = root / "host-captures"
        host_captures.mkdir(mode=0o700)
        run_id = "n3-linux-evidence-test"
        sha = "c" * 40
        booking_id = "booking-evidence-test"
        player_pin, player_registry_path, _player_bundle, _player_sidecar = (
            self._make_player_release_fixture()
        )
        checked_out_root = self.scratch / "checked-out-source"
        (checked_out_root / "packaging").mkdir(parents=True, mode=0o700)
        (checked_out_root / "requirements-lock.txt").write_bytes(
            b"provider-free test lock\n"
        )
        (checked_out_root / "packaging" / "player-assets.manifest.json").write_bytes(
            player_registry_path.read_bytes()
        )
        image_lock_sha256 = hashlib.sha256(
            (checked_out_root / "requirements-lock.txt").read_bytes()
        ).hexdigest()
        offline_network_name, online_network_name = (
            runner_protocol._run_network_names(run_id)
        )
        offline_network_id = "d" * 64
        online_network_id = "e" * 64
        preflight_report = self._write_preflight_report(
            root / "preflight" / "preflight.json", run_id, sha
        )
        live_record = {
            "run_id": run_id,
            "sha": sha,
            "booking_id": booking_id,
            "platform": "linux-arm64",
            "manifest_id": evidence_tools.LIVE_MANIFEST_ID,
            "manifest_sha256": evidence_tools.LIVE_MANIFEST_SHA256,
        }
        summary = {
            **live_record,
            "rows": [
                {"row_id": row_id, "verdict": "BLOCKED"}
                for row_id in evidence_tools.EXPECTED_ROWS
            ],
        }
        (capture / "run.json").write_text(
            json.dumps(live_record), encoding="ascii"
        )
        (capture / "summary.json").write_text(
            json.dumps(summary), encoding="ascii"
        )
        evidence_tools.write_top_level_sums(capture)
        for phase in ("prebooking-ready", "prebooking-approved"):
            runner_protocol.write_signal(
                root,
                phase,
                run_id,
                sha,
                preflight_report=preflight_report,
            )
        for phase in ("network-ready", "network-attached"):
            runner_protocol.write_signal(root, phase, run_id, sha, booking_id)
        leak_report = json.dumps(
            {"result": "PASS", "closed_reasons": []}, sort_keys=True
        )
        (root / "leak-check.json").write_text(leak_report, encoding="ascii")
        for name in (
            "pre-start-leak-check.json",
            "prebooking-leak-check.json",
            "pre-live-leak-check.json",
        ):
            (host_captures / name).write_text(leak_report, encoding="ascii")
        before_inspect = [
            {
                "HostConfig": {
                    "NetworkMode": offline_network_name,
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": False},
                "NetworkSettings": {
                    "Networks": {
                        offline_network_name: {
                            "NetworkID": offline_network_id,
                        }
                    },
                    "Ports": None,
                },
            }
        ]
        connected_inspect = [
            {
                "HostConfig": {
                    "NetworkMode": offline_network_name,
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": True},
                "NetworkSettings": {
                    "Networks": {
                        offline_network_name: {
                            "NetworkID": offline_network_id,
                        },
                        online_network_name: {
                            "NetworkID": online_network_id,
                        },
                    },
                    "Ports": None,
                },
            }
        ]
        online_only_inspect = [
            {
                "HostConfig": {
                    "NetworkMode": offline_network_name,
                    "PortBindings": None,
                    "PublishAllPorts": False,
                },
                "State": {"Paused": True},
                "NetworkSettings": {
                    "Networks": {
                        online_network_name: {
                            "NetworkID": online_network_id,
                        }
                    },
                    "Ports": None,
                },
            }
        ]
        for name, document in (
            ("container-inspect.json", before_inspect),
            ("container-inspect-with-both-networks.json", connected_inspect),
            ("container-inspect-online-only.json", online_only_inspect),
        ):
            path = host_captures / name
            path.write_text(json.dumps(document), encoding="ascii")
            path.chmod(0o600)
        for role, network_id in (
            ("offline", offline_network_id),
            ("online", online_network_id),
        ):
            network_record = {
                "Id": network_id,
                "Name": "neq-n3-" + run_id + "-" + role,
                "Driver": "bridge",
                "Scope": "local",
                "Internal": role == "offline",
                "Labels": {"neq.n3.run": run_id, "neq.n3.role": role},
                "Containers": {},
            }
            network_path = host_captures / f"network-inspect-{role}.json"
            network_path.write_text(
                json.dumps([network_record]), encoding="ascii"
            )
            network_path.chmod(0o600)
            remove_path = (
                host_captures
                / f"network-inspect-{role}-before-remove.json"
            )
            remove_path.write_text(
                json.dumps([network_record]), encoding="ascii"
            )
            remove_path.chmod(0o600)
            (host_captures / f"network-remove-{role}.txt").write_text(
                network_record["Name"] + "\n", encoding="ascii"
            )
        for name in (
            "networks-by-run-label-after-remove.txt",
            "network-ls-offline-after-remove.txt",
            "network-ls-online-after-remove.txt",
        ):
            (host_captures / name).write_text("", encoding="ascii")
        for name, content in (
            ("image-inspect-before.json", "[]\n"),
            ("image-inspect-after.json", "[]\n"),
            ("image-history.txt", "pinned image history\n"),
            ("image-history-after.txt", "pinned image history\n"),
        ):
            (host_captures / name).write_text(content, encoding="ascii")
        (root / "runtime-identity.json").write_text(
            json.dumps(
                {
                    "container_system": "Linux",
                    "container_machine": "aarch64",
                    "container_uname_machine": "aarch64",
                    "python_version": "3.13.2",
                }
            ),
            encoding="ascii",
        )
        (root / "companion-identity.json").write_text(
            json.dumps(
                {
                    "platform": "linux-arm64",
                    "relative_path": (
                        "runtime/opentunnel/v0.6.2/"
                        "opentunnel-linux-arm64/opentunnel"
                    ),
                    "sha256": evidence_tools.LINUX_COMPANION_SHA256,
                    "runtime_manifest_sha256": "a" * 64,
                }
            ),
            encoding="ascii",
        )
        (root / "player-identity.json").write_text(
            json.dumps(
                {
                    "schema": "neq.n3.player-identity.v1",
                    "version": player_pin.version,
                    "build_id": player_pin.client_build_id,
                    "bundle_sha256": player_pin.outer_sha256,
                    "manifest_sha256": player_pin.player_manifest_sha256,
                    "relative_path": "web/frontend/dist",
                }
            ),
            encoding="ascii",
        )
        (root / "image-identity.json").write_text(
            json.dumps(
                {
                    "requirements_lock_sha256": image_lock_sha256,
                    "pip_freeze_sha256": "b" * 64,
                }
            ),
            encoding="ascii",
        )
        (root / "host-postcheck.txt").write_text(
            "\n".join(
                (
                    "container_exit_status=1",
                    "docker_wait_status=0",
                    "watchdog_hit=0",
                    "container_removed=1",
                    "image_id_unchanged=1",
                    "owner_lock_cleared=1",
                    "pre_start_leak_scan=1",
                    "prebooking_leak_scan=1",
                    "pre_live_leak_scan=1",
                    "live_network_attached_after_lock=1",
                    "network_handoff_paused=1",
                    "offline_network_removed=1",
                    "online_network_removed=1",
                    "run_networks_removed=1",
                    "secret_input_removed=1",
                    "host_uname_s=Linux",
                    "host_uname_m=aarch64",
                    "container_platform=linux/arm64",
                    "docker_architecture=arm64",
                    "docker_operating_system=Ubuntu",
                    "image_id=sha256:" + ("b" * 64),
                    "completed_at_utc=2026-12-03T12:00:00Z",
                    "postcheck_reason=clean",
                )
            )
            + "\n",
            encoding="ascii",
        )
        for evidence_file in root.rglob("*"):
            if evidence_file.is_file() and not evidence_file.is_symlink():
                evidence_file.chmod(0o600)
        evidence_tools.write_top_level_sums(root)
        evidence_tools._verify_sums(root)
        evidence_tools._verify_sums(capture)
        with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
            run_record, verified_summary = evidence_tools._verify_live_evidence(root)
        self.assertEqual(run_record["platform"], "linux-arm64")
        self.assertEqual(len(verified_summary["rows"]), 10)

        output = io.StringIO()
        with (
            patch.object(evidence_tools, "REPO_ROOT", checked_out_root),
            contextlib.redirect_stdout(output),
        ):
            verify_status = evidence_tools._verify_evidence(str(root), None)
        self.assertEqual(verify_status, 0)
        self.assertIn("install_attestation_checked\":false", output.getvalue())
        self.assertIn("primary judgement requires it", output.getvalue())

        install_attestation = {
            "schema": installed_attestation.ATTESTATION_SCHEMA,
            "sha": sha,
            "worktree": "clean",
            "platform": "linux-arm64",
            "runtime_manifest_path": (
                "runtime/opentunnel/v0.6.2/manifest.json"
            ),
            "runtime_manifest_sha256": "a" * 64,
            "companion": {
                "relative_path": (
                    "runtime/opentunnel/v0.6.2/"
                    "opentunnel-linux-arm64/opentunnel"
                ),
                "sha256": evidence_tools.LINUX_COMPANION_SHA256,
            },
            "player": {
                "version": player_pin.version,
                "build_id": player_pin.client_build_id,
                "bundle_sha256": player_pin.outer_sha256,
                "manifest_sha256": player_pin.player_manifest_sha256,
                "relative_path": "web/frontend/dist",
            },
        }
        attestation_path = self._write_secret(
            json.dumps(install_attestation, sort_keys=True).encode("ascii"),
            "valid-install-attestation.json",
        )
        output = io.StringIO()
        with (
            patch.object(evidence_tools, "REPO_ROOT", checked_out_root),
            contextlib.redirect_stdout(output),
        ):
            verify_status = evidence_tools._verify_evidence(
                str(root), None, str(attestation_path)
            )
        self.assertEqual(verify_status, 0)
        self.assertIn("install_attestation_checked\":true", output.getvalue())
        self.assertNotIn("primary judgement requires it", output.getvalue())

        wrong_sha_attestation = dict(install_attestation)
        wrong_sha_attestation["sha"] = "d" * 40
        wrong_sha_path = self._write_secret(
            json.dumps(wrong_sha_attestation, sort_keys=True).encode("ascii"),
            "wrong-sha-install-attestation.json",
        )
        with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
            with self.assertRaisesRegex(
                evidence_tools._Failure, "install_attestation_sha_mismatch"
            ):
                evidence_tools._verify_evidence(
                    str(root), None, str(wrong_sha_path)
                )

        for field, reason in (
            ("runtime_manifest_sha256", "install_attestation_companion_mismatch"),
            ("companion_sha256", "install_attestation_companion_mismatch"),
            ("player_manifest_sha256", "install_attestation_player_mismatch"),
        ):
            changed_attestation = json.loads(json.dumps(install_attestation))
            if field == "runtime_manifest_sha256":
                changed_attestation[field] = "c" * 64
            elif field == "companion_sha256":
                changed_attestation["companion"]["sha256"] = "c" * 64
            else:
                changed_attestation["player"]["manifest_sha256"] = "c" * 64
            changed_path = self._write_secret(
                json.dumps(changed_attestation, sort_keys=True).encode("ascii"),
                "changed-" + field + "-attestation.json",
            )
            with self.subTest(attestation_field=field):
                with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
                    with self.assertRaisesRegex(evidence_tools._Failure, reason):
                        evidence_tools._verify_evidence(
                            str(root), None, str(changed_path)
                        )

        original_player_identity = (root / "player-identity.json").read_text(
            encoding="ascii"
        )
        original_image_identity = (root / "image-identity.json").read_text(
            encoding="ascii"
        )
        for name, content, reason in (
            (
                "player-identity.json",
                json.dumps(
                    {
                        "schema": "neq.n3.player-identity.v1",
                        "version": "9.9.9",
                        "build_id": player_pin.client_build_id,
                        "bundle_sha256": player_pin.outer_sha256,
                        "manifest_sha256": player_pin.player_manifest_sha256,
                        "relative_path": "web/frontend/dist",
                    }
                ),
                "player_identity_mismatch",
            ),
            (
                "image-identity.json",
                json.dumps(
                    {
                        "requirements_lock_sha256": "0" * 64,
                        "pip_freeze_sha256": "b" * 64,
                    }
                ),
                "image_identity_invalid",
            ),
        ):
            target = root / name
            original = (
                original_player_identity
                if name == "player-identity.json"
                else original_image_identity
            )
            target.write_text(content, encoding="ascii")
            (root / "SHA256SUMS").unlink()
            evidence_tools.write_top_level_sums(root)
            with self.subTest(identity_file=name):
                with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
                    with self.assertRaisesRegex(evidence_tools._Failure, reason):
                        evidence_tools._verify_live_evidence(root)
            target.write_text(original, encoding="ascii")
            (root / "SHA256SUMS").unlink()
            evidence_tools.write_top_level_sums(root)

        for name in (
            "runtime-identity.json",
            "companion-identity.json",
            "player-identity.json",
            "image-identity.json",
        ):
            target = root / name
            original = target.read_bytes()
            target.unlink()
            (root / "SHA256SUMS").unlink()
            evidence_tools.write_top_level_sums(root)
            with self.subTest(missing_identity=name):
                with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
                    with self.assertRaisesRegex(
                        evidence_tools._Failure, "evidence_file_missing"
                    ):
                        evidence_tools._verify_live_evidence(root)
            target.write_bytes(original)
            target.chmod(0o600)
            (root / "SHA256SUMS").unlink()
            evidence_tools.write_top_level_sums(root)

        postcheck_path = root / "host-postcheck.txt"
        original_postcheck = postcheck_path.read_text(encoding="ascii")
        for field in (
            "container_removed",
            "image_id_unchanged",
            "offline_network_removed",
            "online_network_removed",
            "run_networks_removed",
            "owner_lock_cleared",
        ):
            with self.subTest(postcheck_field=field):
                postcheck_path.write_text(
                    original_postcheck.replace(f"{field}=1", f"{field}=0"),
                    encoding="ascii",
                )
                (root / "SHA256SUMS").unlink()
                evidence_tools.write_top_level_sums(root)
                with patch.object(evidence_tools, "REPO_ROOT", checked_out_root):
                    with self.assertRaisesRegex(
                        evidence_tools._Failure, "runner_identity_invalid"
                    ):
                        evidence_tools._verify_live_evidence(root)

    def test_runner_rejects_invalid_player_files_before_docker_invocation(self) -> None:
        checkout = self.scratch / "runner-input-checkout"
        runner = checkout / "scripts" / "n3_linux_leg" / "run_n3_linux_leg.sh"
        runner.parent.mkdir(parents=True, mode=0o700)
        shutil.copy2(_LEG_DIR / "run_n3_linux_leg.sh", runner)
        (checkout / ".gitignore").write_text("tmp/\n", encoding="ascii")
        subprocess.run(
            ["git", "init", "-q", str(checkout)],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(checkout),
                "add",
                ".gitignore",
                "scripts/n3_linux_leg/run_n3_linux_leg.sh",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(checkout),
                "-c",
                "user.name=N3 Fixture",
                "-c",
                "user.email=n3@example.invalid",
                "commit",
                "-q",
                "-m",
                "runner input fixture",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        sha = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        (checkout / "tmp").mkdir(mode=0o700)
        checkout_bundle = checkout / "tmp" / "player-bundle.tar.gz"
        checkout_bundle.write_bytes(b"private-looking checkout file\n")
        checkout_bundle.chmod(0o600)

        fake_bin = self.scratch / "runner-fake-bin"
        fake_bin.mkdir(mode=0o700)
        docker_called = self.scratch / "docker-was-invoked"
        docker_shim = fake_bin / "docker"
        docker_shim.write_text(
            "#!/bin/sh\nprintf invoked > \"$N3_DOCKER_CALLED\"\nexit 99\n",
            encoding="ascii",
        )
        docker_shim.chmod(0o700)

        secret = self._write_secret(b"provider-key\n", "runner-provider-key")
        companion_archive = self._write_secret(
            b"companion archive fixture\n", "runner-companion.tar.gz"
        )
        companion_sums = self._write_secret(
            b"companion checksum fixture\n", "runner-companion-SHA256SUMS"
        )
        valid_bundle = self._write_secret(
            b"player bundle fixture\n", "runner-player-bundle.tar.gz"
        )
        valid_sidecar = self._write_secret(
            b"player sidecar fixture\n", "runner-player-sidecar.json"
        )
        link_targets: list[Path] = []
        invalid_values: list[tuple[str, str, str, str]] = []
        for option in ("--player-bundle", "--player-bundle-sidecar"):
            label = option.removeprefix("--player-")
            reason = (
                "player_bundle_invalid"
                if option == "--player-bundle"
                else "player_bundle_sidecar_invalid"
            )
            invalid_values.extend(
                (
                    (
                        label + "-missing",
                        option,
                        str(self.scratch / (label + "-missing")),
                        reason,
                    ),
                    (
                        label + "-relative",
                        option,
                        os.path.relpath(
                            valid_bundle
                            if option == "--player-bundle"
                            else valid_sidecar,
                            checkout,
                        ),
                        reason,
                    ),
                    (label + "-symlink", option, "", reason),
                    (label + "-group-readable", option, "", reason),
                )
            )
        for index, case in enumerate(invalid_values):
            name, option, value, _reason = case
            if name.endswith("-symlink"):
                target = self._write_secret(
                    b"symlink target\n", name + "-target"
                )
                link_targets.append(target)
                link = self.scratch / (name + ".link")
                link.symlink_to(target)
                invalid_values[index] = (name, option, str(link), _reason)
            elif name.endswith("-group-readable"):
                readable = self._write_secret(
                    b"group-readable fixture\n", name + ".asset"
                )
                readable.chmod(0o640)
                invalid_values[index] = (name, option, str(readable), _reason)
        invalid_values.extend(
            (
                (
                    "bundle-inside-checkout",
                    "--player-bundle",
                    str(checkout_bundle),
                    "player_bundle_invalid",
                ),
                (
                    "missing-bundle-option",
                    "--player-bundle",
                    "",
                    "arguments_invalid",
                ),
                (
                    "missing-sidecar-option",
                    "--player-bundle-sidecar",
                    "",
                    "arguments_invalid",
                ),
            )
        )

        environment = self._safe_environment()
        fixture_home = self.scratch / "runner-home"
        fixture_home.mkdir(mode=0o700)
        environment.update(
            {
                "HOME": str(fixture_home),
                "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                "N3_DOCKER_CALLED": str(docker_called),
            }
        )
        run_id = "n3-private-input-test"
        image_id = "sha256:" + ("a" * 64)
        base_command = [
            "bash",
            str(runner),
            "run",
            "--run-id",
            run_id,
            "--sha",
            sha,
            "--image-id",
            image_id,
            "--secret-file",
            str(secret),
            "--companion-archive",
            str(companion_archive),
            "--companion-sums",
            str(companion_sums),
            "--player-bundle",
            str(valid_bundle),
            "--player-bundle-sidecar",
            str(valid_sidecar),
            "--booking-id",
            "booking-private-input-test",
            "--authorizing-ruling",
            "approved fixture ruling",
            "--window-start",
            "2026-12-06T10:00:00Z",
            "--window-end",
            "2026-12-06T11:00:00Z",
            "--window-hours",
            "1",
            "--confirm",
            "LINUX-N3-" + run_id + "-" + sha[:12],
        ]
        for name, option, invalid_value, reason in invalid_values:
            command = list(base_command)
            option_index = command.index(option)
            if name.startswith("missing-"):
                del command[option_index : option_index + 2]
                expected_reason = "arguments_invalid"
            else:
                command[option_index + 1] = invalid_value
                expected_reason = reason
            with self.subTest(input_case=name):
                result = subprocess.run(
                    command,
                    cwd=checkout,
                    capture_output=True,
                    text=True,
                    check=False,
                    env=environment,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("FAIL: " + expected_reason, result.stderr)
                self.assertFalse(docker_called.exists())

        accepted_sources = subprocess.run(
            base_command,
            cwd=checkout,
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertNotEqual(accepted_sources.returncode, 0)
        self.assertIn("FAIL: built_image_id_missing", accepted_sources.stderr)
        self.assertFalse(docker_called.exists())

    def test_runner_requires_private_player_inputs_and_passes_optional_attestation(self) -> None:
        runner_text = (_LEG_DIR / "run_n3_linux_leg.sh").read_text(
            encoding="ascii"
        )
        entrypoint_text = (_LEG_DIR / "container_entrypoint.sh").read_text(
            encoding="ascii"
        )
        self.assertIn(
            "--companion-sums|--player-bundle|--player-bundle-sidecar",
            runner_text,
        )
        run_start = runner_text.index('if [[ "$operation" == "run" ]]; then', 1400)
        rehearse_start = runner_text.index(
            'elif [[ "$operation" == "rehearse" ]]; then', run_start
        )
        run_validation = runner_text[run_start:rehearse_start]
        for required in (
            "-n \"$player_bundle\"",
            "-n \"$player_bundle_sidecar\"",
            "_n3_validate_private_input \"$player_bundle\" 1 \"$repo_root\"",
            "_n3_validate_private_input \"$player_bundle_sidecar\" 1 \"$repo_root\"",
        ):
            self.assertIn(required, run_validation)
        self.assertIn("real.relative_to(checkout)", runner_text)
        rehearse_end = runner_text.index("\nelse\n", rehearse_start)
        rehearse_validation = runner_text[rehearse_start:rehearse_end]
        self.assertIn('-z "$player_bundle"', rehearse_validation)
        self.assertIn('-z "$player_bundle_sidecar"', rehearse_validation)
        self.assertIn("--install-attestation", runner_text)
        self.assertIn('command+=(--install-attestation "$install_attestation")', runner_text)
        self.assertIn("player_bundle_install", entrypoint_text)
        self.assertIn("player_bundle_verify", entrypoint_text)
        self.assertIn("/run/secrets/neq-player-bundle.tar.gz,readonly", runner_text)
        self.assertIn(
            "/run/secrets/neq-player-bundle.metadata.json,readonly",
            runner_text,
        )

    def test_runner_definition_is_pinned_restricted_and_entrypoint_fails_closed(self) -> None:
        dockerfile = (_LEG_DIR / "Dockerfile").read_text(encoding="ascii")
        ignore = (_LEG_DIR / "Dockerfile.dockerignore").read_text(encoding="ascii")
        entrypoint = _LEG_DIR / "container_entrypoint.sh"
        runner = _LEG_DIR / "run_n3_linux_leg.sh"
        lock_sha = hashlib.sha256((_REPO_ROOT / "requirements-lock.txt").read_bytes()).hexdigest()

        self.assertIn(
            "FROM --platform=linux/arm64 python:3.13-slim-bookworm@sha256:"
            "281d39ff02e3b389401586134ff9e6572954687822a58055ec07a60ded4e0b7f",
            dockerfile,
        )
        self.assertIn(
            'LABEL neq.n3.linux-runner.requirements-lock-sha256="'
            + lock_sha
            + '"',
            dockerfile,
        )
        self.assertIn(
            "COPY requirements-lock.txt /opt/n3/requirements-lock.txt",
            dockerfile,
        )
        self.assertNotIn(
            "rm -f /opt/n3/requirements-lock.txt",
            dockerfile,
        )
        self.assertIn("COPY scripts/n3_linux_leg/container_entrypoint.sh", dockerfile)
        self.assertIn("git lsof", dockerfile)
        self.assertIn("test -x /usr/bin/lsof", dockerfile)
        self.assertIn("USER neq:neq", dockerfile)
        self.assertIn("ENTRYPOINT [\"/opt/n3/entrypoint.sh\"]", dockerfile)
        self.assertNotRegex(dockerfile, r"(?im)^\s*ADD\s+https?://")
        self.assertNotRegex(
            dockerfile,
            r"(?im)^\s*(?:ARG|ENV)\s+[A-Z0-9_]*(?:KEY|SECRET|TOKEN)",
        )
        self.assertNotIn("ARG REQUIREMENTS_LOCK_SHA256", dockerfile)
        self.assertNotRegex(
            dockerfile,
            r"(?im)^\s*COPY\s+[^\\\n]*(?:config(?:\.py)?|\.env|\.git)",
        )
        self.assertIn("**", ignore)
        self.assertIn("!requirements-lock.txt", ignore)
        self.assertIn("!scripts/n3_linux_leg/container_entrypoint.sh", ignore)
        self.assertNotIn("!config.py", ignore)
        self.assertNotIn("!config_template.py", ignore)

        syntax = subprocess.run(
            ["bash", "-n", str(entrypoint), str(runner)],
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )
        self.assertEqual(syntax.returncode, 0)
        runner_text = runner.read_text(encoding="ascii")
        entrypoint_text = entrypoint.read_text(encoding="ascii")
        self.assertLess(
            entrypoint_text.index("_n3_step preflight_leak_check"),
            entrypoint_text.index("_n3_step prebooking_handoff"),
        )
        self.assertLess(
            entrypoint_text.index("_n3_step prebooking_handoff"),
            entrypoint_text.index("_n3_step owner_lock_write"),
        )
        self.assertLess(
            entrypoint_text.index("_n3_step owner_lock_verify"),
            entrypoint_text.index("_n3_step network_handoff"),
        )
        self.assertLess(
            entrypoint_text.index("_n3_step network_handoff"),
            entrypoint_text.index("_n3_step live_driver"),
        )
        self.assertIn(
            '--out-dir "$N3_CONTROL_DIR" --phase prebooking-approved',
            entrypoint_text,
        )
        self.assertIn(
            '--out-dir "$N3_CONTROL_DIR" --phase network-attached',
            entrypoint_text,
        )
        common_dir = subprocess.run(
            [
                "git",
                "-C",
                str(_REPO_ROOT),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )
        self.assertEqual(common_dir.returncode, 0)
        self.assertTrue(Path(common_dir.stdout.strip()).is_absolute())
        self.assertEqual(
            write_owner_lock._git_output(
                _REPO_ROOT,
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ),
            common_dir.stdout.strip(),
        )
        self.assertIn("--path-format=absolute --git-common-dir", runner_text)
        self.assertIn("--path-format=absolute --git-common-dir", entrypoint_text)
        self.assertNotIn("--absolute-git-common-dir", runner_text)
        self.assertNotIn("--absolute-git-common-dir", entrypoint_text)
        self.assertIn(
            'target=/git-common,readonly',
            runner_text,
        )
        self.assertIn(
            'target=/git-common/neq-coordination"',
            runner_text,
        )
        self.assertIn(
            "install_companion_offline.py",
            entrypoint_text,
        )
        self.assertNotIn(
            "-m scripts.network_packaging.opentunnel_installer",
            entrypoint_text,
        )
        self.assertLess(
            entrypoint_text.index("_n3_step preflight_leak_check"),
            entrypoint_text.index("_n3_step owner_lock_write"),
        )
        self.assertNotIn('--network host', runner_text)
        self.assertNotIn('--pid host', runner_text)
        self.assertNotIn('--publish', runner_text)
        self.assertIn("owner_lock_cleared=%s", runner_text)
        self.assertIn("docker stop --time 30", runner_text)
        self.assertIn("docker rm -v", runner_text)
        self.assertIn("_n3_prepare_evidence_parent", runner_text)
        self.assertIn('--network "$initial_network"', runner_text)
        self.assertIn("network create --driver bridge --internal", runner_text)
        self.assertIn('network connect "$online_network_name"', runner_text)
        self.assertIn(
            'network disconnect "$offline_network_name" "$container_id"',
            runner_text,
        )
        self.assertNotIn("network connect bridge", runner_text)
        self.assertNotIn("network disconnect --force bridge", runner_text)
        self.assertIn("target=/run/n3-control,readonly", runner_text)
        self.assertIn("target=/out/$run_id/host-captures,readonly", runner_text)
        self.assertIn(
            'host_argv_file="$output_run/host-captures/host-argv.txt"',
            runner_text,
        )
        self.assertIn("prebooking-ready.json", runner_text)
        self.assertIn("network-ready.json", runner_text)
        self.assertIn("_n3_verify_host_owner_lock", runner_text)
        self.assertIn("stage-secret", runner_text)
        create_start = runner_text.index("local -a create_command=(")
        create_end = runner_text.index(
            'if ! _n3_docker "${create_command[@]}"', create_start
        )
        create_block = runner_text[create_start:create_end]
        self.assertLess(
            create_block.index("opentunnel-linux-arm64.tar.gz"),
            create_block.index('create_command+=("$image_id")'),
        )
        self.assertLess(
            create_block.index('create_command+=("$image_id")'),
            create_block.index('create_command+=(--booking-id "$booking_id")'),
        )
        self.assertLess(
            runner_text.index('image inspect "$image_id" > "$image_json_before"'),
            runner_text.index('_n3_docker start "$container_id"'),
        )
        self.assertLess(
            runner_text.index('_n3_approve_prebooking "$output_run"'),
            runner_text.index('_n3_attach_live_network "$output_run"'),
        )
        handoff_start = runner_text.index("_n3_attach_live_network()")
        handoff_end = runner_text.index("\n_n3_abort_handoff()", handoff_start)
        handoff_block = runner_text[handoff_start:handoff_end]
        self.assertLess(
            handoff_block.index("_n3_verify_host_owner_lock"),
            handoff_block.index('_n3_docker pause "$container_id"'),
        )
        self.assertLess(
            handoff_block.index('_n3_docker pause "$container_id"'),
            handoff_block.index(
                '_n3_docker network connect "$online_network_name"'
            ),
        )
        self.assertLess(
            handoff_block.index('network connect "$online_network_name"'),
            handoff_block.index('> "$connected_inspect"'),
        )
        self.assertLess(
            handoff_block.index("--phase connected"),
            handoff_block.index('network disconnect "$offline_network_name"'),
        )
        self.assertLess(
            handoff_block.index('network disconnect "$offline_network_name"'),
            handoff_block.index('> "$online_only_inspect"'),
        )
        self.assertLess(
            handoff_block.index("--phase online-only"),
            handoff_block.index("_n3_scan_output"),
        )
        self.assertLess(
            handoff_block.index("_n3_scan_output"),
            handoff_block.index("--phase network-attached"),
        )
        self.assertLess(
            handoff_block.index("--phase network-attached"),
            handoff_block.index('_n3_docker unpause "$container_id"'),
        )
        prebooking_start = runner_text.index("_n3_approve_prebooking()")
        prebooking_end = runner_text.index("_n3_stage_host_preflight()", prebooking_start)
        prebooking_block = runner_text[prebooking_start:prebooking_end]
        self.assertLess(
            prebooking_block.index("live-window.lock"),
            prebooking_block.index("_n3_scan_output"),
        )
        self.assertLess(
            prebooking_block.index("_n3_scan_output"),
            prebooking_block.rindex("live-window.lock"),
        )
        self.assertLess(
            prebooking_block.index("copy-private"),
            prebooking_block.index("_n3_scan_output"),
        )
        self.assertLess(
            prebooking_block.index("_n3_scan_output"),
            prebooking_block.index("--phase prebooking-approved"),
        )
        self.assertIn(
            'local host_preflight_report="$run_scratch/preflight-report.json"',
            prebooking_block,
        )
        self.assertIn("preflight-scan/preflight/preflight.json", runner_text)
        self.assertIn(
            "_n3_publish_preflight_snapshot || return 1", entrypoint_text
        )
        self.assertIn("live_gate.load_preflight_report", entrypoint_text)
        self.assertIn('work_size="3g"', runner_text)
        self.assertIn(
            "tmp/router-rollout/v2-network/n3/$run_id",
            runner_text,
        )
        runner_syntax = subprocess.run(
            ["bash", "-n", str(runner)],
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )
        self.assertEqual(runner_syntax.returncode, 0)
        run = subprocess.run(
            ["bash", str(entrypoint)],
            capture_output=True,
            text=True,
            check=False,
            env=self._safe_environment(),
        )
        self.assertEqual(run.returncode, 64)
        self.assertEqual(run.stderr.strip(), "N3 entrypoint: arguments_invalid")


if __name__ == "__main__":
    unittest.main()
