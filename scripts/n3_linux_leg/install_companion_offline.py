# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Install the pinned Linux companion only from owner-supplied local files."""

from __future__ import annotations

import argparse
import os
import platform
import stat
from pathlib import Path

from scripts.network_packaging.opentunnel_installer import (
    InstallResult,
    install_companion,
    load_pinned_manifest,
)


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
            ):
                raise ValueError("source_invalid")
            data = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
        if (
            len(data) != before.st_size
            or len(data) > max_bytes
            or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
        ):
            raise ValueError("source_invalid")
        return data
    except (OSError, ValueError):
        raise ValueError("source_invalid") from None


def _copy_local_asset(
    source: Path,
    destination: Path,
    *,
    max_bytes: int,
) -> None:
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
    manifest_path: Path,
    archive_path: Path,
    sums_path: Path,
) -> InstallResult:
    manifest = load_pinned_manifest(manifest_path)
    if (
        "linux-arm64" not in manifest.platforms
        or manifest.sha256sums_provenance.size_bytes <= 0
    ):
        return InstallResult("install_failed", "linux-arm64")
    pin = manifest.platforms["linux-arm64"]

    def local_downloader(
        url: str,
        destination: Path,
        *,
        timeout_seconds: float,
        max_bytes: int,
    ) -> None:
        del timeout_seconds
        if url == manifest.sha256sums_provenance.url:
            source = sums_path
        elif url == manifest.release_url + "/" + pin.asset_name:
            source = archive_path
        else:
            raise ValueError("unapproved_asset")
        _copy_local_asset(source, destination, max_bytes=max_bytes)

    return install_companion(
        install_root,
        manifest,
        platform_key="linux-arm64",
        downloader=local_downloader,
        system="Linux",
        machine=platform.machine(),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-root", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--sums", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        result = install_offline(
            Path(args.install_root),
            Path(args.manifest),
            Path(args.archive),
            Path(args.sums),
        )
    except SystemExit:
        raise
    except BaseException:
        print("OpenTunnel offline installation: install_failed")
        return 1
    print("OpenTunnel offline installation: " + result.reason)
    return 0 if result.reason in {"installed", "already_installed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
