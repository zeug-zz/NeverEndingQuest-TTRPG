# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
#
# Architecture:
# - Profile only the disposable stress-world path from a verified G1 corpus.
# - Execute through the harness's verified engine runner without touching the corpus.
# - Compare host-only process variants and a byte-identical atomic checkpoint write.

"""Profile Firelight G1 stress-world host stages without mutating the corpus."""

from __future__ import annotations

import argparse
import builtins
import hashlib
import inspect
import io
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
_RESPONSE_DECODE_VARIANT = {
    "id": "json-loads-utf8-bytes",
    "description": (
        "Re-encode the harness text stdout as UTF-8 bytes and pass those bytes "
        "to json.loads, retaining the same response checks."
    ),
    "selection_rationale": (
        "The prior real profile measured 4.114 ms p50 response decode for a "
        "1,330,835-byte p50 stdout payload."
    ),
}
_WRITEBACK_VARIANT = {
    "id": "pre-serialized-byte-identical-checkpoint-json",
    "description": (
        "Serialize the checkpoint once with json.dumps and write the exact "
        "same indented, sorted JSON bytes through atomic fsync-and-replace."
    ),
    "decision": "CANDIDATE",
    "bytes_identical_to_harness_write_json": True,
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


def _atomic_write_bytes(
    path: Path,
    content: bytes,
    stage_timings_ns: Dict[str, int] | None = None,
) -> None:
    """Mirror the harness JSON atomic-write durability for pre-serialized bytes."""
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open("wb") as stream:
            write_started_ns = time.perf_counter_ns()
            stream.write(content)
            if stage_timings_ns is not None:
                stage_timings_ns["checkpoint_bytes_write"] = (
                    time.perf_counter_ns() - write_started_ns
                )
            flush_started_ns = time.perf_counter_ns()
            stream.flush()
            if stage_timings_ns is not None:
                stage_timings_ns["checkpoint_flush"] = (
                    time.perf_counter_ns() - flush_started_ns
                )
            fsync_started_ns = time.perf_counter_ns()
            try:
                os.fsync(stream.fileno())
            except Exception:
                pass
            if stage_timings_ns is not None:
                stage_timings_ns["checkpoint_fsync"] = (
                    time.perf_counter_ns() - fsync_started_ns
                )
        replace_started_ns = time.perf_counter_ns()
        harness.atomic_writer._atomic_replace(str(temporary_path), str(path))
        if stage_timings_ns is not None:
            stage_timings_ns["checkpoint_atomic_replace"] = (
                time.perf_counter_ns() - replace_started_ns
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


def _validated_response(
    completed: Any,
    world_name: str,
    *,
    response_payload: str | bytes | None = None,
) -> Dict[str, Any]:
    if completed.returncode != 0:
        raise RuntimeError(
            "Firelight profile engine failed for %s (exit %d): %s" % (
                world_name,
                completed.returncode,
                completed.stderr[:500],
            )
        )
    try:
        response = json.loads(
            completed.stdout if response_payload is None else response_payload
        )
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
    decode_response_as_bytes: bool = False,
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

    response_payload = completed.stdout
    if decode_response_as_bytes:
        encode_started_ns = time.perf_counter_ns()
        response_payload = completed.stdout.encode("utf-8")
        sub_stages_ns["response_bytes_encode"] = (
            time.perf_counter_ns() - encode_started_ns
        )
    decode_started_ns = time.perf_counter_ns()
    response = _validated_response(
        completed,
        world_name,
        response_payload=response_payload,
    )
    sub_stages_ns["response_decode_validation"] = (
        time.perf_counter_ns() - decode_started_ns
    )
    total_ns = time.perf_counter_ns() - process_started_ns
    response_hash_started_ns = time.perf_counter_ns()
    response_stdout_sha256 = hashlib.sha256(
        completed.stdout.encode("utf-8")
    ).hexdigest()
    response_hash_ns = time.perf_counter_ns() - response_hash_started_ns
    return {
        "total_ns": total_ns,
        "sub_stages_ns": sub_stages_ns,
        "diagnostic_ns": {
            "response_stdout_sha256": response_hash_ns,
        },
        "response": response,
        "request_text": request_text,
        "response_stdout": completed.stdout,
        "response_stdout_sha256": response_stdout_sha256,
    }


def _checkpoint_json_bytes(checkpoint: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(
            checkpoint,
            indent=2,
            ensure_ascii=True,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


class _TimedTextStream:
    """Delegate a text stream while timing only its explicit flush call."""

    def __init__(self, stream: Any, timings_ns: Dict[str, int]) -> None:
        self._stream = stream
        self._timings_ns = timings_ns
        self.write = stream.write
        self.fileno = stream.fileno

    def __enter__(self) -> "_TimedTextStream":
        self._stream.__enter__()
        return self

    def __exit__(self, *args: Any) -> Any:
        return self._stream.__exit__(*args)

    def flush(self) -> Any:
        started_ns = time.perf_counter_ns()
        try:
            return self._stream.flush()
        finally:
            self._timings_ns["checkpoint_flush"] = (
                self._timings_ns.get("checkpoint_flush", 0)
                + time.perf_counter_ns()
                - started_ns
            )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


class _ModuleProxy:
    """Delegate module attributes while replacing selected operations."""

    def __init__(self, module: Any, **overrides: Any) -> None:
        self._module = module
        self._overrides = overrides

    def __getattr__(self, name: str) -> Any:
        if name in self._overrides:
            return self._overrides[name]
        return getattr(self._module, name)


def _profile_harness_json_write(
    path: Path,
    payload: Mapping[str, Any],
) -> Tuple[int, Dict[str, int]]:
    """Time the real harness _write_json path and its major internal stages."""
    timings_ns: Dict[str, int] = {
        "checkpoint_json_dump_file": 0,
        "checkpoint_flush": 0,
        "checkpoint_fsync": 0,
        "checkpoint_atomic_replace": 0,
    }
    writer = harness.atomic_writer
    # TABLETOP MODE: unwrap the after_move.guarded decorator to reach write_json's real module globals.
    writer_globals = inspect.unwrap(writer.write_json.__func__).__globals__
    original_json = writer_globals["json"]
    original_os = writer_globals["os"]
    original_open_existed = "open" in writer_globals
    original_open = writer_globals.get("open")
    previous_replace_existed = "_atomic_replace" in vars(writer)
    previous_replace = vars(writer).get("_atomic_replace")

    def timed_dump(*args: Any, **kwargs: Any) -> Any:
        started_ns = time.perf_counter_ns()
        try:
            return original_json.dump(*args, **kwargs)
        finally:
            timings_ns["checkpoint_json_dump_file"] += (
                time.perf_counter_ns() - started_ns
            )

    def timed_fsync(descriptor: int) -> Any:
        started_ns = time.perf_counter_ns()
        try:
            return original_os.fsync(descriptor)
        finally:
            timings_ns["checkpoint_fsync"] += (
                time.perf_counter_ns() - started_ns
            )

    def timed_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        stream = builtins.open(file, *args, **kwargs)
        if os.fspath(file) == str(path) + ".tmp":
            return _TimedTextStream(stream, timings_ns)
        return stream

    def timed_replace(*args: Any, **kwargs: Any) -> Any:
        started_ns = time.perf_counter_ns()
        try:
            return previous_replace_fn(*args, **kwargs)
        finally:
            timings_ns["checkpoint_atomic_replace"] += (
                time.perf_counter_ns() - started_ns
            )

    previous_replace_fn = writer._atomic_replace
    writer_globals["json"] = _ModuleProxy(original_json, dump=timed_dump)
    writer_globals["os"] = _ModuleProxy(original_os, fsync=timed_fsync)
    writer_globals["open"] = timed_open
    writer._atomic_replace = timed_replace
    write_started_ns = time.perf_counter_ns()
    try:
        harness._write_json(path, payload)
    finally:
        write_total_ns = time.perf_counter_ns() - write_started_ns
        if original_open_existed:
            writer_globals["open"] = original_open
        else:
            writer_globals.pop("open", None)
        writer_globals["json"] = original_json
        writer_globals["os"] = original_os
        if previous_replace_existed:
            writer._atomic_replace = previous_replace
        else:
            del writer._atomic_replace

    measured_ns = sum(timings_ns.values())
    if measured_ns > write_total_ns:
        raise ValueError(
            "instrumented JSON write stages exceed _write_json duration"
        )
    timings_ns["checkpoint_writer_other"] = write_total_ns - measured_ns
    return write_total_ns, timings_ns


def _time_json_dump_to_stringio(payload: Mapping[str, Any]) -> int:
    """Measure json.dump streaming encode+write without a filesystem sink."""
    sink = io.StringIO()
    started_ns = time.perf_counter_ns()
    json.dump(
        payload,
        sink,
        ensure_ascii=True,
        indent=2,
        sort_keys=True,
    )
    return time.perf_counter_ns() - started_ns


def _profile_writeback(
    response: Mapping[str, Any],
    world_name: str,
    output_root: Path,
    *,
    pre_serialize_checkpoint: bool,
    collect_dump_diagnostic: bool,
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

    measurement_overhead_ns = 0
    try:
        if pre_serialize_checkpoint:
            checkpoint_started_ns = time.perf_counter_ns()
            checkpoint_bytes = _checkpoint_json_bytes(checkpoint)
            sub_stages_ns["checkpoint_json_serialization"] = (
                time.perf_counter_ns() - checkpoint_started_ns
            )
            atomic_write_started_ns = time.perf_counter_ns()
            _atomic_write_bytes(
                checkpoint_path,
                checkpoint_bytes,
                stage_timings_ns=sub_stages_ns,
            )
            atomic_write_total_ns = time.perf_counter_ns() - atomic_write_started_ns
            byte_write_stages_ns = sum(sub_stages_ns[name] for name in (
                "checkpoint_bytes_write",
                "checkpoint_flush",
                "checkpoint_fsync",
                "checkpoint_atomic_replace",
            ))
            if byte_write_stages_ns > atomic_write_total_ns:
                raise ValueError(
                    "instrumented byte-write stages exceed atomic write duration"
                )
            sub_stages_ns["checkpoint_atomic_writer_other"] = (
                atomic_write_total_ns - byte_write_stages_ns
            )
        else:
            _, writer_stages_ns = _profile_harness_json_write(
                checkpoint_path,
                checkpoint,
            )
            sub_stages_ns.update(writer_stages_ns)
            measurement_overhead_started_ns = time.perf_counter_ns()
            checkpoint_bytes = checkpoint_path.read_bytes()
            checkpoint_json_sha256 = hashlib.sha256(checkpoint_bytes).hexdigest()
            measurement_overhead_ns = (
                time.perf_counter_ns() - measurement_overhead_started_ns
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

    raw_total_ns = time.perf_counter_ns() - writeback_started_ns
    total_ns = raw_total_ns - measurement_overhead_ns
    if pre_serialize_checkpoint:
        measurement_overhead_started_ns = time.perf_counter_ns()
        checkpoint_json_sha256 = hashlib.sha256(checkpoint_bytes).hexdigest()
        measurement_overhead_ns = (
            time.perf_counter_ns() - measurement_overhead_started_ns
        )
    stringio_dump_ns = (
        _time_json_dump_to_stringio(checkpoint)
        if collect_dump_diagnostic
        else None
    )
    return {
        "total_ns": total_ns,
        "sub_stages_ns": sub_stages_ns,
        "checkpoint_json_bytes": checkpoint_bytes,
        "checkpoint_json_sha256": checkpoint_json_sha256,
        "document_json_text": document_text,
        "diagnostic_ns": {
            "checkpoint_json_dump_measurement_overhead": measurement_overhead_ns,
            **(
                {"checkpoint_json_dump_stringio": stringio_dump_ns}
                if stringio_dump_ns is not None
                else {}
            ),
        },
    }


def _profile_iteration(
    engine_info: Mapping[str, Any],
    output_root: Path,
    world_name: str,
    *,
    cached_request_text: str | None = None,
    decode_response_as_bytes: bool = False,
    pre_serialize_checkpoint: bool = False,
    collect_dump_diagnostic: bool = False,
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
        decode_response_as_bytes=decode_response_as_bytes,
    )
    writeback_result = _profile_writeback(
        process_result["response"],
        world_name,
        output_root,
        pre_serialize_checkpoint=pre_serialize_checkpoint,
        collect_dump_diagnostic=collect_dump_diagnostic,
    )
    total_ns = time.perf_counter_ns() - total_started_ns
    total_ns -= sum(process_result["diagnostic_ns"].values())
    total_ns -= sum(writeback_result["diagnostic_ns"].values())
    request_text = process_result.pop("request_text")
    response_stdout = process_result.pop("response_stdout")
    response_stdout_sha256 = process_result.pop("response_stdout_sha256")
    checkpoint_bytes = writeback_result.pop("checkpoint_json_bytes")
    checkpoint_json_sha256 = writeback_result["checkpoint_json_sha256"]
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
    process_result["response_stdout_sha256"] = response_stdout_sha256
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
        "checkpoint_json_sha256": checkpoint_json_sha256,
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
            "diagnostic_ns": dict(process["diagnostic_ns"]),
            "unaccounted_ns": record["timing_reconciliation_ns"][
                "process_call_unaccounted_ns"
            ],
            "request_size_bytes": process["request_size_bytes"],
            "response_size_bytes": process["response_size_bytes"],
            "response_stdout_sha256": process["response_stdout_sha256"],
        })
        writeback_samples.append({
            "sample": sample_index,
            "total_ns": writeback["total_ns"],
            "sub_stages_ns": dict(writeback["sub_stages_ns"]),
            "diagnostic_ns": dict(writeback["diagnostic_ns"]),
            "unaccounted_ns": record["timing_reconciliation_ns"][
                "writeback_document_unaccounted_ns"
            ],
            "checkpoint_json_size_bytes": writeback[
                "checkpoint_json_size_bytes"
            ],
            "checkpoint_json_sha256": writeback["checkpoint_json_sha256"],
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
    json_dump_stringio_values = [
        sample["diagnostic_ns"].get("checkpoint_json_dump_stringio", 0)
        for sample in writeback_samples
    ]
    file_dump_delta_values = [
        sample["sub_stages_ns"].get("checkpoint_json_dump_file")
        for sample in writeback_samples
    ]
    diagnostic_stages: Dict[str, Any] = {
        "response_stdout_sha256_measurement_overhead": _summary_ns([
            sample["diagnostic_ns"]["response_stdout_sha256"]
            for sample in process_samples
        ]),
        "checkpoint_json_hash_measurement_overhead": _summary_ns([
            sample["diagnostic_ns"][
                "checkpoint_json_dump_measurement_overhead"
            ]
            for sample in writeback_samples
        ]),
    }
    if any(value > 0 for value in json_dump_stringio_values):
        diagnostic_stages["checkpoint_json_dump_stringio"] = _summary_ns(
            json_dump_stringio_values
        )
        if all(value is not None for value in file_dump_delta_values):
            diagnostic_stages[
                "checkpoint_json_dump_file_minus_stringio_p50_ns"
            ] = harness._percentile_nearest_rank(
                [
                    file_dump_ns
                    - sample["diagnostic_ns"][
                        "checkpoint_json_dump_stringio"
                    ]
                    for sample, file_dump_ns in zip(
                        writeback_samples, file_dump_delta_values
                    )
                ],
                50,
            )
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
        "diagnostic_stages": diagnostic_stages,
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


def _official_writeback_p50(
    run_root: Path,
    manifest: Mapping[str, Any],
) -> Dict[str, Any]:
    report_value = manifest.get("measurement_report")
    report_path = harness._manifest_path(run_root, report_value)
    official_report = harness._read_json(report_path)
    if (
        official_report.get("run_id") != manifest.get("run_id")
        or official_report.get("status") != manifest.get("measurement_status")
    ):
        raise ValueError("official measurement report does not match its corpus")
    stress_worlds = [
        world
        for world in official_report.get("worlds", [])
        if isinstance(world, dict) and world.get("shape") == "stress-10000"
    ]
    if len(stress_worlds) != 1:
        raise ValueError(
            "official measurement report must contain one stress-10000 world"
        )
    latency = stress_worlds[0].get("latency_ms", {})
    writeback = latency.get("writeback_document", {})
    p50_ns = writeback.get("p50_ns")
    if type(p50_ns) is not int or p50_ns <= 0:
        raise ValueError(
            "official stress-10000 writeback p50_ns is missing or invalid"
        )
    return {
        "report_path": report_value,
        "report_sha256": manifest.get("artifact_sha256", {}).get(report_value),
        "p50_ns": p50_ns,
        "p50_ms": writeback.get("p50_ms", round(p50_ns / 1_000_000.0, 3)),
        "sample_count": writeback.get("sample_count"),
        "status": official_report.get("status"),
    }


def _fidelity_assessment(
    profiler_p50_ns: int,
    official: Mapping[str, Any],
    *,
    tolerance_percent: float = 25.0,
) -> Dict[str, Any]:
    official_p50_ns = official["p50_ns"]
    difference_percent = (
        abs(profiler_p50_ns - official_p50_ns) * 100.0 / official_p50_ns
    )
    within_tolerance = difference_percent <= tolerance_percent
    return {
        "assertion": (
            "baseline writeback_document p50 is within 25 percent of the "
            "official stress-10000 measurement"
        ),
        "official_measurement_report": official["report_path"],
        "official_report_sha256": official["report_sha256"],
        "official_writeback_document_p50_ns": official_p50_ns,
        "official_writeback_document_p50_ms": official["p50_ms"],
        "profiler_baseline_writeback_document_p50_ns": profiler_p50_ns,
        "profiler_baseline_writeback_document_p50_ms": round(
            profiler_p50_ns / 1_000_000.0, 3
        ),
        "absolute_difference_percent": round(difference_percent, 3),
        "tolerance_percent": tolerance_percent,
        "within_tolerance": within_tolerance,
        "status": "PASS" if within_tolerance else "FAIL",
    }


def _render_markdown(report: Mapping[str, Any]) -> str:
    baseline = report["measurements"]["baseline"]
    process_variant = report["measurements"]["process_call_variant"]
    decode_variant = report["measurements"]["response_decode_variant"]
    writeback_variant = report["measurements"]["writeback_document_variant"]
    fidelity = report["fidelity_vs_official_measurement"]
    engine_floor = report["process_call_engine_floor"]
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
        "bytes-decode=%s, byte-identical-checkpoint=%s."
        % (
            report["budget_assessment"]["baseline"],
            report["budget_assessment"]["process_call_variant"],
            report["budget_assessment"]["response_decode_variant"],
            report["budget_assessment"]["writeback_document_variant"],
        ),
        "- Official-measurement fidelity: **%s** (%0.3f ms profiler vs "
        "%0.3f ms official; tolerance %0.1f%%)."
        % (
            fidelity["status"],
            fidelity["profiler_baseline_writeback_document_p50_ms"],
            fidelity["official_writeback_document_p50_ms"],
            fidelity["tolerance_percent"],
        ),
        "",
        "## Official writeback fidelity",
        "",
        "- `%s`: %0.3f ms (p50_ns=%d)."
        % (
            fidelity["official_measurement_report"],
            fidelity["official_writeback_document_p50_ms"],
            fidelity["official_writeback_document_p50_ns"],
        ),
        "- Profiler baseline writeback_document p50: %0.3f ms (p50_ns=%d)."
        % (
            fidelity["profiler_baseline_writeback_document_p50_ms"],
            fidelity["profiler_baseline_writeback_document_p50_ns"],
        ),
        "- Difference: %0.3f%%; required maximum: %0.1f%%; result: **%s**."
        % (
            fidelity["absolute_difference_percent"],
            fidelity["tolerance_percent"],
            fidelity["status"],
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

    dump_stringio = baseline["diagnostic_stages"][
        "checkpoint_json_dump_stringio"
    ]
    dump_file = baseline["stages"]["writeback_document"]["sub_stages"][
        "checkpoint_json_dump_file"
    ]
    dump_file_delta_ns = baseline["diagnostic_stages"].get(
        "checkpoint_json_dump_file_minus_stringio_p50_ns"
    )
    lines.extend([
        "- `json.dump` to io.StringIO, outside the measured writeback interval: "
        "%0.3f / %0.3f ms; actual-file json.dump: %0.3f / %0.3f ms."
        % (
            dump_stringio["p50_ms"],
            dump_stringio["p95_ms"],
            dump_file["p50_ms"],
            dump_file["p95_ms"],
        ),
        "- Actual-file minus StringIO json.dump p50: %s ms (diagnostic only)."
        % (
            "n/a"
            if dump_file_delta_ns is None
            else "%0.3f" % (dump_file_delta_ns / 1_000_000.0)
        ),
        "",
        "## Process-call floor",
        "",
        "- Pinned engine_call p50: %0.3f ms; process p50 budget: %0.3f ms; "
        "remaining host-side headroom at that floor: %0.3f ms."
        % (
            engine_floor["engine_call_p50_ms"],
            engine_floor["process_call_p50_budget_ms"],
            engine_floor["remaining_budget_headroom_ms"],
        ),
        "- Engine_call is an unchangeable floor for host-side variants; process "
        "p50 cannot be lower than this engine p50. Response decode p50 is "
        "%0.3f ms for %d-byte p50 stdout."
        % (
            baseline["stages"]["process_call"]["sub_stages"][
                "response_decode_validation"
            ]["p50_ms"],
            report["payload_sizes_bytes"]["response_stdout_baseline"][
                "p50_bytes"
            ],
        ),
        "",
    ])

    process_before = baseline["stages"]["process_call"]["overall"]
    process_after = process_variant["stages"]["process_call"]["overall"]
    decode_after = decode_variant["stages"]["process_call"]["overall"]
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
        "- **Response decode - %s:** %s"
        % (
            _RESPONSE_DECODE_VARIANT["id"],
            _RESPONSE_DECODE_VARIANT["description"],
        ),
        "  - Process p50/p95: %0.3f / %0.3f -> %0.3f / %0.3f ms; "
        "p50 delta: %0.3f ms."
        % (
            process_before["p50_ms"],
            process_before["p95_ms"],
            decode_after["p50_ms"],
            decode_after["p95_ms"],
            report["variant_effects"]["response_decode"]["p50_delta_ms"],
        ),
        "  - Engine request and raw stdout SHA-256 match baseline; the same "
        "response shape validation runs once.",
        "  - Selection rationale: %s"
        % _RESPONSE_DECODE_VARIANT["selection_rationale"],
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
        "  - SHA-256 matches the real `_write_json` output for the same "
        "checkpoint; decision: CANDIDATE, no owner decision needed.",
        "",
        "## Caveats",
        "",
        "- Request caching is valid only for an unchanged world source and world "
        "name; a production cache would need an explicit content-based key.",
        "- The bytes-decode candidate re-encodes the text stdout returned by "
        "the harness; it is an experiment, not an assumed optimization.",
        "- A fidelity FAIL remains visible in both reports, and the CLI exits "
        "nonzero after writing them.",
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
    official_measurement = _official_writeback_p50(run_root, manifest)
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
    response_decode_records = []
    writeback_variant_records = []
    try:
        total_iterations = sample_count + warmup_count
        for iteration in range(total_iterations):
            baseline = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                collect_dump_diagnostic=True,
            )
            process_variant = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                cached_request_text=cached_request_text,
            )
            if (
                baseline["process_call"]["response"]
                != process_variant["process_call"]["response"]
            ):
                raise ValueError(
                    "paired engine responses differ; variant equivalence is unverified"
                )
            response_decode_variant = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                decode_response_as_bytes=True,
            )
            if (
                baseline["process_call"]["response"]
                != response_decode_variant["process_call"]["response"]
            ):
                raise ValueError(
                    "paired engine responses differ; variant equivalence is unverified"
                )
            if (
                baseline["process_call"]["response_stdout_sha256"]
                != response_decode_variant["process_call"][
                    "response_stdout_sha256"
                ]
            ):
                raise ValueError(
                    "response-decode candidate changed raw engine response bytes"
                )
            writeback_variant = _profile_iteration(
                staged_engine_info,
                output_root,
                world_name,
                pre_serialize_checkpoint=True,
            )
            if (
                baseline["process_call"]["response"]
                != writeback_variant["process_call"]["response"]
            ):
                raise ValueError(
                    "paired engine responses differ; variant equivalence is unverified"
                )
            if (
                baseline["checkpoint_json_sha256"]
                != writeback_variant["checkpoint_json_sha256"]
            ):
                raise ValueError(
                    "byte-identical checkpoint candidate differs from real "
                    "_write_json output"
                )
            for observation in (
                baseline,
                process_variant,
                response_decode_variant,
                writeback_variant,
            ):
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
                response_decode_records.append(response_decode_variant)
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
    response_decode_measurement = _measurement_result(
        response_decode_records,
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
    candidate_writeback_sizes = _copy_size_samples(
        writeback_variant_measurement, "checkpoint_json_size_bytes"
    )
    fidelity = _fidelity_assessment(
        baseline_measurement["stages"]["writeback_document"]["overall"][
            "p50_ns"
        ],
        official_measurement,
    )
    engine_call_p50_ns = baseline_measurement["stages"]["process_call"][
        "sub_stages"
    ]["engine_call"]["p50_ns"]
    process_p50_budget_ns = (
        budget_ms_p50_p95["process_call"][0] * 1_000_000
    )
    process_call_engine_floor = {
        "engine_call_p50_ns": engine_call_p50_ns,
        "engine_call_p50_ms": round(engine_call_p50_ns / 1_000_000.0, 3),
        "process_call_p50_budget_ms": budget_ms_p50_p95["process_call"][0],
        "remaining_budget_headroom_ns": (
            process_p50_budget_ns - engine_call_p50_ns
        ),
        "remaining_budget_headroom_ms": round(
            (process_p50_budget_ns - engine_call_p50_ns) / 1_000_000.0,
            3,
        ),
        "lower_bound_exceeds_budget": engine_call_p50_ns > process_p50_budget_ns,
    }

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
        "fidelity_vs_official_measurement": fidelity,
        "process_call_engine_floor": process_call_engine_floor,
        "timing_reconciliation_tolerance_ns": (
            TIMING_RECONCILIATION_TOLERANCE_NS
        ),
        "timing_reconciliation": {
            "within_tolerance": all(
                measurement["timing_reconciliation"]["within_tolerance"]
                for measurement in (
                    baseline_measurement,
                    process_variant_measurement,
                    response_decode_measurement,
                    writeback_variant_measurement,
                )
            ),
            "tolerance_ns": TIMING_RECONCILIATION_TOLERANCE_NS,
            "measurements": {
                "baseline": baseline_measurement["timing_reconciliation"],
                "process_call_variant": process_variant_measurement[
                    "timing_reconciliation"
                ],
                "response_decode_variant": response_decode_measurement[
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
            "response_decode_variant": response_decode_measurement,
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
                ("response_decode_variant", response_decode_measurement),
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
            "response_decode": {
                **_RESPONSE_DECODE_VARIANT,
                "decision": "CANDIDATE",
                "engine_request_unchanged": True,
                "raw_response_bytes_unchanged": True,
                "shape_validation_passes": 1,
                "measurement": "response_decode_variant",
            },
            "writeback_document": {
                **_WRITEBACK_VARIANT,
                "measurement": "writeback_document_variant",
                "atomic_durability_preserved": True,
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
            "response_decode": {
                **_variant_effect(
                    baseline_measurement,
                    response_decode_measurement,
                    "process_call",
                ),
                "total": _variant_effect(
                    baseline_measurement,
                    response_decode_measurement,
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
            "response_stdout_decode_variant": _payload_size_summary([
                sample["response_size_bytes"]
                for sample in response_decode_measurement["stages"][
                    "process_call"
                ]["samples_ns"]
            ]),
            "checkpoint_json_pretty": _payload_size_summary(
                baseline_writeback_sizes
            ),
            "checkpoint_json_pre_serialized_candidate": _payload_size_summary(
                candidate_writeback_sizes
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
            "response_decode_raw_stdout_bytes_equal": all(
                baseline["process_call"]["response_stdout_sha256"]
                == candidate["process_call"]["response_stdout_sha256"]
                for baseline, candidate in zip(
                    baseline_records, response_decode_records
                )
            ),
            "checkpoint_json_sha256_matches_real_write_json": all(
                baseline["checkpoint_json_sha256"]
                == candidate["checkpoint_json_sha256"]
                for baseline, candidate in zip(
                    baseline_records, writeback_variant_records
                )
            ),
            "checkpoint_json_sha256": {
                "real_write_json": baseline_records[0][
                    "checkpoint_json_sha256"
                ],
                "pre_serialized_candidate": writeback_variant_records[0][
                    "checkpoint_json_sha256"
                ],
            },
            "pre_serialized_checkpoint_semantically_equivalent": all(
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
        "[PROFILE] stress world samples=%d warmup=%d fidelity=%s report=%s"
        % (
            report["frozen_method"]["sample_count"],
            report["frozen_method"]["warmup_count"],
            report["fidelity_vs_official_measurement"]["status"],
            Path(args.out_dir) / "profile-report.json",
        )
    )
    return (
        0
        if report["fidelity_vs_official_measurement"]["status"] == "PASS"
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
