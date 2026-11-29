# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Allocate private test scratch paths that respect Unix-socket path limits."""

from __future__ import annotations

import os
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path

from web.extensions.opentunnel_sharing.profile_state import (
    DEFAULT_PROFILE,
    MAX_UNIX_SOCKET_PATH,
)

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _cleanup_scratch(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _socket_path_fits(scratch: Path, suffix: Path) -> bool:
    socket_path = scratch / suffix
    return len(os.fsencode(os.fspath(socket_path))) < MAX_UNIX_SOCKET_PATH


def _shorten_system_scratch(path: Path, suffix: Path) -> Path:
    parent = path.parent
    _cleanup_scratch(path)
    for random_length in range(7, 0, -1):
        candidate = parent / ("neq" + secrets.token_hex(8)[:random_length])
        try:
            candidate.mkdir(mode=0o700)
        except FileExistsError:
            continue
        candidate.chmod(0o700)
        if _socket_path_fits(candidate, suffix):
            return candidate
        _cleanup_scratch(candidate)
    raise AssertionError("system temporary path exceeds Unix-socket limit")


def make_short_scratch(
    test_case: unittest.TestCase,
    *,
    state_root_relative: str | Path = "state",
    socket_path_suffix: str | Path | None = None,
) -> Path:
    """Return private scratch storage with a socket path shorter than the limit.

    Project-local ``tmp/`` remains preferred when the resulting socket path
    fits. Long checkout paths use a short, private directory under the system
    temporary root instead.
    """
    if socket_path_suffix is None:
        state_root = Path(state_root_relative)
        socket_path_suffix = (
            state_root
            / "neq"
            / "opentunnel"
            / DEFAULT_PROFILE
            / "run"
            / (DEFAULT_PROFILE + ".sock")
        )
    suffix = Path(socket_path_suffix)
    if suffix.is_absolute():
        raise ValueError("socket path suffix must be relative")

    project_tmp = _REPOSITORY_ROOT / "tmp"
    project_tmp.mkdir(parents=True, exist_ok=True)
    project_scratch = Path(tempfile.mkdtemp(prefix="tmp", dir=project_tmp))
    project_scratch.chmod(0o700)
    if _socket_path_fits(project_scratch, suffix):
        test_case.addCleanup(_cleanup_scratch, project_scratch)
        return project_scratch
    _cleanup_scratch(project_scratch)

    short_scratch = Path(tempfile.mkdtemp(prefix="neq", dir=tempfile.gettempdir()))
    short_scratch.chmod(0o700)
    if not _socket_path_fits(short_scratch, suffix):
        short_scratch = _shorten_system_scratch(short_scratch, suffix)
    test_case.addCleanup(_cleanup_scratch, short_scratch)
    return short_scratch
