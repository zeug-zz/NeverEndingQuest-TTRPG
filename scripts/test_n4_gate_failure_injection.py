# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Provider-free tests for the injected N4 S5/S6 failure-injection harness."""

from __future__ import annotations

import ast
import json
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from scripts.n4_gate import collector
from scripts.n4_gate import failure_injection as injection


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_MODULE_PATH = _REPOSITORY_ROOT / "scripts" / "n4_gate" / "failure_injection.py"
_DRAFT_PATH = (
    _REPOSITORY_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-live-manifest.draft.json"
)
_STATE_DIGEST_A = "a" * 64
_STATE_DIGEST_B = "b" * 64
_COMBAT_DIGEST = "c" * 64
_HOST_IDENTITY = injection.HostProcessIdentity(
    pid=110,
    start_time=100.0,
    executable_identity="host-image-identity",
    argv=("host-runner", "web-entry"),
)
_POLICY = injection.OwnedCompanionPolicy(
    owner_uid=501,
    host=_HOST_IDENTITY,
    companion_executable_identity="companion-image-identity",
    companion_argv=("companion", "serve", "--profile", "n4-test"),
)
_HOST_PROCESS = injection.ProcessRecord(
    pid=110,
    parent_pid=1,
    uid=501,
    start_time=100.0,
    executable_identity="host-image-identity",
    argv=("host-runner", "web-entry"),
)
_COMPANION_PROCESS = injection.ProcessRecord(
    pid=220,
    parent_pid=110,
    uid=501,
    start_time=101.0,
    executable_identity="companion-image-identity",
    argv=("companion", "serve", "--profile", "n4-test"),
)
_UNRELATED_PROCESS = injection.ProcessRecord(
    pid=330,
    parent_pid=1,
    uid=501,
    start_time=99.0,
    executable_identity="other-image-identity",
    argv=("other-process",),
)
_NON_OWNED_PROCESS = injection.ProcessRecord(
    pid=440,
    parent_pid=110,
    uid=502,
    start_time=102.0,
    executable_identity="companion-image-identity",
    argv=("companion", "serve", "--profile", "n4-test"),
)


def _receipt(
    request_id: str,
    *,
    request_count: int = 1,
    receipt_count: int = 1,
    applied_count: int = 1,
    mutation_count: int = 1,
    duplicate_count: int = 0,
) -> injection.RequestReceipt:
    return injection.RequestReceipt(
        request_id=request_id,
        request_count=request_count,
        receipt_count=receipt_count,
        applied_count=applied_count,
        mutation_count=mutation_count,
        duplicate_count=duplicate_count,
    )


def _snapshot(
    *,
    instance_id: str = "instance-a",
    healthy: bool = True,
    event_cursor: int = 12,
    digests: dict[str, str] | None = None,
    receipts: tuple[injection.RequestReceipt, ...] = (),
    pending_request_ids: tuple[str, ...] = (),
    session_epoch: str = "epoch-a",
    client_build_id: str = "build-a",
    asset_identity: str = "assets-a",
    active_pc: str = "pc-1",
    active_pc_revision: int = 4,
    combat_state_digest: str = _COMBAT_DIGEST,
    busy_state: bool = True,
) -> injection.HostSnapshot:
    return injection.HostSnapshot(
        canonical_state_digests=digests
        if digests is not None
        else {"party": _STATE_DIGEST_A, "encounter": _STATE_DIGEST_B},
        receipts=receipts,
        instance_id=instance_id,
        session_epoch=session_epoch,
        client_build_id=client_build_id,
        asset_identity=asset_identity,
        event_cursor=event_cursor,
        active_pc=active_pc,
        active_pc_revision=active_pc_revision,
        combat_state_digest=combat_state_digest,
        busy_state=busy_state,
        healthy=healthy,
        pending_request_ids=pending_request_ids,
    )


def _reconnect(snapshot: injection.HostSnapshot) -> injection.ReconnectObservation:
    return injection.ReconnectObservation(
        connected=True,
        event_cursor=snapshot.event_cursor,
        canonical_state_digests=dict(snapshot.canonical_state_digests),
        active_pc=snapshot.active_pc,
        active_pc_revision=snapshot.active_pc_revision,
        combat_state_digest=snapshot.combat_state_digest,
        busy_state=snapshot.busy_state,
    )


class FakeClock:
    def __init__(self, start: float = 10.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeProcessTable:
    def __init__(self, observations: Sequence[Sequence[injection.ProcessRecord]]) -> None:
        self.observations = [tuple(value) for value in observations]
        self.snapshot_calls = 0

    def snapshot(self) -> Sequence[injection.ProcessRecord]:
        index = min(self.snapshot_calls, len(self.observations) - 1)
        self.snapshot_calls += 1
        return self.observations[index]


class FakeSignaler:
    def __init__(self) -> None:
        self.pids: list[int] = []
        self.snapshot_counts_at_signal: list[int] = []
        self.process_table: FakeProcessTable | None = None
        self.on_signal = None

    def send_kill(self, pid: int) -> None:
        self.pids.append(pid)
        if self.process_table is not None:
            self.snapshot_counts_at_signal.append(self.process_table.snapshot_calls)
        if self.on_signal is not None:
            self.on_signal()


class FakeTunnel:
    def __init__(
        self,
        clock: FakeClock,
        *,
        recovery_delay: float | None = 2.0,
        overrun: float = 0.0,
    ) -> None:
        self.clock = clock
        self.recovery_delay = recovery_delay
        self.overrun = overrun
        self.ready = True
        self.wait_calls = 0

    def companion_status(self) -> injection.CompanionStatus:
        return injection.CompanionStatus(ready=self.ready)

    def wait_recovered(self, deadline: float, clock: injection.Clock) -> bool:
        self.wait_calls += 1
        if self.recovery_delay is None:
            return False
        now = clock.monotonic()
        clock.sleep(self.recovery_delay + self.overrun)
        if clock.monotonic() <= deadline:
            self.ready = True
            return True
        return self.overrun > 0


class FakeHost:
    def __init__(self, snapshots: Sequence[injection.HostSnapshot]) -> None:
        self.snapshots = list(snapshots)
        self.snapshot_calls = 0
        self.restart_calls = 0
        self.ack_cut_calls = 0
        self.restart_raises = False

    def snapshot(self) -> injection.HostSnapshot:
        index = min(self.snapshot_calls, len(self.snapshots) - 1)
        self.snapshot_calls += 1
        return self.snapshots[index]

    def restart_owned_server(self) -> None:
        self.restart_calls += 1
        if self.restart_raises:
            raise injection.AdapterFailure()

    def cut_ack_next_submission(self) -> None:
        self.ack_cut_calls += 1


class FakeClient:
    def __init__(
        self,
        *,
        reconnect: injection.ReconnectObservation | None = None,
        submission: injection.SubmissionObservation | None = None,
        stale_session: injection.StaleIdentityProbe | None = None,
        stale_asset: injection.StaleIdentityProbe | None = None,
    ) -> None:
        self.reconnect_observation = reconnect
        self.submission_observation = submission
        self.stale_session_observation = stale_session or injection.StaleIdentityProbe(
            accepted=False, refused=True, reauth_required=False, forces_reload=False
        )
        self.stale_asset_observation = stale_asset or injection.StaleIdentityProbe(
            accepted=False, refused=True, reauth_required=False, forces_reload=False
        )
        self.reconnect_calls = 0
        self.submit_calls: list[str] = []
        self.stale_session_calls = 0
        self.stale_asset_calls = 0
        self.stale_session_identities: list[injection.PriorClientIdentity] = []
        self.stale_asset_identities: list[injection.PriorClientIdentity] = []

    def reconnect(self) -> injection.ReconnectObservation:
        self.reconnect_calls += 1
        if self.reconnect_observation is None:
            raise injection.AdapterFailure()
        return self.reconnect_observation

    def attempt_stale_session(
        self, prior_identity: injection.PriorClientIdentity
    ) -> injection.StaleIdentityProbe:
        self.stale_session_calls += 1
        self.stale_session_identities.append(prior_identity)
        return self.stale_session_observation

    def attempt_stale_asset(
        self, prior_identity: injection.PriorClientIdentity
    ) -> injection.StaleIdentityProbe:
        self.stale_asset_calls += 1
        self.stale_asset_identities.append(prior_identity)
        return self.stale_asset_observation

    def submit_request(self, request_id: str) -> injection.SubmissionObservation:
        self.submit_calls.append(request_id)
        if self.submission_observation is None:
            raise injection.AdapterFailure()
        return self.submission_observation


def _s5_adapters(
    *,
    before: injection.HostSnapshot | None = None,
    after: injection.HostSnapshot | None = None,
    process_observations: Sequence[Sequence[injection.ProcessRecord]] | None = None,
    recovery_delay: float | None = 2.0,
    recovery_overrun: float = 0.0,
    reconnect: injection.ReconnectObservation | None = None,
) -> tuple[injection.FailureInjectionAdapters, FakeHost, FakeClient, FakeClock, FakeTunnel, FakeSignaler, FakeProcessTable]:
    before_snapshot = before or _snapshot(
        receipts=(_receipt("accepted-1"),),
        pending_request_ids=("pending-1",),
    )
    after_snapshot = after or before_snapshot
    clock = FakeClock()
    tunnel = FakeTunnel(
        clock,
        recovery_delay=recovery_delay,
        overrun=recovery_overrun,
    )
    observations = process_observations or [
        (_HOST_PROCESS, _COMPANION_PROCESS, _UNRELATED_PROCESS, _NON_OWNED_PROCESS)
    ]
    process_table = FakeProcessTable(observations)
    signaler = FakeSignaler()
    signaler.process_table = process_table
    signaler.on_signal = lambda: setattr(tunnel, "ready", False)
    host = FakeHost([before_snapshot, after_snapshot, after_snapshot])
    client = FakeClient(reconnect=reconnect or _reconnect(after_snapshot))
    adapters = injection.FailureInjectionAdapters(
        process_table=process_table,
        signaler=signaler,
        clock=clock,
        host=host,
        tunnel=tunnel,
        client=client,
    )
    return adapters, host, client, clock, tunnel, signaler, process_table


def _s6_adapters(
    *,
    before: injection.HostSnapshot | None = None,
    after: injection.HostSnapshot | None = None,
    submission: injection.SubmissionObservation | None = None,
    stale_session: injection.StaleIdentityProbe | None = None,
    stale_asset: injection.StaleIdentityProbe | None = None,
) -> tuple[injection.FailureInjectionAdapters, FakeHost, FakeClient]:
    before_snapshot = before or _snapshot()
    after_snapshot = after or _snapshot(
        instance_id="instance-b",
        session_epoch="epoch-b",
        digests={"party": _STATE_DIGEST_B, "encounter": _STATE_DIGEST_B},
        receipts=(_receipt("request-1"),),
    )
    clock = FakeClock()
    process_table = FakeProcessTable([(_HOST_PROCESS, _COMPANION_PROCESS)])
    signaler = FakeSignaler()
    host = FakeHost([before_snapshot, after_snapshot])
    client = FakeClient(
        reconnect=_reconnect(after_snapshot),
        submission=submission
        or injection.SubmissionObservation(
            request_id="request-1",
            attempt_count=1,
            admitted=True,
            committed=True,
            acknowledgement_lost=True,
        ),
        stale_session=stale_session,
        stale_asset=stale_asset,
    )
    adapters = injection.FailureInjectionAdapters(
        process_table=process_table,
        signaler=signaler,
        clock=clock,
        host=host,
        tunnel=FakeTunnel(clock),
        client=client,
    )
    return adapters, host, client


class N4GateFailureInjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.draft = json.loads(_DRAFT_PATH.read_text(encoding="ascii"))
        caps = cls.draft["caps"]
        cls.manifest_caps = injection.ManifestCaps.from_mapping(caps)

    def _run_s5(self, adapters: injection.FailureInjectionAdapters, **kwargs: object) -> injection.Outcome:
        return injection.run_s5(
            adapters,
            self.manifest_caps,
            _POLICY,
            accepted_request_id="accepted-1",
            pending_request_id="pending-1",
            **kwargs,
        )

    def _scenario_ids(self, scenario_id: str) -> list[str]:
        for scenario in self.draft["scenarios"]:
            if scenario["id"] == scenario_id:
                return list(scenario["assertion_ids"])
        self.fail("scenario missing from draft manifest")
        return []

    def _assert_rows_valid(
        self, outcome: injection.Outcome, expected_ids: Sequence[str]
    ) -> None:
        self.assertEqual([row["id"] for row in outcome.assertion_rows], list(expected_ids))
        result = collector.validate_assertion_rows(
            list(outcome.assertion_rows), list(expected_ids)
        )
        self.assertEqual(
            result.verdict,
            "READY_FOR_PRIMARY_REVIEW"
            if all(row["verdict"] == "ok" for row in outcome.assertion_rows)
            else "FAIL",
        )

    def test_manifest_assertion_ids_are_exact_and_happy_paths_are_ready(self) -> None:
        self.assertEqual(
            list(injection.S5_ASSERTION_IDS), self._scenario_ids("S5")
        )
        self.assertEqual(
            list(injection.S6_ASSERTION_IDS), self._scenario_ids("S6")
        )

        s5_adapters, _host, s5_client, _clock, _tunnel, signaler, table = _s5_adapters()
        s5_result = self._run_s5(s5_adapters)
        self.assertEqual(s5_result.verdict, "READY_FOR_PRIMARY_REVIEW")
        self.assertEqual(s5_result.reasons, ())
        self._assert_rows_valid(s5_result, self._scenario_ids("S5"))
        self.assertTrue(all(row["verdict"] == "ok" for row in s5_result.assertion_rows))
        self.assertEqual(signaler.pids, [_COMPANION_PROCESS.pid])
        self.assertEqual(signaler.snapshot_counts_at_signal, [3])
        self.assertEqual(table.snapshot_calls, 3)
        self.assertEqual(s5_client.reconnect_calls, 1)
        self.assertIsNotNone(s5_result.interruption)
        assert s5_result.interruption is not None
        self.assertEqual(len(s5_result.interruption.target_checks), 3)
        self.assertEqual(s5_result.interruption.seconds, 2.0)
        self.assertEqual(len(s5_result.interruption.pid_identity_hash or ""), 64)
        fields = s5_result.to_result_fields()
        self.assertEqual(fields["assertions"], list(s5_result.assertion_rows))
        self.assertEqual(
            fields["failure_injection"]["interruption"]["signal_sent"], True
        )
        self.assertEqual(
            fields["failure_injection"]["interruption"]["effective_cap_seconds"],
            self.manifest_caps.max_tunnel_interruption_seconds,
        )

        s6_adapters, s6_host, s6_client = _s6_adapters()
        s6_result = injection.run_s6(s6_adapters, request_id="request-1")
        self.assertEqual(s6_result.verdict, "READY_FOR_PRIMARY_REVIEW")
        self.assertEqual(s6_result.reasons, ())
        self._assert_rows_valid(s6_result, self._scenario_ids("S6"))
        self.assertTrue(all(row["verdict"] == "ok" for row in s6_result.assertion_rows))
        self.assertEqual(s6_host.ack_cut_calls, 1)
        self.assertEqual(s6_host.restart_calls, 1)
        self.assertEqual(s6_client.submit_calls, ["request-1"])
        self.assertEqual(s6_client.reconnect_calls, 1)
        expected_prior_identity = injection.PriorClientIdentity(
            session_epoch="epoch-a",
            client_build_id="build-a",
            asset_identity="assets-a",
        )
        self.assertEqual(s6_client.stale_session_identities, [expected_prior_identity])
        self.assertEqual(s6_client.stale_asset_identities, [expected_prior_identity])
        s6_fields = s6_result.to_result_fields()
        self.assertEqual(s6_fields["failure_injection"]["scenario_id"], "S6")
        self.assertTrue(s6_fields["failure_injection"]["committed_before_ack_loss"])
        self.assertTrue(s6_fields["failure_injection"]["session_epoch_changed"])
        failure_json = json.dumps(s6_fields["failure_injection"], sort_keys=True)
        self.assertNotIn("request-1", failure_json)
        self.assertNotIn("epoch-a", failure_json)
        self.assertNotIn("epoch-b", failure_json)

    def test_collector_public_assertion_wrapper_rejects_incomplete_and_failed_rows(self) -> None:
        expected = list(injection.S5_ASSERTION_IDS)
        incomplete = collector.validate_assertion_rows([], expected)
        self.assertEqual(incomplete.verdict, "BLOCKED")
        self.assertIn("assertions_missing", incomplete.reasons)
        planted_marker = [
            {"id": expected[0], "expected": "one", "observed": "two", "verdict": "failed"},
            *[
                {"id": assertion_id, "expected": "one", "observed": "one", "verdict": "ok"}
                for assertion_id in expected[1:]
            ],
        ]
        failed = collector.validate_assertion_rows(planted_marker, expected)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertIn("assertion_failed", failed.reasons)
        invalid_ids = collector.validate_assertion_rows([], "S5")
        self.assertEqual(invalid_ids.verdict, "FAIL")
        self.assertIn("assertion_unknown", invalid_ids.reasons)

    def test_manifest_cap_is_honored_and_cannot_be_raised(self) -> None:
        draft_caps = self.draft["caps"]
        self.assertEqual(
            self.manifest_caps.max_tunnel_interruption_seconds,
            draft_caps["max_tunnel_interruption_seconds"],
        )
        adapters, _host, _client, _clock, _tunnel, signaler, _table = _s5_adapters()
        too_large = self._run_s5(
            adapters,
            max_interruption_seconds=self.manifest_caps.max_tunnel_interruption_seconds + 1,
        )
        self.assertEqual(too_large.verdict, "BLOCKED")
        self.assertEqual(too_large.reasons, ("s5_cap_argument_exceeds_manifest",))
        self.assertEqual(signaler.pids, [])

        smaller_adapters, _host, _client, _clock, _tunnel, _signaler, _table = _s5_adapters()
        smaller = self._run_s5(smaller_adapters, max_interruption_seconds=5)
        self.assertEqual(smaller.verdict, "READY_FOR_PRIMARY_REVIEW")
        assert smaller.interruption is not None
        self.assertEqual(smaller.interruption.effective_cap_seconds, 5)

    def test_zero_and_multiple_candidates_block_without_signalling(self) -> None:
        zero_adapters, _host, _client, _clock, _tunnel, zero_signaler, _table = _s5_adapters(
            process_observations=[
                (_HOST_PROCESS, _UNRELATED_PROCESS, _NON_OWNED_PROCESS)
            ]
        )
        zero = self._run_s5(zero_adapters)
        self.assertEqual(zero.verdict, "BLOCKED")
        self.assertEqual(zero.reasons, ("s5_owned_companion_unproven",))
        self.assertEqual(zero_signaler.pids, [])

        second_companion = injection.ProcessRecord(
            pid=221,
            parent_pid=110,
            uid=501,
            start_time=102.0,
            executable_identity="companion-image-identity",
            argv=("companion", "serve", "--profile", "n4-test"),
        )
        multiple_adapters, _host, _client, _clock, _tunnel, multiple_signaler, _table = _s5_adapters(
            process_observations=[
                (_HOST_PROCESS, _COMPANION_PROCESS, second_companion)
            ]
        )
        multiple = self._run_s5(multiple_adapters)
        self.assertEqual(multiple.verdict, "BLOCKED")
        self.assertEqual(multiple.reasons, ("s5_owned_companion_ambiguous",))
        self.assertEqual(multiple_signaler.pids, [])

    def test_second_observation_mismatch_and_final_revalidation_abort(self) -> None:
        mismatched = injection.ProcessRecord(
            pid=220,
            parent_pid=110,
            uid=501,
            start_time=101.0,
            executable_identity="companion-image-identity",
            argv=("companion", "serve", "--profile", "other-profile"),
        )
        second_adapters, _host, _client, _clock, _tunnel, second_signaler, _table = _s5_adapters(
            process_observations=[
                (_HOST_PROCESS, _COMPANION_PROCESS),
                (_HOST_PROCESS, mismatched),
            ]
        )
        second_result = self._run_s5(second_adapters)
        self.assertEqual(second_result.verdict, "BLOCKED")
        self.assertEqual(second_result.reasons, ("s5_owned_companion_changed",))
        self.assertEqual(second_signaler.pids, [])

        final_target = injection.ProcessRecord(
            pid=221,
            parent_pid=110,
            uid=501,
            start_time=102.0,
            executable_identity="companion-image-identity",
            argv=("companion", "serve", "--profile", "n4-test"),
        )
        final_adapters, _host, _client, _clock, _tunnel, final_signaler, _table = _s5_adapters(
            process_observations=[
                (_HOST_PROCESS, _COMPANION_PROCESS),
                (_HOST_PROCESS, _COMPANION_PROCESS),
                (_HOST_PROCESS, final_target),
            ]
        )
        final_result = self._run_s5(final_adapters)
        self.assertEqual(final_result.verdict, "BLOCKED")
        self.assertEqual(final_result.reasons, ("s5_owned_companion_changed",))
        self.assertEqual(final_signaler.pids, [])

    def test_pid_reuse_aborts_before_signal(self) -> None:
        reused = injection.ProcessRecord(
            pid=_COMPANION_PROCESS.pid,
            parent_pid=_COMPANION_PROCESS.parent_pid,
            uid=_COMPANION_PROCESS.uid,
            start_time=_COMPANION_PROCESS.start_time + 1.0,
            executable_identity=_COMPANION_PROCESS.executable_identity,
            argv=_COMPANION_PROCESS.argv,
        )
        adapters, _host, _client, _clock, _tunnel, signaler, _table = _s5_adapters(
            process_observations=[
                (_HOST_PROCESS, _COMPANION_PROCESS),
                (_HOST_PROCESS, _COMPANION_PROCESS),
                (_HOST_PROCESS, reused),
            ]
        )
        result = self._run_s5(adapters)
        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reasons, ("s5_pid_reused",))
        self.assertEqual(signaler.pids, [])

    def test_cap_overrun_and_recovery_timeout_never_trigger_a_second_signal(self) -> None:
        overrun_adapters, _host, overrun_client, _clock, overrun_tunnel, overrun_signaler, _table = _s5_adapters(
            recovery_delay=2.0,
            recovery_overrun=0.5,
        )
        overrun = self._run_s5(overrun_adapters, max_interruption_seconds=1)
        self.assertEqual(overrun.verdict, "FAIL")
        self.assertIn("s5_interruption_cap_exceeded", overrun.reasons)
        self.assertEqual(overrun_signaler.pids, [_COMPANION_PROCESS.pid])
        self.assertEqual(overrun_tunnel.wait_calls, 1)
        self.assertEqual(overrun_client.reconnect_calls, 0)

        timeout_adapters, _host, timeout_client, clock, timeout_tunnel, timeout_signaler, _table = _s5_adapters(
            recovery_delay=None,
        )
        timeout = self._run_s5(timeout_adapters, max_interruption_seconds=3)
        self.assertEqual(timeout.verdict, "FAIL")
        self.assertIn("s5_recovery_timeout", timeout.reasons)
        self.assertEqual(timeout_signaler.pids, [_COMPANION_PROCESS.pid])
        self.assertEqual(timeout_tunnel.wait_calls, 1)
        self.assertEqual(timeout_client.reconnect_calls, 0)
        self.assertEqual(clock.now, 13.0)

    def test_replayed_accepted_action_and_cursor_mismatch_fail(self) -> None:
        before = _snapshot(
            receipts=(_receipt("accepted-1"),),
            pending_request_ids=("pending-1",),
        )
        replayed = _snapshot(
            receipts=(_receipt("accepted-1", applied_count=2, mutation_count=2, duplicate_count=1),),
            pending_request_ids=("pending-1",),
        )
        replay_adapters, _host, _client, _clock, _tunnel, replay_signaler, _table = _s5_adapters(
            before=before,
            after=replayed,
        )
        replay = self._run_s5(replay_adapters)
        self.assertEqual(replay.verdict, "FAIL")
        self.assertIn("s5_accepted_action_replayed", replay.reasons)
        self.assertEqual(replay_signaler.pids, [_COMPANION_PROCESS.pid])
        self._assert_rows_valid(replay, self._scenario_ids("S5"))

        after = _snapshot(
            receipts=(_receipt("accepted-1"),),
            pending_request_ids=("pending-1",),
        )
        bad_reconnect = injection.ReconnectObservation(
            connected=True,
            event_cursor=after.event_cursor + 1,
            canonical_state_digests=dict(after.canonical_state_digests),
            active_pc=after.active_pc,
            active_pc_revision=after.active_pc_revision,
            combat_state_digest=after.combat_state_digest,
            busy_state=after.busy_state,
        )
        cursor_adapters, _host, _client, _clock, _tunnel, cursor_signaler, _table = _s5_adapters(
            before=before,
            after=after,
            reconnect=bad_reconnect,
        )
        cursor = self._run_s5(cursor_adapters)
        self.assertEqual(cursor.verdict, "FAIL")
        self.assertIn("s5_authoritative_state_mismatch", cursor.reasons)
        self.assertEqual(cursor_signaler.pids, [_COMPANION_PROCESS.pid])
        self._assert_rows_valid(cursor, self._scenario_ids("S5"))

        for field, value in (
            ("canonical_state_digests", {"party": _STATE_DIGEST_B}),
            ("active_pc", "pc-2"),
            ("active_pc_revision", after.active_pc_revision + 1),
            ("combat_state_digest", "d" * 64),
            ("busy_state", not after.busy_state),
        ):
            with self.subTest(field=field):
                mismatched_reconnect = replace(_reconnect(after), **{field: value})
                mismatch_adapters, *_ = _s5_adapters(
                    before=before,
                    after=after,
                    reconnect=mismatched_reconnect,
                )
                mismatch = self._run_s5(mismatch_adapters)
                self.assertEqual(mismatch.verdict, "FAIL")
                self.assertIn(
                    "s5_authoritative_state_mismatch", mismatch.reasons
                )
                self._assert_rows_valid(mismatch, self._scenario_ids("S5"))

    def test_unhealthy_host_fails_without_or_after_signal_as_observed(self) -> None:
        unhealthy_before = _snapshot(
            healthy=False,
            receipts=(_receipt("accepted-1"),),
            pending_request_ids=("pending-1",),
        )
        before_adapters, _host, _client, _clock, _tunnel, before_signaler, _table = _s5_adapters(
            before=unhealthy_before,
        )
        before_result = self._run_s5(before_adapters)
        self.assertEqual(before_result.verdict, "FAIL")
        self.assertEqual(before_result.reasons, ("s5_host_unhealthy_before",))
        self.assertEqual(before_signaler.pids, [])

        before = _snapshot(
            receipts=(_receipt("accepted-1"),),
            pending_request_ids=("pending-1",),
        )
        unhealthy_after = _snapshot(
            healthy=False,
            receipts=(_receipt("accepted-1"),),
            pending_request_ids=("pending-1",),
        )
        after_adapters, _host, client, _clock, _tunnel, after_signaler, _table = _s5_adapters(
            before=before,
            after=unhealthy_after,
        )
        after_result = self._run_s5(after_adapters)
        self.assertEqual(after_result.verdict, "FAIL")
        self.assertIn("s5_host_unhealthy_after", after_result.reasons)
        self.assertEqual(after_signaler.pids, [_COMPANION_PROCESS.pid])
        self.assertEqual(client.reconnect_calls, 0)
        self._assert_rows_valid(after_result, self._scenario_ids("S5"))

    def test_s6_replayed_action_instance_identity_and_stale_identity_failures(self) -> None:
        before = _snapshot()
        replay_receipt = _receipt(
            "request-1",
            request_count=2,
            receipt_count=2,
            applied_count=2,
            mutation_count=2,
            duplicate_count=1,
        )
        replay_after = _snapshot(
            instance_id="instance-b",
            session_epoch="epoch-b",
            digests={"party": _STATE_DIGEST_B, "encounter": _STATE_DIGEST_B},
            receipts=(replay_receipt,),
        )
        replay_adapters, _host, _client = _s6_adapters(
            before=before,
            after=replay_after,
            submission=injection.SubmissionObservation(
                request_id="request-1",
                attempt_count=2,
                admitted=True,
                committed=True,
                acknowledgement_lost=True,
            ),
        )
        replay = injection.run_s6(replay_adapters, request_id="request-1")
        self.assertEqual(replay.verdict, "FAIL")
        self.assertIn("s6_uncertain_action_replayed", replay.reasons)
        self.assertIn("s6_canonical_mutation_exceeded", replay.reasons)
        self._assert_rows_valid(replay, self._scenario_ids("S6"))

        unchanged_adapters, _host, _client = _s6_adapters(
            before=before,
            after=_snapshot(
                instance_id="instance-a",
                session_epoch="epoch-b",
                digests={"party": _STATE_DIGEST_B, "encounter": _STATE_DIGEST_B},
                receipts=(_receipt("request-1"),),
            ),
        )
        unchanged = injection.run_s6(unchanged_adapters, request_id="request-1")
        self.assertEqual(unchanged.verdict, "FAIL")
        self.assertIn("s6_instance_identity_unchanged", unchanged.reasons)

        unchanged_epoch_adapters, _host, _client = _s6_adapters(
            before=before,
            after=_snapshot(
                instance_id="instance-b",
                session_epoch="epoch-a",
                digests={"party": _STATE_DIGEST_B, "encounter": _STATE_DIGEST_B},
                receipts=(_receipt("request-1"),),
            ),
        )
        unchanged_epoch = injection.run_s6(
            unchanged_epoch_adapters, request_id="request-1"
        )
        self.assertEqual(unchanged_epoch.verdict, "FAIL")
        self.assertIn("s6_session_epoch_unchanged", unchanged_epoch.reasons)

        accepted_session = injection.StaleIdentityProbe(
            accepted=True, refused=False, reauth_required=False, forces_reload=False
        )
        session_adapters, _host, _client = _s6_adapters(
            stale_session=accepted_session,
        )
        session_result = injection.run_s6(session_adapters, request_id="request-1")
        self.assertEqual(session_result.verdict, "FAIL")
        self.assertIn("s6_stale_session_accepted", session_result.reasons)

        accepted_asset = injection.StaleIdentityProbe(
            accepted=True, refused=False, reauth_required=False, forces_reload=False
        )
        asset_adapters, _host, _client = _s6_adapters(stale_asset=accepted_asset)
        asset_result = injection.run_s6(asset_adapters, request_id="request-1")
        self.assertEqual(asset_result.verdict, "FAIL")
        self.assertIn("s6_stale_asset_accepted", asset_result.reasons)

        reload_adapters, _host, reload_client = _s6_adapters(
            stale_session=injection.StaleIdentityProbe(
                accepted=False,
                refused=False,
                reauth_required=True,
                forces_reload=False,
            ),
            stale_asset=injection.StaleIdentityProbe(
                accepted=False,
                refused=False,
                reauth_required=False,
                forces_reload=True,
            ),
        )
        reload_result = injection.run_s6(reload_adapters, request_id="request-1")
        self.assertEqual(reload_result.verdict, "READY_FOR_PRIMARY_REVIEW")
        self.assertEqual(reload_client.stale_session_calls, 1)
        self.assertEqual(reload_client.stale_asset_calls, 1)

    def test_s6_acknowledgement_loss_requires_commit_and_failed_rows_never_ready(self) -> None:
        uncommitted_adapters, host, client = _s6_adapters(
            submission=injection.SubmissionObservation(
                request_id="request-1",
                attempt_count=1,
                admitted=True,
                committed=False,
                acknowledgement_lost=True,
            )
        )
        uncommitted = injection.run_s6(
            uncommitted_adapters, request_id="request-1"
        )
        self.assertEqual(uncommitted.verdict, "BLOCKED")
        self.assertEqual(uncommitted.reasons, ("s6_ack_loss_not_observed",))
        self.assertEqual(host.restart_calls, 0)
        self.assertEqual(client.submit_calls, ["request-1"])
        self.assertFalse(
            uncommitted.to_result_fields()["failure_injection"][
                "committed_before_ack_loss"
            ]
        )

        malformed_receipt_adapters, _host, _client = _s6_adapters(
            after=_snapshot(
                instance_id="instance-b",
                session_epoch="epoch-b",
                digests={"party": _STATE_DIGEST_B, "encounter": _STATE_DIGEST_B},
                receipts=(_receipt("request-1", request_count=0),),
            )
        )
        malformed_receipt = injection.run_s6(
            malformed_receipt_adapters, request_id="request-1"
        )
        self.assertEqual(malformed_receipt.verdict, "FAIL")
        self.assertIn(
            "s6_canonical_diff_inconsistent", malformed_receipt.reasons
        )
        self.assertTrue(
            any(
                row["verdict"] == "failed"
                for row in malformed_receipt.assertion_rows
            )
        )

    def test_s6_restart_exception_is_not_retried_or_resubmitted(self) -> None:
        adapters, host, client = _s6_adapters()
        host.restart_raises = True
        result = injection.run_s6(adapters, request_id="request-1")
        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reasons, ("s6_owned_restart_failed",))
        self.assertEqual(host.restart_calls, 1)
        self.assertEqual(client.submit_calls, ["request-1"])
        self.assertEqual(client.reconnect_calls, 0)
        self.assertEqual(host.ack_cut_calls, 1)

    def test_static_safety_has_no_concrete_process_or_network_operations(self) -> None:
        source = _MODULE_PATH.read_text(encoding="ascii")
        tree = ast.parse(source)
        forbidden_imports = {
            "os",
            "subprocess",
            "socket",
            "signal",
            "urllib",
            "http",
            "requests",
            "websocket",
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertFalse(
                    any(alias.name.split(".", 1)[0] in forbidden_imports for alias in node.names),
                    "failure-injection module imports a forbidden side-effect module",
                )
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(
                    (node.module or "").split(".", 1)[0],
                    forbidden_imports,
                    "failure-injection module imports a forbidden side-effect module",
                )

        direct_calls: list[str] = []
        injected_calls: list[ast.Call] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr in {
                "kill",
                "killpg",
                "send_signal",
                "terminate",
                "Popen",
                "run",
                "connect",
                "create_connection",
                "urlopen",
                "request",
            }:
                direct_calls.append(node.func.attr)
            if node.func.attr == "send_kill":
                injected_calls.append(node)
        self.assertEqual(direct_calls, [])
        self.assertEqual(len(injected_calls), 1)
        self.assertEqual(
            ast.get_source_segment(source, injected_calls[0].func),
            "adapters.signaler.send_kill",
        )
        protocol_methods = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "send_kill"
        ]
        self.assertEqual(len(protocol_methods), 1)
        self.assertEqual(protocol_methods[0].args.args[-1].arg, "pid")


if __name__ == "__main__":
    unittest.main()
