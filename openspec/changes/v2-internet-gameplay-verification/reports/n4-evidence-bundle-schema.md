# N4 Evidence Bundle Schema

One run directory contains:

- `run.json`: `run_id`, 40-character lowercase `source_sha`, `clean_tree`,
  `manifest_sha256`, `booking_digest`, `preflight_digest`, UTC `started_utc`
  and `ended_utc`, both host IDs in `host_lanes`, and
  `tunnel_creations` mapping each host ID to its count.
- `SHA256SUMS`: N3 two-space SHA-256 format covering
  every regular file except `SHA256SUMS`.
- `preflight/n4-preflight-report.json`: the N4 runner report, bound to the run
  and digests, with zero provider attempts, tunnel creations, and network
  contacts. It includes ready results for run-id format, manifest binding,
  manifest freeze readiness, and evidence-directory checks.
- `cells/<host>__<client>/<scenario>/<party_shape>/result.json`: one result
  for each approved cell/scenario/manifest-declared party shape. It records
  `cell`, `scenario`, `party_shape` (`1pc` or `4pc`), seed `fixture_id` and
  SHA-256, client OS and browser names/versions, `external_network_proof`,
  and `assertions`. Each assertion has `id`, `expected`, `observed`, and
  `verdict` (`ok` is the accepted value). The proof includes hashed
  client/host egress identities, host LAN CIDRs and route-proof hash,
  different-network attestation, UTC observation time, public HTTPS hostname
  and public DNS A/AAAA answers, valid hostname-matched TLS and certificate
  fingerprint, absent hosts/proxy overrides, no local/private target or
  host-LAN route, and configured-ingress-only host access evidence.
- `provider/ledger.json`: an `attempts` array. Each record has `host`,
  `scenario`, `task`, positive `attempt`, `model`, `provider`,
  `retry_or_fallback`, and nonnegative integer `cost_cents` or the exact value
  `unknown`.
- `teardown.json`: `owned_processes_stopped`, `port_8360_free`,
  `port_8370_free`, `public_url_unreachable` and its SHA-256 proof,
  `port_8357_touched`, `gate_identity_revoked_or_deleted`, and
  `redacted_evidence_retained`.

The manifest's `party_shapes` list is authoritative: every listed shape is a
required result row for each approved cell/scenario. S3 therefore requires
both `1pc` and `4pc` rows. Missing rows are BLOCKED; undeclared shapes,
duplicate identities, and path/field disagreements are FAIL. Every bundle
path must be regular, contained, ASCII, and checksummed. The collector binds
run and preflight metadata to the exact supplied manifest bytes and reports
only READY_FOR_PRIMARY_REVIEW, FAIL, or BLOCKED with closed reason codes.

## Resumable N4 `--run` parts

Each `--run` invocation requires a primary-owned `--booking-record` and
`--n3-pass-record`, plus the shared evidence root created by provider-free
preflight. Before creating or calling any adapter, the runner verifies the
booking window, exact clean source SHA, manifest and preflight bindings,
approved cell, both N3 platform legs, the frozen N3/OD-6 digests, and the
primary-judged N3 PASS record. Malformed, duplicate-key, symlinked, oversized,
stale, or mismatched records are refused without changing evidence.

An accepted invocation appends result rows under the ordinary `cells/` paths
and writes one immutable invocation directory:

- `run-parts/<host>__<client>__<scenario>/part.json`: `run_id`, `source_sha`,
  manifest/booking/preflight digests, host and cell identity, scenario, UTC
  start/end, tunnel-creation count, and `row_status`.
- `run-parts/<host>__<client>__<scenario>/provider-attempts.json`: the
  invocation's provider attempt records, using the same fields as the final
  provider ledger.
- `run-parts/<host>__<client>__<scenario>/teardown.json`: the exact teardown
  fields described above; anything not positively proven is false.

`row_status` is only `RECORDED`, `FAIL`, or `BLOCKED`. An assertion failure is
`FAIL`; missing prerequisites, adapter errors, or unproven teardown are
`BLOCKED`. `--run` never emits `PASS` or
`READY_FOR_PRIMARY_REVIEW`, and does not write top-level `run.json`,
`provider/ledger.json`, `teardown.json`, or `SHA256SUMS`. Exit status is 0 only
for `RECORDED`, 2 for `FAIL`/`BLOCKED`, and 64 for CLI usage errors.

Resume validation accepts only the matching preflight report and regular,
schema-valid prior rows/parts. It rejects sealed roots, unknown entries,
symlinks, malformed part layouts, duplicate rows/part IDs, and evidence whose
run/source/manifest/booking/preflight identities differ. The run-part writer
does not finalize or seal the shared collector bundle; final aggregation and
verification remain a separate step. PR-A2 adds injected adapter contracts and
controllers behind exact booking-ID authorization. The production port bridge
remains dormant, so a correctly gated production invocation records `BLOCKED`
as `live_adapters_unavailable` without starting gameplay or performing I/O.

## N4 `--finalize` assembly

The primary invokes `--finalize` after all booked host/cell/scenario parts and
their result rows have been written. It rechecks the clean source identity,
manifest bytes/digest, preflight report, booking and judged N3 records, then
requires the booking's approved cells to equal the manifest's owner-approved
cells. Every required row/part must be present exactly once, and all part
timestamps must fall within the inclusive booking window. The finalizer may
run after that window has closed; it does not create a new gameplay run.

Before writing top-level files, finalization checks aggregate provider attempt
and known-cost caps, per-host and cross-host tunnel caps, and positive teardown
proof for every part. Unknown provider costs are omitted from numeric cap
totals, then evaluated by the unchanged collector, which reports
`provider_cost_unknown` and prevents PASS.

FAIL parts are assembled so the real collector returns `FAIL`. A BLOCKED part,
missing or duplicate row/part, identity drift, cap overrun, unproven teardown,
existing finalization output, or sealed root refuses assembly without
overwriting evidence. For a valid bundle, the finalizer writes aggregate
`run.json`, `provider/ledger.json`, and `teardown.json`, seals `SHA256SUMS`,
and invokes the real Python collector. The automated result is exactly
`READY_FOR_PRIMARY_REVIEW`, `FAIL`, or `BLOCKED`; even
`READY_FOR_PRIMARY_REVIEW` is not an N4 PASS and leaves the final judgment to
the primary.

## Client bundle

A returned client bundle contains `client.json`, `results/<scenario>/<party_shape>/result.json`, optional row-scoped `artifacts/<scenario>/<party_shape>/<name>`, and `SHA256SUMS`. `client.json` binds `run_id`, lowercase 40-hex `source_sha`, exact-byte `manifest_sha256`, `booking_digest`, `preflight_digest`, `cell` (`host` and `client`), `attempted` scenario/party-shape rows, client OS/browser names and versions, UTC `started_utc`/`ended_utc`, and a bounded `operator_label`. Result documents use the exact host collector schema.

Artifacts are associated with their result row by the first two path components and allow only `.png`, `.jpg`, `.txt`, `.log`, or `.json`; each is limited to 8 MiB and all artifacts together to 32 MiB. The client record and each result JSON are also limited to 8 MiB. All bundle paths must be ASCII, contained, regular files, and symlink-free. `SHA256SUMS` must use lowercase SHA-256, two spaces, POSIX paths, and LF line endings (including the final LF); CRLF, uppercase digests, and backslash paths are rejected rather than normalized. N3 checksum verification and leak scanning are reused; manifest sensitive-field/value detectors also run on client JSON and text/JSON artifacts.

Run `python -m scripts.n4_gate.client_bundle verify` before accepting a returned bundle. The primary imports each verified bundle into `cells/<host>__<client>/<scenario>/<party_shape>/result.json` and row-scoped artifacts into that row's `client/` directory. Before writing, import checks the target `run.json` against the same run ID, source SHA, manifest, booking, and preflight identities. Import refuses an existing destination row or a run bundle that already has top-level `SHA256SUMS`, and does not seal the run. After all client imports, run `python -m scripts.n4_gate.client_bundle seal <run_bundle_dir>` and then the host collector's `verify`; sealing writes top-level sums through the N3 evidence helper.

## S5/S6 injection records

The provider-free S5/S6 harness copies its assertion rows into the top-level
`assertions` array of `cells/<host>__<client>/S5|S6/4pc/result.json`; each row
uses the manifest assertion ID and `{id, expected, observed, verdict}`, where
only `ok` is accepted by the collector. S5 also writes
`failure_injection.interruption` with `start`, `end`, `seconds`,
`effective_cap_seconds`, `pid_identity_hash`, `target_checks`, and
`signal_sent`. Times are monotonic values local to the run; the process
identity is hashed and raw PID/argv data is not included. S6 writes only
bounded attempt/restart counts and boolean commit, instance, session-epoch,
and stale-identity results; session epochs, build identities, and request IDs
are not copied into the result record. These fields supplement but do not
replace the manifest-driven assertion rows. Concrete live adapters and
run-mode scenario drivers are deferred to tasks 5.x.
