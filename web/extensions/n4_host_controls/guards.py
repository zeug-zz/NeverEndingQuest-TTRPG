# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""D17 request guard pipeline for the N4 host-control surface."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import Request

from .ledger import ControlError

# TABLETOP MODE: This module gates the isolated host-control surface before it
# can parse request bodies or reach canonical state.
MARKER_NAME = ".n4-capture-arena.json"
TOKEN_NAME = ".n4-harness-token"
MAX_REQUEST_BYTES = 8 * 1024
HOST_CONTROL_PREFIX = "/api/n4/host"
HOST_CONTROL_PATHS = {
    "/api/n4/host/snapshot": ("GET", frozenset()),
    "/api/n4/host/seed-canaries": (
        "POST",
        frozenset({"requestId", "partyShape"}),
    ),
    "/api/n4/host/submit-action": (
        "POST",
        frozenset({"action", "requestId"}),
    ),
    "/api/n4/host/cut-ack-next-submission": (
        "POST",
        frozenset({"requestId"}),
    ),
    "/api/n4/host/restart-owned-server": (
        "POST",
        frozenset({"requestId", "instanceId"}),
    ),
}
_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_SOURCE_SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
_MANIFEST_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
_INSTANCE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}\Z")
_TOKEN_RE = re.compile(rb"[A-Za-z0-9_-]{43}\Z")
_UNAVAILABLE_HEADERS = {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def is_host_control_namespace(path: object) -> bool:
    """Match the R2 namespace boundary without catching similarly named routes."""
    return (
        isinstance(path, str)
        and (
            path == HOST_CONTROL_PREFIX
            or path.startswith(HOST_CONTROL_PREFIX + "/")
        )
    )


@dataclass(frozen=True)
class CopyIdentity:
    """Validated run identity read from the non-symlinked capture marker."""

    root: Path
    run_id: str
    instance_id: str


@dataclass(frozen=True)
class GuardResult:
    """Guard output consumed by one route dispatch."""

    identity: CopyIdentity
    payload: dict[str, Any]


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise ValueError("invalid JSON constant")


def _read_regular_file(
    path: Path,
    *,
    limit: int,
    exact_mode: int | None = None,
    require_single_link: bool = False,
) -> bytes:
    """Read a bounded regular file without following symlinks."""
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if not isinstance(nofollow, int) or nofollow == 0:
        raise OSError("safe no-follow open unavailable")
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or stat.S_ISLNK(before.st_mode):
        raise OSError("not a regular file")
    if exact_mode is not None and stat.S_IMODE(before.st_mode) != exact_mode:
        raise OSError("file mode mismatch")
    if require_single_link and before.st_nlink != 1:
        raise OSError("file has multiple links")

    flags = os.O_RDONLY | nofollow | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
            or (exact_mode is not None and stat.S_IMODE(opened.st_mode) != exact_mode)
            or (require_single_link and opened.st_nlink != 1)
            or opened.st_size > limit
        ):
            raise OSError("file changed while opening")
        chunks: list[bytes] = []
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(4096, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) > limit:
            raise OSError("file exceeds bound")
        return content
    finally:
        os.close(descriptor)


class GuardPipeline:
    """Perform D17 checks strictly in order and stop at the first failure."""

    def __init__(
        self,
        runtime_root: Path,
        process_bindings: dict[str, str],
    ) -> None:
        self.runtime_root = Path(runtime_root)
        self.process_bindings = dict(process_bindings)

    def validate_copy_identity(self) -> CopyIdentity | None:
        """Validate the exact capture root and its run/SHA/manifest marker."""
        try:
            root = self.runtime_root
            if root.name != "combat_capture" or root.parent.name != "tmp":
                return None
            checkout_root = root.parent.parent
            if not checkout_root.is_dir() or not (checkout_root / ".git").exists():
                return None
            if (checkout_root / ".git").is_symlink():
                return None
            if checkout_root.is_symlink():
                return None
            if root.is_symlink() or not root.is_dir():
                return None
            if root.resolve(strict=True) != Path(os.path.abspath(root)):
                return None
            if root.parent.is_symlink() or not root.parent.is_dir():
                return None
            modules = root / "modules"
            arena = modules / "Capture_Arena"
            if (
                modules.is_symlink()
                or not modules.is_dir()
                or arena.is_symlink()
                or not arena.is_dir()
                or arena.resolve(strict=True) != Path(os.path.abspath(arena))
            ):
                return None

            marker_bytes = _read_regular_file(root / MARKER_NAME, limit=8192)
            marker = json.loads(
                marker_bytes.decode("utf-8", errors="strict"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_json_constant,
            )
            if not isinstance(marker, dict):
                return None
            expected_keys = {
                "schema_id",
                "booking_id",
                "run_id",
                "source_sha",
                "manifest_sha256",
                "instance_id",
                "fixture_id",
                "resolved_real_path",
                "host_port",
                "player_port",
            }
            if set(marker) != expected_keys:
                return None

            bindings = self.process_bindings
            booking_id = bindings.get("booking_id", "")
            run_id = bindings.get("run_id", "")
            source_sha = bindings.get("source_sha", "")
            manifest_sha = bindings.get("manifest_sha256", "")
            instance_id = bindings.get("instance_id", "")
            if (
                not isinstance(booking_id, str)
                or not _RUN_ID_RE.fullmatch(booking_id)
                or not isinstance(run_id, str)
                or not _RUN_ID_RE.fullmatch(run_id)
                or not isinstance(source_sha, str)
                or not _SOURCE_SHA_RE.fullmatch(source_sha)
                or not isinstance(manifest_sha, str)
                or not _MANIFEST_SHA_RE.fullmatch(manifest_sha)
                or not isinstance(instance_id, str)
                or not _INSTANCE_ID_RE.fullmatch(instance_id)
            ):
                return None
            if (
                marker.get("schema_id") != "n4-capture-arena.v1"
                or marker.get("booking_id") != booking_id
                or marker.get("run_id") != run_id
                or marker.get("source_sha") != source_sha
                or marker.get("manifest_sha256") != manifest_sha
                or marker.get("instance_id") != instance_id
                or marker.get("fixture_id") != "Capture_Arena"
                or marker.get("resolved_real_path") != str(root.resolve(strict=True))
                or marker.get("host_port") != 8360
                or marker.get("player_port") != 8370
            ):
                return None
            return CopyIdentity(root=root, run_id=run_id, instance_id=instance_id)
        except (
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            UnicodeDecodeError,
            RecursionError,
        ):
            return None

    @staticmethod
    def validate_listener(request: Request) -> bool:
        """Require a direct numeric-loopback peer and the literal host listener."""
        try:
            environ = request.environ
            peer = environ.get("REMOTE_ADDR")
            host = request.headers.get("Host", "")
            if host not in {"127.0.0.1:8360", "[::1]:8360"}:
                return False
            if environ.get("SERVER_PORT") != "8360":
                return False
            if not _is_loopback(peer):
                return False

            socket = environ.get("werkzeug.socket")
            if socket is None:
                return False
            local_address = socket.getsockname()
            peer_address = socket.getpeername()
            if (
                not isinstance(local_address, tuple)
                or len(local_address) < 2
                or not isinstance(peer_address, tuple)
                or not peer_address
            ):
                return False
            local_ip = local_address[0]
            peer_ip = peer_address[0]
            if local_ip not in {"127.0.0.1", "::1"}:
                return False
            if peer_ip not in {"127.0.0.1", "::1"} or peer_ip != peer:
                return False
            if local_address[1] != 8360 or not _is_loopback(local_ip):
                return False

            if _has_forbidden_proxy_headers(environ):
                return False
            return True
        except (AttributeError, OSError, TypeError, ValueError):
            return False

    @staticmethod
    def authenticate(request: Request, identity: CopyIdentity) -> bool:
        """Read and compare the per-run token without variable-length comparison."""
        try:
            expected = _read_regular_file(
                identity.root / TOKEN_NAME,
                limit=128,
                exact_mode=0o600,
                require_single_link=True,
            )
        except (OSError, ValueError):
            return False
        if not _TOKEN_RE.fullmatch(expected):
            return False

        header = request.headers.get("Authorization", "")
        token_bytes = b""
        syntax_valid = False
        if isinstance(header, str) and header.startswith("Bearer "):
            try:
                token_bytes = header[7:].encode("ascii", errors="strict")
                syntax_valid = True
            except UnicodeEncodeError:
                token_bytes = b""
        candidate = token_bytes[: len(expected)].ljust(len(expected), b"\x00")
        matches = hmac.compare_digest(candidate, expected)
        return syntax_valid and len(token_bytes) == len(expected) and matches

    @staticmethod
    def parse_request(request: Request, path: str, method: str) -> dict[str, Any]:
        """Enforce the bounded exact request schema after all network/auth guards."""
        if request.environ.get("QUERY_STRING", ""):
            raise ControlError("bad_request")
        if path not in HOST_CONTROL_PATHS:
            raise ControlError("unavailable")
        expected_method, expected_keys = HOST_CONTROL_PATHS[path]
        if method != expected_method:
            raise ControlError("bad_request")

        body = _read_stream_bounded(request, MAX_REQUEST_BYTES)
        if method == "GET":
            if body:
                raise ControlError("bad_request")
            return {}
        if request.mimetype != "application/json":
            raise ControlError("bad_request")
        charset = request.mimetype_params.get("charset")
        if set(request.mimetype_params) - {"charset"}:
            raise ControlError("bad_request")
        if charset is not None and charset.casefold() != "utf-8":
            raise ControlError("bad_request")
        if not body:
            raise ControlError("bad_request")
        try:
            payload = json.loads(
                body.decode("utf-8", errors="strict"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_json_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
            raise ControlError("bad_request") from None
        if not isinstance(payload, dict) or set(payload) != set(expected_keys):
            raise ControlError("bad_request")
        _validate_payload(path, payload)
        return payload


def _is_loopback(value: object) -> bool:
    if not isinstance(value, str) or value not in {"127.0.0.1", "::1"}:
        return False
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _has_forbidden_proxy_headers(environ: dict[str, Any]) -> bool:
    forbidden_exact = {
        "forwarded",
        "x-real-ip",
        "via",
        "cf-connecting-ip",
        "cf-true-client-ip",
    }
    forbidden_prefixes = (
        "x-forwarded-",
        "x-original-",
        "proxy-",
        "x-proxy-",
        "x-tunnel-",
        "x-ngrok-",
        "ngrok-",
        "tunnel-",
    )
    for key in environ:
        if not isinstance(key, str) or not key.startswith("HTTP_"):
            continue
        header = key[5:].replace("_", "-").casefold()
        if header in forbidden_exact or header.startswith(forbidden_prefixes):
            return True
    return False


def _read_stream_bounded(request: Request, limit: int) -> bytes:
    """Read at most limit+1 bytes from the raw WSGI stream before parsing."""
    raw_length = request.environ.get("CONTENT_LENGTH", "")
    expected_length: int | None = None
    if raw_length:
        if not raw_length.isascii() or not raw_length.isdecimal():
            raise ControlError("bad_request")
        try:
            expected_length = int(raw_length)
        except (TypeError, ValueError):
            raise ControlError("bad_request") from None
        if expected_length < 0:
            raise ControlError("bad_request")
        if expected_length > limit:
            raise ControlError("too_large")

    stream = request.environ.get("wsgi.input")
    if stream is None:
        raise ControlError("bad_request")
    remaining = limit + 1
    bytes_read = 0
    chunks: list[bytes] = []
    try:
        while remaining > 0:
            requested = min(4096, remaining)
            chunk = stream.read(requested)
            if not isinstance(chunk, bytes):
                raise ControlError("bad_request")
            if not chunk:
                break
            if len(chunk) > requested:
                if bytes_read + len(chunk) > limit:
                    raise ControlError("too_large")
                raise ControlError("bad_request")
            chunks.append(chunk)
            bytes_read += len(chunk)
            remaining -= len(chunk)
    except ControlError:
        raise
    except (OSError, ValueError):
        raise ControlError("bad_request") from None
    body = b"".join(chunks)
    if len(body) > limit:
        raise ControlError("too_large")
    if expected_length is not None and len(body) != expected_length:
        raise ControlError("bad_request")
    return body


def _printable_ascii(value: object, minimum: int, maximum: int) -> bool:
    return (
        isinstance(value, str)
        and minimum <= len(value) <= maximum
        and all(0x20 <= ord(character) <= 0x7E for character in value)
    )


def _validate_payload(path: str, payload: dict[str, Any]) -> None:
    request_id = payload.get("requestId")
    if path != "/api/n4/host/snapshot" and not _printable_ascii(
        request_id, 1, 128
    ):
        raise ControlError("bad_request")
    if path == "/api/n4/host/seed-canaries":
        party_shape = payload.get("partyShape")
        if not isinstance(party_shape, str) or party_shape not in ("1pc", "4pc"):
            raise ControlError("bad_request")
    elif path == "/api/n4/host/submit-action":
        if not _printable_ascii(payload.get("action"), 1, 4096):
            raise ControlError("bad_request")
    elif path == "/api/n4/host/restart-owned-server":
        if not _printable_ascii(payload.get("instanceId"), 1, 256):
            raise ControlError("bad_request")
