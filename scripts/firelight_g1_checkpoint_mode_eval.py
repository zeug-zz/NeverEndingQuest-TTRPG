# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
#
# Architecture:
# - Compare checkpoint replay with fresh-world live_state calls on verified G1 inputs.
# - Keep the frozen corpus read-only and route every engine call through the harness.
# - Measure one-time genesis and per-turn stages; support a separate masked,
#   correctness-only comparison using the same frozen inputs.

"""Evaluate Firelight checkpoint and live_state modes on the frozen G1 corpus."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Sequence, Tuple

from scripts import firelight_g1_offline_spike as harness


LOAD_AVERAGE_LIMIT = 3.0
HISTORY_DEPTHS = (0, 10, 50)
MODES = ("checkpoint", "live_state")
MEASURED_STAGES = ("projection", "process_call", "writeback_document", "total")
PROCESS_SUBSTAGES = (
    "host_request_encode",
    "engine_wall",
    "host_response_decode_validation",
)
_CHARACTER_LOCATION_PATTERN = (
    r'^\s*character\s+"([^"]+)"\s+named\s+"[^"]*"\s+at\s+"([^"]+)"'
)
_LOCATION_PATTERN = r'^\s*location\s+"([^"]+)"'
_EVENT_ID_PATTERN = re.compile(r"^event:(\d+):(.+)$")
_MASKED_STATE_KEYS = ("checkpoint", "live_state")
_MASKED_REVISION_KEYS = ("receipt", "revision")


def _load_average() -> List[float]:
    try:
        return [float(value) for value in os.getloadavg()]
    except (AttributeError, OSError) as exc:
        raise RuntimeError("host load average is unavailable") from exc


def _timestamp_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _percentile_summary(values: Sequence[int]) -> Dict[str, Any]:
    if not values:
        raise ValueError("checkpoint-mode evaluation requires samples")
    p50_ns = harness._percentile_nearest_rank(values, 50)
    p95_ns = harness._percentile_nearest_rank(values, 95)
    return {
        "sample_count": len(values),
        "p50_ns": p50_ns,
        "p95_ns": p95_ns,
        "p50_ms": round(p50_ns / 1_000_000.0, 3),
        "p95_ms": round(p95_ns / 1_000_000.0, 3),
    }


def _size_summary(values: Sequence[int]) -> Dict[str, int]:
    if not values:
        raise ValueError("checkpoint-mode size summary requires samples")
    return {
        "sample_count": len(values),
        "p50_bytes": harness._percentile_nearest_rank(values, 50),
        "p95_bytes": harness._percentile_nearest_rank(values, 95),
    }


def _stage_summary(
    stage: str,
    values_ns: Sequence[int],
    budget: Sequence[int],
) -> Dict[str, Any]:
    summary = _percentile_summary(values_ns)
    within_budget = (
        summary["p50_ns"] <= budget[0] * 1_000_000
        and summary["p95_ns"] <= budget[1] * 1_000_000
    )
    summary.update({
        "budget_p50_ms": budget[0],
        "budget_p95_ms": budget[1],
        "within_budget": within_budget,
        "disposition": "PASS" if within_budget else "FAIL",
    })
    return summary


def _request_text(request: Mapping[str, Any]) -> str:
    return json.dumps(request, ensure_ascii=True, separators=(",", ":"))


def _run_verified_engine(
    engine_info: Mapping[str, Any],
    output_root: Path,
    request_text: str,
    world_name: str,
) -> Any:
    """Use the harness's single audited subprocess boundary."""
    try:
        return harness._run_engine(
            [str(engine_info["engine_path"])],
            output_root,
            input_text=request_text,
            timeout=90,
        )
    except harness.subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Firelight evaluation call timed out for %s" % world_name
        ) from exc


def _nql_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _action_text(
    shape: str,
    actor_id: str,
    place_id: str,
    action_id: str,
    label: str,
) -> str:
    """Record one deterministic note at an explicit declared location."""
    entry_id = "journal:neq-checkpoint-mode/%s/%s" % (shape, action_id)
    text = "Checkpoint mode evaluation %s %s" % (shape, label)
    return (
        "record journal %s note at %s with %s text %s;"
        % (
            _nql_quote(entry_id),
            _nql_quote(place_id),
            _nql_quote(actor_id),
            _nql_quote(text),
        )
    )


def _world_identity(world_source: str) -> Tuple[str, str, str]:
    character_locations = re.findall(
        _CHARACTER_LOCATION_PATTERN, world_source, re.MULTILINE
    )
    locations = re.findall(_LOCATION_PATTERN, world_source, re.MULTILINE)
    if not character_locations or not locations:
        raise ValueError("evaluation world must declare a character and location")
    actor_id, place_id = character_locations[0]
    if place_id not in locations:
        raise ValueError("evaluation character location is not declared")
    source_bytes = world_source.encode("utf-8")
    return (
        actor_id,
        place_id,
        hashlib.sha256(source_bytes).hexdigest(),
    )


def _semantic_response(response: Mapping[str, Any]) -> Dict[str, Any]:
    """Drop only the mode-specific persisted-state return values."""
    return {
        key: value
        for key, value in response.items()
        if key not in _MASKED_STATE_KEYS
    }


def _masked_literal_response(response: Mapping[str, Any]) -> Dict[str, Any]:
    """Remove only receipt/revision and the existing mode-specific state keys."""
    excluded = set(_MASKED_REVISION_KEYS) | set(_MASKED_STATE_KEYS)
    return {
        key: copy.deepcopy(value)
        for key, value in response.items()
        if key not in excluded
    }


def _json_path_key(path: str, key: str) -> str:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return path + "." + key
    return path + "[" + json.dumps(key, ensure_ascii=True) + "]"


def _json_difference_paths(
    left: Any,
    right: Any,
    path: str = "$",
) -> List[str]:
    """Return all leaf/container paths where canonical JSON values differ."""
    if type(left) is not type(right):
        return [path]
    if isinstance(left, Mapping):
        differing: List[str] = []
        keys = sorted(set(left) | set(right), key=str)
        for key in keys:
            child_path = _json_path_key(path, str(key))
            if key not in left or key not in right:
                differing.append(child_path)
            else:
                differing.extend(
                    _json_difference_paths(left[key], right[key], child_path)
                )
        return differing
    if isinstance(left, list):
        differing = []
        for index in range(max(len(left), len(right))):
            child_path = "%s[%d]" % (path, index)
            if index >= len(left) or index >= len(right):
                differing.append(child_path)
            else:
                differing.extend(
                    _json_difference_paths(left[index], right[index], child_path)
                )
        return differing
    return [] if left == right else [path]


def _mask_receipt_revision_values(receipt: Mapping[str, Any]) -> Dict[str, Any]:
    """Mask only the four revision-derived receipt/event values."""
    masked = copy.deepcopy(dict(receipt))
    masked.pop("revision", None)
    request = masked.get("request")
    if isinstance(request, dict):
        request.pop("expected_revision", None)
    events = masked.get("events")
    if isinstance(events, list):
        for event in events:
            if not isinstance(event, dict):
                continue
            event.pop("revision", None)
            event_id = event.get("id")
            if isinstance(event_id, str):
                match = _EVENT_ID_PATTERN.fullmatch(event_id)
                if match and match.group(2).isdigit():
                    event["id"] = "event:<revision>:%s" % match.group(2)
    return masked


def _expected_revision_check(
    errors: List[Dict[str, Any]],
    path: str,
    actual: Any,
    expected: int,
) -> None:
    if type(actual) is not int or actual != expected:
        errors.append({
            "path": path,
            "expected": expected,
            "actual": actual,
        })


def _revision_relation_observation(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
    *,
    prior_actions: int,
    is_action_pair: bool,
) -> Dict[str, Any]:
    if not is_action_pair:
        return {
            "applicable": False,
            "passed": True,
            "checks": [],
            "exceptions": [],
        }

    errors: List[Dict[str, Any]] = []
    checkpoint_revision = checkpoint_response.get("revision")
    live_state_revision = live_state_response.get("revision")
    live_state_payload = live_state_response.get("live_state")
    live_document_revision = (
        live_state_payload.get("revision")
        if isinstance(live_state_payload, Mapping)
        else None
    )

    expected_checkpoint_revision = prior_actions + 1
    _expected_revision_check(
        errors,
        "checkpoint.response.revision",
        checkpoint_revision,
        expected_checkpoint_revision,
    )
    _expected_revision_check(
        errors,
        "live_state.response.revision",
        live_state_revision,
        1,
    )
    _expected_revision_check(
        errors,
        "live_state.document.revision",
        live_document_revision,
        expected_checkpoint_revision,
    )

    receipts = (
        ("checkpoint", checkpoint_response.get("receipt"), checkpoint_revision),
        ("live_state", live_state_response.get("receipt"), live_state_revision),
    )
    for mode, receipt_value, response_revision in receipts:
        receipt_path = "%s.receipt" % mode
        if not isinstance(receipt_value, Mapping):
            errors.append({
                "path": receipt_path,
                "expected": "receipt object",
                "actual": receipt_value,
            })
            continue
        receipt_revision = receipt_value.get("revision")
        _expected_revision_check(
            errors,
            receipt_path + ".revision",
            receipt_revision,
            response_revision if type(response_revision) is int else -1,
        )
        request = receipt_value.get("request")
        expected_request_revision = prior_actions if mode == "checkpoint" else 0
        if not isinstance(request, Mapping):
            errors.append({
                "path": receipt_path + ".request",
                "expected": "request object",
                "actual": request,
            })
        else:
            _expected_revision_check(
                errors,
                receipt_path + ".request.expected_revision",
                request.get("expected_revision"),
                expected_request_revision,
            )
        events = receipt_value.get("events")
        if not isinstance(events, list):
            errors.append({
                "path": receipt_path + ".events",
                "expected": "event list",
                "actual": events,
            })
            continue
        for index, event in enumerate(events):
            event_path = "%s.events[%d]" % (receipt_path, index)
            if not isinstance(event, Mapping):
                errors.append({
                    "path": event_path,
                    "expected": "event object",
                    "actual": event,
                })
                continue
            event_revision = event.get("revision")
            _expected_revision_check(
                errors,
                event_path + ".revision",
                event_revision,
                receipt_revision if type(receipt_revision) is int else -1,
            )
            event_id = event.get("id")
            event_id_match = (
                _EVENT_ID_PATTERN.fullmatch(event_id)
                if isinstance(event_id, str)
                else None
            )
            if event_id_match is None or not event_id_match.group(2).isdigit():
                errors.append({
                    "path": event_path + ".id",
                    "expected": "event:<revision>:<sequence integer>",
                    "actual": event_id,
                })
            else:
                _expected_revision_check(
                    errors,
                    event_path + ".id revision",
                    int(event_id_match.group(1)),
                    event_revision if type(event_revision) is int else -1,
                )

    return {
        "applicable": True,
        "passed": not errors,
        "checks": [
            {
                "path": "checkpoint.response.revision",
                "expected": expected_checkpoint_revision,
                "actual": checkpoint_revision,
            },
            {
                "path": "live_state.response.revision",
                "expected": 1,
                "actual": live_state_revision,
            },
            {
                "path": "live_state.document.revision",
                "expected": expected_checkpoint_revision,
                "actual": live_document_revision,
            },
        ],
        "exceptions": errors,
    }


def _masked_equivalence_observation(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
    *,
    shape: str,
    prior_actions: int,
    label: str,
    request_id: str | None = None,
) -> Dict[str, Any]:
    checkpoint_literal = _masked_literal_response(checkpoint_response)
    live_state_literal = _masked_literal_response(live_state_response)
    literal_differences = _json_difference_paths(
        checkpoint_literal,
        live_state_literal,
    )
    literal_equivalent = (
        harness._json_bytes(checkpoint_literal)
        == harness._json_bytes(live_state_literal)
    )

    checkpoint_receipt = checkpoint_response.get("receipt")
    live_state_receipt = live_state_response.get("receipt")
    if checkpoint_receipt is None and live_state_receipt is None:
        receipt_differences: List[str] = []
    elif not isinstance(checkpoint_receipt, Mapping) or not isinstance(
        live_state_receipt, Mapping
    ):
        receipt_differences = ["$.receipt"]
    else:
        receipt_differences = _json_difference_paths(
            _mask_receipt_revision_values(checkpoint_receipt),
            _mask_receipt_revision_values(live_state_receipt),
            "$.receipt",
        )
    receipt_equivalent = not receipt_differences

    relation = _revision_relation_observation(
        checkpoint_response,
        live_state_response,
        prior_actions=prior_actions,
        is_action_pair=(
            checkpoint_response.get("phase") == "executed"
            and live_state_response.get("phase") == "executed"
        ),
    )
    observation: Dict[str, Any] = {
        "shape": shape,
        "prior_accepted_actions": prior_actions,
        "case": label,
        "equivalent": literal_equivalent,
        "differing_key_paths": literal_differences,
        "receipt_equivalent": receipt_equivalent,
        "receipt_differing_key_paths": receipt_differences,
        "revision_relation": relation,
    }
    if request_id is not None:
        observation["request_id"] = request_id
    return observation


def _normalize_revision_numbers(
    response: Mapping[str, Any],
    checkpoint_offset: int,
) -> Dict[str, Any]:
    """Map only the documented response and event revision numbers."""
    normalized = copy.deepcopy(_semantic_response(response))
    if type(normalized.get("revision")) is int:
        normalized["revision"] -= checkpoint_offset
    receipt = normalized.get("receipt")
    if not isinstance(receipt, dict):
        return normalized
    if type(receipt.get("revision")) is int:
        receipt["revision"] -= checkpoint_offset
    events = receipt.get("events")
    if not isinstance(events, list):
        return normalized
    for event in events:
        if not isinstance(event, dict):
            continue
        if type(event.get("revision")) is int:
            event["revision"] -= checkpoint_offset
        event_id = event.get("id")
        if isinstance(event_id, str):
            match = _EVENT_ID_PATTERN.fullmatch(event_id)
            if match:
                event["id"] = "event:%d:%s" % (
                    int(match.group(1)) - checkpoint_offset,
                    match.group(2),
                )
    return normalized


def _observed_revision_offset(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
) -> int | None:
    checkpoint_revision = checkpoint_response.get("revision")
    live_state_revision = live_state_response.get("revision")
    if type(checkpoint_revision) is not int or type(live_state_revision) is not int:
        return None
    return checkpoint_revision - live_state_revision


def _revision_numbering_errors(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
    expected_offset: int,
) -> List[str]:
    """Check that every permitted revision path uses the shape's same offset."""
    errors: List[str] = []

    def check_delta(path: str, checkpoint_value: Any, live_state_value: Any) -> None:
        if type(checkpoint_value) is not int or type(live_state_value) is not int:
            errors.append("%s is not an integer in both responses" % path)
        elif checkpoint_value - live_state_value != expected_offset:
            errors.append(
                "%s offset %d does not match shape offset %d"
                % (
                    path,
                    checkpoint_value - live_state_value,
                    expected_offset,
                )
            )

    check_delta(
        "response.revision",
        checkpoint_response.get("revision"),
        live_state_response.get("revision"),
    )
    checkpoint_receipt = checkpoint_response.get("receipt")
    live_state_receipt = live_state_response.get("receipt")
    if checkpoint_receipt is None and live_state_receipt is None:
        return errors
    if not isinstance(checkpoint_receipt, Mapping) or not isinstance(
        live_state_receipt, Mapping
    ):
        errors.append("receipt is not present as an object in both responses")
        return errors

    checkpoint_receipt_revision = checkpoint_receipt.get("revision")
    live_state_receipt_revision = live_state_receipt.get("revision")
    check_delta(
        "receipt.revision",
        checkpoint_receipt_revision,
        live_state_receipt_revision,
    )
    if (
        type(checkpoint_receipt_revision) is int
        and type(checkpoint_response.get("revision")) is int
        and checkpoint_receipt_revision != checkpoint_response["revision"]
    ):
        errors.append("checkpoint receipt.revision differs from response.revision")
    if (
        type(live_state_receipt_revision) is int
        and type(live_state_response.get("revision")) is int
        and live_state_receipt_revision != live_state_response["revision"]
    ):
        errors.append("live_state receipt.revision differs from response.revision")

    checkpoint_events = checkpoint_receipt.get("events")
    live_state_events = live_state_receipt.get("events")
    if not isinstance(checkpoint_events, list) or not isinstance(
        live_state_events, list
    ):
        errors.append("receipt.events is not a list in both responses")
        return errors
    if len(checkpoint_events) != len(live_state_events):
        errors.append("receipt.events length differs between modes")

    for index, (checkpoint_event, live_state_event) in enumerate(
        zip(checkpoint_events, live_state_events)
    ):
        path = "receipt.events[%d]" % index
        if not isinstance(checkpoint_event, Mapping) or not isinstance(
            live_state_event, Mapping
        ):
            errors.append("%s is not an object in both responses" % path)
            continue
        checkpoint_event_revision = checkpoint_event.get("revision")
        live_state_event_revision = live_state_event.get("revision")
        check_delta(
            path + ".revision",
            checkpoint_event_revision,
            live_state_event_revision,
        )
        for mode, event, receipt_revision in (
            ("checkpoint", checkpoint_event, checkpoint_receipt_revision),
            ("live_state", live_state_event, live_state_receipt_revision),
        ):
            if (
                type(event.get("revision")) is int
                and type(receipt_revision) is int
                and event["revision"] != receipt_revision
            ):
                errors.append(
                    "%s %s.revision differs from receipt.revision"
                    % (mode, path)
                )

        checkpoint_id = checkpoint_event.get("id")
        live_state_id = live_state_event.get("id")
        checkpoint_match = (
            _EVENT_ID_PATTERN.fullmatch(checkpoint_id)
            if isinstance(checkpoint_id, str)
            else None
        )
        live_state_match = (
            _EVENT_ID_PATTERN.fullmatch(live_state_id)
            if isinstance(live_state_id, str)
            else None
        )
        if checkpoint_match is None or live_state_match is None:
            errors.append("%s.id is not a revision-bearing event ID" % path)
            continue
        checkpoint_id_revision = int(checkpoint_match.group(1))
        live_state_id_revision = int(live_state_match.group(1))
        check_delta(
            path + ".id revision",
            checkpoint_id_revision,
            live_state_id_revision,
        )
        if (
            type(checkpoint_event_revision) is int
            and checkpoint_id_revision != checkpoint_event_revision
        ):
            errors.append("checkpoint %s.id revision differs from event.revision" % path)
        if (
            type(live_state_event_revision) is int
            and live_state_id_revision != live_state_event_revision
        ):
            errors.append("live_state %s.id revision differs from event.revision" % path)
    return errors


def _responses_equivalent(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
    *,
    revision_offset: int = 0,
) -> bool:
    """Compare semantic responses with only the supplied revision map."""
    return _normalize_revision_numbers(
        checkpoint_response, revision_offset
    ) == _semantic_response(live_state_response)


def _semantic_sha256(
    response: Mapping[str, Any],
    *,
    checkpoint_offset: int = 0,
) -> str:
    return hashlib.sha256(
        harness._json_bytes(
            _normalize_revision_numbers(response, checkpoint_offset)
        )
    ).hexdigest()


def _equivalence_observation(
    checkpoint_response: Mapping[str, Any],
    live_state_response: Mapping[str, Any],
    *,
    shape: str,
    prior_actions: int | None,
    label: str,
    request_id: str | None = None,
    revision_offsets: Dict[str, int | None] | None = None,
) -> Dict[str, Any]:
    checkpoint_semantics = _semantic_response(checkpoint_response)
    live_semantics = _semantic_response(live_state_response)
    raw_changed_fields = sorted(
        key
        for key in set(checkpoint_semantics) | set(live_semantics)
        if (
            key not in checkpoint_semantics
            or key not in live_semantics
            or checkpoint_semantics[key] != live_semantics[key]
        )
    )
    offsets = revision_offsets if revision_offsets is not None else {}
    observed_offset = _observed_revision_offset(
        checkpoint_response, live_state_response
    )
    if shape not in offsets:
        offsets[shape] = observed_offset
    expected_offset = offsets[shape]
    revision_errors: List[str] = []
    if observed_offset is None:
        revision_errors.append(
            "response.revision is not an integer in both responses"
        )
    elif expected_offset is None:
        revision_errors.append("no valid first-pair offset exists for this shape")
    elif observed_offset != expected_offset:
        revision_errors.append(
            "observed offset %d differs from first-pair shape offset %d"
            % (observed_offset, expected_offset)
        )
    if expected_offset is not None:
        revision_errors.extend(_revision_numbering_errors(
            checkpoint_response,
            live_state_response,
            expected_offset,
        ))

    normalization_offset = expected_offset if expected_offset is not None else 0
    checkpoint_normalized = _normalize_revision_numbers(
        checkpoint_response, normalization_offset
    )
    live_normalized = _semantic_response(live_state_response)
    normalized_changed_fields = sorted(
        key
        for key in set(checkpoint_normalized) | set(live_normalized)
        if (
            key not in checkpoint_normalized
            or key not in live_normalized
            or checkpoint_normalized[key] != live_normalized[key]
        )
    )
    matching = not normalized_changed_fields and not revision_errors
    observation: Dict[str, Any] = {
        "shape": shape,
        "prior_accepted_actions": prior_actions,
        "case": label,
        "equivalent": matching,
        "raw_equivalent": not raw_changed_fields,
        "revision_offset_observed": observed_offset,
        "revision_offset_expected": expected_offset,
        "revision_numbering_consistent": not revision_errors,
        "revision_numbering_errors": revision_errors,
    }
    if request_id is not None:
        observation["request_id"] = request_id
    if not matching:
        observation.update({
            "checkpoint_normalized_semantic_sha256": _semantic_sha256(
                checkpoint_response,
                checkpoint_offset=normalization_offset,
            ),
            "live_state_semantic_sha256": _semantic_sha256(live_state_response),
            "checkpoint_only_or_changed_fields": normalized_changed_fields,
        })
    if raw_changed_fields:
        observation["raw_checkpoint_only_or_changed_fields"] = raw_changed_fields
    return observation


def _correctness_equivalence_report(
    observations: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    mismatches = [
        dict(item) for item in observations if not item.get("equivalent", False)
    ]
    return {
        "status": "PASS" if not mismatches else "FAIL",
        "pairs_compared": len(observations),
        "mismatch_count": len(mismatches),
        "raw_revision_mismatch_count": sum(
            not item.get("raw_equivalent", False) for item in observations
        ),
        "comparison_basis": (
            "Normalized response comparison; raw_revision_mismatch_count counts "
            "pairs that differed before revision normalization."
        ),
        "mismatches": mismatches,
    }


def _revision_numbering_report(
    observations: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    observations_by_shape: Dict[str, List[Mapping[str, Any]]] = {}
    for observation in observations:
        shape = str(observation["shape"])
        observations_by_shape.setdefault(shape, []).append(observation)

    offsets_by_shape: Dict[str, Dict[str, Any]] = {}
    for shape, shape_observations in observations_by_shape.items():
        first_offset = shape_observations[0].get("revision_offset_expected")
        observed_offsets = sorted({
            item["revision_offset_observed"]
            for item in shape_observations
            if type(item.get("revision_offset_observed")) is int
        })
        inconsistent = [
            item
            for item in shape_observations
            if not item.get("revision_numbering_consistent", False)
        ]
        constant = (
            first_offset is not None
            and not inconsistent
            and all(
                item.get("revision_offset_observed") == first_offset
                for item in shape_observations
            )
        )
        first_inconsistent = inconsistent[0] if inconsistent else None
        offsets_by_shape[shape] = {
            "checkpoint_minus_live_state_first_pair_offset": first_offset,
            "observed_offsets": observed_offsets,
            "pairs_compared": len(shape_observations),
            "pairs_with_consistent_offset": (
                len(shape_observations) - len(inconsistent)
            ),
            "constant_across_all_pairs": constant,
            "status": "PASS" if constant else "FAIL",
            "first_inconsistent_case": (
                {
                    "case": first_inconsistent.get("case"),
                    "prior_accepted_actions": first_inconsistent.get(
                        "prior_accepted_actions"
                    ),
                    "observed_offset": first_inconsistent.get(
                        "revision_offset_observed"
                    ),
                    "errors": first_inconsistent.get(
                        "revision_numbering_errors", []
                    ),
                }
                if first_inconsistent is not None
                else None
            ),
        }

    passed = bool(offsets_by_shape) and all(
        item["constant_across_all_pairs"]
        for item in offsets_by_shape.values()
    )
    has_nonzero_offset = any(
        offset != 0
        for item in offsets_by_shape.values()
        for offset in item["observed_offsets"]
    )
    if not passed:
        interpretation = (
            "Revision numbering differs by design across the paired protocol "
            "paths: checkpoint replay accumulates world revisions, while "
            "live_state requests rebuild the world and its document has a separate "
            "changed-request count. The observed checkpoint-minus-live_state "
            "offset is not constant across every pair for each shape, so strict "
            "shape-level normalization fails."
        )
    elif has_nonzero_offset:
        interpretation = (
            "Revision numbering differs by a constant observed offset per shape. "
            "This is consistent with PROTOCOL.md counting the built world's "
            "revision and LIVE_STATE.md counting requests that changed the held "
            "document."
        )
    else:
        interpretation = (
            "No numerical revision offset was observed. PROTOCOL.md and "
            "LIVE_STATE.md still define different revision meanings."
        )

    return {
        "status": "PASS" if passed else "FAIL",
        "offset_definition": (
            "checkpoint response.revision minus live_state response.revision"
        ),
        "normalization_scope": [
            "response.revision",
            "receipt.revision",
            "receipt.events[*].revision",
            "the numeric revision prefix in receipt.events[*].id",
        ],
        "not_normalized": [
            "receipt.request.expected_revision and every other revision-like "
            "field outside the four listed paths remain part of semantic comparison."
        ],
        "offsets_by_shape": offsets_by_shape,
        "references": [
            {
                "document": "Firelight source/docs/PROTOCOL.md",
                "sections": ["Response", "Versioning > Revision"],
                "line_references": [52, 84],
                "claim": (
                    "Response revision is the world's revision after the call; "
                    "every committed request advances the world by one revision "
                    "and all its events share it."
                ),
            },
            {
                "document": "Firelight source/docs/LIVE_STATE.md",
                "sections": ["Facts and totals > revision"],
                "line_references": [298],
                "claim": (
                    "The live_state document revision is how many requests have "
                    "changed what the document holds."
                ),
            },
        ],
        "interpretation": interpretation,
    }


def _validate_response(
    completed: Any,
    world_name: str,
    *,
    expected_phase: str,
    state_key: str,
) -> Dict[str, Any]:
    if completed.returncode != 0:
        raise RuntimeError(
            "Firelight evaluation call failed for %s (exit %d): %s"
            % (world_name, completed.returncode, completed.stderr[:500])
        )
    try:
        response = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "Firelight evaluation returned invalid JSON for %s" % world_name
        ) from exc
    if (
        not isinstance(response, dict)
        or response.get("ok") is not True
        or response.get("phase") != expected_phase
        or not isinstance(response.get(state_key), dict)
    ):
        detail = response.get("error", "") if isinstance(response, dict) else ""
        raise RuntimeError(
            "Firelight %s call did not produce %s for %s: %s"
            % (expected_phase, state_key, world_name, detail)
        )
    if expected_phase == "executed":
        receipt = response.get("receipt")
        if (
            not isinstance(receipt, dict)
            or not isinstance(receipt.get("events"), list)
            or not receipt["events"]
            or not isinstance(response.get("revision"), int)
        ):
            raise RuntimeError(
                "Firelight action was not accepted for %s" % world_name
            )
    return response


def _execute_request(
    engine_info: Mapping[str, Any],
    output_root: Path,
    request: Mapping[str, Any],
    world_name: str,
    *,
    expected_phase: str,
    state_key: str,
) -> Dict[str, Any]:
    """Encode, invoke the audited harness runner, decode, and validate."""
    request_text = _request_text(request)
    completed = _run_verified_engine(
        engine_info, output_root, request_text, world_name
    )
    return _validate_response(
        completed,
        world_name,
        expected_phase=expected_phase,
        state_key=state_key,
    )


def _write_state_payload(
    output_root: Path,
    state_payload: Mapping[str, Any],
    *,
    prefix: str,
) -> Tuple[int, int]:
    """Persist the mode-owned state with the harness's real atomic JSON writer."""
    started_ns = time.perf_counter_ns()
    with tempfile.TemporaryDirectory(
        prefix=prefix,
        dir=str(output_root),
    ) as temporary_directory:
        state_path = Path(temporary_directory) / "engine-state.json"
        harness._write_json(state_path, state_payload)
        persisted_bytes = state_path.stat().st_size
    return time.perf_counter_ns() - started_ns, persisted_bytes


def _state_depth(mode: str, state_payload: Mapping[str, Any]) -> int:
    if mode == "checkpoint":
        history = state_payload.get("History")
        head = state_payload.get("Head")
        if not isinstance(history, list) or type(head) is not int:
            raise ValueError("checkpoint response is missing History or Head")
        if len(history) != head:
            raise ValueError("checkpoint history depth differs from its head")
        return len(history)
    revision = state_payload.get("revision")
    if type(revision) is not int:
        raise ValueError("live_state response is missing its revision")
    return revision


def _action_request(
    mode: str,
    state_payload: Mapping[str, Any],
    world_source: str,
    world_name: str,
    actor_id: str,
    action: str,
    request_id: str,
) -> Dict[str, Any]:
    request: Dict[str, Any] = {
        "actions": action,
        "actor": {"kind": "character", "id": actor_id},
        "request": request_id,
    }
    if mode == "checkpoint":
        request["checkpoint"] = state_payload
    else:
        request.update({
            "world": world_source,
            "world_name": world_name,
            "live_state": state_payload,
        })
    return request


def _fresh_world(
    world: Mapping[str, Any],
    expected_size: int,
    expected_sha256: str,
) -> Tuple[str, int]:
    source, item_count = world["project_world"]()
    source_bytes = source.encode("utf-8")
    if item_count != expected_size:
        raise ValueError("projected item count changed for %s" % world["shape"])
    if hashlib.sha256(source_bytes).hexdigest() != expected_sha256:
        raise ValueError("projected world source changed for %s" % world["shape"])
    return source, item_count


def _state_key(mode: str) -> str:
    return "checkpoint" if mode == "checkpoint" else "live_state"


def _initialize_mode(
    mode: str,
    world_source: str,
    world_name: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    state_key = _state_key(mode)
    request: Dict[str, Any] = {
        "world": world_source,
        "world_name": world_name,
    }
    if mode == "live_state":
        request["new_live_state"] = True

    process_started_ns = time.perf_counter_ns()
    request_text = _request_text(request)
    request_bytes = len(request_text.encode("utf-8"))
    engine_started_ns = time.perf_counter_ns()
    completed = _run_verified_engine(
        engine_info, output_root, request_text, world_name
    )
    engine_wall_ns = time.perf_counter_ns() - engine_started_ns
    decode_started_ns = time.perf_counter_ns()
    response = _validate_response(
        completed,
        world_name,
        expected_phase="ready",
        state_key=state_key,
    )
    response_decode_ns = time.perf_counter_ns() - decode_started_ns
    process_call_ns = time.perf_counter_ns() - process_started_ns
    persisted_ns, persisted_bytes = _write_state_payload(
        output_root,
        response[state_key],
        prefix=".firelight-checkpoint-mode-init-",
    )
    initialization = {
        "request_bytes": request_bytes,
        "response_bytes": len(completed.stdout.encode("utf-8")),
        "process_call_ns": process_call_ns,
        "engine_wall_ns": engine_wall_ns,
        "host_response_decode_validation_ns": response_decode_ns,
        "writeback_document_ns": persisted_ns,
        "persisted_state_bytes": persisted_bytes,
        "state_depth": _state_depth(mode, response[state_key]),
    }
    return response[state_key], {
        "response": response,
        "initialization": initialization,
    }


def _initialize_mode_for_equivalence(
    mode: str,
    world_source: str,
    world_name: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
) -> Tuple[Mapping[str, Any], Dict[str, Any]]:
    """Initialize a protocol mode without timing or state-payload writeback."""
    state_key = _state_key(mode)
    request: Dict[str, Any] = {
        "world": world_source,
        "world_name": world_name,
    }
    if mode == "live_state":
        request["new_live_state"] = True
    response = _execute_request(
        engine_info,
        output_root,
        request,
        world_name,
        expected_phase="ready",
        state_key=state_key,
    )
    state = response[state_key]
    if _state_depth(mode, state) != 0:
        raise ValueError("%s genesis state must start at depth zero" % mode)
    return state, response


def _setup_prefixes(
    world: Mapping[str, Any],
    world_source: str,
    world_name: str,
    actor_id: str,
    place_id: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
    initial_states: Mapping[str, Mapping[str, Any]],
    equivalence_observations: List[Dict[str, Any]] | None,
    revision_offsets: Dict[str, int | None] | None,
    masked_observations: List[Dict[str, Any]] | None = None,
) -> Dict[str, Dict[int, Mapping[str, Any]]]:
    shape = str(world["shape"])
    item_count = int(world["expected_item_count"])
    world_sha256 = hashlib.sha256(world_source.encode("utf-8")).hexdigest()
    snapshots: Dict[str, Dict[int, Mapping[str, Any]]] = {
        mode: {0: initial_states[mode]} for mode in MODES
    }
    current_states: Dict[str, Mapping[str, Any]] = {
        mode: initial_states[mode] for mode in MODES
    }

    for prior_actions in range(1, max(HISTORY_DEPTHS) + 1):
        action_id = "prefix-%03d" % prior_actions
        action = _action_text(
            shape, actor_id, place_id, action_id, action_id
        )
        request_id = "neq-checkpoint-mode:%s:%s" % (shape, action_id)
        responses: Dict[str, Dict[str, Any]] = {}
        mode_order = MODES if prior_actions % 2 else tuple(reversed(MODES))
        for mode in mode_order:
            mode_source = world_source
            if mode == "live_state":
                mode_source, projected_count = _fresh_world(
                    world, item_count, world_sha256
                )
                if projected_count != item_count:
                    raise ValueError("live_state projection changed item count")
            request = _action_request(
                mode,
                current_states[mode],
                mode_source,
                world_name,
                actor_id,
                action,
                request_id,
            )
            response = _execute_request(
                engine_info,
                output_root,
                request,
                world_name,
                expected_phase="executed",
                state_key=_state_key(mode),
            )
            next_state = response[_state_key(mode)]
            if _state_depth(mode, next_state) != prior_actions:
                raise ValueError(
                    "%s prefix did not reach history depth %d"
                    % (mode, prior_actions)
                )
            current_states[mode] = next_state
            responses[mode] = response
        if equivalence_observations is not None:
            if revision_offsets is None:
                raise ValueError("revision offsets are required for timing evaluation")
            equivalence_observations.append(_equivalence_observation(
                responses["checkpoint"],
                responses["live_state"],
                shape=shape,
                prior_actions=prior_actions - 1,
                label="prefix-%03d" % prior_actions,
                request_id=request_id,
                revision_offsets=revision_offsets,
            ))
        if masked_observations is not None:
            masked_observations.append(_masked_equivalence_observation(
                responses["checkpoint"],
                responses["live_state"],
                shape=shape,
                prior_actions=prior_actions - 1,
                label="prefix-%03d" % prior_actions,
                request_id=request_id,
            ))
        if prior_actions in HISTORY_DEPTHS:
            for mode in MODES:
                snapshots[mode][prior_actions] = current_states[mode]
    return snapshots


def _masked_trial_pair(
    world: Mapping[str, Any],
    world_source: str,
    world_name: str,
    actor_id: str,
    place_id: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
    snapshots: Mapping[str, Mapping[int, Mapping[str, Any]]],
    *,
    depth: int,
    iteration: int,
    label: str,
) -> Dict[str, Any]:
    """Run one paired action from immutable snapshots, without measurement stages."""
    shape = str(world["shape"])
    action_id = "depth-%02d-sample-%04d" % (depth, iteration + 1)
    action = _action_text(
        shape,
        actor_id,
        place_id,
        action_id,
        "turn-%04d" % (iteration + 1),
    )
    request_id = "neq-checkpoint-mode:%s:%s" % (shape, action_id)
    responses: Dict[str, Dict[str, Any]] = {}
    mode_order = MODES if iteration % 2 == 0 else tuple(reversed(MODES))
    for mode in mode_order:
        projected_source = world_source
        if mode == "live_state":
            projected_source, projected_items = world["project_world"]()
            if projected_items != world["expected_item_count"]:
                raise ValueError("live_state projected a changed item count")
            if projected_source != world_source:
                raise ValueError("live_state projected a changed world source")
        request = _action_request(
            mode,
            snapshots[mode][depth],
            projected_source,
            world_name,
            actor_id,
            action,
            request_id,
        )
        response = _execute_request(
            engine_info,
            output_root,
            request,
            world_name,
            expected_phase="executed",
            state_key=_state_key(mode),
        )
        if _state_depth(mode, response[_state_key(mode)]) != depth + 1:
            raise ValueError(
                "%s equivalence trial did not reach history depth %d"
                % (mode, depth + 1)
            )
        responses[mode] = response
    return _masked_equivalence_observation(
        responses["checkpoint"],
        responses["live_state"],
        shape=shape,
        prior_actions=depth,
        label=label,
        request_id=request_id,
    )


def _measure_turn(
    mode: str,
    base_state: Mapping[str, Any],
    world: Mapping[str, Any],
    world_source: str,
    world_name: str,
    actor_id: str,
    place_id: str,
    engine_info: Mapping[str, Any],
    output_root: Path,
    *,
    depth: int,
    iteration: int,
) -> Dict[str, Any]:
    total_started_ns = time.perf_counter_ns()

    projection_started_ns = time.perf_counter_ns()
    projected_source = world_source
    if mode == "live_state":
        projected_source, projected_items = world["project_world"]()
        if projected_items != world["expected_item_count"]:
            raise ValueError("live_state projected a changed item count")
        if projected_source != world_source:
            raise ValueError("live_state projected a changed world source")
    action_id = "depth-%02d-sample-%04d" % (depth, iteration + 1)
    action = _action_text(
        str(world["shape"]),
        actor_id,
        place_id,
        action_id,
        "turn-%04d" % (iteration + 1),
    )
    projection_ns = time.perf_counter_ns() - projection_started_ns

    process_started_ns = time.perf_counter_ns()
    request = _action_request(
        mode,
        base_state,
        projected_source,
        world_name,
        actor_id,
        action,
        "neq-checkpoint-mode:%s:%s"
        % (world["shape"], action_id),
    )
    encode_started_ns = time.perf_counter_ns()
    request_text = _request_text(request)
    request_bytes = len(request_text.encode("utf-8"))
    request_encode_ns = time.perf_counter_ns() - encode_started_ns
    engine_started_ns = time.perf_counter_ns()
    completed = _run_verified_engine(
        engine_info, output_root, request_text, world_name
    )
    engine_wall_ns = time.perf_counter_ns() - engine_started_ns
    decode_started_ns = time.perf_counter_ns()
    response = _validate_response(
        completed,
        world_name,
        expected_phase="executed",
        state_key=_state_key(mode),
    )
    response_bytes = len(completed.stdout.encode("utf-8"))
    response_decode_ns = time.perf_counter_ns() - decode_started_ns
    process_call_ns = time.perf_counter_ns() - process_started_ns

    persisted_ns, persisted_bytes = _write_state_payload(
        output_root,
        response[_state_key(mode)],
        prefix=".firelight-checkpoint-mode-write-",
    )
    total_ns = time.perf_counter_ns() - total_started_ns
    return {
        "response": response,
        "timings_ns": {
            "projection": projection_ns,
            "process_call": process_call_ns,
            "writeback_document": persisted_ns,
            "total": total_ns,
            "host_request_encode": request_encode_ns,
            "engine_wall": engine_wall_ns,
            "host_response_decode_validation": response_decode_ns,
        },
        "sizes_bytes": {
            "request": request_bytes,
            "response_stdout": response_bytes,
            "persisted_state": persisted_bytes,
        },
    }


def _validate_initial_world(
    run_root: Path,
    world: Mapping[str, Any],
    world_source: str,
) -> Tuple[str, str, str]:
    recorded_path = harness._manifest_path(run_root, world["world_source"])
    recorded_source = recorded_path.read_text(encoding="utf-8")
    if world_source != recorded_source:
        raise ValueError(
            "deterministic projection differs from frozen source for %s"
            % world["shape"]
        )
    actor_id, place_id, source_sha256 = _world_identity(world_source)
    return actor_id, place_id, source_sha256


def _summary_for_depth(
    mode: str,
    depth: int,
    frozen_method: Mapping[str, Any],
    observations: Sequence[Mapping[str, Any]],
    state_input_bytes: int,
) -> Dict[str, Any]:
    budgets = frozen_method["budget_ms_p50_p95"]
    stage_samples: Dict[str, List[int]] = {
        stage: [] for stage in MEASURED_STAGES
    }
    substage_samples: Dict[str, List[int]] = {
        stage: [] for stage in PROCESS_SUBSTAGES
    }
    size_samples: Dict[str, List[int]] = {
        "request": [],
        "response_stdout": [],
        "persisted_state": [],
    }
    for observation in observations:
        for stage in MEASURED_STAGES:
            stage_samples[stage].append(observation["timings_ns"][stage])
        for stage in PROCESS_SUBSTAGES:
            substage_samples[stage].append(observation["timings_ns"][stage])
        for name in size_samples:
            size_samples[name].append(observation["sizes_bytes"][name])

    stages = {
        stage: _stage_summary(stage, stage_samples[stage], budgets[stage])
        for stage in MEASURED_STAGES
    }
    process_substages = {
        stage: _percentile_summary(values)
        for stage, values in substage_samples.items()
    }
    within_full_budget = all(
        summary["within_budget"] for summary in stages.values()
    )
    sizes: Dict[str, Any] = {
        "request": _size_summary(size_samples["request"]),
        "response_stdout": _size_summary(size_samples["response_stdout"]),
        "persisted_state": _size_summary(size_samples["persisted_state"]),
        "state_input_bytes": state_input_bytes,
    }
    sizes["checkpoint_input"] = (
        _size_summary([state_input_bytes] * len(observations))
        if mode == "checkpoint"
        else None
    )
    sizes["checkpoint_persisted"] = (
        _size_summary(size_samples["persisted_state"])
        if mode == "checkpoint"
        else None
    )
    sizes["live_state_input"] = (
        _size_summary([state_input_bytes] * len(observations))
        if mode == "live_state"
        else None
    )
    sizes["live_state_persisted"] = (
        _size_summary(size_samples["persisted_state"])
        if mode == "live_state"
        else None
    )
    return {
        "mode": mode,
        "prior_accepted_actions": depth,
        "sample_count": len(observations),
        "warmup_count": frozen_method["warmup_count"],
        "percentile_method": "nearest-rank",
        "engine_calls_per_player_turn": 1,
        "within_full_budget": within_full_budget,
        "budget_disposition": "PASS" if within_full_budget else "FAIL",
        "stages": stages,
        "process_substages": process_substages,
        "sizes_bytes": sizes,
    }


def _write_text_once(path: Path, content: str) -> None:
    """Atomically create a UTF-8 text report without replacing existing data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        raise FileExistsError("refusing to overwrite existing artifact: %s" % path)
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


def _masked_correctness_report(
    observations: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    pair_reports: List[Dict[str, Any]] = []
    literal_exceptions: List[Dict[str, Any]] = []
    receipt_exceptions: List[Dict[str, Any]] = []
    relation_exceptions: List[Dict[str, Any]] = []
    relation_pairs_checked = 0
    relation_pairs_not_applicable = 0
    for pair_index, observation in enumerate(observations):
        pair = {
            "pair_index": pair_index,
            "shape": observation["shape"],
            "prior_accepted_actions": observation["prior_accepted_actions"],
            "case": observation["case"],
            "equivalent": bool(observation["equivalent"]),
            "differing_key_paths": list(observation["differing_key_paths"]),
            "receipt_equivalent": bool(observation["receipt_equivalent"]),
            "receipt_differing_key_paths": list(
                observation["receipt_differing_key_paths"]
            ),
            "revision_relation": dict(observation["revision_relation"]),
        }
        if "request_id" in observation:
            pair["request_id"] = observation["request_id"]
        pair_reports.append(pair)
        if not pair["equivalent"]:
            literal_exceptions.append({
                "pair_index": pair_index,
                "shape": pair["shape"],
                "prior_accepted_actions": pair["prior_accepted_actions"],
                "case": pair["case"],
                "differing_key_paths": pair["differing_key_paths"],
            })
        if not pair["receipt_equivalent"]:
            receipt_exceptions.append({
                "pair_index": pair_index,
                "shape": pair["shape"],
                "prior_accepted_actions": pair["prior_accepted_actions"],
                "case": pair["case"],
                "differing_key_paths": pair["receipt_differing_key_paths"],
            })
        relation = pair["revision_relation"]
        if relation["applicable"]:
            relation_pairs_checked += 1
        else:
            relation_pairs_not_applicable += 1
        if not relation["passed"]:
            relation_exceptions.append({
                "pair_index": pair_index,
                "shape": pair["shape"],
                "prior_accepted_actions": pair["prior_accepted_actions"],
                "case": pair["case"],
                "checks": relation["checks"],
                "exceptions": relation["exceptions"],
            })

    literal_status = "PASS" if not literal_exceptions else "FAIL"
    receipt_status = "PASS" if not receipt_exceptions else "FAIL"
    relation_status = "PASS" if not relation_exceptions else "FAIL"
    verdict_block = "\n".join([
        "A: %s (%d exceptions)" % (literal_status, len(literal_exceptions)),
        "B: %s (%d exceptions)" % (receipt_status, len(receipt_exceptions)),
        "revision_relation: %s" % relation_status,
    ])
    return {
        "pairs_compared": len(pair_reports),
        "pairs": pair_reports,
        "A": {
            "status": literal_status,
            "exception_count": len(literal_exceptions),
            "comparison_basis": (
                "Canonical JSON byte equality after deleting only the top-level "
                "receipt and revision keys. The existing comparator's "
                "mode-specific returned state payloads are also excluded: "
                "checkpoint and live_state. Every other response key is compared."
            ),
            "masked_top_level_keys": list(_MASKED_REVISION_KEYS),
            "excluded_mode_specific_state_payload_keys": list(_MASKED_STATE_KEYS),
            "exceptions": literal_exceptions,
        },
        "B": {
            "status": receipt_status,
            "exception_count": len(receipt_exceptions),
            "comparison_basis": (
                "Exact canonical JSON receipt comparison, preserving event order "
                "and all receipt/event fields except receipt.revision, "
                "receipt.request.expected_revision, event.revision, and only the "
                "revision number in event.id values matching event:<rev>:<n>."
            ),
            "masked_revision_paths": [
                "$.receipt.revision",
                "$.receipt.request.expected_revision",
                "$.receipt.events[*].revision",
                "$.receipt.events[*].id revision in event:<rev>:<n>",
            ],
            "exceptions": receipt_exceptions,
        },
        "revision_relation": {
            "status": relation_status,
            "exception_count": len(relation_exceptions),
            "pairs_checked": relation_pairs_checked,
            "pairs_not_applicable": relation_pairs_not_applicable,
            "required_relations": [
                "checkpoint response.revision == prior accepted actions + 1",
                "live_state response.revision == 1 for each fresh-world call",
                "live_state document revision == prior accepted actions + 1",
                "checkpoint receipt/event revisions and event IDs agree with the "
                "checkpoint response revision",
                "live_state receipt/event revisions and event IDs agree with the "
                "fresh-call response revision",
                "checkpoint receipt.request.expected_revision == prior accepted "
                "actions; live_state receipt.request.expected_revision == 0",
            ],
            "exceptions": relation_exceptions,
        },
        "verdict_block": verdict_block,
    }


def _render_masked_equivalence_markdown(report: Mapping[str, Any]) -> str:
    comparison = report["masked_correctness"]
    lines = [
        "# Firelight G1 checkpoint-mode masked equivalence",
        "",
        "```text",
        report["verdict_block"],
        "```",
        "",
        "- Pairs compared: %d" % comparison["pairs_compared"],
        "- Engine: `%s`, SHA-256 `%s`."
        % (
            report["engine"]["engine_name"],
            report["engine"]["engine_sha256"],
        ),
        "- Frozen corpus SHA-256: `%s`."
        % report["input"]["tree_sha256_before"],
        "",
        "## Comparison contract",
        "",
        "- **A (primary):** canonical JSON byte equality after deleting only "
        "top-level `receipt` and `revision`, plus the existing comparator's "
        "mode-specific returned state payload keys `checkpoint` and `live_state`. "
        "All remaining response fields are compared.",
        "- **B (secondary):** receipt fields and events by index are compared "
        "separately. Only the four revision-derived paths listed in "
        "`report.json` are masked.",
        "- **revision_relation:** every action pair checks checkpoint response "
        "revision, fresh-call live_state response revision, live_state document "
        "revision, and internal receipt/event revision consistency. Genesis "
        "pairs are not applicable.",
        "",
        "## Exceptions",
        "",
        "- A: %d pair exceptions."
        % comparison["A"]["exception_count"],
        "- B: %d pair exceptions."
        % comparison["B"]["exception_count"],
        "- revision_relation: %d pair exceptions."
        % comparison["revision_relation"]["exception_count"],
        "",
        "Full per-pair results and every differing key path are in `report.json`.",
        "",
    ]
    return "\n".join(lines)


def _render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Firelight G1 checkpoint-mode evaluation",
        "",
        "- Status: **%s**" % report["status"],
        "- Correctness equivalence: **%s**"
        % report["correctness_equivalence"]["status"],
        "- Full-budget configurations: **%s**"
        % report["budget_summary"]["status"],
        "- Frozen method: %d samples, %d warmups, nearest-rank."
        % (
            report["frozen_method"]["sample_count"],
            report["frozen_method"]["warmup_count"],
        ),
        "- Engine: `%s`, SHA-256 `%s`."
        % (
            report["engine"]["engine_name"],
            report["engine"]["engine_sha256"],
        ),
        "",
        "## Mode model and action",
        "",
        "- **Checkpoint:** after one-time genesis, each per-turn request sends the "
        "stored checkpoint plus one action. The engine replays checkpoint history; "
        "the host does not rebuild or project the world source per turn.",
        "- **live_state:** each per-turn request sends a freshly projected world "
        "source, the stored engine-only document, and the same action. The host "
        "persists the returned live_state document.",
        "- Both modes use one deterministic `record journal ... note` action per "
        "turn, with an explicit existing character and place. Every action must "
        "commit in both modes; semantic responses are compared after excluding "
        "only the mode-specific returned state payload and applying the recorded "
        "revision-numbering check.",
        "- History depth N is exactly N preceding accepted one-action requests. "
        "Each measured trial starts from a frozen depth-N state snapshot; the "
        "trial result is not used by the next sample.",
        "- The reported engine wall is elapsed time around the harness runner: "
        "process spawn, pipes, and engine execution together, not engine CPU time.",
        "",
        "## One-time world initialization",
        "",
        "| Shape | Mode | Host projection ms | Process call ms | Engine wall ms | "
        "Writeback ms | One-time total ms | Persisted bytes |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for world in report["worlds"]:
        for mode in world["modes"]:
            init = mode["initialization"]
            lines.append(
                "| %s | %s | %.3f | %.3f | %.3f | %.3f | %.3f | %d |"
                % (
                    world["shape"],
                    mode["mode"],
                    init["world_source_projection_ns"] / 1_000_000.0,
                    init["process_call_ns"] / 1_000_000.0,
                    init["engine_wall_ns"] / 1_000_000.0,
                    init["writeback_document_ns"] / 1_000_000.0,
                    init["one_time_world_build_total_ns"] / 1_000_000.0,
                    init["persisted_state_bytes"],
                )
            )
    lines.extend([
        "",
        "## Per-turn measurements",
        "",
        "| Shape | Items | Mode | Prior actions | Projection p50/p95 ms | "
        "Process p50/p95 ms | Engine wall p50/p95 ms | "
        "Writeback p50/p95 ms | Total p50/p95 ms | Budget |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for world in report["worlds"]:
        for mode in world["modes"]:
            for depth in mode["depths"]:
                stages = depth["stages"]
                engine_wall = depth["process_substages"]["engine_wall"]
                lines.append(
                    "| %s | %d | %s | %d | %.3f / %.3f | %.3f / %.3f | "
                    "%.3f / %.3f | %.3f / %.3f | %.3f / %.3f | %s |"
                    % (
                        world["shape"],
                        world["item_count"],
                        mode["mode"],
                        depth["prior_accepted_actions"],
                        stages["projection"]["p50_ms"],
                        stages["projection"]["p95_ms"],
                        stages["process_call"]["p50_ms"],
                        stages["process_call"]["p95_ms"],
                        engine_wall["p50_ms"],
                        engine_wall["p95_ms"],
                        stages["writeback_document"]["p50_ms"],
                        stages["writeback_document"]["p95_ms"],
                        stages["total"]["p50_ms"],
                        stages["total"]["p95_ms"],
                        depth["budget_disposition"],
                    )
                )
                sizes = depth["sizes_bytes"]
                state_kind = "checkpoint" if mode["mode"] == "checkpoint" else "live_state"
                lines.append(
                    "| | | | | | | | | | %s bytes in/out: %s / %s; request "
                    "p50/p95: %d / %d bytes; response p50/p95: %d / %d bytes. |"
                    % (
                        state_kind,
                        sizes["state_input_bytes"],
                        sizes["persisted_state"]["p50_bytes"],
                        sizes["request"]["p50_bytes"],
                        sizes["request"]["p95_bytes"],
                        sizes["response_stdout"]["p50_bytes"],
                        sizes["response_stdout"]["p95_bytes"],
                    )
                )
    lines.extend([
        "",
        "## Correctness and revision numbering",
        "",
        "- Normalized semantic equivalence: **%s** (%d mismatches); raw "
        "pre-normalization differing pairs: %d."
        % (
            report["correctness_equivalence"]["status"],
            report["correctness_equivalence"]["mismatch_count"],
            report["correctness_equivalence"]["raw_revision_mismatch_count"],
        ),
        "- Revision numbering: **%s**. %s"
        % (
            report["revision_numbering"]["status"],
            report["revision_numbering"]["interpretation"],
        ),
    ])
    for shape, offsets in report["revision_numbering"]["offsets_by_shape"].items():
        lines.append(
            "- `%s` checkpoint-minus-live_state first-pair offset: `%s`; "
            "observed offsets: `%s`."
            % (
                shape,
                offsets["checkpoint_minus_live_state_first_pair_offset"],
                offsets["observed_offsets"],
            )
        )
    lines.extend([
        "",
        "Revision references: PROTOCOL.md Response/Versioning defines the "
        "world's post-call revision and one increment per committed request; "
        "LIVE_STATE.md Facts and totals defines document revision as the count "
        "of requests that changed the held document. Only response.revision, "
        "receipt.revision, event.revision, and the numeric event-ID prefix are "
        "normalized. `receipt.request.expected_revision` and all other fields "
        "remain compared.",
        "",
        "## Summary",
        "",
        "- Configurations meeting all four ratified stage budgets: %d / %d."
        % (
            len(report["budget_summary"]["configurations_meeting_full_budget"]),
            report["budget_summary"]["configuration_count"],
        ),
        "- Stress-10000 engine-call floor (p50 process wall): checkpoint %.3f ms; "
        "live_state %.3f ms. This is a lower bound for process-call latency; "
        "spawn and host encode/decode still contribute."
        % (
            report["summary"]["stress_engine_call_floor_ms"]["checkpoint"],
            report["summary"]["stress_engine_call_floor_ms"]["live_state"],
        ),
        "- Correctness pairs compared: %d; normalized mismatches: %d; "
        "raw revision mismatches: %d."
        % (
            report["correctness_equivalence"]["pairs_compared"],
            report["correctness_equivalence"]["mismatch_count"],
            report["correctness_equivalence"][
                "raw_revision_mismatch_count"
            ],
        ),
        "- Engine calls: %d measured, %d prefix setup, %d initialization; "
        "evaluation elapsed %.1f seconds."
        % (
            report["summary"]["sample_runtime_estimate"]["engine_calls_measured"],
            report["summary"]["sample_runtime_estimate"][
                "engine_calls_history_prefix_setup"
            ],
            report["summary"]["sample_runtime_estimate"][
                "engine_calls_world_initialization"
            ],
            report["summary"]["sample_runtime_estimate"][
                "evaluation_elapsed_ns"
            ]
            / 1_000_000_000.0,
        ),
        "",
        "## Upstream performance finding",
        "",
        report["upstream_performance_finding"]["finding"],
        "",
        "No upstream contact or provider call was made. Timing is specific to "
        "the local checksum-verified binary and this host.",
        "",
        "## Host and run integrity",
        "",
        "- Platform: `%s`; engine SHA-256: `%s`."
        % (
            report["host"]["platform"],
            report["engine"]["engine_sha256"],
        ),
        "- Load average start/end: `%s` / `%s`; the start guard is %.1f unless "
        "`--allow-load` is supplied."
        % (
            report["host"]["load_average_start"],
            report["host"]["load_average_end"],
            report["host"]["load_average_limit"],
        ),
        "- Frozen corpus tree SHA-256 before/after: `%s` / `%s`."
        % (
            report["input"]["tree_sha256_before"],
            report["input"]["tree_sha256_after"],
        ),
        "- Reports are write-once: `report.json` and `report.md`.",
        "",
        "## Caveats",
        "",
        "- Checkpoint mode replays recorded history on each invocation; the 0, 10, "
        "and 50 depths are bounded evaluations, not a claim about unbounded growth.",
        "- Checkpoint and live_state persist different protocol payloads. Their "
        "persisted-byte sizes are not directly interchangeable.",
        "- Engine wall includes process creation and standard I/O; the protocol "
        "exposes no internal engine-only timer.",
        "- Budgets remain fixed at projection 20/60 ms, process 50/150 ms, "
        "writeback/document 15/40 ms, and total 100/250 ms; no relaxation is "
        "applied.",
        "",
    ])
    return "\n".join(lines)


def _evaluation_out_dir(value: str | Path, run_root: Path) -> Path:
    output_root = harness._run_directory(value)
    if output_root.exists() or output_root.is_symlink():
        raise FileExistsError("refusing to use existing evaluation output directory")
    try:
        output_root.relative_to(run_root)
    except ValueError:
        return output_root
    raise ValueError("evaluation output directory must not be inside the corpus run")


@contextmanager
def _stage_verified_engine(
    engine_info: Mapping[str, Any],
    output_root: Path,
) -> Iterator[Dict[str, Any]]:
    """Stage the verified build only in the new output tree."""
    run_build = output_root / "build"
    run_build.mkdir(parents=True, exist_ok=True)
    if run_build.is_symlink():
        raise ValueError("evaluation build directory must not be a symlink")
    source_engine = Path(engine_info["engine_path"])
    source_build = source_engine.parent
    source_root = Path(engine_info["build_root"])
    with tempfile.TemporaryDirectory(
        prefix=".firelight-checkpoint-mode-engine-",
        dir=str(run_build),
    ) as temporary_directory:
        staged_root = Path(temporary_directory)
        staged_build = staged_root / "build"
        staged_release = staged_root / "release"
        staged_build.mkdir()
        staged_release.mkdir()
        staged_engine = staged_build / str(engine_info["engine_name"])
        shutil.copy2(source_engine, staged_engine)
        shutil.copy2(
            source_build / "build-record.json",
            staged_build / "build-record.json",
        )
        shutil.copy2(
            source_root / "release" / "SHA256SUMS",
            staged_release / "SHA256SUMS",
        )
        staged_info = dict(engine_info)
        staged_info["engine_path"] = harness._validated_engine_path(
            staged_engine,
            output_root,
        )
        yield staged_info


def _validate_corpus_for_evaluation(
    run_root: Path,
) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    tree_sha256_before = harness._tree_sha256(run_root)
    manifest = harness.verify_corpus(run_root)
    frozen_method = harness._verify_frozen_method(run_root, manifest)
    if frozen_method is None:
        raise ValueError("checkpoint-mode evaluation requires a frozen method")
    if (
        manifest.get("measurement_status") not in ("COMPLETE", "BUDGET_MISS")
        or not isinstance(manifest.get("measurement_report"), str)
    ):
        raise ValueError("evaluation requires a verified original G1 measurement")
    tree_sha256_after_verify = harness._tree_sha256(run_root)
    if tree_sha256_before != tree_sha256_after_verify:
        raise ValueError("corpus changed during read-only verification")
    return manifest, frozen_method, tree_sha256_before


def evaluate_checkpoint_modes(
    run_dir: str | Path,
    engine: str | Path,
    out_dir: str | Path,
    *,
    allow_load: bool = False,
) -> Dict[str, Any]:
    """Compare checkpoint and live_state modes using the frozen G1 method."""
    evaluation_started_ns = time.perf_counter_ns()
    load_average_start = _load_average()
    if load_average_start[0] > LOAD_AVERAGE_LIMIT and not allow_load:
        raise ValueError(
            "host load average %.2f exceeds %.1f; pass --allow-load to proceed"
            % (load_average_start[0], LOAD_AVERAGE_LIMIT)
        )

    run_root = harness._run_directory(run_dir)
    if not run_root.is_dir():
        raise ValueError("corpus run directory does not exist: %s" % run_root)
    output_root = _evaluation_out_dir(out_dir, run_root)
    manifest, frozen_method, corpus_hash_before = _validate_corpus_for_evaluation(
        run_root
    )
    engine_info = harness._verified_engine(engine)
    if frozen_method.get("percentile_method") != "nearest-rank":
        raise ValueError("frozen method must use nearest-rank percentiles")
    if (
        type(frozen_method.get("sample_count")) is not int
        or frozen_method["sample_count"] < 1
        or type(frozen_method.get("warmup_count")) is not int
        or frozen_method["warmup_count"] < 0
    ):
        raise ValueError("frozen method sample or warmup count is invalid")
    for stage in MEASURED_STAGES:
        if stage not in frozen_method["budget_ms_p50_p95"]:
            raise ValueError("frozen method is missing the %s budget" % stage)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    output_root.mkdir()
    measurement_started_utc = _timestamp_utc()
    equivalence_observations: List[Dict[str, Any]] = []
    revision_offsets: Dict[str, int | None] = {}
    world_reports: List[Dict[str, Any]] = []
    with _stage_verified_engine(engine_info, output_root) as staged_engine:
        for world in harness._measurement_worlds(run_root, manifest):
            source_projection_started_ns = time.perf_counter_ns()
            world_source, item_count = world["project_world"]()
            source_projection_ns = (
                time.perf_counter_ns() - source_projection_started_ns
            )
            if item_count != world["expected_item_count"]:
                raise ValueError(
                    "projected item count changed for %s" % world["shape"]
                )
            actor_id, place_id, source_sha256 = _validate_initial_world(
                run_root, world, world_source
            )
            source_bytes = world_source.encode("utf-8")
            world_name = str(world["world_source"])
            world_initializations: Dict[str, Dict[str, Any]] = {}
            initial_states: Dict[str, Mapping[str, Any]] = {}
            initialization_responses: Dict[str, Mapping[str, Any]] = {}

            for mode in MODES:
                state, details = _initialize_mode(
                    mode,
                    world_source,
                    world_name,
                    staged_engine,
                    output_root,
                )
                if _state_depth(mode, state) != 0:
                    raise ValueError(
                        "%s genesis state must start at depth zero" % mode
                    )
                initial_states[mode] = state
                world_initializations[mode] = details["initialization"]
                initialization_responses[mode] = details["response"]
            equivalence_observations.append(_equivalence_observation(
                initialization_responses["checkpoint"],
                initialization_responses["live_state"],
                shape=str(world["shape"]),
                prior_actions=0,
                label="genesis",
                revision_offsets=revision_offsets,
            ))

            snapshots = _setup_prefixes(
                world,
                world_source,
                world_name,
                actor_id,
                place_id,
                staged_engine,
                output_root,
                initial_states,
                equivalence_observations,
                revision_offsets,
            )
            depth_reports_by_mode: Dict[str, List[Dict[str, Any]]] = {
                mode: [] for mode in MODES
            }
            total_iterations = (
                frozen_method["sample_count"] + frozen_method["warmup_count"]
            )
            for depth in HISTORY_DEPTHS:
                trial_observations_by_mode: Dict[
                    str, List[Dict[str, Any]]
                ] = {mode: [] for mode in MODES}
                input_sizes_by_mode: Dict[str, int] = {}
                for mode in MODES:
                    base_state = snapshots[mode][depth]
                    if _state_depth(mode, base_state) != depth:
                        raise ValueError(
                            "%s snapshot does not have history depth %d"
                            % (mode, depth)
                        )
                    input_sizes_by_mode[mode] = len(
                        harness._json_bytes(base_state)
                    )
                for iteration in range(total_iterations):
                    paired: Dict[str, Dict[str, Any]] = {}
                    mode_order = (
                        MODES if iteration % 2 == 0 else tuple(reversed(MODES))
                    )
                    for paired_mode in mode_order:
                        result = _measure_turn(
                            paired_mode,
                            snapshots[paired_mode][depth],
                            world,
                            world_source,
                            world_name,
                            actor_id,
                            place_id,
                            staged_engine,
                            output_root,
                            depth=depth,
                            iteration=iteration,
                        )
                        paired[paired_mode] = result
                    request_id = (
                        "neq-checkpoint-mode:%s:depth-%02d-sample-%04d"
                        % (world["shape"], depth, iteration + 1)
                    )
                    equivalence_observations.append(_equivalence_observation(
                        paired["checkpoint"]["response"],
                        paired["live_state"]["response"],
                        shape=str(world["shape"]),
                        prior_actions=depth,
                        label=(
                            "warmup-%04d" % (iteration + 1)
                            if iteration < frozen_method["warmup_count"]
                            else "sample-%04d"
                            % (
                                iteration
                                - frozen_method["warmup_count"]
                                + 1
                            )
                        ),
                        request_id=request_id,
                        revision_offsets=revision_offsets,
                    ))
                    if iteration >= frozen_method["warmup_count"]:
                        for mode in MODES:
                            trial_observations_by_mode[mode].append(paired[mode])
                for mode in MODES:
                    depth_reports_by_mode[mode].append(_summary_for_depth(
                        mode,
                        depth,
                        frozen_method,
                        trial_observations_by_mode[mode],
                        input_sizes_by_mode[mode],
                    ))

            mode_reports = []
            for mode in MODES:
                mode_reports.append({
                    "mode": mode,
                    "per_turn_call": (
                        "stored checkpoint plus one action; world source is not "
                        "rebuilt or sent per turn"
                        if mode == "checkpoint"
                        else (
                            "fresh projected world source plus stored live_state "
                            "document and one action"
                        )
                    ),
                    "persisted_payload": (
                        "checkpoint" if mode == "checkpoint" else "live_state"
                    ),
                    "initialization": {
                        "world_source_projection_ns": source_projection_ns,
                        "one_time_world_build_total_ns": (
                            source_projection_ns
                            + world_initializations[mode]["process_call_ns"]
                            + world_initializations[mode]["writeback_document_ns"]
                        ),
                        **world_initializations[mode],
                    },
                    "depths": depth_reports_by_mode[mode],
                })
            world_reports.append({
                "shape": world["shape"],
                "party_size": world.get("party_size"),
                "item_count": item_count,
                "world_source_path": world_name,
                "world_source_size_utf8_bytes": len(source_bytes),
                "world_source_sha256": source_sha256,
                "modes": mode_reports,
            })

    load_average_end = _load_average()
    corpus_hash_after = harness._tree_sha256(run_root)
    if corpus_hash_after != corpus_hash_before:
        raise ValueError("read-only evaluation changed the frozen corpus tree")

    correctness_equivalence = _correctness_equivalence_report(
        equivalence_observations
    )
    revision_numbering = _revision_numbering_report(equivalence_observations)
    budget_configurations = []
    for world in world_reports:
        for mode in world["modes"]:
            for depth in mode["depths"]:
                if depth["within_full_budget"]:
                    budget_configurations.append({
                        "shape": world["shape"],
                        "mode": mode["mode"],
                        "prior_accepted_actions": depth["prior_accepted_actions"],
                    })
    configuration_count = sum(
        len(mode["depths"])
        for world in world_reports
        for mode in world["modes"]
    )
    stress_engine_floor = {}
    for world in world_reports:
        if world["shape"] != "stress-10000":
            continue
        for mode in world["modes"]:
            depth_zero = next(
                depth for depth in mode["depths"]
                if depth["prior_accepted_actions"] == 0
            )
            stress_engine_floor[mode["mode"]] = (
                depth_zero["process_substages"]["engine_wall"]["p50_ms"]
            )
    engine_wall_by_world = []
    for world in world_reports:
        for mode in world["modes"]:
            for depth in mode["depths"]:
                engine_wall = depth["process_substages"]["engine_wall"]
                engine_wall_by_world.append({
                    "shape": world["shape"],
                    "item_count": world["item_count"],
                    "mode": mode["mode"],
                    "prior_accepted_actions": depth["prior_accepted_actions"],
                    "p50_ms": engine_wall["p50_ms"],
                    "p95_ms": engine_wall["p95_ms"],
                })

    report: Dict[str, Any] = {
        "schema_version": 2,
        "report_kind": "firelight-g1-checkpoint-mode-evaluation",
        "status": "COMPLETE",
        "measurement_started_utc": measurement_started_utc,
        "measurement_finished_utc": _timestamp_utc(),
        "host": {
            "platform": "%s %s %s" % (
                platform.system(),
                platform.release(),
                platform.machine(),
            ),
            "python_version": platform.python_version(),
            "load_average_start": load_average_start,
            "load_average_end": load_average_end,
            "load_average_limit": LOAD_AVERAGE_LIMIT,
            "load_override_used": bool(allow_load),
        },
        "engine": {
            "engine_name": engine_info["engine_name"],
            "engine_sha256": engine_info["engine_sha256"],
            "release_sha256sums_sha256": engine_info[
                "release_sha256sums_sha256"
            ],
            "source_commit": engine_info["source_commit"],
            "platform": engine_info["platform"],
        },
        "input": {
            "run_id": manifest["run_id"],
            "world_shapes": [world["shape"] for world in world_reports],
            "tree_sha256_before": corpus_hash_before,
            "tree_sha256_after": corpus_hash_after,
            "read_only": True,
        },
        "frozen_method": {
            "sample_count": frozen_method["sample_count"],
            "warmup_count": frozen_method["warmup_count"],
            "percentile_method": frozen_method["percentile_method"],
            "method_sha256": frozen_method["method_sha256"],
            "budget_ms_p50_p95": frozen_method["budget_ms_p50_p95"],
            "depths": list(HISTORY_DEPTHS),
            "depth_rule": (
                "N prior accepted one-action requests. Each trial starts from "
                "an immutable depth-N state snapshot and its result is discarded."
            ),
        },
        "protocol": {
            "checkpoint_mode": (
                "One-time world-source genesis, then send the returned checkpoint "
                "and one action per call. The checkpoint contains Genesis, Head, "
                "History, and State; the engine replays History, and the host "
                "keeps the returned checkpoint."
            ),
            "live_state_mode": (
                "Send a freshly projected world source, the prior live_state "
                "document, and one action per call. Persist the returned "
                "engine-only live_state document."
            ),
            "action_grammar": (
                'record journal "<unique-id>" note at "<existing-place>" with '
                '"<existing-character>" text "<deterministic-note>";'
            ),
            "action_reason": (
                "A journal note is small, deterministic, accepted by the "
                "documented grammar, and lives in the engine-owned document in "
                "live_state mode without requiring host canonical character "
                "writeback."
            ),
            "action_scope": (
                "Measurement fixture only; it does not authorize adopting the "
                "journal family in the host runtime."
            ),
            "action_acceptance_checked": True,
            "request_id_policy": (
                "Each action has a unique deterministic request ID. Paired modes "
                "use the same ID and identical action; reusing an ID with changed "
                "content is refused as E_REQUEST_REUSE."
            ),
            "equivalence_fields": (
                "All response fields except the mode-specific checkpoint and "
                "live_state payloads, including receipt and events. Only the "
                "four paths listed in revision_numbering.normalization_scope "
                "may be normalized; all other fields remain compared."
            ),
            "max_engine_calls_per_player_turn": 2,
            "calls_per_measured_turn": 1,
            "initialization_call_is_one_time": True,
            "live_state_request_window_limit": 64,
            "checkpoint_replay_limit_exceeded": False,
        },
        "worlds": world_reports,
        "correctness_equivalence": correctness_equivalence,
        "revision_numbering": revision_numbering,
        "budget_summary": {
            "status": (
                "PASS"
                if len(budget_configurations) == configuration_count
                else "FAIL"
            ),
            "configuration_count": configuration_count,
            "configurations_meeting_full_budget": budget_configurations,
            "budget_relaxation": "PROHIBITED",
        },
        "summary": {
            "stress_engine_call_floor_ms": stress_engine_floor,
            "engine_wall_by_world_size": engine_wall_by_world,
            "sample_runtime_estimate": {
                "engine_calls_per_shape_mode_depth": (
                    frozen_method["sample_count"]
                    + frozen_method["warmup_count"]
                ),
                "history_prefix_calls_per_shape_mode": max(HISTORY_DEPTHS),
                "measured_configurations": configuration_count,
                "engine_calls_measured": (
                    len(world_reports)
                    * len(MODES)
                    * len(HISTORY_DEPTHS)
                    * (
                        frozen_method["sample_count"]
                        + frozen_method["warmup_count"]
                    )
                ),
                "engine_calls_history_prefix_setup": (
                    len(world_reports) * len(MODES) * max(HISTORY_DEPTHS)
                ),
                "engine_calls_world_initialization": (
                    len(world_reports) * len(MODES)
                ),
                "engine_calls_total": (
                    len(world_reports)
                    * len(MODES)
                    * (
                        len(HISTORY_DEPTHS)
                        * (
                            frozen_method["sample_count"]
                            + frozen_method["warmup_count"]
                        )
                        + max(HISTORY_DEPTHS)
                        + 1
                    )
                ),
                "evaluation_elapsed_ns": time.perf_counter_ns()
                - evaluation_started_ns,
            },
        },
        "upstream_performance_finding": {
            "status": "LOCAL_OFFLINE_MEASUREMENT_ONLY",
            "upstream_contact": False,
            "finding": (
                "Engine-process wall time is reported against item count for "
                "checkpoint and live_state modes at each history depth. This is "
                "the wall time around the local verified process invocation "
                "(including spawn and pipes), not a pure in-engine timer; no "
                "claim is made about upstream-host performance."
            ),
            "engine_wall_by_world_size": engine_wall_by_world,
        },
        "caveats": [
            "The frozen sample_count and warmup_count are used at all three depths.",
            "History depths are bounded to 0, 10, and 50 previous accepted actions.",
            "Checkpoint replay cost may grow beyond the measured maximum depth.",
            "Checkpoint and live_state persist different protocol payloads.",
            "The journal action is a measurement fixture only; it does not change "
            "the rule-family adoption decision.",
            "Writeback measures the mode-owned JSON state payload through the "
            "harness writer, not the host's pending-response and canonical-record "
            "write sequence.",
            "The maximum live_state history is 50 prefix requests plus one "
            "independent trial, within the 64-request retention window.",
            "Engine wall includes process spawn and pipes; the protocol exposes no internal engine-only timer.",
            "Load average is checked at start and recorded at end; --allow-load only bypasses the start guard.",
            "No upstream contact, provider call, or network access is used.",
        ],
    }
    harness._write_json_once(output_root / "report.json", report)
    _write_text_once(output_root / "report.md", _render_markdown(report))
    return report


def evaluate_masked_equivalence(
    run_dir: str | Path,
    engine: str | Path,
    out_dir: str | Path,
    *,
    allow_load: bool = False,
) -> Dict[str, Any]:
    """Compare all frozen-method response pairs without collecting timings."""
    load_average_start = _load_average()
    if load_average_start[0] > LOAD_AVERAGE_LIMIT and not allow_load:
        raise ValueError(
            "host load average %.2f exceeds %.1f; pass --allow-load to proceed"
            % (load_average_start[0], LOAD_AVERAGE_LIMIT)
        )

    run_root = harness._run_directory(run_dir)
    if not run_root.is_dir():
        raise ValueError("corpus run directory does not exist: %s" % run_root)
    output_root = _evaluation_out_dir(out_dir, run_root)
    manifest, frozen_method, corpus_hash_before = _validate_corpus_for_evaluation(
        run_root
    )
    engine_info = harness._verified_engine(engine)
    if frozen_method.get("percentile_method") != "nearest-rank":
        raise ValueError("frozen method must use nearest-rank percentiles")
    if (
        type(frozen_method.get("sample_count")) is not int
        or frozen_method["sample_count"] < 1
        or type(frozen_method.get("warmup_count")) is not int
        or frozen_method["warmup_count"] < 0
    ):
        raise ValueError("frozen method sample or warmup count is invalid")
    for stage in MEASURED_STAGES:
        if stage not in frozen_method["budget_ms_p50_p95"]:
            raise ValueError("frozen method is missing the %s budget" % stage)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    output_root.mkdir()
    pair_observations: List[Dict[str, Any]] = []
    world_summaries: List[Dict[str, Any]] = []
    with _stage_verified_engine(engine_info, output_root) as staged_engine:
        for world in harness._measurement_worlds(run_root, manifest):
            world_source, item_count = world["project_world"]()
            if item_count != world["expected_item_count"]:
                raise ValueError(
                    "projected item count changed for %s" % world["shape"]
                )
            actor_id, place_id, source_sha256 = _validate_initial_world(
                run_root, world, world_source
            )
            world_name = str(world["world_source"])
            initial_states: Dict[str, Mapping[str, Any]] = {}
            initial_responses: Dict[str, Mapping[str, Any]] = {}
            for mode in MODES:
                state, response = _initialize_mode_for_equivalence(
                    mode,
                    world_source,
                    world_name,
                    staged_engine,
                    output_root,
                )
                initial_states[mode] = state
                initial_responses[mode] = response
            pair_observations.append(_masked_equivalence_observation(
                initial_responses["checkpoint"],
                initial_responses["live_state"],
                shape=str(world["shape"]),
                prior_actions=0,
                label="genesis",
            ))

            snapshots = _setup_prefixes(
                world,
                world_source,
                world_name,
                actor_id,
                place_id,
                staged_engine,
                output_root,
                initial_states,
                None,
                None,
                masked_observations=pair_observations,
            )
            for depth in HISTORY_DEPTHS:
                for mode in MODES:
                    if _state_depth(mode, snapshots[mode][depth]) != depth:
                        raise ValueError(
                            "%s snapshot does not have history depth %d"
                            % (mode, depth)
                        )
                for iteration in range(
                    frozen_method["sample_count"]
                    + frozen_method["warmup_count"]
                ):
                    label = (
                        "warmup-%04d" % (iteration + 1)
                        if iteration < frozen_method["warmup_count"]
                        else "sample-%04d"
                        % (
                            iteration
                            - frozen_method["warmup_count"]
                            + 1
                        )
                    )
                    pair_observations.append(_masked_trial_pair(
                        world,
                        world_source,
                        world_name,
                        actor_id,
                        place_id,
                        staged_engine,
                        output_root,
                        snapshots,
                        depth=depth,
                        iteration=iteration,
                        label=label,
                    ))
            world_summaries.append({
                "shape": world["shape"],
                "party_size": world.get("party_size"),
                "item_count": item_count,
                "world_source_path": world_name,
                "world_source_sha256": source_sha256,
            })

    corpus_hash_after = harness._tree_sha256(run_root)
    if corpus_hash_after != corpus_hash_before:
        raise ValueError("read-only evaluation changed the frozen corpus tree")
    masked_correctness = _masked_correctness_report(pair_observations)
    all_pass = all(
        masked_correctness[section]["status"] == "PASS"
        for section in ("A", "B", "revision_relation")
    )
    trial_iterations = (
        frozen_method["sample_count"] + frozen_method["warmup_count"]
    )
    expected_pair_count = len(world_summaries) * (
        1 + max(HISTORY_DEPTHS) + len(HISTORY_DEPTHS) * trial_iterations
    )
    if len(pair_observations) != expected_pair_count:
        raise ValueError(
            "masked equivalence compared %d pairs; expected %d"
            % (len(pair_observations), expected_pair_count)
        )

    report: Dict[str, Any] = {
        "schema_version": 1,
        "report_kind": "firelight-g1-checkpoint-mode-masked-equivalence",
        "status": "COMPLETE",
        "verdict": "PASS" if all_pass else "FAIL",
        "verdict_block": masked_correctness["verdict_block"],
        "host": {
            "load_average_start": load_average_start,
            "load_average_limit": LOAD_AVERAGE_LIMIT,
            "load_override_used": bool(allow_load),
        },
        "engine": {
            "engine_name": engine_info["engine_name"],
            "engine_sha256": engine_info["engine_sha256"],
            "release_sha256sums_sha256": engine_info[
                "release_sha256sums_sha256"
            ],
            "source_commit": engine_info["source_commit"],
            "platform": engine_info["platform"],
        },
        "input": {
            "run_id": manifest["run_id"],
            "world_shapes": [world["shape"] for world in world_summaries],
            "tree_sha256_before": corpus_hash_before,
            "tree_sha256_after": corpus_hash_after,
            "read_only": True,
        },
        "frozen_method": {
            "sample_count": frozen_method["sample_count"],
            "warmup_count": frozen_method["warmup_count"],
            "percentile_method": frozen_method["percentile_method"],
            "method_sha256": frozen_method["method_sha256"],
            "depths": list(HISTORY_DEPTHS),
            "depth_rule": (
                "N prior accepted one-action requests. Trial results are "
                "discarded; depth snapshots are immutable."
            ),
        },
        "comparison_scope": {
            "history_prefix_action_pairs_per_shape": max(HISTORY_DEPTHS),
            "independent_trial_depths": list(HISTORY_DEPTHS),
            "trial_iterations_per_depth": trial_iterations,
            "expected_pairs": expected_pair_count,
            "timing_stages_performed": [],
            "mode_state_payload_writeback_performed": False,
        },
        "worlds": world_summaries,
        "masked_correctness": masked_correctness,
    }
    harness._write_json_once(output_root / "report.json", report)
    _write_text_once(
        output_root / "report.md",
        _render_masked_equivalence_markdown(report),
    )
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate Firelight G1 checkpoint and live_state modes"
    )
    parser.add_argument(
        "--run-dir",
        required=True,
        help="read-only frozen G1 corpus under tmp/firelight-g1-offline-spike/",
    )
    parser.add_argument(
        "--engine",
        required=True,
        help="checksum-verified local Firelight apply build",
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="new output directory under tmp/firelight-g1-offline-spike/",
    )
    action_group = parser.add_mutually_exclusive_group()
    action_group.add_argument(
        "--equivalence-only",
        action="store_true",
        help=(
            "run the full masked correctness comparison without timing stages "
            "or state-payload writeback"
        ),
    )
    action_group.add_argument(
        "--timing",
        action="store_true",
        help="run the existing timing evaluation (the default)",
    )
    parser.add_argument(
        "--allow-load",
        action="store_true",
        help="allow evaluation when starting 1-minute load average exceeds 3",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.equivalence_only:
            report = evaluate_masked_equivalence(
                args.run_dir,
                args.engine,
                args.out_dir,
                allow_load=args.allow_load,
            )
        else:
            report = evaluate_checkpoint_modes(
                args.run_dir,
                args.engine,
                args.out_dir,
                allow_load=args.allow_load,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        print("[FAIL] %s" % exc, file=sys.stderr)
        return 1
    if args.equivalence_only:
        print(report["verdict_block"])
        print(
            "[EVALUATION] masked-equivalence=%s pairs=%d report=%s"
            % (
                report["verdict"],
                report["masked_correctness"]["pairs_compared"],
                Path(args.out_dir) / "report.json",
            )
        )
        return 0 if report["verdict"] == "PASS" else 1
    print(
        "[EVALUATION] equivalence=%s budget=%s worlds=%d report=%s"
        % (
            report["correctness_equivalence"]["status"],
            report["budget_summary"]["status"],
            len(report["worlds"]),
            Path(args.out_dir) / "report.json",
        )
    )
    return 0 if report["correctness_equivalence"]["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
