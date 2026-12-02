# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Create, verify, or release the owner-authorized Linux N3 live-window lock."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from scripts import n3_live_lifecycle_gate as live_gate

try:
    from scripts.n3_linux_leg import runner_protocol
except ModuleNotFoundError:
    import runner_protocol


REPO_ROOT = Path(__file__).resolve().parents[2]
_RUN_ID_PATTERN = re.compile(r"n3-[a-z0-9][a-z0-9-]{0,36}\Z")
_CONFIRM_PATTERN = re.compile(
    r"LINUX-N3-(n3-[a-z0-9][a-z0-9-]{0,36})-([0-9a-f]{12})\Z"
)
_RESULT_CODES = {
    "lock_created": 0,
    "lock_verified": 0,
    "lock_released": 0,
    "arguments_invalid": 2,
    "workspace_invalid": 3,
    "lock_exists": 4,
    "lock_invalid": 5,
    "lock_write_failed": 6,
    "internal_error": 7,
}
_LOCK_FIELDS = {
    "booking_id",
    "holder",
    "gate",
    "authorizing_ruling",
    "window_start",
    "window_end",
    "run_id",
    "evidence",
    "preflight_report",
    "head",
    "frozen_caps",
}


class _Failure(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason if reason in _RESULT_CODES else "internal_error")
        self.reason = reason if reason in _RESULT_CODES else "internal_error"


def _preflight_path(run_id: str) -> str:
    return (
        live_gate.EVIDENCE_BASE / run_id / "preflight" / "preflight.json"
    ).as_posix()


def _git_output(root: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                "safe.directory=" + str(root),
                "-C",
                str(root),
                *arguments,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        raise _Failure("workspace_invalid") from None
    if result.returncode != 0:
        raise _Failure("workspace_invalid")
    return result.stdout.strip()


def _validate_workspace(root: Path, sha: str) -> Path:
    if live_gate.SHA_PATTERN.fullmatch(sha) is None:
        raise _Failure("arguments_invalid")
    try:
        root_real = root.resolve(strict=True)
        if root_real != root.absolute() or root.is_symlink():
            raise _Failure("workspace_invalid")
        head = _git_output(root_real, "rev-parse", "--verify", "HEAD")
        status = _git_output(root_real, "status", "--porcelain", "--untracked-files=all")
        common_value = _git_output(
            root_real,
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        )
        common = Path(common_value)
        common_real = common.resolve(strict=True)
        common_info = common_real.lstat()
        if (
            head != sha
            or status
            or common.is_symlink()
            or not stat.S_ISDIR(common_info.st_mode)
            or common_info.st_uid != os.getuid()
        ):
            raise _Failure("workspace_invalid")
        return common_real
    except _Failure:
        raise
    except (OSError, RuntimeError, ValueError):
        raise _Failure("workspace_invalid") from None


def _read_preflight(root: Path, args: argparse.Namespace) -> Mapping[str, object]:
    try:
        report = live_gate.load_preflight_report(
            root, args.preflight_report, args.sha
        )
    except live_gate.GateError:
        raise _Failure("workspace_invalid") from None
    identity = report.get("identity")
    if not isinstance(identity, dict) or identity.get("platform") != "linux-arm64":
        raise _Failure("workspace_invalid")
    return report


def _validate_window(
    args: argparse.Namespace, *, require_active: bool = True
) -> tuple[datetime, datetime]:
    try:
        start = live_gate._parse_aware_datetime(args.window_start)
        end = live_gate._parse_aware_datetime(args.window_end)
    except live_gate.GateError:
        raise _Failure("arguments_invalid") from None
    duration = (end - start).total_seconds()
    now = datetime.now(timezone.utc)
    if (
        type(args.window_hours) is not int
        or not 0 < args.window_hours <= 3
        or duration <= 0
        or duration > 3 * 60 * 60
        or duration > args.window_hours * 60 * 60
        or (require_active and start > now)
        or (require_active and end <= now)
    ):
        raise _Failure("arguments_invalid")
    return start, end


def _validate_arguments(
    args: argparse.Namespace, *, validate_preflight: bool = True
) -> tuple[Path, Path, Path]:
    root = Path(args.root).absolute()
    if (
        _RUN_ID_PATTERN.fullmatch(args.run_id) is None
        or live_gate.SHA_PATTERN.fullmatch(args.sha) is None
        or live_gate.BOOKING_ID_PATTERN.fullmatch(args.booking_id) is None
        or args.preflight_report != _preflight_path(args.run_id)
        or not live_gate._valid_authorizing_ruling(args.authorizing_ruling)
    ):
        raise _Failure("arguments_invalid")
    confirm_match = _CONFIRM_PATTERN.fullmatch(args.confirm)
    if (
        confirm_match is None
        or confirm_match.group(1) != args.run_id
        or confirm_match.group(2) != args.sha[:12]
    ):
        raise _Failure("arguments_invalid")
    _validate_window(args, require_active=args.operation != "release")
    if not live_gate.verify_frozen_manifest():
        raise _Failure("arguments_invalid")

    common_dir = _validate_workspace(root, args.sha)

    report_path = root / args.preflight_report
    try:
        report_info = report_path.lstat()
    except OSError:
        raise _Failure("workspace_invalid") from None
    if (
        stat.S_ISLNK(report_info.st_mode)
        or not stat.S_ISREG(report_info.st_mode)
        or report_path.resolve(strict=True) != report_path
    ):
        raise _Failure("workspace_invalid")
    if validate_preflight:
        _read_preflight(root, args)
    else:
        try:
            runner_protocol.verify_preflight_report(
                report_path, args.run_id, args.sha
            )
        except runner_protocol.ProtocolError:
            raise _Failure("workspace_invalid") from None

    coordination_dir = common_dir / "neq-coordination"
    lock_dir = coordination_dir / "live-window.lock"
    try:
        if coordination_dir.exists() or coordination_dir.is_symlink():
            parent_info = coordination_dir.lstat()
            if (
                stat.S_ISLNK(parent_info.st_mode)
                or not stat.S_ISDIR(parent_info.st_mode)
                or parent_info.st_uid != os.getuid()
                or stat.S_IMODE(parent_info.st_mode) != 0o700
            ):
                raise _Failure("lock_invalid")
        elif args.operation == "create":
            os.mkdir(coordination_dir, 0o700)

        if lock_dir.exists() or lock_dir.is_symlink():
            lock_info = lock_dir.lstat()
            if (
                stat.S_ISLNK(lock_info.st_mode)
                or not stat.S_ISDIR(lock_info.st_mode)
                or lock_info.st_uid != os.getuid()
                or stat.S_IMODE(lock_info.st_mode) != 0o700
            ):
                raise _Failure("lock_invalid")
            if args.operation == "create":
                raise _Failure("lock_exists")
        elif args.operation in {"verify", "release", "lock_record_only"}:
            raise _Failure("lock_invalid")
    except _Failure:
        raise
    except OSError:
        raise _Failure("lock_invalid") from None
    return root, common_dir, lock_dir


def _iso_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _lock_record(args: argparse.Namespace) -> dict[str, Any]:
    _validate_window(args)
    return {
        "booking_id": args.booking_id,
        "holder": "N agent-run",
        "gate": live_gate.GATE_ID,
        "authorizing_ruling": args.authorizing_ruling,
        "window_start": args.window_start,
        "window_end": args.window_end,
        "run_id": args.run_id,
        "evidence": (
            live_gate.EVIDENCE_BASE / args.run_id / "capture"
        ).as_posix(),
        "preflight_report": args.preflight_report,
        "head": args.sha,
        "frozen_caps": {
            "party_size": 1,
            "platform": "linux-arm64",
            "provider_dispatch_attempts": live_gate.FROZEN_CAPS["provider_attempts"],
            "max_tunnel_creations": live_gate.FROZEN_CAPS["relay_tunnel_creations"],
            "max_companion_launches": live_gate.FROZEN_CAPS["companion_serve_launches"],
            "window_hours": args.window_hours,
        },
    }


def _encode_record(record: Mapping[str, object]) -> bytes:
    return (
        json.dumps(record, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        + "\n"
    ).encode("ascii")


def _write_exclusive(path: Path, content: bytes) -> os.stat_result:
    descriptor: int | None = None
    try:
        descriptor = os.open(
            path,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            return os.fstat(stream.fileno())
    except FileExistsError:
        raise _Failure("lock_exists") from None
    except OSError:
        raise _Failure("lock_write_failed") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _read_lock_file(path: Path) -> bytes:
    try:
        before = path.lstat()
        if (
            stat.S_ISLNK(before.st_mode)
            or not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_size > live_gate.MAX_LOCK_BYTES
        ):
            raise _Failure("lock_invalid")
        descriptor = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0),
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or not stat.S_ISREG(opened.st_mode)
                or opened.st_uid != os.getuid()
                or stat.S_IMODE(opened.st_mode) != 0o600
            ):
                raise _Failure("lock_invalid")
            raw = stream.read(live_gate.MAX_LOCK_BYTES + 1)
            after = os.fstat(stream.fileno())
        if (
            len(raw) > live_gate.MAX_LOCK_BYTES
            or (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
            or after.st_size != opened.st_size
        ):
            raise _Failure("lock_invalid")
        return raw
    except _Failure:
        raise
    except OSError:
        raise _Failure("lock_invalid") from None


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _verify_record(
    args: argparse.Namespace,
    root: Path,
    lock_dir: Path,
    *,
    require_active_window: bool,
    verify_live_gate: bool = True,
) -> dict[str, object]:
    try:
        lock_info = lock_dir.lstat()
        if (
            stat.S_ISLNK(lock_info.st_mode)
            or not stat.S_ISDIR(lock_info.st_mode)
            or lock_info.st_uid != os.getuid()
            or stat.S_IMODE(lock_info.st_mode) != 0o700
        ):
            raise _Failure("lock_invalid")
        holder_raw = _read_lock_file(lock_dir / "holder.json")
        holder_lines = holder_raw.decode("utf-8").splitlines()
        if len(holder_lines) != 1 or not holder_lines[0].strip():
            raise ValueError("line_count")
        record = json.loads(holder_lines[0], object_pairs_hook=_unique_object)
        if (
            not isinstance(record, dict)
            or set(record) != _LOCK_FIELDS
            or record.get("booking_id") != args.booking_id
            or record.get("holder") != "N agent-run"
            or record.get("gate") != live_gate.GATE_ID
            or record.get("authorizing_ruling") != args.authorizing_ruling
            or record.get("run_id") != args.run_id
            or record.get("head") != args.sha
            or record.get("preflight_report") != args.preflight_report
            or record.get("evidence")
            != (live_gate.EVIDENCE_BASE / args.run_id / "capture").as_posix()
            or not live_gate._valid_authorizing_ruling(
                record.get("authorizing_ruling")
            )
        ):
            raise ValueError("record_shape")
        frozen_caps = record.get("frozen_caps")
        if (
            not isinstance(frozen_caps, dict)
            or frozen_caps.get("window_hours") != args.window_hours
            or not live_gate._valid_lock_caps(frozen_caps, "linux-arm64")
        ):
            raise ValueError("caps")
        start = live_gate._parse_aware_datetime(record.get("window_start"))
        end = live_gate._parse_aware_datetime(record.get("window_end"))
        duration = (end - start).total_seconds()
        if (
            record.get("window_start") != args.window_start
            or record.get("window_end") != args.window_end
            or duration <= 0
            or duration > 3 * 60 * 60
            or duration > args.window_hours * 60 * 60
        ):
            raise ValueError("window")
        if require_active_window and verify_live_gate:
            arguments = live_gate.RunArguments(
                run_id=args.run_id,
                sha=args.sha,
                booking_id=args.booking_id,
                preflight_report=args.preflight_report,
                party_size=1,
            )
            live_gate.verify_lock_record(
                lock_dir,
                root=root,
                arguments=arguments,
                platform_key="linux-arm64",
                now=datetime.now(timezone.utc),
            )
        return record
    except _Failure:
        raise
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        TypeError,
        ValueError,
        live_gate.GateError,
    ):
        raise _Failure("lock_invalid") from None


def _open_coordination(path: Path) -> int:
    try:
        info = path.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise _Failure("lock_invalid")
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        opened = os.fstat(descriptor)
        if (
            (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
            or opened.st_uid != os.getuid()
            or stat.S_IMODE(opened.st_mode) != 0o700
        ):
            os.close(descriptor)
            raise _Failure("lock_invalid")
        return descriptor
    except _Failure:
        raise
    except OSError:
        raise _Failure("lock_write_failed") from None


def _append_booking(coordination_dir: Path, record: Mapping[str, object]) -> None:
    parent_descriptor = _open_coordination(coordination_dir)
    descriptor: int | None = None
    try:
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_APPEND
            | os.O_NONBLOCK
            | nofollow
        )
        descriptor = os.open(
            "bookings.log", flags, 0o600, dir_fd=parent_descriptor
        )
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise _Failure("lock_invalid")
        data = _encode_record(record)
        if os.write(descriptor, data) != len(data):
            raise _Failure("lock_write_failed")
        os.fsync(descriptor)
        os.fsync(parent_descriptor)
    except _Failure:
        raise
    except OSError:
        raise _Failure("lock_write_failed") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(parent_descriptor)


def _remove_created_lock(lock_dir: Path, directory_identity: tuple[int, int]) -> None:
    try:
        current = lock_dir.lstat()
        if (
            stat.S_ISLNK(current.st_mode)
            or not stat.S_ISDIR(current.st_mode)
            or current.st_uid != os.getuid()
            or (current.st_dev, current.st_ino) != directory_identity
        ):
            return
        holder = lock_dir / "holder.json"
        try:
            holder_info = holder.lstat()
        except FileNotFoundError:
            holder_info = None
        if holder_info is not None:
            if (
                stat.S_ISLNK(holder_info.st_mode)
                or not stat.S_ISREG(holder_info.st_mode)
                or holder_info.st_uid != os.getuid()
            ):
                return
            holder.unlink()
        lock_dir.rmdir()
        _open_descriptor = os.open(
            lock_dir.parent,
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            os.fsync(_open_descriptor)
        finally:
            os.close(_open_descriptor)
    except OSError:
        return


def _create_lock(args: argparse.Namespace, root: Path, lock_dir: Path) -> None:
    try:
        lock_dir.mkdir(mode=0o700)
    except FileExistsError:
        raise _Failure("lock_exists") from None
    except OSError:
        raise _Failure("lock_write_failed") from None
    info = lock_dir.lstat()
    identity = (info.st_dev, info.st_ino)
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise _Failure("lock_write_failed")

    record = _lock_record(args)
    try:
        _write_exclusive(lock_dir / "holder.json", _encode_record(record))
        _append_booking(lock_dir.parent, record)
        _verify_record(args, root, lock_dir, require_active_window=True)
    except BaseException:
        _remove_created_lock(lock_dir, identity)
        raise


def _release_lock(args: argparse.Namespace, root: Path, lock_dir: Path) -> None:
    record = _verify_record(
        args, root, lock_dir, require_active_window=False
    )
    lock_info = lock_dir.lstat()
    parent_descriptor = _open_coordination(lock_dir.parent)
    lock_descriptor: int | None = None
    try:
        lock_descriptor = os.open(
            lock_dir.name,
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=parent_descriptor,
        )
        opened = os.fstat(lock_descriptor)
        if (
            (opened.st_dev, opened.st_ino) != (lock_info.st_dev, lock_info.st_ino)
            or opened.st_uid != os.getuid()
            or stat.S_IMODE(opened.st_mode) != 0o700
        ):
            raise _Failure("lock_invalid")
        holder_info = os.stat(
            "holder.json", dir_fd=lock_descriptor, follow_symlinks=False
        )
        if (
            stat.S_ISLNK(holder_info.st_mode)
            or not stat.S_ISREG(holder_info.st_mode)
            or holder_info.st_uid != os.getuid()
            or stat.S_IMODE(holder_info.st_mode) != 0o600
        ):
            raise _Failure("lock_invalid")
        release_record = {
            "event": "release",
            "booking_id": args.booking_id,
            "authorizing_ruling": args.authorizing_ruling,
            "run_id": args.run_id,
            "head": args.sha,
            "released_at": _iso_utc(datetime.now(timezone.utc)),
        }
        _append_booking(lock_dir.parent, release_record)
        os.unlink("holder.json", dir_fd=lock_descriptor)
        os.close(lock_descriptor)
        lock_descriptor = None
        os.rmdir(lock_dir.name, dir_fd=parent_descriptor)
        os.fsync(parent_descriptor)
    except _Failure:
        raise
    except OSError:
        raise _Failure("lock_write_failed") from None
    finally:
        if lock_descriptor is not None:
            os.close(lock_descriptor)
        os.close(parent_descriptor)


def _verify_host_visible_record(args: argparse.Namespace) -> None:
    """Recheck the shared holder after in-container preflight verification."""
    root, _common_dir, lock_dir = _validate_arguments(
        args, validate_preflight=False
    )
    _verify_record(
        args,
        root,
        lock_dir,
        require_active_window=True,
        verify_live_gate=False,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--booking-id", required=True)
    parser.add_argument("--authorizing-ruling", required=True)
    parser.add_argument("--window-start", required=True)
    parser.add_argument("--window-end", required=True)
    parser.add_argument("--window-hours", required=True, type=int)
    parser.add_argument("--preflight-report", required=True)
    parser.add_argument("--confirm", required=True)
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument(
        "--verify", dest="operation", action="store_const", const="verify"
    )
    operation.add_argument(
        "--release", dest="operation", action="store_const", const="release"
    )
    operation.add_argument(
        "--verify-lock-record",
        dest="operation",
        action="store_const",
        const="lock_record_only",
    )
    parser.set_defaults(operation="create")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.operation == "lock_record_only":
            _verify_host_visible_record(args)
            reason = "lock_verified"
            print(reason)
            return 0
        root, _common_dir, lock_dir = _validate_arguments(args)
        if args.operation == "verify":
            _verify_record(args, root, lock_dir, require_active_window=True)
            reason = "lock_verified"
        elif args.operation == "release":
            _release_lock(args, root, lock_dir)
            reason = "lock_released"
        else:
            _create_lock(args, root, lock_dir)
            reason = "lock_created"
        print(json.dumps({"result": "PASS", "reason": reason}, sort_keys=True))
        return _RESULT_CODES[reason]
    except _Failure as exc:
        print(json.dumps({"result": "FAIL", "reason": exc.reason}, sort_keys=True))
        return _RESULT_CODES[exc.reason]
    except SystemExit:
        raise
    except BaseException:
        print(json.dumps({"result": "FAIL", "reason": "internal_error"}, sort_keys=True))
        return _RESULT_CODES["internal_error"]


if __name__ == "__main__":
    raise SystemExit(main())
