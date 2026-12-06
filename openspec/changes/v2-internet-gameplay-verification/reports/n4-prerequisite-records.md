# N4 prerequisite records, run parts, and finalization

This note documents the exact record shapes consumed by the N4 `--run` and
`--finalize` modes. These records are inputs to fail-closed checks, not proof by
themselves that a live run is authorized. The production host/tunnel/player
port bridge remains dormant and fails closed. No booking, gameplay, provider
traffic, tunnel creation, or external network activity is authorized by this
implementation.

## Booking record

The file passed with `--booking-record` is a JSON object with exactly these
fields and no others:

| Field | Type and accepted value |
|---|---|
| `schema` | Exact string `neq.n4.booking-record.v1`. |
| `booking_id` | Non-placeholder ASCII identifier, 1-128 characters, matching `[A-Za-z0-9][A-Za-z0-9._:-]*`. |
| `authorizing_ruling` | Non-placeholder ASCII identifier, 1-160 characters, matching `[A-Za-z0-9][A-Za-z0-9._:-]*`. |
| `window_start_utc` | Valid UTC timestamp with seconds, exactly `YYYY-MM-DDTHH:MM:SSZ`. |
| `window_end_utc` | Same timestamp format and later than `window_start_utc`. `--run` requires the current time to be in the inclusive window; `--finalize` may run later, but every part's start and end time must be within it. |
| `source_sha` | Exactly 40 lowercase hexadecimal characters; must match the clean current worktree identity. |
| `manifest_sha256` | Exactly 64 lowercase hexadecimal characters; must match the raw manifest bytes and `--booking-digest`. |
| `od6_preflight_report_sha256` | Exactly 64 lowercase hexadecimal characters; must match the raw bytes of `preflight/n4-preflight-report.json`. Despite the field name, this N4 booking field binds the N4 report file, not the OD-6 manifest. |
| `approved_cells` | Non-empty array of unique `host:client` lane identifiers; `--run` requires the requested cell, while `--finalize` requires the complete set of manifest cells marked owner-approved. |
| `lock_token` | Non-placeholder ASCII string, 8-512 characters. |
| `lock_holder` | Exact string `primary`. |

`--booking-digest` and `--preflight-digest` both bind to the SHA-256 of the
exact manifest file bytes. The report independently records the run ID, source
identity, manifest digest, booking digest, and preflight digest. A booking
record is re-read and byte-compared after manifest validation to reject a
concurrent replacement.

## Judged N3 PASS record

The file passed with `--n3-pass-record` is a JSON object with exactly these
top-level fields:

| Field | Type and accepted value |
|---|---|
| `schema` | Exact string `neq.n4.n3-pass-record.v1`. |
| `authored_by` | Exact string `primary`. |
| `source_sha` | Exactly 40 lowercase hexadecimal characters; must match the booking/current source SHA. |
| `judged_at_utc` | Valid UTC timestamp with seconds, exactly `YYYY-MM-DDTHH:MM:SSZ`. |
| `judging_ruling` | Non-placeholder printable ASCII text, at most 256 characters. |
| `live_manifest_id` | Exact N3 v6 manifest ID `n3-live-lifecycle-v6`. |
| `live_manifest_sha256` | Exact frozen N3 v6 manifest digest listed below. |
| `od6_preflight_manifest_sha256` | Exact frozen OD-6 preflight manifest digest listed below. |
| `macos` | Exact macOS leg shape below, with platform `darwin-arm64`. |
| `linux` | Exact Linux leg shape below, with platform `linux-arm64`. |
| `packaging_6_1` | Exact two-hash shape below. |
| `overall_verdict` | Exact string `PASS`. |

The `macos` object has exactly `run_id`, `verdict_record_sha256`, `platform`,
`rows_passed`, and `rows_required`. The `linux` object has exactly `run_id`,
`evidence_tar_sha256`, `install_attestation_sha256`, `platform`, `rows_passed`,
and `rows_required`. Each `run_id` is a non-placeholder N3 run ID; each listed
digest is 64 lowercase hexadecimal characters. Both legs require
`rows_passed: 10` and `rows_required: 10`.

The `packaging_6_1` object has exactly `macos_install_evidence_sha256` and
`linux_install_evidence_sha256`, each a 64-character lowercase hexadecimal
digest. Both platform legs, both packaging hashes, and the overall PASS are
required; a partial leg is never promoted to a complete N3 PASS.

### Frozen digest sources and parity test

The N3 live-manifest ID and digest come from
`scripts/n3_live_lifecycle_gate.py` (`MANIFEST_ID` and
`FROZEN_MANIFEST_SHA256`). The OD-6 preflight-manifest digest comes from
`scripts/n3_linux_leg/runner_protocol.py` (`OD6_PREFLIGHT_MANIFEST_SHA256`).
The N4 verifier keeps read-only copies in
`web/frontend/e2e/n4-run/prerequisites.mjs`. The provider-free
`scripts.test_n4_gameplay_docs` parity test checks all three copied literals
against those authoritative Python sources, so a reviewed N3/OD-6 contract
revision must update the N4 constants in the same change.

The OD-6 manifest digest above is distinct from the booking's
`od6_preflight_report_sha256`: the first identifies the frozen OD-6 manifest
recorded by N3; the second is a hash of the N4 provider-free preflight report
bytes in this run's evidence root.

## File safety, verification order, and closed reasons

Prerequisite files must be non-empty ASCII JSON no larger than 64 KiB. Parsing
rejects duplicate object keys. Every path component must be non-symlinked; the
opened target must be a stable regular file, read without following a final
symlink. Relative paths must remain inside the repository. Unknown fields are
rejected rather than ignored. Placeholder/example text is rejected in
identity/ruling fields.

Before an adapter factory can be called, `--run` verifies the manifest
digest arguments, selected manifest cell/scenario, clean exact source SHA,
matching provider-free preflight report and report-byte hash, booking window,
booking bindings and approved cell, and the primary-judged N3 record. It
repeats source, preflight, booking, and N3 checks after manifest validation;
record bytes must remain unchanged. It then requires
`N4_LIVE_ADAPTERS_AUTHORIZED` to exactly equal the verified `booking_id`.
Missing or non-identical authorization does not call the adapter factory or
modify the evidence root. Matching authorization is only an additional code
gate: `live/real-ports.mjs:createRealPorts()` remains a fail-closed stub that
throws `live_adapters_unavailable` without I/O. Remaining integrations and
owner decisions are listed in
[`n4-live-adapters.md`](n4-live-adapters.md).

| Closed reason | Condition |
|---|---|
| `booking_record_invalid` | Missing, unsafe, malformed, duplicate-key, oversized, placeholder, wrong-schema, unknown-key, or otherwise invalid booking record. |
| `booking_not_started` | Current time precedes the booking window. |
| `booking_expired` | Current time is later than the booking window. |
| `booking_sha_mismatch` | Booking/current source identity differs or the worktree is not clean. |
| `booking_manifest_mismatch` | Booking manifest digest differs from the raw manifest or `--booking-digest`. |
| `booking_cell_not_approved` | Requested cell is not in `approved_cells`. |
| `preflight_report_missing` | Matching N4 preflight report is absent. |
| `preflight_report_invalid` | Preflight report is malformed or its run/source/digest identity is invalid. |
| `preflight_report_mismatch` | Booking report hash differs from the report's raw-byte SHA-256. |
| `preflight_report_changed` | The report changes between the initial and final identity checks. |
| `n3_pass_record_invalid` | Missing, unsafe, malformed, duplicate-key, oversized, placeholder, wrong-schema, unknown-key, or otherwise invalid N3 record. |
| `n3_pass_single_leg` | Exactly one required N3 platform leg is present. |
| `n3_pass_sha_mismatch` | N3 record source SHA differs from the current exact SHA. |
| `n3_pass_digest_mismatch` | N3 v6 manifest ID/digest or OD-6 preflight-manifest digest differs from the frozen source values. |
| `n3_pass_not_judged_pass` | Overall verdict is not PASS, a leg is not 10/10, or either packaging 6.1 hash is absent/invalid. |
| `manifest_digest_mismatch` | Either manifest-bound CLI digest differs from the raw manifest SHA-256. |
| `live_adapters_unavailable` | Prerequisites passed but booking-ID authorization is absent/non-identical, or PR-A2's `createRealPorts()` fail-closed stub refuses production activation. An authorization mismatch does not call the factory or modify evidence. |
| `duplicate_result_row` | The selected manifest result row already exists. |
| `duplicate_run_part` | The selected cell/scenario run-part already exists. |
| `bundle_already_sealed` | The shared evidence root already contains `SHA256SUMS`. |
| `finalize_already_written` | One or more top-level finalization outputs already exist; they are never overwritten. |
| `finalize_part_blocked` | A part is BLOCKED, so finalization refuses without writing top-level evidence. |
| `finalize_parts_incomplete` | An approved cell/scenario/party-shape result or run part is missing. |
| `finalize_identity_drift` | A part identity differs from the expected run/source/manifest/booking/preflight/cell or its timestamps fall outside the booked window. |
| `finalize_duplicate_part` | Duplicate logical part or result identities exist. |
| `finalize_provider_cap_exceeded` | Recorded attempts or known numeric costs exceed a frozen per-scenario, per-host, or aggregate cap. |
| `finalize_tunnel_cap_exceeded` | Recorded tunnel creations exceed a frozen per-host or aggregate cap. |
| `collector_unavailable` | The real collector could not return one of its recognized verdicts. |
| `teardown_unproven` | A part lacks positive teardown evidence; finalization refuses assembly. |

## Run-part layout and `--finalize` contract

Each accepted `--run` writes only its selected result rows under
`cells/<host>__<client>/<scenario>/<party_shape>/result.json` and one
invocation record under
`run-parts/<host>__<client>__<scenario>/`:

| File | Exact content |
|---|---|
| `part.json` | `run_id`, `source_sha`, `manifest_sha256`, `booking_digest`, `preflight_digest`, `host`, `cell`, `scenario`, `started_utc`, `ended_utc`, `tunnel_creations`, and `row_status`. |
| `provider-attempts.json` | Object with the `attempts` array using the collector provider-ledger fields. |
| `teardown.json` | Exact teardown fields: process stop, ports 8360/8370 free, public URL unreachable plus proof digest (or false/null when unproven), port 8357 untouched, gate identity revoked/deleted, and redacted evidence retained. |

`row_status` is `RECORDED`, `FAIL`, or `BLOCKED`; it is never PASS.
`RECORDED` exits 0. `FAIL` and `BLOCKED` exit 2. CLI usage errors exit 64.
Teardown is attempted in `finally`; unproven fields remain false. A refusal
before adapter invocation writes no gameplay rows or run part.

`--finalize` validates all run parts and result rows against the complete
manifest-approved matrix, the exact run/source/manifest/booking/preflight
identity, booking/N3 records, provider and tunnel caps, timestamps, and teardown
proof before writing. Finalization can happen after the booking window closes;
each part's `started_utc` and `ended_utc` must be within the inclusive booked
window. FAIL parts are assembled so the unchanged real collector returns FAIL.
BLOCKED parts, missing/duplicate parts, identity drift, cap overruns, and
unproven teardown refuse assembly without changing evidence bytes.

After validation, the primary's `--finalize` invocation assembles top-level
`run.json`, provider ledger, and aggregate teardown, seals `SHA256SUMS`, then
invokes the real Python collector. The only positive collector verdict is
`READY_FOR_PRIMARY_REVIEW`; it does not assign N4 PASS. Unknown provider costs
are excluded from numeric cap sums, but the collector separately reports
`provider_cost_unknown` and blocks the evidence from PASS. `--run` never writes
the top-level files or finalizes/seals the bundle. The production
`createRealPorts()` bridge remains a fail-closed stub.

## Deliberately fake examples (the verifier rejects these)

These examples are documentation fixtures only. Their placeholder identity
values are intentionally invalid; do not copy them into a booking or evidence
bundle.

<!-- n4-prerequisite-example:booking -->
```json
{
  "schema": "neq.n4.booking-record.v1",
  "booking_id": "EXAMPLE-ONLY",
  "authorizing_ruling": "EXAMPLE-ONLY",
  "window_start_utc": "2026-12-06T12:00:00Z",
  "window_end_utc": "2026-12-06T13:00:00Z",
  "source_sha": "0000000000000000000000000000000000000000",
  "manifest_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "od6_preflight_report_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "approved_cells": ["macos-arm64:windows-chrome"],
  "lock_token": "EXAMPLE-ONLY",
  "lock_holder": "primary"
}
```
<!-- /n4-prerequisite-example:booking -->

<!-- n4-prerequisite-example:n3-pass -->
```json
{
  "schema": "neq.n4.n3-pass-record.v1",
  "authored_by": "primary",
  "source_sha": "0000000000000000000000000000000000000000",
  "judged_at_utc": "2026-12-06T12:00:00Z",
  "judging_ruling": "EXAMPLE-ONLY",
  "live_manifest_id": "n3-live-lifecycle-v6",
  "live_manifest_sha256": "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9",
  "od6_preflight_manifest_sha256": "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648",
  "macos": {
    "run_id": "n3-example-macos",
    "verdict_record_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "platform": "darwin-arm64",
    "rows_passed": 10,
    "rows_required": 10
  },
  "linux": {
    "run_id": "n3-example-linux",
    "evidence_tar_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "install_attestation_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "platform": "linux-arm64",
    "rows_passed": 10,
    "rows_required": 10
  },
  "packaging_6_1": {
    "macos_install_evidence_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "linux_install_evidence_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
  },
  "overall_verdict": "PASS"
}
```
<!-- /n4-prerequisite-example:n3-pass -->

The provider-free N4 Node test extracts both marked examples and asserts that
the corresponding verifier rejects each with its closed invalid-record reason.
