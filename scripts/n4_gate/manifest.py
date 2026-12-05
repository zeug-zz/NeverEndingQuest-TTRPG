# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Validate and bind N4 live manifests without external dependencies.

The SHA-256 digest is computed over the exact manifest file bytes. The digest
does not canonicalize or reserialize JSON, so a Node runner can independently
hash the same bytes with ``crypto`` and detect any byte-level change. Provider
cost caps are positive integer USD cents; decimal strings and floats are refused.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn


HOSTS = ("macos-arm64", "linux-arm64")
CLIENTS = (
    "windows-chrome",
    "windows-edge",
    "linux-chrome",
    "linux-firefox",
    "macos-safari",
    "macos-chrome",
)
SCENARIOS = tuple(f"S{index}" for index in range(1, 9))
PARTY_SHAPES = ("1pc", "4pc")
MAX_SAFE_INTEGER = 9_007_199_254_740_991

REASON_CODES = frozenset(
    {
        "manifest_malformed",
        "manifest_unbounded_cap",
        "manifest_cap_inconsistent",
        "manifest_matrix_incomplete",
        "manifest_matrix_duplicate",
        "manifest_scenario_unknown",
        "manifest_scenario_duplicate",
        "manifest_cell_scenarios_incomplete",
        "manifest_cell_unapproved",
        "manifest_route_undecided",
        "manifest_not_frozen",
        "manifest_digest_mismatch",
        "manifest_target_unsafe",
        "manifest_secret_field",
        "manifest_secret_value",
        "manifest_non_ascii",
        "manifest_port_unsafe",
        "manifest_browser_policy_missing",
        "manifest_seed_missing",
        "manifest_assertions_missing",
        "manifest_party_shape_incomplete",
        "manifest_timeout_invalid",
        "manifest_evidence_schema_invalid",
        "manifest_teardown_incomplete",
    }
)

_HEX_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_SENSITIVE_FIELD_PATTERN = re.compile(
    r"(?:password|passwd|secret|token|credential|cookie|invitation|invite"
    r"|authorization|auth[_-]?header|api[_-]?key|private[_-]?key"
    r"|session[_-]?id)",
    re.IGNORECASE,
)
_SENSITIVE_VALUE_PATTERN = re.compile(
    r"(?:\bpassword\b|\bpasswd\b|\bsecret\b|\btoken\b|\bcredential\b"
    r"|\bcookie\b|\binvitation\b|\binvite\b|https?://"
    r"|(?:^|\W)sk-[A-Za-z0-9]{12,}(?:$|\W)"
    r"|(?:^|\W)gh[pousr]_[A-Za-z0-9]{12,}(?:$|\W))",
    re.IGNORECASE,
)
_DIRECT_LAN_PATTERN = re.compile(r"direct[\s_-]*lan", re.IGNORECASE)
_DNS_LABEL_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_VERSION_PATTERN = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")

_REQUIRED_EVIDENCE_FIELDS = frozenset(
    {
        "run_id",
        "booking_id",
        "source_sha",
        "manifest_id",
        "manifest_version",
        "manifest_sha256",
        "preflight_sha256",
        "worktree_clean",
        "host_platform",
        "host_os_version",
        "client_platform",
        "client_os_version",
        "browser_version",
        "scenario_id",
        "party_shape",
        "seed_identity",
        "expected_assertion_ids",
        "observed_assertion_ids",
        "provider_route",
        "provider_model",
        "provider_attempt_count",
        "provider_reservations",
        "provider_receipts_sha256",
        "provider_retry_or_fallback_status",
        "provider_cost_usd_cents",
        "provider_cost_status",
        "active_character_revision",
        "server_instance_id",
        "state_snapshot_sha256s",
        "external_network_proof_ref",
        "client_egress_sha256",
        "host_egress_sha256",
        "host_lan_cidrs",
        "client_route_proof",
        "dns_public_address_classes",
        "tls_chain_valid",
        "tls_hostname_match",
        "certificate_fingerprint_sha256",
        "proxy_override_absent",
        "hosts_override_absent",
        "tunnel_ingress_peer",
        "artifact_sha256s",
        "teardown_status",
    }
)
_REQUIRED_TEARDOWN_STEPS = frozenset(
    {
        "stop_gate_owned_processes",
        "free_ports_8360_8370",
        "revoke_gate_identity_only",
        "verify_public_target_unreachable",
        "retain_redacted_evidence",
    }
)


class ManifestError(ValueError):
    """A bounded manifest refusal identified only by closed reason codes."""

    def __init__(self, reason: str, *, reasons: tuple[str, ...] | None = None) -> None:
        collected = reasons or (reason,)
        if reason not in REASON_CODES or any(item not in REASON_CODES for item in collected):
            raise ValueError("ManifestError requires a closed reason code")
        self.reason = reason
        self.reasons = tuple(dict.fromkeys(collected))
        super().__init__(self.reason)


@dataclass(frozen=True)
class ManifestValidationResult:
    """Summary returned after a structurally valid manifest is checked."""

    manifest_id: str
    manifest_version: str
    status: str
    freeze_ready: bool


def _fail(reason: str, *, reasons: tuple[str, ...] | None = None) -> NoReturn:
    raise ManifestError(reason, reasons=reasons)


def _check_ascii_text(value: str) -> None:
    if not value.isascii():
        _fail("manifest_non_ascii")


def _walk_manifest(value: object, active_containers: set[int] | None = None) -> None:
    if active_containers is None:
        active_containers = set()
    if isinstance(value, Mapping):
        identity = id(value)
        if identity in active_containers:
            _fail("manifest_malformed")
        active_containers.add(identity)
        for field_name, field_value in value.items():
            if type(field_name) is not str:
                _fail("manifest_malformed")
            _check_ascii_text(field_name)
            if _SENSITIVE_FIELD_PATTERN.search(field_name):
                _fail("manifest_secret_field")
            _walk_manifest(field_value, active_containers)
        active_containers.remove(identity)
        return
    if isinstance(value, list):
        identity = id(value)
        if identity in active_containers:
            _fail("manifest_malformed")
        active_containers.add(identity)
        for item in value:
            _walk_manifest(item, active_containers)
        active_containers.remove(identity)
        return
    if type(value) is str:
        _check_ascii_text(value)
        if _SENSITIVE_VALUE_PATTERN.search(value):
            _fail("manifest_secret_value")
        if _DIRECT_LAN_PATTERN.search(value):
            _fail("manifest_target_unsafe")
        return
    if value is None or type(value) in (bool, int, float):
        return
    _fail("manifest_malformed")


def _require_object(
    value: object, expected_fields: set[str] | frozenset[str]
) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(type(field) is not str for field in value):
        _fail("manifest_malformed")
    if set(value) != set(expected_fields):
        _fail("manifest_malformed")
    return value


def _require_string(value: object, reason: str = "manifest_malformed") -> str:
    if type(value) is not str or not value.strip():
        _fail(reason)
    _check_ascii_text(value)
    return value


def _positive_finite_integer(value: object, reason: str) -> int:
    if type(value) is not int or value <= 0 or value > MAX_SAFE_INTEGER:
        _fail(reason)
    return value


def _validate_public_host(host: object) -> None:
    if type(host) is not str or not host or not host.isascii():
        _fail("manifest_target_unsafe")
    normalized = host.rstrip(".").lower()
    if (
        not normalized
        or "://" in normalized
        or "/" in normalized
        or "\\" in normalized
        or "@" in normalized
        or "%" in normalized
        or _DIRECT_LAN_PATTERN.search(normalized)
    ):
        _fail("manifest_target_unsafe")

    address_text = normalized[1:-1] if normalized.startswith("[") and normalized.endswith("]") else normalized
    try:
        address = ipaddress.ip_address(address_text)
    except ValueError:
        address = None
    if address is not None:
        mapped_address = getattr(address, "ipv4_mapped", None)
        if mapped_address is not None:
            address = mapped_address
        if not address.is_global:
            _fail("manifest_target_unsafe")
        return

    if (
        normalized == "localhost"
        or normalized.endswith(".localhost")
        or normalized.endswith(".local")
        or normalized.endswith(".localdomain")
        or normalized.endswith(".loopback")
        or normalized.endswith(".internal")
        or normalized.endswith(".home.arpa")
        or normalized.endswith(".lan")
        or normalized.endswith(".test")
        or normalized.endswith(".example")
        or normalized.endswith(".invalid")
        or normalized.endswith(".onion")
    ):
        _fail("manifest_target_unsafe")
    if len(normalized) > 253:
        _fail("manifest_target_unsafe")
    labels = normalized.split(".")
    if (
        len(labels) < 2
        or labels[-1].isdigit()
        or re.search(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", normalized)
        or any(_DNS_LABEL_PATTERN.fullmatch(label) is None for label in labels)
    ):
        _fail("manifest_target_unsafe")


def _validate_target_policy(value: object) -> None:
    policy = _require_object(
        value,
        {
            "kind",
            "host",
            "allow_direct_lan",
            "allow_local_targets",
            "require_public_dns",
        },
    )
    if policy["kind"] != "public_https":
        _fail("manifest_target_unsafe")
    if policy["host"] is not None:
        _validate_public_host(policy["host"])
    if (
        type(policy["allow_direct_lan"]) is not bool
        or policy["allow_direct_lan"] is not False
        or type(policy["allow_local_targets"]) is not bool
        or policy["allow_local_targets"] is not False
        or type(policy["require_public_dns"]) is not bool
        or policy["require_public_dns"] is not True
    ):
        _fail("manifest_target_unsafe")


def _validate_caps(value: object) -> None:
    if not isinstance(value, Mapping):
        _fail("manifest_unbounded_cap")
    expected_cap_fields = {
        "per_scenario_per_host_run",
        "per_host_run",
        "both_host_runs",
    }
    if set(value) != {
        "provider_attempts",
        "provider_cost_usd_cents",
        "tunnel_creations_per_host_run",
        "tunnel_creations_both_host_runs",
        "certificate_issuances_per_tunnel_per_day",
        "max_tunnel_interruption_seconds",
    }:
        _fail("manifest_unbounded_cap")

    attempt_values: list[int] = []
    cost_values: list[int] = []
    for field_name, destination in (
        ("provider_attempts", attempt_values),
        ("provider_cost_usd_cents", cost_values),
    ):
        group = value[field_name]
        if not isinstance(group, Mapping):
            _fail("manifest_unbounded_cap")
        if set(group) != expected_cap_fields:
            _fail("manifest_unbounded_cap")
        for cap_name in (
            "per_scenario_per_host_run",
            "per_host_run",
            "both_host_runs",
        ):
            cap = group[cap_name]
            if field_name == "provider_attempts":
                if not isinstance(cap, Mapping) or set(cap) != {"attempts"}:
                    _fail("manifest_unbounded_cap")
                number = _positive_finite_integer(
                    cap["attempts"], "manifest_unbounded_cap"
                )
            else:
                if not isinstance(cap, Mapping) or set(cap) != {"usd_cents"}:
                    _fail("manifest_unbounded_cap")
                number = _positive_finite_integer(
                    cap["usd_cents"], "manifest_unbounded_cap"
                )
            destination.append(number)

    if (
        attempt_values[0] > attempt_values[1]
        or attempt_values[1] > attempt_values[2]
        or cost_values[0] > cost_values[1]
        or cost_values[1] > cost_values[2]
    ):
        _fail("manifest_cap_inconsistent")

    host_tunnels = _positive_finite_integer(
        value["tunnel_creations_per_host_run"], "manifest_unbounded_cap"
    )
    all_tunnels = _positive_finite_integer(
        value["tunnel_creations_both_host_runs"], "manifest_unbounded_cap"
    )
    _positive_finite_integer(
        value["certificate_issuances_per_tunnel_per_day"],
        "manifest_unbounded_cap",
    )
    _positive_finite_integer(
        value["max_tunnel_interruption_seconds"], "manifest_unbounded_cap"
    )
    if host_tunnels > all_tunnels:
        _fail("manifest_cap_inconsistent")


def _validate_timeouts(value: object) -> None:
    timeout_fields = {
        "provider_call_seconds",
        "browser_action_seconds",
        "scenario_seconds",
        "host_run_seconds",
    }
    try:
        timeouts = _require_object(value, timeout_fields)
    except ManifestError:
        _fail("manifest_timeout_invalid")
    for timeout in timeouts.values():
        _positive_finite_integer(timeout, "manifest_timeout_invalid")


def _validate_matrix(value: object) -> list[Mapping[str, object]]:
    if not isinstance(value, Mapping) or set(value) != {"hosts", "clients", "cells"}:
        _fail("manifest_matrix_incomplete")
    hosts = value["hosts"]
    clients = value["clients"]
    cells = value["cells"]
    if (
        not isinstance(hosts, list)
        or not isinstance(clients, list)
        or not isinstance(cells, list)
        or len(hosts) != len(HOSTS)
        or len(clients) != len(CLIENTS)
        or any(type(item) is not str for item in hosts)
        or any(type(item) is not str for item in clients)
        or set(hosts) != set(HOSTS)
        or set(clients) != set(CLIENTS)
        or len(set(hosts)) != len(hosts)
        or len(set(clients)) != len(clients)
        or len(cells) != len(HOSTS) * len(CLIENTS)
    ):
        _fail("manifest_matrix_incomplete")

    expected_cells = {(host, client) for host in HOSTS for client in CLIENTS}
    seen_cells: set[tuple[str, str]] = set()
    checked_cells: list[Mapping[str, object]] = []
    for cell_value in cells:
        try:
            cell = _require_object(
                cell_value,
                {"host", "client", "scenarios", "browser_version_policy", "owner_approved"},
            )
        except ManifestError:
            _fail("manifest_matrix_incomplete")
        host = cell["host"]
        client = cell["client"]
        if type(host) is not str or type(client) is not str:
            _fail("manifest_matrix_incomplete")
        pair = (host, client)
        if pair in seen_cells:
            _fail("manifest_matrix_duplicate")
        seen_cells.add(pair)
        if pair not in expected_cells:
            _fail("manifest_matrix_incomplete")

        scenarios = cell["scenarios"]
        if not isinstance(scenarios, list):
            _fail("manifest_matrix_incomplete")
        if any(type(item) is not str or item not in SCENARIOS for item in scenarios):
            _fail("manifest_scenario_unknown")
        if len(set(scenarios)) != len(scenarios):
            _fail("manifest_scenario_duplicate")
        if client in ("windows-chrome", "windows-edge") and set(scenarios) != set(SCENARIOS):
            _fail("manifest_cell_scenarios_incomplete")

        browser_policy = cell["browser_version_policy"]
        if not isinstance(browser_policy, Mapping) or set(browser_policy) != {
            "release_track",
            "record_exact_version",
        }:
            _fail("manifest_browser_policy_missing")
        if (
            browser_policy["release_track"] != "current_stable"
            or type(browser_policy["record_exact_version"]) is not bool
            or browser_policy["record_exact_version"] is not True
        ):
            _fail("manifest_browser_policy_missing")
        if type(cell["owner_approved"]) is not bool:
            _fail("manifest_malformed")
        checked_cells.append(cell)

    if seen_cells != expected_cells:
        _fail("manifest_matrix_incomplete")
    return checked_cells


def _validate_scenarios(value: object) -> None:
    if not isinstance(value, list) or len(value) != len(SCENARIOS):
        _fail("manifest_scenario_unknown")
    seen: set[str] = set()
    scenario_shapes: dict[str, set[str]] = {}
    for scenario_value in value:
        try:
            scenario = _require_object(
                scenario_value,
                {"id", "name", "party_shapes", "assertion_ids"},
            )
        except ManifestError:
            _fail("manifest_scenario_unknown")
        scenario_id = scenario["id"]
        if type(scenario_id) is not str or scenario_id not in SCENARIOS:
            _fail("manifest_scenario_unknown")
        if scenario_id in seen:
            _fail("manifest_scenario_duplicate")
        seen.add(scenario_id)
        _require_string(scenario["name"])

        shapes = scenario["party_shapes"]
        if (
            not isinstance(shapes, list)
            or not shapes
            or any(type(shape) is not str or shape not in PARTY_SHAPES for shape in shapes)
            or len(set(shapes)) != len(shapes)
        ):
            _fail("manifest_party_shape_incomplete")
        scenario_shapes[scenario_id] = set(shapes)

        assertion_ids = scenario["assertion_ids"]
        if (
            not isinstance(assertion_ids, list)
            or not assertion_ids
            or any(type(assertion_id) is not str or not assertion_id for assertion_id in assertion_ids)
            or len(set(assertion_ids)) != len(assertion_ids)
            or any(not assertion_id.startswith(f"{scenario_id}-") for assertion_id in assertion_ids)
        ):
            _fail("manifest_assertions_missing")

    if seen != set(SCENARIOS):
        _fail("manifest_scenario_unknown")
    for scenario_id in ("S3", "S4", "S8"):
        if scenario_shapes.get(scenario_id) != set(PARTY_SHAPES):
            _fail("manifest_party_shape_incomplete")


def _validate_frozen_requirements(
    status: str,
    cells: list[Mapping[str, object]],
    route: object,
) -> None:
    blockers: list[str] = []
    if status != "frozen":
        blockers.append("manifest_not_frozen")
    if any(cell["owner_approved"] is not True for cell in cells):
        blockers.append("manifest_cell_unapproved")
    if any(not cell["scenarios"] for cell in cells):
        blockers.append("manifest_cell_scenarios_incomplete")
    for cell in cells:
        if cell["client"] in ("windows-chrome", "windows-edge") and set(
            cell["scenarios"]
        ) != set(SCENARIOS):
            blockers.append("manifest_cell_scenarios_incomplete")
            break
    if route is None or (type(route) is str and route.strip().lower() == "n3-luna"):
        blockers.append("manifest_route_undecided")
    if blockers:
        _fail(blockers[0], reasons=tuple(blockers))


def validate_manifest(
    obj: object, *, require_freeze_ready: bool = False
) -> ManifestValidationResult:
    """Validate the closed N4 manifest schema and optional freeze readiness.

    The draft may pass structural checks. Freeze readiness is an additional
    gate and reports all applicable closed reason codes on ``ManifestError``.
    """

    if type(require_freeze_ready) is not bool:
        _fail("manifest_malformed")
    _walk_manifest(obj)
    manifest = _require_object(
        obj,
        {
            "description",
            "manifest_version",
            "manifest_id",
            "status",
            "source_sha_policy",
            "target_policy",
            "ports",
            "matrix",
            "scenarios",
            "seed_identity",
            "model_provider_route",
            "caps",
            "timeouts",
            "evidence_schema",
            "teardown_requirements",
        },
    )

    description = _require_string(manifest["description"])
    manifest_version = _require_string(manifest["manifest_version"])
    if _VERSION_PATTERN.fullmatch(manifest_version) is None:
        _fail("manifest_malformed")
    manifest_id = _require_string(manifest["manifest_id"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", manifest_id):
        _fail("manifest_malformed")
    status = manifest["status"]
    if status not in ("draft", "frozen"):
        _fail("manifest_malformed")
    draft_description = description.startswith("DRAFT only;")
    if (status == "draft") != draft_description:
        _fail("manifest_malformed")

    source_policy = _require_object(
        manifest["source_sha_policy"],
        {"required_format", "clean_worktree", "same_sha_across_host_runs"},
    )
    if (
        source_policy["required_format"] != "full_git_commit_sha"
        or type(source_policy["clean_worktree"]) is not bool
        or source_policy["clean_worktree"] is not True
        or type(source_policy["same_sha_across_host_runs"]) is not bool
        or source_policy["same_sha_across_host_runs"] is not True
    ):
        _fail("manifest_malformed")

    _validate_target_policy(manifest["target_policy"])
    ports = manifest["ports"]
    if not isinstance(ports, Mapping) or set(ports) != {
        "host",
        "player",
        "forbidden",
    }:
        _fail("manifest_port_unsafe")
    if (
        type(ports["host"]) is not int
        or ports["host"] != 8360
        or type(ports["player"]) is not int
        or ports["player"] != 8370
        or ports["forbidden"] != [8357]
    ):
        _fail("manifest_port_unsafe")

    cells = _validate_matrix(manifest["matrix"])
    _validate_scenarios(manifest["scenarios"])

    seed_identity = _require_object(
        manifest["seed_identity"], {"fixture_id", "identity_policy"}
    )
    try:
        _require_string(seed_identity["fixture_id"])
        _require_string(seed_identity["identity_policy"])
    except ManifestError:
        _fail("manifest_seed_missing")

    route = manifest["model_provider_route"]
    if route is not None:
        route = _require_string(route, "manifest_route_undecided")
        if route != route.strip():
            _fail("manifest_route_undecided")

    _validate_caps(manifest["caps"])
    _validate_timeouts(manifest["timeouts"])

    evidence_schema = manifest["evidence_schema"]
    if not isinstance(evidence_schema, Mapping) or set(evidence_schema) != {
        "version",
        "required_fields",
    }:
        _fail("manifest_evidence_schema_invalid")
    if evidence_schema["version"] != "1":
        _fail("manifest_evidence_schema_invalid")
    evidence_fields = evidence_schema["required_fields"]
    if (
        not isinstance(evidence_fields, list)
        or any(type(field) is not str or not field for field in evidence_fields)
        or len(set(evidence_fields)) != len(evidence_fields)
        or not _REQUIRED_EVIDENCE_FIELDS.issubset(set(evidence_fields))
    ):
        _fail("manifest_evidence_schema_invalid")

    teardown = manifest["teardown_requirements"]
    if (
        not isinstance(teardown, list)
        or any(type(step) is not str or not step for step in teardown)
        or len(set(teardown)) != len(teardown)
        or not _REQUIRED_TEARDOWN_STEPS.issubset(set(teardown))
    ):
        _fail("manifest_teardown_incomplete")

    if require_freeze_ready:
        _validate_frozen_requirements(status, cells, route)
    freeze_ready = (
        status == "frozen"
        and all(cell["owner_approved"] is True for cell in cells)
        and all(cell["scenarios"] for cell in cells)
        and route is not None
        and not (type(route) is str and route.strip().lower() == "n3-luna")
    )
    return ManifestValidationResult(
        manifest_id=manifest_id,
        manifest_version=manifest_version,
        status=status,
        freeze_ready=freeze_ready,
    )


def inspect_sensitive_content(value: object) -> tuple[str, ...]:
    """Return closed reasons for sensitive fields, values, or non-ASCII text.

    Evidence bundles share the manifest's detectors but do not share its
    schema. This narrow accessor applies the same patterns to parsed JSON or
    plain text without imposing manifest structure or target-policy rules.
    """

    reasons: set[str] = set()
    pending: list[object] = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Mapping):
            for field_name, field_value in current.items():
                if type(field_name) is not str:
                    reasons.add("manifest_malformed")
                    continue
                if not field_name.isascii():
                    reasons.add("manifest_non_ascii")
                if _SENSITIVE_FIELD_PATTERN.search(field_name):
                    reasons.add("manifest_secret_field")
                pending.append(field_value)
        elif isinstance(current, list):
            pending.extend(current)
        elif type(current) is str:
            if not current.isascii():
                reasons.add("manifest_non_ascii")
            if _SENSITIVE_VALUE_PATTERN.search(current):
                reasons.add("manifest_secret_value")
    return tuple(sorted(reasons))


def manifest_digest(path_or_bytes: str | Path | bytes | bytearray) -> str:
    """Return the lowercase SHA-256 of exact file bytes or supplied bytes."""

    if isinstance(path_or_bytes, (bytes, bytearray)):
        raw_bytes = bytes(path_or_bytes)
    elif isinstance(path_or_bytes, (str, Path)):
        try:
            raw_bytes = Path(path_or_bytes).read_bytes()
        except OSError:
            _fail("manifest_malformed")
    else:
        _fail("manifest_malformed")
    return hashlib.sha256(raw_bytes).hexdigest()


def bind_check(
    manifest_bytes: bytes,
    *,
    booking_digest: str,
    preflight_digest: str,
) -> str:
    """Require both exact lowercase SHA-256 bindings to match these bytes."""

    if type(manifest_bytes) is not bytes:
        _fail("manifest_malformed")
    computed_digest = hashlib.sha256(manifest_bytes).hexdigest()
    booking_is_valid = (
        type(booking_digest) is str
        and _HEX_DIGEST_PATTERN.fullmatch(booking_digest) is not None
    )
    preflight_is_valid = (
        type(preflight_digest) is str
        and _HEX_DIGEST_PATTERN.fullmatch(preflight_digest) is not None
    )
    booking_matches = (
        hmac.compare_digest(computed_digest, booking_digest)
        if booking_is_valid
        else False
    )
    preflight_matches = (
        hmac.compare_digest(computed_digest, preflight_digest)
        if preflight_is_valid
        else False
    )
    if not (booking_matches and preflight_matches):
        _fail("manifest_digest_mismatch")
    return computed_digest


def _reject_json_constant(_: str) -> NoReturn:
    raise ValueError("non-standard JSON constant")


def _reject_duplicate_object_fields(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for field_name, field_value in pairs:
        if field_name in result:
            raise ValueError("duplicate JSON field")
        result[field_name] = field_value
    return result


def _parse_manifest(raw_bytes: bytes) -> object:
    try:
        text = raw_bytes.decode("ascii")
        return json.loads(
            text,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_reject_duplicate_object_fields,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        _fail("manifest_malformed")


def _read_manifest_bytes(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        _fail("manifest_malformed")


def _build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate and bind N4 manifests.")
    commands = parser.add_subparsers(dest="command", required=True)

    digest_parser = commands.add_parser("digest", help="Hash the exact file bytes.")
    digest_parser.add_argument("file")

    validate_parser = commands.add_parser("validate", help="Validate a manifest.")
    validate_parser.add_argument("file")
    validate_parser.add_argument("--freeze-ready", action="store_true")

    bind_parser = commands.add_parser("bind", help="Check booking and preflight digests.")
    bind_parser.add_argument("file")
    bind_parser.add_argument("--booking-digest", required=True)
    bind_parser.add_argument("--preflight-digest", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the provider-free manifest CLI and print only bounded results."""

    arguments = _build_argument_parser().parse_args(argv)
    try:
        if arguments.command == "digest":
            print(manifest_digest(arguments.file))
            return 0

        raw_bytes = _read_manifest_bytes(arguments.file)
        if arguments.command == "validate":
            result = validate_manifest(
                _parse_manifest(raw_bytes),
                require_freeze_ready=arguments.freeze_ready,
            )
            print("freeze-ready" if result.freeze_ready else "valid")
            return 0

        bind_check(
            raw_bytes,
            booking_digest=arguments.booking_digest,
            preflight_digest=arguments.preflight_digest,
        )
        print("bound")
        return 0
    except ManifestError as error:
        print(",".join(error.reasons))
        return 2


if __name__ == "__main__":
    sys.exit(main())
