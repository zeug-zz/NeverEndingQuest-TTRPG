# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free N4 S5/S6 failure-injection orchestration.

This module contains only protocols and scenario logic. It has no concrete
process, tunnel, host, client, or network adapters; future live adapters belong
to the scenario drivers in tasks 5.x and must preserve the injected boundaries.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol


Verdict = Literal["READY_FOR_PRIMARY_REVIEW", "FAIL", "BLOCKED"]
AssertionVerdict = Literal["ok", "failed"]

S5_ASSERTION_IDS = (
    "S5-authoritative-cursor-restored",
    "S5-accepted-action-not-replayed",
    "S5-interruption-within-cap",
)
S6_ASSERTION_IDS = (
    "S6-uncertain-action-not-replayed",
    "S6-instance-identity-changed",
    "S6-stale-client-identity-refused",
)
MAX_TUNNEL_INTERRUPTION_SECONDS = 60
_MAX_SAFE_INTEGER = 9_007_199_254_740_991
_MAX_PROCESS_FIELD_LENGTH = 8192
_MAX_REQUEST_ID_LENGTH = 128

REASON_CODES = frozenset(
    {
        "s5_manifest_caps_invalid",
        "s5_cap_argument_invalid",
        "s5_cap_argument_exceeds_manifest",
        "s5_snapshot_unavailable_before",
        "s5_host_unhealthy_before",
        "s5_work_precondition_unavailable",
        "s5_companion_unavailable",
        "s5_process_table_unavailable",
        "s5_process_table_invalid",
        "s5_owned_companion_unproven",
        "s5_owned_companion_ambiguous",
        "s5_owned_companion_changed",
        "s5_pid_reused",
        "s5_signal_failed",
        "s5_clock_invalid",
        "s5_recovery_wait_failed",
        "s5_recovery_timeout",
        "s5_interruption_cap_exceeded",
        "s5_snapshot_unavailable_after",
        "s5_host_unhealthy_after",
        "s5_reconnect_failed",
        "s5_authoritative_state_mismatch",
        "s5_accepted_action_replayed",
        "s5_interruption_invalid",
        "s6_snapshot_unavailable_before",
        "s6_host_unhealthy_before",
        "s6_identity_precondition_unavailable",
        "s6_ack_cut_failed",
        "s6_submission_failed",
        "s6_ack_loss_not_observed",
        "s6_owned_restart_failed",
        "s6_reconnect_failed",
        "s6_stale_probe_unavailable",
        "s6_snapshot_unavailable_after",
        "s6_host_unhealthy_after",
        "s6_uncertain_action_replayed",
        "s6_canonical_mutation_exceeded",
        "s6_canonical_diff_inconsistent",
        "s6_instance_identity_unchanged",
        "s6_session_epoch_unchanged",
        "s6_stale_session_accepted",
        "s6_stale_asset_accepted",
    }
)
_BLOCKED_REASONS = frozenset(
    {
        "s5_manifest_caps_invalid",
        "s5_cap_argument_invalid",
        "s5_cap_argument_exceeds_manifest",
        "s5_snapshot_unavailable_before",
        "s5_work_precondition_unavailable",
        "s5_companion_unavailable",
        "s5_process_table_unavailable",
        "s5_process_table_invalid",
        "s5_owned_companion_unproven",
        "s5_owned_companion_ambiguous",
        "s5_owned_companion_changed",
        "s5_pid_reused",
        "s5_clock_invalid",
        "s5_recovery_wait_failed",
        "s5_snapshot_unavailable_after",
        "s5_reconnect_failed",
        "s5_interruption_invalid",
        "s6_snapshot_unavailable_before",
        "s6_identity_precondition_unavailable",
        "s6_ack_cut_failed",
        "s6_submission_failed",
        "s6_ack_loss_not_observed",
        "s6_stale_probe_unavailable",
        "s6_snapshot_unavailable_after",
        "s6_reconnect_failed",
    }
)


class AdapterFailure(RuntimeError):
    """A deterministic adapter failure with no untrusted diagnostic payload."""


class ProcessTable(Protocol):
    """Return a complete census including the owned host and companion candidates.

    A concrete adapter must fail closed if its native process observation is
    incomplete and must compare PID/start-time identity before and after reading
    executable/argv facts. This mirrors N3's PID-reuse guard. This task
    intentionally supplies no concrete implementation.
    """

    def snapshot(self) -> Sequence[ProcessRecord]: ...


class Signaler(Protocol):
    """The sole injected seam that may send the companion SIGKILL."""

    def send_kill(self, pid: int) -> None: ...


class Clock(Protocol):
    """Monotonic time and sleep supplied by the caller."""

    def monotonic(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


class HostAdapter(Protocol):
    """Read canonical host state and perform explicitly owned test actions."""

    def snapshot(self) -> HostSnapshot: ...

    def restart_owned_server(self) -> None: ...

    def cut_ack_next_submission(self) -> None: ...


class TunnelAdapter(Protocol):
    """Observe the companion and wait for bounded recovery."""

    def companion_status(self) -> CompanionStatus: ...

    def wait_recovered(self, deadline: float, clock: Clock) -> bool: ...


class ClientAdapter(Protocol):
    """Perform deterministic client probes without a gameplay provider.

    Stale probes receive the pre-restart epoch/build/asset identity explicitly
    but must never copy those values into result evidence.
    """

    def reconnect(self) -> ReconnectObservation: ...

    def attempt_stale_session(
        self, prior_identity: PriorClientIdentity
    ) -> StaleIdentityProbe: ...

    def attempt_stale_asset(
        self, prior_identity: PriorClientIdentity
    ) -> StaleIdentityProbe: ...

    def submit_request(self, request_id: str) -> SubmissionObservation: ...


@dataclass(frozen=True)
class ProcessRecord:
    """One process observation; argv and executable identity are never emitted."""

    pid: int
    parent_pid: int
    uid: int
    start_time: float
    executable_identity: str = field(repr=False)
    argv: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class HostProcessIdentity:
    """Expected identity for the already-owned host parent process."""

    pid: int
    start_time: float
    executable_identity: str = field(repr=False)
    argv: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class OwnedCompanionPolicy:
    """Exact ownership facts required before the injected signal is allowed."""

    owner_uid: int
    host: HostProcessIdentity
    companion_executable_identity: str = field(repr=False)
    companion_argv: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class RequestReceipt:
    """Canonical receipt counters for one request identifier."""

    request_id: str = field(repr=False)
    request_count: int
    receipt_count: int
    applied_count: int
    mutation_count: int
    duplicate_count: int


@dataclass(frozen=True)
class HostSnapshot:
    """Read-only canonical state required by the S5/S6 evaluators."""

    canonical_state_digests: Mapping[str, str]
    receipts: tuple[RequestReceipt, ...]
    instance_id: str
    session_epoch: str = field(repr=False)
    client_build_id: str = field(repr=False)
    asset_identity: str = field(repr=False)
    event_cursor: int
    active_pc: str
    active_pc_revision: int
    combat_state_digest: str
    busy_state: bool
    healthy: bool
    pending_request_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompanionStatus:
    ready: bool


@dataclass(frozen=True)
class ReconnectObservation:
    connected: bool
    event_cursor: int
    canonical_state_digests: Mapping[str, str]
    active_pc: str
    active_pc_revision: int
    combat_state_digest: str
    busy_state: bool


@dataclass(frozen=True)
class SubmissionObservation:
    request_id: str = field(repr=False)
    attempt_count: int
    admitted: bool
    committed: bool
    acknowledgement_lost: bool


@dataclass(frozen=True)
class StaleIdentityProbe:
    accepted: bool
    refused: bool
    reauth_required: bool
    forces_reload: bool


@dataclass(frozen=True)
class PriorClientIdentity:
    """Non-serialized client identities captured before the restart."""

    session_epoch: str = field(repr=False)
    client_build_id: str = field(repr=False)
    asset_identity: str = field(repr=False)


@dataclass(frozen=True)
class S6Probes:
    request_id: str = field(repr=False)
    submission: SubmissionObservation
    reconnect: ReconnectObservation
    stale_session: StaleIdentityProbe
    stale_asset: StaleIdentityProbe


@dataclass(frozen=True)
class TargetCheck:
    observation: int
    matching_candidates: int
    result: str
    identity_hash: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "observation": self.observation,
            "matching_candidates": self.matching_candidates,
            "result": self.result,
            "identity_hash": self.identity_hash,
        }


@dataclass(frozen=True)
class InterruptionRecord:
    start: float | None
    end: float | None
    seconds: float | None
    pid_identity_hash: str | None
    target_checks: tuple[TargetCheck, ...]
    signal_attempted: bool
    signal_sent: bool
    effective_cap_seconds: int
    accepted_request_id: str = field(repr=False)
    pending_request_id: str = field(repr=False)
    reconnect: ReconnectObservation | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, object]:
        """Return bounded, non-sensitive result evidence."""

        return {
            "start": self.start,
            "end": self.end,
            "seconds": self.seconds,
            "effective_cap_seconds": self.effective_cap_seconds,
            "pid_identity_hash": self.pid_identity_hash,
            "target_checks": [check.to_dict() for check in self.target_checks],
            "signal_sent": self.signal_sent,
        }


@dataclass(frozen=True)
class ManifestCaps:
    max_tunnel_interruption_seconds: int

    def __post_init__(self) -> None:
        value = self.max_tunnel_interruption_seconds
        if (
            type(value) is not int
            or value <= 0
            or value > _MAX_SAFE_INTEGER
        ):
            raise ValueError("manifest_interruption_cap_invalid")

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> ManifestCaps:
        """Read the maximum interruption cap from the manifest ``caps`` object."""

        cap = value.get("max_tunnel_interruption_seconds")
        if type(cap) is not int:
            raise ValueError("manifest_interruption_cap_invalid")
        return cls(max_tunnel_interruption_seconds=cap)


@dataclass(frozen=True)
class FailureInjectionAdapters:
    process_table: ProcessTable
    signaler: Signaler
    clock: Clock
    host: HostAdapter
    tunnel: TunnelAdapter
    client: ClientAdapter


@dataclass(frozen=True)
class Outcome:
    verdict: Verdict
    reasons: tuple[str, ...]
    assertion_rows: tuple[Mapping[str, object], ...] = ()
    interruption: InterruptionRecord | None = None
    failure_injection: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        if self.verdict not in {
            "READY_FOR_PRIMARY_REVIEW",
            "FAIL",
            "BLOCKED",
        }:
            raise ValueError("failure injection requires a closed verdict")
        if self.reasons != tuple(sorted(set(self.reasons))):
            raise ValueError("failure injection reasons must be unique and sorted")
        if any(reason not in REASON_CODES for reason in self.reasons):
            raise ValueError("failure injection requires closed reason codes")
        for row in self.assertion_rows:
            if set(row) != {"id", "expected", "observed", "verdict"}:
                raise ValueError("failure injection assertion row is invalid")

    def to_result_fields(self) -> dict[str, object]:
        """Map scenario rows and bounded injection metadata into result.json."""

        fields: dict[str, object] = {
            "assertions": [dict(row) for row in self.assertion_rows]
        }
        if self.interruption is not None:
            fields["failure_injection"] = {
                "schema": "n4-failure-injection.v1",
                "scenario_id": "S5",
                "interruption": self.interruption.to_dict(),
            }
        elif self.failure_injection is not None:
            fields["failure_injection"] = dict(self.failure_injection)
        return fields


def _outcome(
    reasons: Sequence[str] = (),
    *,
    assertion_rows: Sequence[Mapping[str, object]] = (),
    interruption: InterruptionRecord | None = None,
    failure_injection: Mapping[str, object] | None = None,
) -> Outcome:
    normalized = tuple(sorted(set(reasons)))
    if any(reason not in REASON_CODES for reason in normalized):
        raise ValueError("failure injection requires closed reason codes")
    if any(reason not in _BLOCKED_REASONS for reason in normalized):
        verdict: Verdict = "FAIL"
    elif normalized:
        verdict = "BLOCKED"
    else:
        verdict = "READY_FOR_PRIMARY_REVIEW"
    return Outcome(
        verdict=verdict,
        reasons=normalized,
        assertion_rows=tuple(assertion_rows),
        interruption=interruption,
        failure_injection=failure_injection,
    )


def _row(
    assertion_id: str,
    expected: str,
    observed: str,
    passed: bool,
) -> dict[str, object]:
    return {
        "id": assertion_id,
        "expected": expected,
        "observed": observed,
        "verdict": "ok" if passed else "failed",
    }


def _valid_text(value: object, *, max_length: int = 512) -> bool:
    return bool(
        type(value) is str
        and value
        and len(value) <= max_length
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
    )


def _valid_request_id(value: object) -> bool:
    return bool(
        _valid_text(value, max_length=_MAX_REQUEST_ID_LENGTH)
        and str(value).isascii()
    )


def _valid_process_record(record: object) -> bool:
    return bool(
        isinstance(record, ProcessRecord)
        and type(record.pid) is int
        and record.pid > 0
        and type(record.parent_pid) is int
        and record.parent_pid >= 0
        and type(record.uid) is int
        and record.uid >= 0
        and type(record.start_time) in (int, float)
        and not isinstance(record.start_time, bool)
        and math.isfinite(float(record.start_time))
        and record.start_time > 0
        and _valid_text(record.executable_identity, max_length=_MAX_PROCESS_FIELD_LENGTH)
        and isinstance(record.argv, tuple)
        and bool(record.argv)
        and len(record.argv) <= 128
        and all(
            _valid_text(argument, max_length=_MAX_PROCESS_FIELD_LENGTH)
            for argument in record.argv
        )
    )


def _valid_host_identity(policy: OwnedCompanionPolicy) -> bool:
    host = policy.host
    return bool(
        type(policy.owner_uid) is int
        and policy.owner_uid >= 0
        and type(host.pid) is int
        and host.pid > 0
        and type(host.start_time) in (int, float)
        and not isinstance(host.start_time, bool)
        and math.isfinite(float(host.start_time))
        and host.start_time > 0
        and _valid_text(
            host.executable_identity, max_length=_MAX_PROCESS_FIELD_LENGTH
        )
        and isinstance(host.argv, tuple)
        and bool(host.argv)
        and all(
            _valid_text(argument, max_length=_MAX_PROCESS_FIELD_LENGTH)
            for argument in host.argv
        )
        and _valid_text(
            policy.companion_executable_identity,
            max_length=_MAX_PROCESS_FIELD_LENGTH,
        )
        and isinstance(policy.companion_argv, tuple)
        and bool(policy.companion_argv)
        and all(
            _valid_text(argument, max_length=_MAX_PROCESS_FIELD_LENGTH)
            for argument in policy.companion_argv
        )
    )


def _identity_hash(record: ProcessRecord) -> str:
    fields = (
        str(record.pid),
        str(record.parent_pid),
        str(record.uid),
        format(float(record.start_time), ".17g"),
        record.executable_identity,
        *record.argv,
    )
    return hashlib.sha256("\0".join(fields).encode("utf-8")).hexdigest()


def _same_process(first: ProcessRecord, second: ProcessRecord) -> bool:
    return bool(
        first.pid == second.pid
        and first.parent_pid == second.parent_pid
        and first.uid == second.uid
        and first.start_time == second.start_time
        and first.executable_identity == second.executable_identity
        and first.argv == second.argv
    )


def _select_owned_companion(
    table: ProcessTable,
    policy: OwnedCompanionPolicy,
    observation: int,
) -> tuple[ProcessRecord | None, TargetCheck, str | None]:
    try:
        records = table.snapshot()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        check = TargetCheck(observation, 0, "observation_unavailable", None)
        return None, check, "s5_process_table_unavailable"

    if (
        not isinstance(records, Sequence)
        or isinstance(records, (str, bytes, bytearray))
        or any(not _valid_process_record(record) for record in records)
        or len({record.pid for record in records}) != len(records)
    ):
        check = TargetCheck(observation, 0, "observation_invalid", None)
        return None, check, "s5_process_table_invalid"

    host = policy.host
    hosts = [
        record
        for record in records
        if record.pid == host.pid
        and record.uid == policy.owner_uid
        and record.start_time == host.start_time
        and record.executable_identity == host.executable_identity
        and record.argv == host.argv
    ]
    if len(hosts) != 1:
        check = TargetCheck(observation, 0, "owned_host_unproven", None)
        return None, check, "s5_owned_companion_unproven"

    matches = [
        record
        for record in records
        if record.pid != host.pid
        and record.parent_pid == host.pid
        and record.uid == policy.owner_uid
        and record.start_time > host.start_time
        and record.executable_identity == policy.companion_executable_identity
        and record.argv == policy.companion_argv
    ]
    if len(matches) == 0:
        check = TargetCheck(observation, 0, "target_unproven", None)
        return None, check, "s5_owned_companion_unproven"
    if len(matches) != 1:
        check = TargetCheck(observation, len(matches), "target_ambiguous", None)
        return None, check, "s5_owned_companion_ambiguous"

    target = matches[0]
    check = TargetCheck(
        observation,
        1,
        "target_verified",
        _identity_hash(target),
    )
    return target, check, None


def _pid_was_reused(first: ProcessRecord, second: ProcessRecord) -> bool:
    return bool(first.pid == second.pid and first.start_time != second.start_time)


def _receipt_matches(snapshot: HostSnapshot, request_id: str) -> list[RequestReceipt]:
    return [
        receipt for receipt in snapshot.receipts if receipt.request_id == request_id
    ]


def _receipt_counters_valid(receipt: RequestReceipt) -> bool:
    return all(
        type(value) is int and value >= 0
        for value in (
            receipt.request_count,
            receipt.receipt_count,
            receipt.applied_count,
            receipt.mutation_count,
            receipt.duplicate_count,
        )
    )


def _valid_snapshot(snapshot: object) -> bool:
    if not isinstance(snapshot, HostSnapshot):
        return False
    if (
        type(snapshot.healthy) is not bool
        or not _valid_text(snapshot.instance_id)
        or not _valid_text(snapshot.session_epoch)
        or not _valid_text(snapshot.client_build_id)
        or not _valid_text(snapshot.asset_identity)
        or type(snapshot.event_cursor) is not int
        or snapshot.event_cursor < 0
        or not _valid_text(snapshot.active_pc)
        or type(snapshot.active_pc_revision) is not int
        or snapshot.active_pc_revision < 0
        or not _valid_text(snapshot.combat_state_digest)
        or type(snapshot.busy_state) is not bool
        or not isinstance(snapshot.canonical_state_digests, Mapping)
        or not snapshot.canonical_state_digests
        or any(
            not _valid_text(key)
            or not _valid_digest(value)
            for key, value in snapshot.canonical_state_digests.items()
        )
        or not isinstance(snapshot.receipts, tuple)
        or any(
            not isinstance(receipt, RequestReceipt)
            or not _valid_request_id(receipt.request_id)
            or not _receipt_counters_valid(receipt)
            for receipt in snapshot.receipts
        )
        or not isinstance(snapshot.pending_request_ids, tuple)
        or any(not _valid_request_id(item) for item in snapshot.pending_request_ids)
    ):
        return False
    return True


def _valid_digest(value: object) -> bool:
    return bool(
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _valid_reconnect(value: object) -> bool:
    return bool(
        isinstance(value, ReconnectObservation)
        and type(value.connected) is bool
        and type(value.event_cursor) is int
        and value.event_cursor >= 0
        and isinstance(value.canonical_state_digests, Mapping)
        and bool(value.canonical_state_digests)
        and all(
            _valid_text(key) and _valid_digest(digest)
            for key, digest in value.canonical_state_digests.items()
        )
        and _valid_text(value.active_pc)
        and type(value.active_pc_revision) is int
        and value.active_pc_revision >= 0
        and _valid_text(value.combat_state_digest)
        and type(value.busy_state) is bool
    )


def _reconnect_matches_snapshot(
    reconnect: ReconnectObservation, snapshot: HostSnapshot
) -> bool:
    return bool(
        _valid_reconnect(reconnect)
        and reconnect.connected
        and reconnect.event_cursor == snapshot.event_cursor
        and dict(reconnect.canonical_state_digests)
        == dict(snapshot.canonical_state_digests)
        and reconnect.active_pc == snapshot.active_pc
        and reconnect.active_pc_revision == snapshot.active_pc_revision
        and reconnect.combat_state_digest == snapshot.combat_state_digest
        and reconnect.busy_state is snapshot.busy_state
    )


def _cap_seconds(caps: ManifestCaps | Mapping[str, object]) -> int:
    if isinstance(caps, ManifestCaps):
        return caps.max_tunnel_interruption_seconds
    if isinstance(caps, Mapping):
        return ManifestCaps.from_mapping(caps).max_tunnel_interruption_seconds
    raise ValueError("manifest_interruption_cap_invalid")


def _effective_cap(manifest_cap: int, requested_cap: int | None) -> int:
    values = [manifest_cap, MAX_TUNNEL_INTERRUPTION_SECONDS]
    if requested_cap is not None:
        values.append(requested_cap)
    return min(values)


def evaluate_s5(
    before: HostSnapshot,
    after: HostSnapshot,
    interruption: InterruptionRecord,
    caps: ManifestCaps | Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    """Purely evaluate the three manifest-declared S5 assertions."""

    manifest_cap = _cap_seconds(caps)
    effective_cap = min(
        manifest_cap,
        MAX_TUNNEL_INTERRUPTION_SECONDS,
        interruption.effective_cap_seconds,
    )
    reconnect = interruption.reconnect
    authoritative = bool(
        _valid_snapshot(after)
        and _valid_reconnect(reconnect)
        and reconnect.connected
        and reconnect.event_cursor == after.event_cursor
        and dict(reconnect.canonical_state_digests)
        == dict(after.canonical_state_digests)
        and reconnect.active_pc == after.active_pc
        and reconnect.active_pc_revision == after.active_pc_revision
        and reconnect.combat_state_digest == after.combat_state_digest
        and reconnect.busy_state is after.busy_state
    )

    accepted_id = interruption.accepted_request_id
    accepted_before = _receipt_matches(before, accepted_id)
    accepted_after = _receipt_matches(after, accepted_id)
    accepted_not_replayed = bool(
        len(accepted_before) == 1
        and len(accepted_after) == 1
        and accepted_before[0].applied_count >= 1
        and accepted_after[0].applied_count == accepted_before[0].applied_count
        and accepted_after[0].request_count == accepted_before[0].request_count
        and accepted_after[0].receipt_count == accepted_before[0].receipt_count
        and accepted_after[0].mutation_count == accepted_before[0].mutation_count
        and accepted_after[0].duplicate_count == accepted_before[0].duplicate_count
        and accepted_after[0].duplicate_count == 0
    )

    elapsed_valid = bool(
        interruption.start is not None
        and interruption.end is not None
        and interruption.seconds is not None
        and math.isfinite(interruption.start)
        and math.isfinite(interruption.end)
        and math.isfinite(interruption.seconds)
        and interruption.end >= interruption.start
        and interruption.seconds >= 0
        and math.isclose(
            interruption.end - interruption.start,
            interruption.seconds,
            rel_tol=0.0,
            abs_tol=0.000001,
        )
    )
    within_cap = bool(
        interruption.signal_sent
        and elapsed_valid
        and interruption.seconds is not None
        and interruption.seconds <= effective_cap
    )

    return (
        _row(
            S5_ASSERTION_IDS[0],
            "reconnect matches authoritative cursor, snapshot digests, active PC, combat, and busy state",
            "matched" if authoritative else "not_matched",
            authoritative,
        ),
        _row(
            S5_ASSERTION_IDS[1],
            "accepted request counts and receipt show no replay or duplicate mutation",
            "unchanged_without_duplicate" if accepted_not_replayed else "replay_or_duplicate_observed",
            accepted_not_replayed,
        ),
        _row(
            S5_ASSERTION_IDS[2],
            "interruption duration is within the manifest cap",
            (
                "within_cap"
                if within_cap
                else "outside_cap_or_duration_unavailable"
            ),
            within_cap,
        ),
    )


def _stale_session_refused(probe: StaleIdentityProbe) -> bool:
    return bool(
        not probe.accepted and (probe.refused or probe.reauth_required)
    )


def _stale_asset_refused(probe: StaleIdentityProbe) -> bool:
    return bool(not probe.accepted and (probe.refused or probe.forces_reload))


def _canonical_diff(
    before: HostSnapshot, after: HostSnapshot
) -> tuple[str, ...]:
    names = set(before.canonical_state_digests) | set(after.canonical_state_digests)
    return tuple(
        sorted(
            name
            for name in names
            if before.canonical_state_digests.get(name)
            != after.canonical_state_digests.get(name)
        )
    )


def evaluate_s6(
    before: HostSnapshot,
    after: HostSnapshot,
    probes: S6Probes,
) -> tuple[dict[str, object], ...]:
    """Purely evaluate the three manifest-declared S6 assertions."""

    before_receipts = _receipt_matches(before, probes.request_id)
    after_receipts = _receipt_matches(after, probes.request_id)
    receipt = after_receipts[0] if len(after_receipts) == 1 else None
    submission = probes.submission
    request_observed_once = bool(
        not before_receipts
        and len(after_receipts) == 1
        and receipt is not None
        and receipt.request_count == 1
        and receipt.receipt_count == 1
        and submission.request_id == probes.request_id
        and submission.attempt_count == 1
        and submission.admitted
        and submission.committed is True
        and submission.acknowledgement_lost
        and receipt.duplicate_count == 0
        and receipt.applied_count <= 1
        and receipt.mutation_count <= 1
    )
    changed_digests = _canonical_diff(before, after)
    diff_consistent = bool(
        receipt is not None
        and (
            (receipt.mutation_count == 0 and not changed_digests)
            or (receipt.mutation_count == 1 and bool(changed_digests))
        )
    )
    no_more_than_one_mutation = bool(
        request_observed_once
        and receipt is not None
        and receipt.mutation_count <= 1
        and receipt.applied_count <= 1
        and diff_consistent
    )
    reconnect_ok = _reconnect_matches_snapshot(probes.reconnect, after)
    stale_session_ok = _stale_session_refused(probes.stale_session)
    stale_asset_ok = _stale_asset_refused(probes.stale_asset)
    session_epoch_changed = before.session_epoch != after.session_epoch
    stale_identity_ok = (
        reconnect_ok
        and session_epoch_changed
        and stale_session_ok
        and stale_asset_ok
    )
    instance_changed = bool(before.instance_id != after.instance_id)

    return (
        _row(
            S6_ASSERTION_IDS[0],
            "one client submission, one request receipt, and at most one canonical mutation",
            "single_request_at_most_one_mutation"
            if no_more_than_one_mutation
            else "replay_or_mutation_evidence_invalid",
            no_more_than_one_mutation,
        ),
        _row(
            S6_ASSERTION_IDS[1],
            "owned-server restart changes server instance identity",
            "changed" if instance_changed else "unchanged",
            instance_changed,
        ),
        _row(
            S6_ASSERTION_IDS[2],
            "client reconnects with a changed session epoch; stale session is refused or requires reauth and stale asset is refused or reloads",
            "stale_identities_refused_or_reloaded"
            if stale_identity_ok
            else "stale_identity_or_epoch_unhandled",
            stale_identity_ok,
        ),
    )


def _rows_failed(rows: Sequence[Mapping[str, object]]) -> bool:
    return any(row.get("verdict") != "ok" for row in rows)


def _new_interruption_record(
    *,
    effective_cap: int,
    accepted_request_id: str,
    pending_request_id: str,
    checks: Sequence[TargetCheck] = (),
    target: ProcessRecord | None = None,
    start: float | None = None,
    end: float | None = None,
    signal_attempted: bool = False,
    signal_sent: bool = False,
    reconnect: ReconnectObservation | None = None,
) -> InterruptionRecord:
    seconds = (
        end - start
        if start is not None and end is not None and end >= start
        else None
    )
    return InterruptionRecord(
        start=start,
        end=end,
        seconds=seconds,
        pid_identity_hash=_identity_hash(target) if target is not None else None,
        target_checks=tuple(checks),
        signal_attempted=signal_attempted,
        signal_sent=signal_sent,
        effective_cap_seconds=effective_cap,
        accepted_request_id=accepted_request_id,
        pending_request_id=pending_request_id,
        reconnect=reconnect,
    )


def _clock_value(clock: Clock) -> float | None:
    try:
        value = clock.monotonic()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return None
    if (
        type(value) not in (int, float)
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        or value < 0
    ):
        return None
    return float(value)


def _snapshot_once(host: HostAdapter) -> HostSnapshot | None:
    try:
        snapshot = host.snapshot()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return None
    return snapshot if _valid_snapshot(snapshot) else None


def _reason_from_s5_rows(rows: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
    reasons: list[str] = []
    for row in rows:
        if row.get("verdict") == "ok":
            continue
        assertion_id = row.get("id")
        if assertion_id == S5_ASSERTION_IDS[0]:
            reasons.append("s5_authoritative_state_mismatch")
        elif assertion_id == S5_ASSERTION_IDS[1]:
            reasons.append("s5_accepted_action_replayed")
        elif assertion_id == S5_ASSERTION_IDS[2]:
            reasons.append("s5_interruption_cap_exceeded")
    return tuple(reasons)


def run_s5(
    adapters: FailureInjectionAdapters,
    manifest_caps: ManifestCaps | Mapping[str, object],
    owned_companion: OwnedCompanionPolicy,
    *,
    accepted_request_id: str,
    pending_request_id: str,
    max_interruption_seconds: int | None = None,
) -> Outcome:
    """Run one injected S5 tunnel-companion interruption and recovery check.

    The process census and ownership checks are repeated three times: two
    identical positive observations followed by an immediate final
    revalidation. This function calls only the injected Signaler; it never
    directly signals a process and never retries an injection.
    """

    try:
        manifest_cap = _cap_seconds(manifest_caps)
    except (TypeError, ValueError):
        return _outcome(("s5_manifest_caps_invalid",))
    if (
        max_interruption_seconds is not None
        and (
            type(max_interruption_seconds) is not int
            or max_interruption_seconds <= 0
        )
    ):
        return _outcome(("s5_cap_argument_invalid",))
    if (
        max_interruption_seconds is not None
        and max_interruption_seconds > manifest_cap
    ):
        return _outcome(("s5_cap_argument_exceeds_manifest",))
    if (
        not _valid_request_id(accepted_request_id)
        or not _valid_request_id(pending_request_id)
        or accepted_request_id == pending_request_id
        or not _valid_host_identity(owned_companion)
    ):
        return _outcome(("s5_work_precondition_unavailable",))

    effective_cap = _effective_cap(manifest_cap, max_interruption_seconds)
    checks: list[TargetCheck] = []
    empty_record = _new_interruption_record(
        effective_cap=effective_cap,
        accepted_request_id=accepted_request_id,
        pending_request_id=pending_request_id,
    )

    before = _snapshot_once(adapters.host)
    if before is None:
        return _outcome(
            ("s5_snapshot_unavailable_before",), interruption=empty_record
        )
    if not before.healthy:
        return _outcome(("s5_host_unhealthy_before",), interruption=empty_record)
    accepted = _receipt_matches(before, accepted_request_id)
    if (
        len(accepted) != 1
        or accepted[0].request_count != 1
        or accepted[0].receipt_count != 1
        or accepted[0].applied_count != 1
        or accepted[0].mutation_count != 1
        or accepted[0].duplicate_count != 0
        or pending_request_id not in before.pending_request_ids
    ):
        return _outcome(
            ("s5_work_precondition_unavailable",), interruption=empty_record
        )

    try:
        tunnel_status = adapters.tunnel.companion_status()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(("s5_companion_unavailable",), interruption=empty_record)
    if (
        not isinstance(tunnel_status, CompanionStatus)
        or type(tunnel_status.ready) is not bool
        or not tunnel_status.ready
    ):
        return _outcome(("s5_companion_unavailable",), interruption=empty_record)

    first, first_check, reason = _select_owned_companion(
        adapters.process_table, owned_companion, 1
    )
    checks.append(first_check)
    if reason is not None or first is None:
        return _outcome(
            (reason or "s5_owned_companion_unproven",),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
            ),
        )
    second, second_check, reason = _select_owned_companion(
        adapters.process_table, owned_companion, 2
    )
    checks.append(second_check)
    if reason is not None or second is None:
        second_reason = (
            reason
            if reason
            in {
                "s5_process_table_unavailable",
                "s5_process_table_invalid",
                "s5_owned_companion_ambiguous",
            }
            else "s5_owned_companion_changed"
        )
        return _outcome(
            (second_reason,),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )
    if not _same_process(first, second):
        reason = (
            "s5_pid_reused"
            if _pid_was_reused(first, second)
            else "s5_owned_companion_changed"
        )
        checks[-1] = TargetCheck(2, 1, "target_changed", _identity_hash(second))
        return _outcome(
            (reason,),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )

    final, final_check, reason = _select_owned_companion(
        adapters.process_table, owned_companion, 3
    )
    checks.append(final_check)
    if reason is not None or final is None:
        final_reason = (
            reason
            if reason
            in {
                "s5_process_table_unavailable",
                "s5_process_table_invalid",
                "s5_owned_companion_ambiguous",
            }
            else "s5_owned_companion_changed"
        )
        return _outcome(
            (final_reason,),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )
    if not _same_process(second, final):
        reason = (
            "s5_pid_reused"
            if _pid_was_reused(second, final)
            else "s5_owned_companion_changed"
        )
        checks[-1] = TargetCheck(3, 1, "target_changed", _identity_hash(final))
        return _outcome(
            (reason,),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )

    start = _clock_value(adapters.clock)
    if start is None:
        return _outcome(
            ("s5_clock_invalid",),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )
    deadline = start + effective_cap
    if not math.isfinite(deadline):
        return _outcome(
            ("s5_clock_invalid",),
            interruption=_new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
            ),
        )
    signal_attempted = True
    try:
        adapters.signaler.send_kill(first.pid)
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        end = _clock_value(adapters.clock)
        record = _new_interruption_record(
            effective_cap=effective_cap,
            accepted_request_id=accepted_request_id,
            pending_request_id=pending_request_id,
            checks=checks,
            target=first,
            start=start,
            end=end,
            signal_attempted=signal_attempted,
            signal_sent=False,
        )
        return _outcome(("s5_signal_failed",), interruption=record)

    try:
        recovered = adapters.tunnel.wait_recovered(deadline, adapters.clock)
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        end = _clock_value(adapters.clock)
        record = _new_interruption_record(
            effective_cap=effective_cap,
            accepted_request_id=accepted_request_id,
            pending_request_id=pending_request_id,
            checks=checks,
            target=first,
            start=start,
            end=end,
            signal_attempted=signal_attempted,
            signal_sent=True,
        )
        return _outcome(("s5_recovery_wait_failed",), interruption=record)
    if type(recovered) is not bool:
        end = _clock_value(adapters.clock)
        record = _new_interruption_record(
            effective_cap=effective_cap,
            accepted_request_id=accepted_request_id,
            pending_request_id=pending_request_id,
            checks=checks,
            target=first,
            start=start,
            end=end,
            signal_attempted=signal_attempted,
            signal_sent=True,
        )
        return _outcome(("s5_recovery_wait_failed",), interruption=record)

    now = _clock_value(adapters.clock)
    if now is None:
        record = _new_interruption_record(
            effective_cap=effective_cap,
            accepted_request_id=accepted_request_id,
            pending_request_id=pending_request_id,
            checks=checks,
            target=first,
            start=start,
            signal_attempted=signal_attempted,
            signal_sent=True,
        )
        return _outcome(("s5_clock_invalid",), interruption=record)
    if not recovered and now < deadline:
        try:
            adapters.clock.sleep(deadline - now)
        except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
            end = _clock_value(adapters.clock)
            record = _new_interruption_record(
                effective_cap=effective_cap,
                accepted_request_id=accepted_request_id,
                pending_request_id=pending_request_id,
                checks=checks,
                target=first,
                start=start,
                end=end,
                signal_attempted=signal_attempted,
                signal_sent=True,
            )
            return _outcome(("s5_recovery_wait_failed",), interruption=record)
        now = _clock_value(adapters.clock)
    end = now
    if end is None or end < start:
        record = _new_interruption_record(
            effective_cap=effective_cap,
            accepted_request_id=accepted_request_id,
            pending_request_id=pending_request_id,
            checks=checks,
            target=first,
            start=start,
            end=end,
            signal_attempted=signal_attempted,
            signal_sent=True,
        )
        return _outcome(("s5_clock_invalid",), interruption=record)

    record = _new_interruption_record(
        effective_cap=effective_cap,
        accepted_request_id=accepted_request_id,
        pending_request_id=pending_request_id,
        checks=checks,
        target=first,
        start=start,
        end=end,
        signal_attempted=signal_attempted,
        signal_sent=True,
    )
    reasons: list[str] = []
    elapsed = end - start
    if elapsed > effective_cap or end > deadline:
        reasons.append("s5_interruption_cap_exceeded")
    if not recovered:
        reasons.append("s5_recovery_timeout")

    after = _snapshot_once(adapters.host)
    if after is None:
        reasons.append("s5_snapshot_unavailable_after")
        return _outcome(reasons, interruption=record)
    if not after.healthy:
        rows = evaluate_s5(before, after, record, manifest_caps)
        return _outcome(
            ("s5_host_unhealthy_after",) + _reason_from_s5_rows(rows),
            assertion_rows=rows,
            interruption=record,
        )
    if reasons:
        rows = evaluate_s5(before, after, record, manifest_caps)
        row_reasons = _reason_from_s5_rows(rows)
        return _outcome(
            tuple(reasons) + row_reasons,
            assertion_rows=rows,
            interruption=record,
        )

    try:
        reconnect = adapters.client.reconnect()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(("s5_reconnect_failed",), interruption=record)
    if not _valid_reconnect(reconnect):
        return _outcome(("s5_reconnect_failed",), interruption=record)
    record = _new_interruption_record(
        effective_cap=effective_cap,
        accepted_request_id=accepted_request_id,
        pending_request_id=pending_request_id,
        checks=checks,
        target=first,
        start=start,
        end=end,
        signal_attempted=signal_attempted,
        signal_sent=True,
        reconnect=reconnect,
    )

    after = _snapshot_once(adapters.host)
    if after is None:
        return _outcome(("s5_snapshot_unavailable_after",), interruption=record)
    if not after.healthy:
        rows = evaluate_s5(before, after, record, manifest_caps)
        return _outcome(
            ("s5_host_unhealthy_after",) + _reason_from_s5_rows(rows),
            assertion_rows=rows,
            interruption=record,
        )
    rows = evaluate_s5(before, after, record, manifest_caps)
    row_reasons = _reason_from_s5_rows(rows)
    return _outcome(row_reasons, assertion_rows=rows, interruption=record)


def _s6_failure_record(
    *,
    submission: SubmissionObservation | None = None,
    restart_attempts: int = 0,
    instance_changed: bool = False,
    session_epoch_changed: bool = False,
    stale_session_ok: bool = False,
    stale_asset_ok: bool = False,
) -> Mapping[str, object]:
    return {
        "schema": "n4-failure-injection.v1",
        "scenario_id": "S6",
        "submission_attempt_count": (
            min(submission.attempt_count, _MAX_SAFE_INTEGER)
            if submission is not None
            and type(submission.attempt_count) is int
            and submission.attempt_count >= 0
            else 0
        ),
        "ack_lost_after_admission": bool(
            submission is not None
            and submission.admitted
            and submission.acknowledgement_lost
        ),
        "committed_before_ack_loss": bool(
            submission is not None and submission.committed
        ),
        "owned_restart_attempts": restart_attempts,
        "instance_identity_changed": instance_changed,
        "session_epoch_changed": session_epoch_changed,
        "stale_session_refused_or_reauth_required": stale_session_ok,
        "stale_asset_refused_or_reload_required": stale_asset_ok,
    }


def _reason_from_s6_rows(
    rows: Sequence[Mapping[str, object]],
    probes: S6Probes,
    before: HostSnapshot,
    after: HostSnapshot,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if rows[0].get("verdict") != "ok":
        receipt_rows = _receipt_matches(after, probes.request_id)
        receipt = receipt_rows[0] if len(receipt_rows) == 1 else None
        initial_reason_count = len(reasons)
        if (
            probes.submission.attempt_count > 1
            or len(receipt_rows) > 1
            or (
                receipt is not None
                and (
                    receipt.request_count > 1
                    or receipt.receipt_count > 1
                    or receipt.duplicate_count > 0
                )
            )
        ):
            reasons.append("s6_uncertain_action_replayed")
        if receipt is not None and (
            receipt.applied_count > 1 or receipt.mutation_count > 1
        ):
            reasons.append("s6_canonical_mutation_exceeded")
        if receipt is None:
            reasons.append("s6_canonical_diff_inconsistent")
        elif not (
            (receipt.mutation_count == 0 and not _canonical_diff(before, after))
            or (
                receipt.mutation_count == 1
                and receipt.applied_count >= 1
                and bool(_canonical_diff(before, after))
            )
        ):
            reasons.append("s6_canonical_diff_inconsistent")
        if len(reasons) == initial_reason_count:
            reasons.append("s6_canonical_diff_inconsistent")
    if rows[1].get("verdict") != "ok":
        reasons.append("s6_instance_identity_unchanged")
    if rows[2].get("verdict") != "ok":
        if not _reconnect_matches_snapshot(probes.reconnect, after):
            reasons.append("s6_reconnect_failed")
        if before.session_epoch == after.session_epoch:
            reasons.append("s6_session_epoch_unchanged")
        if not _stale_session_refused(probes.stale_session):
            reasons.append("s6_stale_session_accepted")
        if not _stale_asset_refused(probes.stale_asset):
            reasons.append("s6_stale_asset_accepted")
    return tuple(reasons)


def run_s6(
    adapters: FailureInjectionAdapters,
    *,
    request_id: str,
) -> Outcome:
    """Run one injected acknowledgement-loss and owned-server restart check."""

    if not _valid_request_id(request_id):
        return _outcome(("s6_identity_precondition_unavailable",))
    before = _snapshot_once(adapters.host)
    if before is None:
        return _outcome(("s6_snapshot_unavailable_before",))
    if not before.healthy:
        return _outcome(("s6_host_unhealthy_before",))
    if not all(
        _valid_text(value)
        for value in (
            before.instance_id,
            before.session_epoch,
            before.client_build_id,
            before.asset_identity,
        )
    ):
        return _outcome(("s6_identity_precondition_unavailable",))
    if _receipt_matches(before, request_id):
        return _outcome(("s6_identity_precondition_unavailable",))

    try:
        adapters.host.cut_ack_next_submission()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(("s6_ack_cut_failed",))
    try:
        submission = adapters.client.submit_request(request_id)
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(("s6_submission_failed",))
    if (
        not isinstance(submission, SubmissionObservation)
        or submission.request_id != request_id
        or type(submission.attempt_count) is not int
        or submission.attempt_count < 1
        or submission.admitted is not True
        or submission.committed is not True
        or submission.acknowledgement_lost is not True
    ):
        return _outcome(
            ("s6_ack_loss_not_observed",),
            failure_injection=_s6_failure_record(submission=submission),
        )

    try:
        adapters.host.restart_owned_server()
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(
            ("s6_owned_restart_failed",),
            failure_injection=_s6_failure_record(
                submission=submission,
                restart_attempts=1,
            ),
        )

    try:
        reconnect = adapters.client.reconnect()
        prior_identity = PriorClientIdentity(
            session_epoch=before.session_epoch,
            client_build_id=before.client_build_id,
            asset_identity=before.asset_identity,
        )
        stale_session = adapters.client.attempt_stale_session(prior_identity)
        stale_asset = adapters.client.attempt_stale_asset(prior_identity)
    except (AdapterFailure, OSError, RuntimeError, TypeError, ValueError):
        return _outcome(
            ("s6_stale_probe_unavailable",),
            failure_injection=_s6_failure_record(
                submission=submission,
                restart_attempts=1,
            ),
        )
    if (
        not _valid_reconnect(reconnect)
        or not isinstance(stale_session, StaleIdentityProbe)
        or not isinstance(stale_asset, StaleIdentityProbe)
        or any(
            type(value) is not bool
            for probe in (stale_session, stale_asset)
            for value in (
                probe.accepted,
                probe.refused,
                probe.reauth_required,
                probe.forces_reload,
            )
        )
    ):
        return _outcome(
            ("s6_stale_probe_unavailable",),
            failure_injection=_s6_failure_record(
                submission=submission,
                restart_attempts=1,
            ),
        )

    after = _snapshot_once(adapters.host)
    if after is None:
        return _outcome(
            ("s6_snapshot_unavailable_after",),
            failure_injection=_s6_failure_record(
                submission=submission,
                restart_attempts=1,
            ),
        )
    if not after.healthy:
        return _outcome(
            ("s6_host_unhealthy_after",),
            failure_injection=_s6_failure_record(
                submission=submission,
                restart_attempts=1,
                instance_changed=before.instance_id != after.instance_id,
                session_epoch_changed=(
                    before.session_epoch != after.session_epoch
                ),
                stale_session_ok=_stale_session_refused(stale_session),
                stale_asset_ok=_stale_asset_refused(stale_asset),
            ),
        )

    probes = S6Probes(
        request_id=request_id,
        submission=submission,
        reconnect=reconnect,
        stale_session=stale_session,
        stale_asset=stale_asset,
    )
    rows = evaluate_s6(before, after, probes)
    reasons = list(_reason_from_s6_rows(rows, probes, before, after))
    changed = before.instance_id != after.instance_id
    failure_record = _s6_failure_record(
        submission=submission,
        restart_attempts=1,
        instance_changed=changed,
        session_epoch_changed=before.session_epoch != after.session_epoch,
        stale_session_ok=_stale_session_refused(stale_session),
        stale_asset_ok=_stale_asset_refused(stale_asset),
    )
    return _outcome(
        reasons,
        assertion_rows=rows,
        failure_injection=failure_record,
    )
