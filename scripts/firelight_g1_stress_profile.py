# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
#
# Architecture:
# - Profile only the disposable stress-world path from a verified G1 corpus.
# - Execute through the harness's verified engine runner without touching the corpus.
# - Compare one request-cache candidate and one atomic compact-JSON candidate.

"""Profile Firelight G1 stress-world host stages without mutating the corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from scripts import firelight_g1_offline_spike as harness


LOAD_AVERAGE_LIMIT = 3.0
TIMING_RECONCILIATION_TOLERANCE_NS = 5_000_000
_PROCESS_VARIANT = {
    "id": "cache-serialized-request-for-unchanged-stress-world",
    "description": (
        "Serialize the exact request once and reuse it for the immutable "
        "stress-world source and world name."
    ),
}
_WRITEBACK_VARIANT = {
    "id": "compact-sorted-checkpoint-json",
    "description": (
        "Use compact, sorted JSON for the disposable checkpoint while keeping "
        "the same atomic fsync-and-replace write."
    ),
    "decision": "REQUIRES_OWNER_DECISION",
    "decision_reason": (
        "The JSON remains semantically equivalent and atomic, but its bytes "
        "differ from the harness's indented checkpoint output."
    ),
}
_MEASURED_STAGES = (
    "projection",
    "process_call",
    "writeback_document",
    "total",
)


def _load_average() -> List[float]:
    try:
        return [float(value) for value in os.getloadavg()]
    except (AttributeError, OSError) as exc:
        raise RuntimeError("host load average is unavailable") from exc


def _summary_ns(values: Sequence[int]) -> Dict[str, Any]:
    if not values:
        raise ValueError("profile percentile requires at least one sample")
    p50_ns = harness._percentile_nearest_rank(values, 50)
    p95_ns = harness._percentile_nearest_rank(values, 95)
    return {
        "sample_count": len(values),
        "p50_ns": p50_ns,
        "p95_ns": p95_ns,
        "p50_ms": round(p50_ns / 1_000_000.0, 3),
        "p95_ms": round(p95_ns / 1_000_000.0, 3),
    }


def _size_summary(values: Sequence[int]) -> Dict[str, Any]:
    if not values:
        raise ValueError("profile size summary requires at least one sample")
    return {
        "sample_count": len(values),
        "p50_bytes": harness._percentile_nearest_rank(values, 50),
        "p95_bytes": harness._percentile_nearest_rank(values, 95),
    }


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    """Mirror the harness JSON atomic-write durability for pre-serialized bytes."""
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open("wb") as stream:
            stream.write(content)
            stream.flush()
            try:
                os.fsync(stream.fileno())
            except OSError:
                pass
        harness.atomic_writer._atomic_replace(
            str(temporary_path), str(path)
        )
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _write_text_once(path: Path, content: str) -> None:
    """Atomically create a UTF-8 text artifact without replacing existing data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".%s-" % path.name,
        suffix=".tmp",
        dir=str(path.parent),
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(
            descriptor,
            "w",
            encoding="utf-8",
            newline="\n",
        ) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(str(temporary_path), str(path))
        except FileExistsError as exc:
            raise FileExistsError(
                "refusing to overwrite existing artifact: %s" % path
            ) from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _request_text(world_source: str, world_name: str) -> str:
    return json.dumps(
        {"world": world_source, "world_name": world_name},
        ensure_ascii=True,
        separators=(",", ":"),
    )


def _validated_response(completed: Any, world_name: str) -> Dict[str, Any]:
    if completed.returncode != 0:
        raise RuntimeError(
            "Firelight profile engine failed for %s (exit %d): %s" % (
                world_name,
                completed.returncode,
                completed.stderr[:500],
            )
        )
    try:
        response = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "Firelight profile engine returned invalid JSON for %s" % world_name
        ) from exc
    if (
        not isinstance(response, dict)
        or response.get("ok") is not True
        or response.get("phase") != "ready"
        or not isinstance(response.get("checkpoint"), dict)
    ):
        detail = response.get("error", "") if isinstance(response, dict) else ""
        raise RuntimeError(
            "Firelight profile engine returned an invalid response for %s: %s"
            % (world_name, detail)
        )
    return response


def _profile_process_call(
    world_source: str,
    world_name: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
    *,
    cached_request_text: str | None = None,
) -> Dict[str, Any]:
    process_started_ns = time.perf_counter_ns()
    sub_stages_ns: Dict[str, int] = {}
    if cached_request_text is None:
        encode_started_ns = time.perf_counter_ns()
        request_text = _request_text(world_source, world_name)
        sub_stages_ns["request_encode"] = (
            time.perf_counter_ns() - encode_started_ns
        )
    else:
        cache_started_ns = time.perf_counter_ns()
        request_text = cached_request_text
        sub_stages_ns["request_cache_lookup"] = (
            time.perf_counter_ns() - cache_started_ns
        )

    engine_started_ns = time.perf_counter_ns()
    try:
        completed = harness._run_engine(
            [str(engine_info["engine_path"])],
            output_root,
            input_text=request_text,
            timeout=90,
        )
    except harness.subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Firelight profile engine timed out for %s" % world_name
        ) from exc
    sub_stages_ns["engine_call"] = time.perf_counter_ns() - engine_started_ns

    decode_started_ns = time.perf_counter_ns()
    response = _validated_response(completed, world_name)
    sub_stages_ns["response_decode_validation"] = (
        time.perf_counter_ns() - decode_started_ns
    )
    total_ns = time.perf_counter_ns() - process_started_ns
    return {
        "total_ns": total_ns,
        "sub_stages_ns": sub_stages_ns,
        "response": response,
        "request_text": request_text,
        "response_stdout": completed.stdout,
    }


def _checkpoint_json_bytes(checkpoint: Mapping[str, Any], *, compact: bool) -> bytes:
    if not compact:
        return harness._json_bytes(checkpoint)
    return (
        json.dumps(
            checkpoint,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


def _profile_writeback(
    response: Mapping[str, Any],
    world_name: str,
    output_root: Path,
    *,
    compact_checkpoint: bool,
) -> Dict[str, Any]:
    writeback_started_ns = time.perf_counter_ns()
    sub_stages_ns: Dict[str, int] = {}

    tempdir_started_ns = time.perf_counter_ns()
    temporary_directory = tempfile.TemporaryDirectory(
        prefix=".firelight-stress-profile-writeback-",
        dir=str(output_root),
    )
    writeback_root = Path(temporary_directory.name)
    sub_stages_ns["tempdir_create"] = (
        time.perf_counter_ns() - tempdir_started_ns
    )

    checkpoint = response["checkpoint"]
    checkpoint_path = writeback_root / "canonical-checkpoint.json"
    checkpoint_started_ns = time.perf_counter_ns()
    checkpoint_bytes = _checkpoint_json_bytes(
        checkpoint, compact=compact_checkpoint
    )
    sub_stages_ns["checkpoint_json_serialization"] = (
        time.perf_counter_ns() - checkpoint_started_ns
    )

    try:
        atomic_write_started_ns = time.perf_counter_ns()
        _atomic_write_bytes(checkpoint_path, checkpoint_bytes)
        sub_stages_ns["checkpoint_atomic_write"] = (
            time.perf_counter_ns() - atomic_write_started_ns
        )

        document_payload = {
            "world_name": world_name,
            "phase": response["phase"],
            "revision": response.get("revision"),
            "checkpoint_path": checkpoint_path.name,
        }
        document_serialization_started_ns = time.perf_counter_ns()
        document_text = (
            json.dumps(
                document_payload,
                ensure_ascii=True,
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        sub_stages_ns["document_json_serialization"] = (
            time.perf_counter_ns() - document_serialization_started_ns
        )
        document_started_ns = time.perf_counter_ns()
        harness._write_text(writeback_root / "document.json", document_text)
        sub_stages_ns["document_json_write"] = (
            time.perf_counter_ns() - document_started_ns
        )
    finally:
        cleanup_started_ns = time.perf_counter_ns()
        temporary_directory.cleanup()
        sub_stages_ns["tempdir_cleanup"] = (
            time.perf_counter_ns() - cleanup_started_ns
        )

    total_ns = time.perf_counter_ns() - writeback_started_ns
    return {
        "total_ns": total_ns,
        "sub_stages_ns": sub_stages_ns,
        "checkpoint_json_bytes": checkpoint_bytes,
        "document_json_text": document_text,
    }


def _profile_iteration(
    engine_info: Mapping[str, Any],
    output_root: Path,
    world_name: str,
    *,
    cached_request_text: str | None = None,
    compact_checkpoint: bool = False,
) -> Dict[str, Any]:
    total_started_ns = time.perf_counter_ns()
    projection_started_ns = total_started_ns
    world_source = harness._stress_world_source()
    source_bytes = world_source.encode("utf-8")
    projection_ns = time.perf_counter_ns() - projection_started_ns
    process_result = _profile_process_call(
        world_source,
        world_name,
        engine_info,
        output_root,
        cached_request_text=cached_request_text,
    )
    writeback_result = _profile_writeback(
        process_result["response"],
        world_name,
        output_root,
        compact_checkpoint=compact_checkpoint,
    )
    total_ns = time.perf_counter_ns() - total_started_ns
    request_text = process_result.pop("request_text")
    response_stdout = process_result.pop("response_stdout")
    checkpoint_bytes = writeback_result.pop("checkpoint_json_bytes")
    document_text = writeback_result.pop("document_json_text")
    try:
        checkpoint_equivalent = (
            json.loads(checkpoint_bytes.decode("utf-8"))
            == process_result["response"]["checkpoint"]
        )
    except (UnicodeDecodeError, json.JSONDecodeError):
        checkpoint_equivalent = False
    if not checkpoint_equivalent:
        raise ValueError("checkpoint JSON variant changed semantic content")
    # ensure_ascii=True makes request JSON ASCII, so its character count is
    # also its exact UTF-8 byte count. Other payload sizes are measured after
    # the timed call to keep profiling overhead out of stage durations.
    process_result["request_size_bytes"] = len(request_text)
    process_result["response_size_bytes"] = len(response_stdout.encode("utf-8"))
    writeback_result["checkpoint_json_size_bytes"] = len(checkpoint_bytes)
    writeback_result["document_json_size_bytes"] = len(
        document_text.encode("utf-8")
    )
    writeback_result["checkpoint_semantically_equivalent"] = (
        checkpoint_equivalent
    )
    process_unaccounted_ns = process_result["total_ns"] - sum(
        process_result["sub_stages_ns"].values()
    )
    writeback_unaccounted_ns = writeback_result["total_ns"] - sum(
        writeback_result["sub_stages_ns"].values()
    )
    total_unaccounted_ns = total_ns - (
        projection_ns
        + process_result["total_ns"]
        + writeback_result["total_ns"]
    )
    reconciliation = {
        "process_call_unaccounted_ns": process_unaccounted_ns,
        "writeback_document_unaccounted_ns": writeback_unaccounted_ns,
        "total_unaccounted_ns": total_unaccounted_ns,
    }
    if any(
        value < 0 or value > TIMING_RECONCILIATION_TOLERANCE_NS
        for value in reconciliation.values()
    ):
        raise ValueError(
            "profile timing stages do not reconcile within %d ns: %s"
            % (TIMING_RECONCILIATION_TOLERANCE_NS, reconciliation)
        )
    return {
        "projection_ns": projection_ns,
        "process_call": process_result,
        "writeback_document": writeback_result,
        "total_ns": total_ns,
        "timing_reconciliation_ns": reconciliation,
        "world_source_size_utf8_bytes": len(source_bytes),
        "world_source_sha256": hashlib.sha256(source_bytes).hexdigest(),
    }


def _profile_stage(
    stage: str,
    total_values: Sequence[int],
    budget: Sequence[int],
    *,
    warmup_count: int,
    substage_samples: Sequence[Mapping[str, Any]] | None = None,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "sample_count": len(total_values),
        "warmup_count": warmup_count,
        "budget_ms_p50_p95": list(budget),
        "overall": harness._summarize_stage(stage, total_values, budget),
    }
    if substage_samples is not None:
        names = (
            tuple(substage_samples[0]["sub_stages_ns"])
            if substage_samples
            else ()
        )
        result["sub_stages"] = {
            name: _summary_ns([
                sample["sub_stages_ns"][name]
                for sample in substage_samples
            ])
            for name in names
        }
        result["samples_ns"] = list(substage_samples)
    return result


def _measurement_result(
    records: Sequence[Mapping[str, Any]],
    *,
    warmup_count: int,
    budget_ms_p50_p95: Mapping[str, Sequence[int]],
) -> Dict[str, Any]:
    process_samples = []
    writeback_samples = []
    full_samples = []
    for sample_index, record in enumerate(records, start=1):
        process = record["process_call"]
        writeback = record["writeback_document"]
        process_samples.append({
            "sample": sample_index,
            "total_ns": process["total_ns"],
            "sub_stages_ns": dict(process["sub_stages_ns"]),
            "unaccounted_ns": record["timing_reconciliation_ns"][
                "process_call_unaccounted_ns"
            ],
            "request_size_bytes": process["request_size_bytes"],
            "response_size_bytes": process["response_size_bytes"],
        })
        writeback_samples.append({
            "sample": sample_index,
            "total_ns": writeback["total_ns"],
            "sub_stages_ns": dict(writeback["sub_stages_ns"]),
            "unaccounted_ns": record["timing_reconciliation_ns"][
                "writeback_document_unaccounted_ns"
            ],
            "checkpoint_json_size_bytes": writeback[
                "checkpoint_json_size_bytes"
            ],
            "document_json_size_bytes": writeback["document_json_size_bytes"],
            "checkpoint_semantically_equivalent": writeback[
                "checkpoint_semantically_equivalent"
            ],
        })
        full_samples.append({
            "sample": sample_index,
            "projection_ns": record["projection_ns"],
            "process_call_ns": process["total_ns"],
            "writeback_document_ns": writeback["total_ns"],
            "total_ns": record["total_ns"],
            "unaccounted_ns": record["timing_reconciliation_ns"][
                "total_unaccounted_ns"
            ],
        })

    projection_values = [sample["projection_ns"] for sample in full_samples]
    process_values = [sample["total_ns"] for sample in process_samples]
    writeback_values = [sample["total_ns"] for sample in writeback_samples]
    total_values = [sample["total_ns"] for sample in full_samples]
    return {
        "sample_count": len(records),
        "warmup_count": warmup_count,
        "stages": {
            "projection": _profile_stage(
                "projection",
                projection_values,
                budget_ms_p50_p95["projection"],
                warmup_count=warmup_count,
            ),
            "process_call": _profile_stage(
                "process_call",
                process_values,
                budget_ms_p50_p95["process_call"],
                warmup_count=warmup_count,
                substage_samples=process_samples,
            ),
            "writeback_document": _profile_stage(
                "writeback_document",
                writeback_values,
                budget_ms_p50_p95["writeback_document"],
                warmup_count=warmup_count,
                substage_samples=writeback_samples,
            ),
            "total": _profile_stage(
                "total",
                total_values,
                budget_ms_p50_p95["total"],
                warmup_count=warmup_count,
            ),
        },
        "timing_reconciliation": {
            "within_tolerance": all(
                0 <= sample["unaccounted_ns"]
                <= TIMING_RECONCILIATION_TOLERANCE_NS
                for sample in full_samples
            ),
            "unaccounted_total_ns": _summary_ns([
                sample["unaccounted_ns"] for sample in full_samples
            ]),
            "unaccounted_process_call_ns": _summary_ns([
                sample["unaccounted_ns"] for sample in process_samples
            ]),
            "unaccounted_writeback_document_ns": _summary_ns([
                sample["unaccounted_ns"] for sample in writeback_samples
            ]),
        },
        "full_call_samples_ns": full_samples,
    }


def _copy_size_samples(measurement: Mapping[str, Any], key: str) -> List[int]:
    return [
        sample[key]
        for sample in measurement["stages"]["writeback_document"]["samples_ns"]
    ]


def _payload_size_summary(values: Sequence[int]) -> Dict[str, Any]:
    return _size_summary(values)


def _variant_effect(
    baseline: Mapping[str, Any],
    variant: Mapping[str, Any],
    stage: str,
) -> Dict[str, Any]:
    before = baseline["stages"][stage]["overall"]
    after = variant["stages"][stage]["overall"]
    return {
        "baseline_p50_ms": before["p50_ms"],
        "variant_p50_ms": after["p50_ms"],
        "p50_delta_ms": round(after["p50_ms"] - before["p50_ms"], 3),
        "baseline_p95_ms": before["p95_ms"],
        "variant_p95_ms": after["p95_ms"],
        "p95_delta_ms": round(after["p95_ms"] - before["p95_ms"], 3),
        "baseline_disposition": before["disposition"],
        "variant_disposition": after["disposition"],
    }


def _render_markdown(report: Mapping[str, Any]) -> str:
    baseline = report["measurements"]["baseline"]
    process_variant = report["measurements"]["process_call_variant"]
    writeback_variant = report["measurements"]["writeback_document_variant"]
    lines = [
        "# Firelight G1 stress-world profile",
        "",
        "- Run: `%s`" % report["run_id"],
        "- Frozen method: %d samples, %d warm-up samples"
        % (
            report["frozen_method"]["sample_count"],
            report["frozen_method"]["warmup_count"],
        ),
        "- Engine SHA-256: `%s`" % report["engine"]["sha256"],
        "- Request payload: %d bytes; response payload p50/p95: %d/%d bytes."
        % (
            report["payload_sizes_bytes"]["request_json"]["p50_bytes"],
            report["payload_sizes_bytes"]["response_stdout_baseline"][
                "p50_bytes"
            ],
            report["payload_sizes_bytes"]["response_stdout_baseline"][
                "p95_bytes"
            ],
        ),
        "- Projected source: %d bytes, SHA-256 `%s`"
        % (
            report["input"]["world_source_size_utf8_bytes"],
            report["input"]["world_source_sha256"],
        ),
        "- Host: %s; load average start/end: %s / %s"
        % (
            report["host"]["platform"],
            report["host"]["load_average_start"],
            report["host"]["load_average_end"],
        ),
        "- Frozen-budget assessment: baseline=%s, request-cache=%s, "
        "compact-checkpoint=%s."
        % (
            report["budget_assessment"]["baseline"],
            report["budget_assessment"]["process_call_variant"],
            report["budget_assessment"]["writeback_document_variant"],
        ),
        "",
        "## Baseline time breakdown",
        "",
        "| Stage | p50 / p95 ms | Budget disposition |",
        "| --- | ---: | --- |",
    ]
    for stage in ("projection", "process_call", "writeback_document", "total"):
        overall = baseline["stages"][stage]["overall"]
        lines.append(
            "| %s | %0.3f / %0.3f | %s |"
            % (
                stage,
                overall["p50_ms"],
                overall["p95_ms"],
                overall["disposition"],
            )
        )

    lines.extend([
        "",
        "Process-call sub-stages (p50 / p95 ms):",
        "",
    ])
    for name, summary in baseline["stages"]["process_call"][
        "sub_stages"
    ].items():
        lines.append(
            "- `%s`: %0.3f / %0.3f ms"
            % (name, summary["p50_ms"], summary["p95_ms"])
        )

    lines.extend([
        "",
        "Writeback/document sub-stages (p50 / p95 ms):",
        "",
    ])
    for name, summary in baseline["stages"]["writeback_document"][
        "sub_stages"
    ].items():
        lines.append(
            "- `%s`: %0.3f / %0.3f ms"
            % (name, summary["p50_ms"], summary["p95_ms"])
        )

    process_before = baseline["stages"]["process_call"]["overall"]
    process_after = process_variant["stages"]["process_call"]["overall"]
    writeback_before = baseline["stages"]["writeback_document"]["overall"]
    writeback_after = writeback_variant["stages"]["writeback_document"]["overall"]
    lines.extend([
        "",
        "## Proposed host-side variants",
        "",
        "- **Process call - %s:** %s"
        % (
            _PROCESS_VARIANT["id"],
            _PROCESS_VARIANT["description"],
        ),
        "  - Process p50/p95: %0.3f / %0.3f -> %0.3f / %0.3f ms."
        % (
            process_before["p50_ms"],
            process_before["p95_ms"],
            process_after["p50_ms"],
            process_after["p95_ms"],
        ),
        "  - Process disposition: %s -> %s; total: %s -> %s."
        % (
            process_before["disposition"],
            process_after["disposition"],
            baseline["stages"]["total"]["overall"]["disposition"],
            process_variant["stages"]["total"]["overall"]["disposition"],
        ),
        "  - Engine-call wall time uses the same pinned binary and remains "
        "unchanged by the request-cache candidate.",
        "  - One-time cache serialization: %d ns (%d ns amortized over %d "
        "frozen measured samples); process p50 delta: %0.3f ms."
        % (
            report["variants"]["process_call"][
                "request_precompute_ns"
            ],
            report["variants"]["process_call"][
                "request_precompute_amortized_ns_per_sample"
            ],
            report["frozen_method"]["sample_count"],
            report["variant_effects"]["process_call"]["p50_delta_ms"],
        ),
        "- **Writeback/document - %s:** %s"
        % (
            _WRITEBACK_VARIANT["id"],
            _WRITEBACK_VARIANT["description"],
        ),
        "  - Writeback p50/p95: %0.3f / %0.3f -> %0.3f / %0.3f ms."
        % (
            writeback_before["p50_ms"],
            writeback_before["p95_ms"],
            writeback_after["p50_ms"],
            writeback_after["p95_ms"],
        ),
        "  - Writeback disposition: %s -> %s; total: %s -> %s."
        % (
            writeback_before["disposition"],
            writeback_after["disposition"],
            baseline["stages"]["total"]["overall"]["disposition"],
            writeback_variant["stages"]["total"]["overall"]["disposition"],
        ),
        "  - Decision: REQUIRES OWNER DECISION. Compact JSON changes output "
        "bytes; atomic fsync-and-replace durability is retained.",
        "",
        "## Caveats",
        "",
        "- OpenSpec design/specs do not require byte-identical checkpoint JSON "
        "formatting. The harness currently emits indented, sorted JSON; the "
        "compact candidate is only a semantic-equivalence experiment.",
        "- Request caching is valid only for an unchanged world source and world "
        "name; a production cache would need an explicit content-based key.",
        "- The engine-call portion is unchanged by host request serialization "
        "and remains a latency floor.",
        "- Timing reconciliation requires total minus measured sub-stages to "
        "remain nonnegative and within %d ns for every sample."
        % report["timing_reconciliation_tolerance_ns"],
        "- These measurements do not change the ratified budgets or the main "
        "harness behavior.",
        "",
    ])
    return "\n".join(lines)


def _write_profile_outputs(output_root: Path, report: Mapping[str, Any]) -> None:
    harness._write_json_once(output_root / "profile-report.json", report)
    _write_text_once(
        output_root / "profile-report.md",
        _render_markdown(report),
    )


def _stage_verified_engine(
    engine_info: Mapping[str, Any], output_root: Path
) -> Tuple[tempfile.TemporaryDirectory[str], Dict[str, Any]]:
    """Copy the verified engine into the output workspace for _run_engine."""
    run_build = output_root / "build"
    run_build.mkdir(parents=True, exist_ok=True)
    temporary_directory = tempfile.TemporaryDirectory(
        prefix=".firelight-profile-engine-",
        dir=str(run_build),
    )
    staged_root = Path(temporary_directory.name)
    staged_build = staged_root / "build"
    staged_release = staged_root / "release"
    staged_build.mkdir()
    staged_release.mkdir()

    source_engine = Path(engine_info["engine_path"])
    source_build = source_engine.parent
    source_root = Path(engine_info["build_root"])
    staged_engine = staged_build / engine_info["engine_name"]
    shutil.copy2(source_engine, staged_engine)
    shutil.copy2(source_build / "build-record.json", staged_build / "build-record.json")
    shutil.copy2(
        source_root / "release" / "SHA256SUMS",
        staged_release / "SHA256SUMS",
    )
    try:
        staged_info = dict(engine_info)
        staged_info["engine_path"] = harness._validated_engine_path(
            staged_engine, output_root
        )
        return temporary_directory, staged_info
    except BaseException:
        temporary_directory.cleanup()
        if run_build.is_dir() and not any(run_build.iterdir()):
            run_build.rmdir()
        raise


def _profile_out_dir(value: str | Path, run_root: Path) -> Path:
    output_root = harness._run_directory(value)
    if output_root.exists() or output_root.is_symlink():
        raise FileExistsError("refusing to use existing profile output directory")
    try:
        output_root.relative_to(run_root)
    except ValueError:
        return output_root
    raise ValueError("profile output directory must not be inside the corpus run")


def profile_stress_world(
    run_dir: str | Path,
    engine: str | Path,
    out_dir: str | Path,
    *,
    allow_load: bool = False,
) -> Dict[str, Any]:
    """Profile the frozen stress world in a new output directory only."""
    load_average_start = _load_average()
    if load_average_start[0] > LOAD_AVERAGE_LIMIT and not allow_load:
        raise ValueError(
            "host load average %.2f exceeds %.1f; pass --allow-load to proceed"
            % (load_average_start[0], LOAD_AVERAGE_LIMIT)
        )

    run_root = harness._run_directory(run_dir)
    output_root = _profile_out_dir(out_dir, run_root)
    # The corpus already has its original G1 measurement. Verify it without
    # using the one-shot measurement gate, which correctly rejects reruns.
    manifest = harness.verify_corpus(run_root)
    if (
        manifest.get("measurement_status") not in ("COMPLETE", "BUDGET_MISS")
        or not isinstance(manifest.get("measurement_report"), str)
    ):
        raise ValueError(
            "stress profiling requires a verified original corpus measurement"
        )
    frozen_method = harness._verify_frozen_method(run_root, manifest)
    if frozen_method is None:
        raise ValueError("stress profiling requires a verified frozen method")
    budget_ms_p50_p95 = {
        stage: frozen_method["budget_ms_p50_p95"][stage]
        for stage in _MEASURED_STAGES
    }

    engine_info = harness._verified_engine(engine)
    world_name = manifest["stress_world"]["world_source"]
    world_path = harness._manifest_path(run_root, world_name)
    recorded_world = world_path.read_text(encoding="utf-8")
    if harness._count_items(recorded_world) != harness.STRESS_ITEM_COUNT:
        raise ValueError("stress profile input is not the 10000-item world")
    projected_world = harness._stress_world_source()
    if projected_world != recorded_world:
        raise ValueError("stress profile projection differs from the corpus world")
    source_bytes = recorded_world.encode("utf-8")
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()

    sample_count = frozen_method["sample_count"]
    warmup_count = frozen_method["warmup_count"]
    precompute_started_ns = time.perf_counter_ns()
    cached_request_text = _request_text(projected_world, world_name)
    request_precompute_ns = time.perf_counter_ns() - precompute_started_ns
    expected_request = {"world": projected_world, "world_name": world_name}
    if json.loads(cached_request_text) != expected_request:
        raise ValueError("cached stress request changed semantic content")

    output_root.parent.mkdir(parents=True, exist_ok=True)
    output_root.mkdir()
    engine_temp, staged_engine_info = _stage_verified_engine(
        engine_info, output_root
    )
    baseline_records = []
    process_variant_records = []
    writeback_variant_records = []
    try:
        total_iterations = sample_count + warmup_count
        for iteration in range(total_iterations):
            baseline = _profile_iteration(
                staged_engine_info, output_root, world_name
            )
            process_variant = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                cached_request_text=cached_request_text,
            )
            writeback_variant = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                compact_checkpoint=True,
            )
            if (
                baseline["process_call"]["response"]
                != process_variant["process_call"]["response"]
                or baseline["process_call"]["response"]
                != writeback_variant["process_call"]["response"]
            ):
                raise ValueError(
                    "paired engine responses differ; variant equivalence is unverified"
                )
            for observation in (baseline, process_variant, writeback_variant):
                if (
                    observation["world_source_size_utf8_bytes"]
                    != len(source_bytes)
                    or observation["world_source_sha256"] != source_sha256
                ):
                    raise ValueError(
                        "stress-world source changed during profile sampling"
                    )
            if iteration >= warmup_count:
                baseline_records.append(baseline)
                process_variant_records.append(process_variant)
                writeback_variant_records.append(writeback_variant)
    finally:
        engine_temp.cleanup()
        build_root = output_root / "build"
        if build_root.is_dir() and not any(build_root.iterdir()):
            build_root.rmdir()

    load_average_end = _load_average()
    baseline_measurement = _measurement_result(
        baseline_records,
        warmup_count=warmup_count,
        budget_ms_p50_p95=budget_ms_p50_p95,
    )
    process_variant_measurement = _measurement_result(
        process_variant_records,
        warmup_count=warmup_count,
        budget_ms_p50_p95=budget_ms_p50_p95,
    )
    writeback_variant_measurement = _measurement_result(
        writeback_variant_records,
        warmup_count=warmup_count,
        budget_ms_p50_p95=budget_ms_p50_p95,
    )
    baseline_writeback_sizes = _copy_size_samples(
        baseline_measurement, "checkpoint_json_size_bytes"
    )
    compact_writeback_sizes = _copy_size_samples(
        writeback_variant_measurement, "checkpoint_json_size_bytes"
    )

    report = {
        "schema_version": 1,
        "profile_kind": "firelight-g1-stress-world-profile",
        "run_id": manifest["run_id"],
        "frozen_method": {
            "path": manifest["frozen_method"]["path"],
            "sha256": manifest["frozen_method"]["sha256"],
            "method_sha256": frozen_method["method_sha256"],
            "sample_count": sample_count,
            "warmup_count": warmup_count,
            "percentile_method": frozen_method["percentile_method"],
            "budget_ms_p50_p95": frozen_method["budget_ms_p50_p95"],
        },
        "host": {
            "platform": harness._host_platform(),
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "load_average_start": load_average_start,
            "load_average_end": load_average_end,
            "allow_load": allow_load,
            "load_guard_overridden": (
                allow_load and load_average_start[0] > LOAD_AVERAGE_LIMIT
            ),
        },
        "engine": {
            "name": engine_info["engine_name"],
            "path": Path(engine_info["engine_path"]).relative_to(
                harness.PROJECT_ROOT
            ).as_posix(),
            "sha256": engine_info["engine_sha256"],
            "release_sha256sums_sha256": engine_info[
                "release_sha256sums_sha256"
            ],
            "source_commit": engine_info["source_commit"],
            "platform": engine_info["platform"],
        },
        "input": {
            "world_source": world_name,
            "world_source_sha256": source_sha256,
            "world_source_size_utf8_bytes": len(source_bytes),
            "item_count": harness.STRESS_ITEM_COUNT,
        },
        "source_measurement": {
            "status": manifest.get("measurement_status"),
            "report_path": manifest.get("measurement_report"),
            "report_sha256": manifest.get("artifact_sha256", {}).get(
                manifest.get("measurement_report")
            ),
        },
        "timing_reconciliation_tolerance_ns": (
            TIMING_RECONCILIATION_TOLERANCE_NS
        ),
        "timing_reconciliation": {
            "within_tolerance": all(
                measurement["timing_reconciliation"]["within_tolerance"]
                for measurement in (
                    baseline_measurement,
                    process_variant_measurement,
                    writeback_variant_measurement,
                )
            ),
            "tolerance_ns": TIMING_RECONCILIATION_TOLERANCE_NS,
            "measurements": {
                "baseline": baseline_measurement["timing_reconciliation"],
                "process_call_variant": process_variant_measurement[
                    "timing_reconciliation"
                ],
                "writeback_document_variant": writeback_variant_measurement[
                    "timing_reconciliation"
                ],
            },
        },
        "measurements": {
            "baseline": baseline_measurement,
            "process_call_variant": process_variant_measurement,
            "writeback_document_variant": writeback_variant_measurement,
        },
        "budget_assessment": {
            name: (
                "WITHIN_BUDGET"
                if all(
                    measurement["stages"][stage]["overall"]["within_budget"]
                    for stage in _MEASURED_STAGES
                )
                else "BUDGET_MISS"
            )
            for name, measurement in (
                ("baseline", baseline_measurement),
                ("process_call_variant", process_variant_measurement),
                ("writeback_document_variant", writeback_variant_measurement),
            )
        },
        "variants": {
            "process_call": {
                **_PROCESS_VARIANT,
                "decision": "CANDIDATE",
                "engine_call_unchanged": True,
                "request_precompute_ns": request_precompute_ns,
                "request_precompute_amortized_ns_per_sample": (
                    request_precompute_ns // sample_count
                ),
                "measurement": "process_call_variant",
            },
            "writeback_document": {
                **_WRITEBACK_VARIANT,
                "measurement": "writeback_document_variant",
                "atomic_durability_preserved": True,
                "canonical_format_requirement": (
                    "OpenSpec design/specs do not require byte-identical "
                    "checkpoint JSON formatting."
                ),
            },
        },
        "variant_effects": {
            "process_call": {
                **_variant_effect(
                    baseline_measurement,
                    process_variant_measurement,
                    "process_call",
                ),
                "total": _variant_effect(
                    baseline_measurement,
                    process_variant_measurement,
                    "total",
                ),
            },
            "writeback_document": {
                **_variant_effect(
                    baseline_measurement,
                    writeback_variant_measurement,
                    "writeback_document",
                ),
                "total": _variant_effect(
                    baseline_measurement,
                    writeback_variant_measurement,
                    "total",
                ),
            },
        },
        "payload_sizes_bytes": {
            "request_json": _payload_size_summary([
                sample["request_size_bytes"]
                for sample in baseline_measurement["stages"]["process_call"][
                    "samples_ns"
                ]
            ]),
            "response_stdout_baseline": _payload_size_summary([
                sample["response_size_bytes"]
                for sample in baseline_measurement["stages"]["process_call"][
                    "samples_ns"
                ]
            ]),
            "response_stdout_process_variant": _payload_size_summary([
                sample["response_size_bytes"]
                for sample in process_variant_measurement["stages"][
                    "process_call"
                ]["samples_ns"]
            ]),
            "checkpoint_json_pretty": _payload_size_summary(
                baseline_writeback_sizes
            ),
            "checkpoint_json_compact": _payload_size_summary(
                compact_writeback_sizes
            ),
            "document_json": _payload_size_summary([
                sample["document_json_size_bytes"]
                for sample in baseline_measurement["stages"][
                    "writeback_document"
                ]["samples_ns"]
            ]),
        },
        "equivalence_checks": {
            "cached_request_json_value": True,
            "paired_engine_responses_equal": True,
            "compact_checkpoint_json_value": all(
                sample["checkpoint_semantically_equivalent"]
                for sample in writeback_variant_measurement["stages"][
                    "writeback_document"
                ]["samples_ns"]
            ),
        },
    }
    _write_profile_outputs(output_root, report)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Profile Firelight G1 stress-world host stages"
    )
    parser.add_argument(
        "--run-dir",
        required=True,
        help="read-only frozen corpus under tmp/firelight-g1-offline-spike/",
    )
    parser.add_argument(
        "--engine",
        required=True,
        help="checksum-verified local Firelight apply build",
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="new project-local output directory under tmp/firelight-g1-offline-spike/",
    )
    parser.add_argument(
        "--allow-load",
        action="store_true",
        help="allow profiling when the starting 1-minute load average exceeds 3",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = profile_stress_world(
            args.run_dir,
            args.engine,
            args.out_dir,
            allow_load=args.allow_load,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print("[FAIL] %s" % exc, file=sys.stderr)
        return 1
    print(
        "[PROFILE] stress world samples=%d warmup=%d report=%s"
        % (
            report["frozen_method"]["sample_count"],
            report["frozen_method"]["warmup_count"],
            Path(args.out_dir) / "profile-report.json",
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
