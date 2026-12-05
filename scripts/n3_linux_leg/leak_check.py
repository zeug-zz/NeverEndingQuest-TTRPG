# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Fail-closed, streaming scan for secret material in N3 evidence and image data."""

from __future__ import annotations

import argparse
import base64
import errno
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import quote, quote_plus


_SECRET_MIN_BYTES = 16
_SECRET_MAX_BYTES = 512
_CHUNK_SIZE = 64 * 1024
_REASONS = {
    "secret_file_invalid",
    "scan_target_missing",
    "unsafe_entry",
    "scan_io_error",
    "scan_changed",
    "empty_scan",
    "needle_found",
    "output_path_unsafe",
    "output_write_failed",
    "internal_error",
}


def _valid_secret_metadata(metadata: os.stat_result) -> bool:
    permissions = stat.S_IMODE(metadata.st_mode)
    return bool(
        stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == os.getuid()
        and permissions == 0o600
    )


def _read_secret_once(path: Path) -> bytes:
    try:
        before = path.lstat()
        if not _valid_secret_metadata(before):
            raise ValueError("invalid")
        if not _SECRET_MIN_BYTES <= before.st_size <= _SECRET_MAX_BYTES:
            raise ValueError("invalid")
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not _valid_secret_metadata(opened)
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or opened.st_size != before.st_size
            ):
                raise ValueError("invalid")
            data = stream.read(_SECRET_MAX_BYTES + 1)
        if (
            len(data) != before.st_size
            or not _SECRET_MIN_BYTES <= len(data) <= _SECRET_MAX_BYTES
            or any(byte < 33 or byte > 126 for byte in data)
        ):
            raise ValueError("invalid")
        return data
    except (OSError, ValueError, TypeError):
        raise ValueError("secret_file_invalid") from None


def _build_needles(secret: bytes) -> tuple[bytes, ...]:
    values = {secret}
    values.add(secret[:16])
    values.add(secret[-16:])
    values.add(base64.b64encode(secret))
    values.add(base64.b64encode(secret).rstrip(b"="))
    values.add(base64.urlsafe_b64encode(secret))
    values.add(base64.urlsafe_b64encode(secret).rstrip(b"="))
    hex_value = secret.hex().encode("ascii")
    values.add(hex_value)
    values.add(hex_value.upper())
    text = secret.decode("ascii")
    quoted = quote(text, safe="").encode("ascii")
    quoted_plus = quote_plus(text, safe="").encode("ascii")
    values.add(quoted)
    values.add(re.sub(rb"%[0-9A-F]{2}", lambda match: match.group(0).lower(), quoted))
    values.add(quoted_plus)
    values.add(
        re.sub(
            rb"%[0-9A-F]{2}",
            lambda match: match.group(0).lower(),
            quoted_plus,
        )
    )
    return tuple(sorted(values, key=lambda item: (-len(item), item)))


def _matches(data: bytes, needles: tuple[bytes, ...]) -> bool:
    return any(needle in data for needle in needles)


def _redact_relative_path(path: bytes, needles: tuple[bytes, ...]) -> str:
    redacted = path
    for needle in needles:
        redacted = redacted.replace(needle, b"<redacted>")
    return os.fsdecode(redacted)


def _changed(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        before.st_dev != after.st_dev
        or before.st_ino != after.st_ino
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_ctime_ns != after.st_ctime_ns
    )


def _record_reason(state: dict[str, object], reason: str) -> None:
    reasons = state["reasons"]
    if isinstance(reasons, set) and reason in _REASONS:
        reasons.add(reason)


def _record_hit(
    state: dict[str, object],
    label: str,
    relative_path: bytes,
    needles: tuple[bytes, ...],
) -> None:
    hits = state["hits"]
    if isinstance(hits, set):
        hits.add(label.encode("ascii") + b"/" + relative_path)
    _record_reason(state, "needle_found")


def _scan_file_descriptor(
    descriptor: int,
    metadata: os.stat_result,
    label: str,
    relative_path: bytes,
    needles: tuple[bytes, ...],
    state: dict[str, object],
) -> None:
    carry = b""
    matched = False
    max_needle = max(len(needle) for needle in needles)
    try:
        while True:
            chunk = os.read(descriptor, _CHUNK_SIZE)
            if not chunk:
                break
            state["bytes_scanned"] = int(state["bytes_scanned"]) + len(chunk)
            block = carry + chunk
            if _matches(block, needles):
                matched = True
            carry = block[-(max_needle - 1):] if max_needle > 1 else b""
        after = os.fstat(descriptor)
        if _changed(metadata, after):
            _record_reason(state, "scan_changed")
            return
        state["files_scanned"] = int(state["files_scanned"]) + 1
        if matched:
            _record_hit(state, label, relative_path, needles)
    except OSError:
        _record_reason(state, "scan_io_error")


def _open_regular_at(
    directory_fd: int,
    name: str,
    metadata: os.stat_result,
) -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise OSError("no no-follow support")
    flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(name, flags, dir_fd=directory_fd)
    opened = os.fstat(descriptor)
    if (
        not stat.S_ISREG(opened.st_mode)
        or (opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino)
        or _changed(metadata, opened)
    ):
        os.close(descriptor)
        raise OSError("entry_changed")
    return descriptor


def _open_directory_at(
    directory_fd: int,
    name: str,
    metadata: os.stat_result,
) -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise OSError("no no-follow support")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | nofollow
    )
    descriptor = os.open(name, flags, dir_fd=directory_fd)
    opened = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(opened.st_mode)
        or (opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino)
        or _changed(metadata, opened)
    ):
        os.close(descriptor)
        raise OSError("entry_changed")
    return descriptor


def _open_directory_path(path: Path) -> int:
    absolute = Path(os.path.abspath(os.fspath(path)))
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise OSError("no no-follow support")
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
    descriptor = os.open(absolute.anchor, flags)
    try:
        for part in absolute.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            if not stat.S_ISDIR(os.fstat(child).st_mode):
                os.close(child)
                raise OSError("path component is not a directory")
            os.close(descriptor)
            descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _scan_directory(
    directory_fd: int,
    prefix: bytes,
    label: str,
    needles: tuple[bytes, ...],
    state: dict[str, object],
) -> None:
    try:
        before_directory = os.fstat(directory_fd)
        with os.scandir(directory_fd) as iterator:
            entries = sorted(list(iterator), key=lambda entry: os.fsencode(entry.name))
        for entry in entries:
            name = entry.name
            name_bytes = os.fsencode(name)
            relative_path = name_bytes if not prefix else prefix + b"/" + name_bytes
            if _matches(name_bytes, needles):
                _record_hit(state, label, relative_path, needles)
            try:
                metadata = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except OSError:
                _record_reason(state, "scan_io_error")
                continue
            if stat.S_ISLNK(metadata.st_mode):
                _record_reason(state, "unsafe_entry")
                continue
            if stat.S_ISDIR(metadata.st_mode):
                try:
                    child_fd = _open_directory_at(directory_fd, name, metadata)
                    try:
                        _scan_directory(
                            child_fd, relative_path, label, needles, state
                        )
                    finally:
                        os.close(child_fd)
                except OSError:
                    _record_reason(state, "scan_io_error")
                continue
            if not stat.S_ISREG(metadata.st_mode):
                _record_reason(state, "unsafe_entry")
                continue
            relative_files = state["relative_files"]
            if isinstance(relative_files, list):
                relative_files.append(label.encode("ascii") + b"/" + relative_path)
            try:
                file_fd = _open_regular_at(directory_fd, name, metadata)
                try:
                    _scan_file_descriptor(
                        file_fd, metadata, label, relative_path,
                        needles, state,
                    )
                finally:
                    os.close(file_fd)
            except OSError:
                _record_reason(state, "scan_io_error")
        if _changed(before_directory, os.fstat(directory_fd)):
            _record_reason(state, "scan_changed")
    except OSError:
        _record_reason(state, "scan_io_error")


def _scan_target(
    raw_target: str,
    label: str,
    needles: tuple[bytes, ...],
    state: dict[str, object],
) -> None:
    absolute = Path(os.path.abspath(os.fspath(Path(raw_target))))
    parent_fd: int | None = None
    try:
        if absolute == Path(absolute.anchor):
            directory_fd = _open_directory_path(absolute)
            try:
                _scan_directory(directory_fd, b"", label, needles, state)
            finally:
                os.close(directory_fd)
            return
        parent_fd = _open_directory_path(absolute.parent)
        name = absolute.name
        name_bytes = os.fsencode(name)
        metadata = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISLNK(metadata.st_mode):
            _record_reason(state, "unsafe_entry")
            return
        if stat.S_ISDIR(metadata.st_mode):
            if _matches(name_bytes, needles):
                _record_hit(state, label, b".", needles)
            descriptor = _open_directory_at(parent_fd, name, metadata)
            try:
                _scan_directory(descriptor, b"", label, needles, state)
            finally:
                os.close(descriptor)
            return
        if not stat.S_ISREG(metadata.st_mode):
            _record_reason(state, "unsafe_entry")
            return
        if _matches(name_bytes, needles):
            _record_hit(state, label, name_bytes, needles)
        relative_files = state["relative_files"]
        if isinstance(relative_files, list):
            relative_files.append(label.encode("ascii") + b"/" + name_bytes)
        file_fd = _open_regular_at(parent_fd, name, metadata)
        try:
            _scan_file_descriptor(
                file_fd, metadata, label, name_bytes, needles, state
            )
        finally:
            os.close(file_fd)
    except FileNotFoundError:
        _record_reason(state, "scan_target_missing")
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            _record_reason(state, "unsafe_entry")
        else:
            _record_reason(state, "scan_io_error")
    finally:
        if parent_fd is not None:
            os.close(parent_fd)


def _new_state(scan_count: int) -> dict[str, object]:
    return {
        "reasons": set(),
        "hits": set(),
        "relative_files": [],
        "files_scanned": 0,
        "bytes_scanned": 0,
        "targets": [
            {"label": "scan-%d" % index, "files_scanned": 0, "bytes_scanned": 0}
            for index in range(1, scan_count + 1)
        ],
    }


def run_check(
    secret_file: str, scan_targets: list[str]
) -> tuple[dict[str, object], int, tuple[bytes, ...]]:
    state = _new_state(len(scan_targets))
    try:
        secret = _read_secret_once(Path(secret_file))
        needles = _build_needles(secret)
    except ValueError:
        needles = ()
        _record_reason(state, "secret_file_invalid")
    if needles:
        for index, target in enumerate(scan_targets, start=1):
            before_files = int(state["files_scanned"])
            before_bytes = int(state["bytes_scanned"])
            _scan_target(target, "scan-%d" % index, needles, state)
            target_summary = state["targets"][index - 1]
            if isinstance(target_summary, dict):
                target_summary["files_scanned"] = int(state["files_scanned"]) - before_files
                target_summary["bytes_scanned"] = int(state["bytes_scanned"]) - before_bytes
    if not scan_targets or int(state["files_scanned"]) == 0:
        _record_reason(state, "empty_scan")
    relative_files = state["relative_files"]
    if isinstance(relative_files, list):
        file_list_digest = hashlib.sha256(b"\n".join(sorted(relative_files))).hexdigest()
    else:
        file_list_digest = hashlib.sha256(b"").hexdigest()
    reasons = sorted(state["reasons"]) if isinstance(state["reasons"], set) else []
    hits = sorted(state["hits"]) if isinstance(state["hits"], set) else []
    if reasons:
        result = "FAIL"
        reason = reasons[0]
    else:
        result = "PASS"
        reason = "clean"
    report: dict[str, object] = {
        "result": result,
        "reason": reason,
        "closed_reasons": reasons,
        "scan_targets": state["targets"],
        "files_scanned": int(state["files_scanned"]),
        "bytes_scanned": int(state["bytes_scanned"]),
        "needle_count": len(needles),
        "relative_file_list_sha256": file_list_digest,
        "hits": [
            _redact_relative_path(hit, needles) if needles else os.fsdecode(hit)
            for hit in hits
        ],
    }
    return report, 0 if result == "PASS" else 1, needles


def _safe_output_parent(
    path: Path, needles: tuple[bytes, ...]
) -> tuple[int, str] | None:
    absolute = Path(os.path.abspath(os.fspath(path)))
    if not absolute.name:
        return None
    for component in absolute.parts:
        if _matches(os.fsencode(component), needles):
            return None
    try:
        parent_fd = _open_directory_path(absolute.parent)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    try:
        os.stat(absolute.name, dir_fd=parent_fd, follow_symlinks=False)
        os.close(parent_fd)
        return None
    except FileNotFoundError:
        return parent_fd, absolute.name
    except OSError:
        os.close(parent_fd)
        return None


def _write_report(
    parent_fd: int, name: str, report: dict[str, object]
) -> bool:
    descriptor: int | None = None
    try:
        descriptor = os.open(
            name,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
            dir_fd=parent_fd,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(
                (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n")
                .encode("ascii")
            )
            stream.flush()
            os.fsync(stream.fileno())
        return True
    except (OSError, UnicodeError, ValueError, TypeError):
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-file", required=True)
    parser.add_argument("--scan", action="append", default=[])
    parser.add_argument("--out", required=True)
    try:
        args = parser.parse_args(argv)
        report, status, needles = run_check(args.secret_file, args.scan)
        output_path = Path(args.out)
        output_parent = _safe_output_parent(output_path, needles)
        if output_parent is None:
            print("leak_check: FAIL output_path_unsafe")
            return 1
        parent_fd, output_name = output_parent
        try:
            if not _write_report(parent_fd, output_name, report):
                print("leak_check: FAIL output_write_failed")
                return 1
        finally:
            os.close(parent_fd)
        print("leak_check: %s %s" % (report["result"], report["reason"]))
        return status
    except SystemExit:
        raise
    except BaseException:
        print("leak_check: FAIL internal_error")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
