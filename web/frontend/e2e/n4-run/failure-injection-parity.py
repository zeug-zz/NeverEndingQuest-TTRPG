# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Run the authoritative Python S5/S6 evaluators over JSON observations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from scripts.n4_gate import failure_injection as injection


def _snapshot(value: dict[str, Any]) -> injection.HostSnapshot:
    return injection.HostSnapshot(
        canonical_state_digests=value["canonical_state_digests"],
        receipts=tuple(
            injection.RequestReceipt(**receipt)
            for receipt in value["receipts"]
        ),
        instance_id=value["instance_id"],
        session_epoch=value["session_epoch"],
        client_build_id=value["client_build_id"],
        asset_identity=value["asset_identity"],
        event_cursor=value["event_cursor"],
        active_pc=value["active_pc"],
        active_pc_revision=value["active_pc_revision"],
        combat_state_digest=value["combat_state_digest"],
        busy_state=value["busy_state"],
        healthy=value["healthy"],
        pending_request_ids=tuple(value["pending_request_ids"]),
    )


def _reconnect(value: dict[str, Any] | None) -> injection.ReconnectObservation | None:
    if value is None:
        return None
    return injection.ReconnectObservation(
        connected=value["connected"],
        event_cursor=value["event_cursor"],
        canonical_state_digests=value["canonical_state_digests"],
        active_pc=value["active_pc"],
        active_pc_revision=value["active_pc_revision"],
        combat_state_digest=value["combat_state_digest"],
        busy_state=value["busy_state"],
    )


def _s5(fixture: dict[str, Any]) -> dict[str, Any]:
    before = _snapshot(fixture["before"])
    after = _snapshot(fixture["after"])
    raw = fixture["interruption"]
    interruption = injection.InterruptionRecord(
        start=raw["start"],
        end=raw["end"],
        seconds=raw["seconds"],
        pid_identity_hash=raw["pid_identity_hash"],
        target_checks=tuple(
            injection.TargetCheck(**check)
            for check in raw["target_checks"]
        ),
        signal_attempted=raw["signal_attempted"],
        signal_sent=raw["signal_sent"],
        effective_cap_seconds=raw["effective_cap_seconds"],
        accepted_request_id=raw["accepted_request_id"],
        pending_request_id=raw["pending_request_id"],
        reconnect=_reconnect(raw["reconnect"]),
    )
    rows = injection.evaluate_s5(
        before,
        after,
        interruption,
        {"max_tunnel_interruption_seconds": fixture["manifest_cap"]},
    )
    outcome = injection._outcome(
        injection._reason_from_s5_rows(rows),
        assertion_rows=rows,
        interruption=interruption,
    )
    return {
        "name": fixture["name"],
        "assertions": list(outcome.assertion_rows),
        "reasons": list(outcome.reasons),
        "failure_injection": outcome.to_result_fields()["failure_injection"],
    }


def _s6(fixture: dict[str, Any]) -> dict[str, Any]:
    before = _snapshot(fixture["before"])
    after = _snapshot(fixture["after"])
    raw = fixture["probes"]
    submission = injection.SubmissionObservation(**raw["submission"])
    probes = injection.S6Probes(
        request_id=raw["request_id"],
        submission=submission,
        reconnect=_reconnect(raw["reconnect"]),
        stale_session=injection.StaleIdentityProbe(**raw["stale_session"]),
        stale_asset=injection.StaleIdentityProbe(**raw["stale_asset"]),
    )
    rows = injection.evaluate_s6(before, after, probes)
    reasons = injection._reason_from_s6_rows(rows, probes, before, after)
    failure_record = injection._s6_failure_record(
        submission=submission,
        restart_attempts=raw["owned_restart_attempts"],
        instance_changed=before.instance_id != after.instance_id,
        session_epoch_changed=before.session_epoch != after.session_epoch,
        stale_session_ok=injection._stale_session_refused(probes.stale_session),
        stale_asset_ok=injection._stale_asset_refused(probes.stale_asset),
    )
    outcome = injection._outcome(
        reasons,
        assertion_rows=rows,
        failure_injection=failure_record,
    )
    return {
        "name": fixture["name"],
        "assertions": list(outcome.assertion_rows),
        "reasons": list(outcome.reasons),
        "failure_injection": outcome.to_result_fields()["failure_injection"],
    }


def main() -> int:
    if len(sys.argv) != 2:
        return 2
    try:
        fixtures = json.loads(Path(sys.argv[1]).read_text(encoding="ascii"))
        if not isinstance(fixtures, list):
            return 2
        results = [
            _s5(fixture) if fixture["scenario"] == "S5" else _s6(fixture)
            for fixture in fixtures
        ]
        sys.stdout.write(json.dumps(results, sort_keys=True) + "\n")
    except (KeyError, TypeError, ValueError, OSError):
        sys.stdout.write("parity-helper-failed\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
