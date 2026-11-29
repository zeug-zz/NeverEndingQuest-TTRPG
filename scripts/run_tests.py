# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
#
# Architecture:
# - Validate the tier manifest against tracked and staged candidate test paths.
# - Run each selected test file in an isolated, provider-key-free subprocess.
# - Aggregate deterministic results into an atomic run-scoped JSON report.

"""Run manifest-classified Python tests in provider-free, isolated processes.

Run this module under the repository virtual environment so ``sys.executable``
selects the project's Python interpreter. The default 300-second per-file
timeout exceeds the 44-second baseline maximum by a wide margin; the complete
baseline took about 6.5 minutes with sequential execution.

One-command all-tier baseline reproduction:
PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier all --jobs 1 \
    --timeout <measured-seconds> \
    --report tmp/test-runs/<run-id>/report.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


SCHEMA_VERSION = 1
TIERS = frozenset({"core", "slow", "manual", "quarantine"})
KINDS = frozenset({"unittest", "script"})
ALLOWED_PARENT_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
FORBIDDEN_ENV_NAME = re.compile(r"(?:API_KEY|TOKEN|SECRET|KEY|_PROXY$)", re.IGNORECASE)
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
SHA_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")
SUMMARY_RAN = re.compile(r"(?m)^Ran\s+(\d+)\s+tests?\b")
SUMMARY_SKIPPED = re.compile(r"\bskipped\s*=\s*(\d+)", re.IGNORECASE)
SUMMARY_FAILED = re.compile(r"(?m)^FAILED\s*\(")
SUMMARY_OK = re.compile(r"(?m)^OK(?:\s*\([^)]*\))?\s*$")
SUMMARY_NO_TESTS = re.compile(r"(?im)^(?:NO TESTS RAN|Ran\s+0\s+tests?\b)")
SKIP_REASON = re.compile(r"\bskipped\s+['\"](.+?)['\"]", re.IGNORECASE)
PROVIDER_TRIPWIRE = re.compile(
    r"core-chat tripwire:|provider boundary accessed:|tripwire .+ was invoked",
    re.IGNORECASE,
)


class RunnerError(Exception):
    """Raised for invalid runner configuration or manifest contents."""


def ascii_text(value: str) -> str:
    """Escape any non-ASCII output so console and report diagnostics are safe."""
    return value.encode("ascii", "backslashreplace").decode("ascii")


def utc_now() -> str:
    """Return an ASCII UTC timestamp suitable for a durable report."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def positive_int(value: str) -> int:
    """Parse a positive integer CLI option."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def positive_float(value: str) -> float:
    """Parse a positive per-file timeout CLI option."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive number of seconds") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return parsed


def git_output(repo_root: Path, args: list[str]) -> str:
    """Run a local Git query using an argument list and return stripped text."""
    completed = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip()
        raise RunnerError(
            "git command failed: "
            + ascii_text(detail or " ".join(["git", *args]))
        )
    return completed.stdout.decode("utf-8", "replace").strip()


def is_candidate_test_path(path: str) -> bool:
    """Return whether a repository-relative path matches the manifest rule."""
    if "\\" in path:
        return False
    parts = PurePosixPath(path).parts
    return (
        len(parts) >= 2
        and parts[0] == "scripts"
        and ".." not in parts
        and PurePosixPath(path).name.startswith("test_")
        and PurePosixPath(path).name.endswith(".py")
    )


def git_paths(repo_root: Path, args: list[str]) -> list[str]:
    """Read a NUL-delimited Git path list without shell parsing."""
    completed = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip()
        raise RunnerError(
            "git path query failed: "
            + ascii_text(detail or " ".join(["git", *args]))
        )
    return [
        item.decode("utf-8", "surrogateescape")
        for item in completed.stdout.split(b"\0")
        if item
    ]


def candidate_paths(repo_root: Path) -> tuple[list[str], list[str]]:
    """Return tracked/staged test candidates and untracked test warnings."""
    tracked = git_paths(repo_root, ["ls-files", "-z", "--", "scripts"])
    staged_new = git_paths(
        repo_root,
        ["diff", "--cached", "--name-only", "-z", "--diff-filter=A", "--", "scripts"],
    )
    untracked = git_paths(
        repo_root,
        ["ls-files", "--others", "-z", "--", "scripts"],
    )
    candidates = sorted(
        {
            path
            for path in tracked + staged_new
            if is_candidate_test_path(path)
        }
    )
    warnings = sorted(
        {
            path
            for path in untracked
            if is_candidate_test_path(path) and path not in candidates
        }
    )
    return candidates, warnings


def _entry_path(entry: dict[str, Any], index: int) -> str:
    """Make a stable diagnostic label for a manifest entry."""
    path = entry.get("path")
    if isinstance(path, str) and path.strip():
        return path
    return f"<entry {index}>"


def load_and_validate_manifest(
    manifest_path: Path,
    repo_root: Path,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Validate schema, classifications, files, duplicates, and tree coverage."""
    try:
        manifest_bytes = manifest_path.read_bytes()
    except OSError as exc:
        raise RunnerError(
            f"cannot read manifest {ascii_text(str(manifest_path))}: "
            f"{ascii_text(str(exc))}"
        ) from exc

    try:
        payload = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RunnerError(
            f"invalid manifest JSON at {ascii_text(str(manifest_path))}: "
            f"{ascii_text(str(exc))}"
        ) from exc

    errors: list[str] = []
    if not isinstance(payload, dict):
        raise RunnerError("manifest root must be a JSON object")
    schema_version = payload.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        errors.append(f"manifest schema_version must be {SCHEMA_VERSION}")

    entries = payload.get("tests")
    if not isinstance(entries, list):
        raise RunnerError("manifest tests field must be an array")

    candidates, untracked_warnings = candidate_paths(repo_root)
    for path in untracked_warnings:
        print(
            f"[WARN] ignoring untracked candidate test file: {ascii_text(path)}",
            flush=True,
        )

    candidate_set = set(candidates)
    seen_paths: set[str] = set()
    manifest_paths: set[str] = set()
    validated_entries: list[dict[str, Any]] = []
    required_fields = {
        "path",
        "kind",
        "tier",
        "tripwire_helpers",
        "provider_network_markers",
        "browser_markers",
        "needs_config",
    }
    marker_fields = (
        "tripwire_helpers",
        "provider_network_markers",
        "browser_markers",
    )

    for index, raw_entry in enumerate(entries, 1):
        if not isinstance(raw_entry, dict):
            errors.append(f"invalid manifest entry {index}: expected an object")
            continue
        entry = raw_entry
        label = _entry_path(entry, index)
        missing_fields = sorted(required_fields - set(entry))
        if missing_fields:
            errors.append(
                f"malformed manifest entry {ascii_text(label)}: missing "
                + ", ".join(missing_fields)
            )

        path = entry.get("path")
        valid_path = isinstance(path, str) and is_candidate_test_path(path)
        if not valid_path:
            errors.append(
                f"malformed manifest path {ascii_text(label)}: expected "
                "scripts/**/test_*.py"
            )
        else:
            if path in seen_paths:
                errors.append(f"duplicate manifest path: {ascii_text(path)}")
            seen_paths.add(path)
            manifest_paths.add(path)
            target = repo_root.joinpath(*PurePosixPath(path).parts)
            try:
                resolved_target = target.resolve()
                resolved_target.relative_to(repo_root)
            except (OSError, ValueError):
                errors.append(
                    f"manifest file resolves outside repo root: {ascii_text(path)}"
                )
            else:
                if not target.is_file():
                    errors.append(f"manifest file does not exist: {ascii_text(path)}")

        kind = entry.get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            errors.append(
                f"invalid kind for {ascii_text(label)}: expected unittest or script"
            )
        tier = entry.get("tier")
        if not isinstance(tier, str) or tier not in TIERS:
            errors.append(
                f"invalid tier for {ascii_text(label)}: expected core, slow, "
                "manual, or quarantine"
            )
        for field in marker_fields:
            values = entry.get(field)
            if not isinstance(values, list) or not all(
                isinstance(value, str) and bool(value.strip()) for value in values
            ):
                errors.append(
                    f"invalid {field} for {ascii_text(label)}: expected strings"
                )
        if type(entry.get("needs_config")) is not bool:
            errors.append(f"invalid needs_config for {ascii_text(label)}: expected bool")

        if tier == "quarantine":
            reason = entry.get("reason")
            first_seen_sha = entry.get("first_seen_sha")
            owner = entry.get("owner")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(
                    f"quarantine entry {ascii_text(label)} requires a non-empty reason"
                )
            if not isinstance(first_seen_sha, str) or not SHA_PATTERN.fullmatch(
                first_seen_sha
            ):
                errors.append(
                    f"quarantine entry {ascii_text(label)} requires a full "
                    "first_seen_sha"
                )
            if not isinstance(owner, str) or not owner.strip():
                errors.append(
                    f"quarantine entry {ascii_text(label)} requires a non-empty owner"
                )
        if tier == "manual" and "external_resource" in entry:
            external_resource = entry.get("external_resource")
            if not isinstance(external_resource, str) or not external_resource.strip():
                errors.append(
                    f"manual entry {ascii_text(label)} has invalid external_resource"
                )

        if (
            valid_path
            and isinstance(kind, str)
            and kind in KINDS
            and isinstance(tier, str)
            and tier in TIERS
        ):
            validated_entries.append(entry)

    for path in sorted(candidate_set - manifest_paths):
        errors.append(f"unclassified candidate test file: {ascii_text(path)}")
    for path in sorted(manifest_paths - candidate_set):
        errors.append(
            f"manifest entry is not a tracked or staged candidate test file: "
            f"{ascii_text(path)}"
        )

    if errors:
        raise RunnerError("; ".join(errors))
    validated_entries.sort(key=lambda entry: entry["path"])
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    return validated_entries, manifest_sha256, untracked_warnings


def choose_run_id(requested: str | None, report_value: str | None, repo_root: Path, sha: str) -> str:
    """Use an explicit ID, infer one from a scoped report path, or generate one."""
    if requested is not None:
        if not RUN_ID_PATTERN.fullmatch(requested):
            raise RunnerError("--run-id must contain only letters, digits, '.', '_' or '-'")
        return requested

    if report_value:
        candidate = Path(report_value)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        try:
            relative = candidate.resolve().relative_to(
                (repo_root / "tmp" / "test-runs").resolve()
            )
        except ValueError:
            relative = Path()
        if len(relative.parts) >= 2 and RUN_ID_PATTERN.fullmatch(relative.parts[0]):
            return relative.parts[0]

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}-{sha[:8]}"


def resolve_report_path(
    report_value: str | None,
    run_id: str,
    repo_root: Path,
) -> Path:
    """Resolve a report destination and require it inside the run directory."""
    run_directory = (repo_root / "tmp" / "test-runs" / run_id).resolve()
    if report_value is None:
        report_path = run_directory / "report.json"
    else:
        requested_path = Path(report_value)
        report_path = (
            requested_path if requested_path.is_absolute() else repo_root / requested_path
        ).resolve()
    try:
        report_path.relative_to(repo_root.resolve())
    except ValueError as exc:
        raise RunnerError("--report must resolve inside --repo-root") from exc
    try:
        report_path.relative_to(run_directory)
    except ValueError as exc:
        raise RunnerError(
            "--report must resolve beneath "
            + ascii_text(str(run_directory))
        ) from exc
    if report_path == run_directory:
        raise RunnerError("--report must name a file beneath the run directory")
    return report_path


def child_environment(repo_root: Path) -> dict[str, str]:
    """Create a minimal child environment without credentials or proxy settings."""
    child_env = {
        key: os.environ[key]
        for key in ALLOWED_PARENT_ENV
        if key in os.environ
    }
    child_env["PYTHONPATH"] = str(repo_root)
    child_env["PYTHONDONTWRITEBYTECODE"] = "1"
    forbidden = sorted(key for key in child_env if FORBIDDEN_ENV_NAME.search(key))
    if forbidden:
        raise RunnerError(
            "unsafe child environment keys: " + ", ".join(ascii_text(key) for key in forbidden)
        )
    return child_env


def command_for(entry: dict[str, Any], repo_root: Path) -> list[str]:
    """Build an argument-list command for one test file."""
    relative = entry["path"]
    if entry["kind"] == "unittest":
        module = ".".join(PurePosixPath(relative).with_suffix("").parts)
        return [sys.executable, "-m", "unittest", module]
    script_path = repo_root.joinpath(*PurePosixPath(relative).parts)
    return [sys.executable, str(script_path)]


def kill_process_group(process: subprocess.Popen[bytes]) -> None:
    """Terminate the full isolated process group, escalating after a grace period."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        # Also kill descendants if the direct child exited but left the group alive.
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def parse_result(
    entry: dict[str, Any],
    return_code: int | None,
    output: str,
    duration: float,
    timed_out: bool,
    start_error: bool = False,
) -> dict[str, Any]:
    """Interpret unittest summaries and retain bounded, ASCII-safe diagnostics."""
    ran_match = SUMMARY_RAN.search(output)
    test_count = int(ran_match.group(1)) if ran_match else None
    skipped_counts = [int(value) for value in SUMMARY_SKIPPED.findall(output)]
    skip_count = sum(skipped_counts)
    output_lines = output.splitlines()
    skip_reasons: list[str] = []
    for line in output_lines:
        if "missing required path" in line.lower():
            reason = ascii_text(line.strip())
            if reason and reason not in skip_reasons:
                skip_reasons.append(reason)
        skip_match = SKIP_REASON.search(line)
        if skip_match:
            reason = ascii_text(skip_match.group(1).strip())
            if reason and reason not in skip_reasons:
                skip_reasons.append(reason)
    if skip_count and not skip_reasons:
        skip_reasons.append(
            f"unittest reported {skip_count} skipped test(s); "
            "individual reasons unavailable at default verbosity"
        )

    provider_calls = sum(1 for line in output_lines if PROVIDER_TRIPWIRE.search(line))
    if timed_out:
        status = "timeout"
    elif start_error or return_code is None:
        status = "error"
    elif SUMMARY_FAILED.search(output):
        status = "fail"
    elif return_code != 0:
        status = "error"
    elif test_count == 0 or SUMMARY_NO_TESTS.search(output):
        status = "error"
    elif test_count is not None and test_count > 0 and skip_count >= test_count:
        status = "skip"
    elif SUMMARY_OK.search(output) or test_count is None:
        status = "pass"
    else:
        status = "error"

    if provider_calls and status in {"pass", "skip"}:
        status = "error"
        skip_reasons.append(
            "provider tripwire output detected; this file is not a provider-free pass"
        )

    return {
        "path": entry["path"],
        "tier": entry["tier"],
        "status": status,
        "duration_seconds": round(duration, 3),
        "exit_code": return_code,
        "test_count": test_count,
        "skip_count": skip_count,
        "skip_reasons": skip_reasons,
        "output_tail": [ascii_text(line) for line in output_lines[-15:]],
        "provider_calls": provider_calls,
    }


def run_one(
    entry: dict[str, Any],
    repo_root: Path,
    child_env: dict[str, str],
    timeout: float,
) -> dict[str, Any]:
    """Run exactly one test file in a new process session."""
    command = command_for(entry, repo_root)
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            cwd=str(repo_root),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        output = f"process start error: {type(exc).__name__}: {exc}"
        return parse_result(
            entry,
            None,
            output,
            time.monotonic() - started,
            False,
            start_error=True,
        )

    timed_out = False
    try:
        output_bytes, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_process_group(process)
        output_bytes, _ = process.communicate()
    output = output_bytes.decode("utf-8", "replace")
    return parse_result(
        entry,
        process.returncode,
        output,
        time.monotonic() - started,
        timed_out,
    )


def selection_for(
    entries: list[dict[str, Any]],
    selected_tier: str,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]]]:
    """Partition manifest entries into launch, not-selected, and manual sets."""
    selected: list[dict[str, Any]] = []
    not_selected: list[dict[str, str]] = []
    not_run: list[dict[str, str]] = []
    automated_tiers = {"core", "slow", "quarantine"}
    requested_tiers = (
        automated_tiers
        if selected_tier == "all"
        else {selected_tier} if selected_tier in automated_tiers else set()
    )

    for entry in entries:
        tier = entry["tier"]
        path = entry["path"]
        if tier == "manual":
            external_resource = entry.get("external_resource")
            reason = (
                external_resource.strip()
                if isinstance(external_resource, str) and external_resource.strip()
                else "manual tier"
            )
            not_run.append(
                {
                    "path": path,
                    "tier": tier,
                    "reason": reason,
                    "external_resource": reason,
                }
            )
        elif tier in requested_tiers:
            selected.append(entry)
        else:
            not_selected.append(
                {
                    "path": path,
                    "tier": tier,
                    "reason": f"tier {tier} not selected by --tier {selected_tier}",
                }
            )
    return selected, not_selected, not_run


def write_report(report_path: Path, report: dict[str, Any]) -> None:
    """Atomically replace a UTF-8/ASCII-safe JSON report in its run directory."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{report_path.name}.",
        suffix=".tmp",
        dir=str(report_path.parent),
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            json.dump(report, stream, indent=2, sort_keys=True, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, report_path)
    except OSError:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass
        raise


def totals_for(
    results: list[dict[str, Any]],
    not_selected: list[dict[str, str]],
    not_run: list[dict[str, str]],
) -> dict[str, int]:
    """Build the stable aggregate counters; skip-only files count as pass."""
    counts = {
        "pass": sum(result["status"] in {"pass", "skip"} for result in results),
        "fail": sum(result["status"] == "fail" for result in results),
        "error": sum(result["status"] == "error" for result in results),
        "timeout": sum(result["status"] == "timeout" for result in results),
        "skip_files": sum(result["status"] == "skip" for result in results),
        "not_selected": len(not_selected),
        "not_run": len(not_run),
    }
    return {key: int(value) for key, value in counts.items()}


def build_parser() -> argparse.ArgumentParser:
    """Construct the public command-line interface."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--tier",
        choices=("core", "slow", "manual", "quarantine", "all"),
        default="core",
        help="tier to select (default: core; all runs core, slow, and quarantine)",
    )
    parser.add_argument(
        "--jobs",
        type=positive_int,
        default=1,
        help="maximum separate test processes to run concurrently (default: 1)",
    )
    parser.add_argument(
        "--timeout",
        type=positive_float,
        default=300,
        help=(
            "timeout in seconds per file (default: 300; baseline maximum was 44s "
            "and the sequential suite took about 6.5 minutes)"
        ),
    )
    parser.add_argument(
        "--report",
        help="report file beneath tmp/test-runs/<run-id>/ (default: report.json)",
    )
    parser.add_argument(
        "--run-id",
        help="report run directory ID; inferred from --report or generated when omitted",
    )
    parser.add_argument(
        "--manifest",
        default="scripts/test_manifest.json",
        help="manifest path, relative to --repo-root by default",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="candidate repository root (default: current working directory)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="print selected and excluded files without launching tests",
    )
    parser.epilog = (
        "All-tier baseline reproduction:\n"
        "  PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier all --jobs 1 "
        "--timeout <measured-seconds> "
        "--report tmp/test-runs/<run-id>/report.json"
    )
    return parser


def print_selection(
    selected: list[dict[str, Any]],
    not_selected: list[dict[str, str]],
    not_run: list[dict[str, str]],
) -> None:
    """Print a deterministic ASCII-only dry-run selection."""
    for entry in selected:
        print(f"[SELECT] {ascii_text(entry['path'])} ({entry['tier']})")
    for entry in not_selected:
        print(
            f"[NOT SELECTED] {ascii_text(entry['path'])} "
            f"({ascii_text(entry['reason'])})"
        )
    for entry in not_run:
        print(
            f"[NOT RUN] {ascii_text(entry['path'])} "
            f"(external_resource: {ascii_text(entry['external_resource'])})"
        )
    print(
        f"[TOTALS] selected={len(selected)} not_selected={len(not_selected)} "
        f"not_run={len(not_run)}"
    )


def print_results(results: list[dict[str, Any]]) -> None:
    """Print concise per-file statuses with stable path ordering."""
    markers = {
        "pass": "[PASS]",
        "fail": "[FAIL]",
        "error": "[ERROR]",
        "timeout": "[TIMEOUT]",
        "skip": "[SKIP]",
    }
    for result in results:
        marker = markers[result["status"]]
        print(
            f"{marker} {ascii_text(result['path'])} "
            f"({result['duration_seconds']:.1f}s)",
            flush=True,
        )


def main(argv: list[str] | None = None) -> int:
    """Validate configuration, optionally run tests, and write the report."""
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    if not repo_root.is_dir():
        print(f"[ERROR] repo root is not a directory: {ascii_text(str(repo_root))}", file=sys.stderr)
        return 2

    try:
        source_sha = git_output(repo_root, ["rev-parse", "HEAD"])
        if not source_sha:
            raise RunnerError("git rev-parse HEAD returned an empty source SHA")
        run_id = choose_run_id(args.run_id, args.report, repo_root, source_sha)
        report_path = resolve_report_path(args.report, run_id, repo_root)
        manifest_value = Path(args.manifest)
        manifest_path = (
            manifest_value
            if manifest_value.is_absolute()
            else repo_root / manifest_value
        ).resolve()
        entries, manifest_sha256, _ = load_and_validate_manifest(
            manifest_path, repo_root
        )
        selected, not_selected, not_run = selection_for(entries, args.tier)
    except (OSError, RunnerError) as exc:
        print(f"[ERROR] {ascii_text(str(exc))}", file=sys.stderr)
        return 2

    if args.list:
        print_selection(selected, not_selected, not_run)
        return 0

    try:
        env = child_environment(repo_root)
    except RunnerError as exc:
        print(f"[ERROR] {ascii_text(str(exc))}", file=sys.stderr)
        return 2

    started_utc = utc_now()
    start_time = time.monotonic()
    results_by_path: dict[str, dict[str, Any]] = {}
    if args.jobs == 1:
        for entry in selected:
            results_by_path[entry["path"]] = run_one(
                entry, repo_root, env, args.timeout
            )
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as executor:
            futures = {
                executor.submit(run_one, entry, repo_root, env, args.timeout): entry
                for entry in selected
            }
            for future in concurrent.futures.as_completed(futures):
                entry = futures[future]
                try:
                    results_by_path[entry["path"]] = future.result()
                except Exception as exc:
                    results_by_path[entry["path"]] = parse_result(
                        entry,
                        None,
                        f"harness error: {type(exc).__name__}: {exc}",
                        0.0,
                        False,
                        start_error=True,
                    )

    results = [results_by_path[path] for path in sorted(results_by_path)]
    finished_utc = utc_now()
    totals = totals_for(results, not_selected, not_run)
    provider_calls = sum(result["provider_calls"] for result in results)
    report = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "source_sha": source_sha,
        "tier": args.tier,
        "jobs": args.jobs,
        "timeout": args.timeout,
        "python": sys.executable,
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "started_utc": started_utc,
        "finished_utc": finished_utc,
        "wall_time_seconds": round(time.monotonic() - start_time, 3),
        "totals": totals,
        "per_file": results,
        "not_selected": not_selected,
        "not_run": not_run,
        "provider_calls": provider_calls,
        "provider_call_detection": (
            "env-keys-absent-and-tripwire-output-markers:"
            "core-chat-tripwire,provider-boundary-accessed"
        ),
        "child_environment_keys": sorted(env),
        "manifest_sha256": manifest_sha256,
    }

    try:
        write_report(report_path, report)
    except OSError as exc:
        print(
            f"[ERROR] could not write report {ascii_text(str(report_path))}: "
            f"{ascii_text(str(exc))}",
            file=sys.stderr,
        )
        return 2

    print_results(results)
    print(
        "[TOTALS] "
        + " ".join(f"{key}={value}" for key, value in totals.items()),
        flush=True,
    )
    print(f"[REPORT] {ascii_text(str(report_path))}", flush=True)
    failed = any(
        result["status"] not in {"pass", "skip"}
        for result in results
    )
    return 1 if failed or provider_calls else 0


if __name__ == "__main__":
    raise SystemExit(main())
