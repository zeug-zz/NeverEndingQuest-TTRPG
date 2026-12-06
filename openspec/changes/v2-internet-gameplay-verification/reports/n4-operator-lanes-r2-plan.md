# N4 Operator Lanes and R2 Host-Control Plan

## Status and scope

This is a planning report, not a booking, preflight, implementation instruction,
or permission to run N4. The work in this change remains provider-free. The
operator-lane protocol and R2 host controls require separate approved PRs in the
order below. Only the primary orchestrator may book, run, and judge a live gate.

The one-line erratum for the darwin companion SHA typo is added in
`reports/n3-l02-diagnosis.md` of the sharing-lifecycle change. This report does
not duplicate that erratum.

## Current source observations

- S1-S8 are separate async scenario drivers. They already call narrow
  `HostController`, `PlayerClient`, `TunnelController`, and evidence adapters;
  the fake-only driver path does not itself establish a real external client.
- R1 real ports leave PlayerPort and ExternalClientHandoffPort fail-closed.
  Host snapshot, host action, canary seeding, acknowledgement cut, and owned
  server restart are also unimplemented. No public gameplay or tunnel operation
  is authorized by this plan.
- `scripts/test_player_route_inventory.py` discovers host surfaces, requires a
  current host-only classification, compares the player app with the N1
  positive allowlists, and negatively dispatches host-only routes/events
  against the player app. R2 endpoints must extend this same inventory; S8
  must not create a second route list.
- Existing player-sharing controls are local-only. R2 must preserve that
  boundary and must not add an inbound listener, callback receiver, or public
  host-control route.
- The current tunnel target parser accepts public HTTPS only, and the tunnel
  adapter already has a target-mismatch refusal. The contract is tightened here:
  the observed route hostname must exactly match the hostname in the booked
  `--target-url`.
- The N4 route is not approved. `ProviderPort.identity` remains fail-closed
  until the booking-time model/provider route is ruled and frozen; identity
  observation alone is not provider dispatch.

## Decisions

1. **Operator-only client lanes.** Every approved lane is run by an operator on
   a non-host network. The host never launches the client browser, and a
   host-launched browser cannot supply N4 external-network evidence.
2. **Signed per-cell execution.** The operator runs a Node agent that verifies a
   primary-signed step script and one-time token before any network request.
   The signature and token bind the booking, run, source SHA, manifest digest,
   script digest, cell, scenario, and exact public target. The token is distinct
   from player access credentials and is never written to argv, logs, or
   evidence.
3. **Public HTTPS only.** The agent uses only the assigned public HTTPS target.
   It does not call host-control endpoints, open a listener, accept callbacks,
   or fall back to localhost, LAN, or another hostname. The operator returns
   the signed agent output through the approved private channel.
4. **Guarded R2 controls.** R2 exposes only the operations required by the N4
   adapter contract: canonical snapshot, bounded host action, canary seeding,
   one-shot acknowledgement cut, and restart of the run-owned host. Controls
   are loopback-only and unavailable unless both a dedicated N4 harness flag
   and validated isolated Capture_Arena-copy guards pass. No new listener or
   public exposure is allowed.
5. **Canonical state and process ownership.** Host state is read from canonical
   character, party, and encounter owners. Writes use canonical mutation APIs;
   direct SQL and ad hoc state writes are out of scope. Restart revalidates and
   signals only the PID created and owned by the current N4 run.
6. **N1 inventory remains authoritative.** Every R2 route is added to the
   current N1-derived route inventory and classified host-only. Provider-free
   negative tests prove the player ASGI/Socket.IO surface cannot reach it.
7. **Booking and route identity.** The tunnel route hostname must exactly equal
   the hostname in the booked `--target-url`. A mismatch or an unapproved
   provider route is a refusal, not an opportunity to retarget or infer.
8. **Asynchronous drivers remain evidence-bounded.** Each signed script has
   ordered steps, bounded waits/deadlines, and explicit observation barriers.
   A timeout or missing observation is BLOCKED; an observed unmet assertion is
   FAIL. Async completion never assigns the primary verdict.

## R2 endpoint contract and guard order

These five routes are the complete allowlist. No `/status/guard-probe` is
needed or permitted: route registration, player-app negative dispatch, and
side-effect assertions test the guards without creating a guard-state oracle.
Every request uses the host-harness token in `Authorization`, strict UTF-8
JSON, exact keys, no duplicate keys, and no query string.

| Method and route | Request JSON | Response JSON | Idempotency, limits, reads/writes |
|---|---|---|---|
| `GET /api/n4/host/snapshot` | Empty; no query. | Exact base `CanonicalSnapshot`: `party_sha256`, `character_sha256s`, `encounter_sha256s`, `receipts[{receipt_sha256,event_cursor,revision}]`, `revisions{active_character_revision,party_revision,encounter_revision}`, `instance_id`, `session_epoch_hash`, `active_character_hash`, `processing_state`, `event_order_hash`, `mutation_count`, `roster_count`. Map keys are stable opaque ordinals. | GET is idempotent; 60/minute; response <=64 KiB. Read-only canonical readers. |
| `POST /api/n4/host/seed-canaries` | Exactly `{"requestId": printable-ASCII 1..128, "partyShape":"1pc"|"4pc"}`. | Exact `CanaryHandle`: `{"kind":"canary-handle","handle":opaque-random-id-ASCII-1..128}`. Handle is not a marker or bearer token. | Same ID/body returns cached handle; changed body is `replay`. One seed per shape/run, two/run; request <=8 KiB, 2/minute, response <=1 KiB. Only fixture-seeding write. |
| `POST /api/n4/host/submit-action` | Exactly `{"action": printable-ASCII 1..4096, "requestId": printable-ASCII 1..128}`. | Exact `SubmissionReceipt`: accepted/applied/duplicate/busy booleans and `revision_after`/`mutation_count_after` counters. | Same ID/body returns original receipt; changed body is `replay`. Request <=8 KiB, 30/minute, 120/run, response <=1 KiB. Existing host action queue only. |
| `POST /api/n4/host/cut-ack-next-submission` | Exactly `{"requestId": printable-ASCII 1..128}`. | Exact `{"cut":boolean}`. | One in-memory arm/run; exact retry is cached. Request <=1 KiB, 1/minute, response <=256 B. |
| `POST /api/n4/host/restart-owned-server` | Exactly `{"requestId": printable-ASCII 1..128, "instanceId": printable-ASCII 1..256}`; no PID/path/signal. | `{"instance_id_sha256":hex64,"running_count":1..16,"stopped_count":1..16,"restarted":true}`. | One restart/run; exact retry is cached. Request <=1 KiB, response <=256 B. Supervisor may signal only its positively identified owned PID set. |

All requests have an 8 KiB hard body cap and all success responses have a
64 KiB hard cap. The endpoint returns only the base snapshot fields, not the
optional `failure_injection` extension. Snapshot fields match
base `CanonicalSnapshot` in `contracts.mjs`; seed and submit match `CanaryHandle`
and `SubmissionReceipt`; cut matches `{cut:boolean}` validated by
`host-controller.mjs`. The local `HostPort` bridge validates the seed JSON and
freezes `{kind,handle}` before returning the `CanaryHandle`. Restart returns
only a safe digest/count projection.
The local `HostPort` bridge verifies it against its in-memory ownership
registry and reconstructs the exact `{instanceId,pids,stoppedPids}` shape
required by `restartOwnedServer`; `host-controller.mjs` returns
`{instanceId}`. No PID list or caller-selected PID crosses the HTTP contract.
All success output is restricted to approved digests, revisions, counts,
booleans/enums, and necessary non-secret opaque IDs. Raw state, action text,
credentials, process lists, and canary marker values are never returned.

The closed error set is `unavailable`, `bad_request`, `too_large`, `replay`,
`conflict`, `busy`, `operation_refused`, and `internal`, mapped respectively
to HTTP 404, 400, 413, 409, 409, 409, 409, and 500. Every guard refusal uses
the identical 404 status and `{"error":"unavailable"}` body without naming
the failed guard. Authenticated errors expose only a closed code.

The process may register these routes only when started with the exact
`NEQ_N4_R2_HOST_CONTROLS=1`; request traffic cannot set this environment flag.
For each call, guards run in this order, stopping at the first failure:

1. Process-start flag and conditional registration.
2. Resolved real root equals this checkout's `tmp/combat_capture`; require a
   non-symlink directory and `.n4-capture-arena.json` marker bound to booking,
   run, source SHA, and manifest digest. Reject installed campaign and port
   8357.
3. Numeric-loopback host listener only (`127.0.0.1` or `::1`, port 8360);
   reject player ASGI/Socket.IO port 8370 and tunnel traffic. Verify socket
   peer and literal `Host` authority `127.0.0.1:8360` or `[::1]:8360`.
   Reject `Forwarded`, `X-Forwarded-*`, `X-Real-IP`, `X-Original-*`, `Via`,
   and every `Proxy-*` header. The tunnel targets player port 8370 only.
4. Read a random per-run token from a non-symlink mode-0600 file inside the
   booked copy; compare in constant time. Never log or echo it.
5. Enforce streaming 8 KiB limit, method/content type, exact schema, bounds,
   duplicate-key rejection, and empty GET body.
6. Enforce run-scoped request-ID replay and serialized one-shot/write
   admission. Same ID/body returns cached result; same ID/different body is
   `replay`; conflicting concurrent mutation is `busy`/`conflict`.

Canonical reads use `pc_manager.get_party_tracker()`,
`pc_manager.read_active_pc_state()`, `pc_manager.get_party_character_states()`,
`pc_manager.get_character_state()`, and the validated `read_active_encounter()`
reader with `ModulePathManager.get_encounter_path_from_id()` and
`safe_read_json()`. The latter encounter reader is currently scoped inside
player-runtime setup; implementation must reuse/extract it, not create a
second owner. Character mutation uses
`updates.update_character_info.update_character_info()`, party mutation uses
`pc_manager.update_party_tracker()`, and encounter mutation uses
`updates.update_encounter.update_encounter()`. `safe_write_json()` may be
called only inside those canonical helpers. Snapshot is read-only; only
seed-canaries and submit-action may write game state; cut changes only an
in-memory one-shot; restart writes no game state and signals only owned PID.

## N1 inventory and required negative-test matrix

Add the five paths to
`web/extensions/player/capabilities.py::_HOST_ONLY_HTTP_ROUTES`; the generated
`HOST_SURFACE_CLASSIFICATION` must label each host-only. Do not change
`PLAYER_HTTP_ALLOWLIST` or the N1 positive player spec. Extend
`scripts/test_player_route_inventory.py` to verify actual R2 host-route
registration/classification, let its HTTP dispatch helper send GET/POST and
bounded JSON, then send each route/method to the player ASGI app and require
404 with no secret/marker text. The current host-only loop must cover all five;
S8 uses this same inventory and adds no parallel route list.

| Case | Provider-free assertion |
|---|---|
| Flag unset | Routes are not registered; zero handler calls or side effects. |
| Wrong root/symlink; installed campaign/8357 | Uniform refusal; no canonical write or process signal; installed campaign untouched. |
| Player listener | Each actual R2 method/path on player ASGI returns 404; positive allowlist unchanged. |
| Non-loopback peer; tunnel/forwarded headers | Uniform refusal; no forwarded identity trusted. |
| Non-loopback or unexpected `Host` authority | Uniform refusal before body parsing or side effects. |
| Missing/wrong harness token | Uniform unavailable response; token and comparison detail absent. |
| Oversized body | Closed `too_large`; parser and handler are not called. |
| Exact replay/changed-body replay | Exact replay has one effect and cached response; changed body is `replay`. |
| Malformed/duplicate-key/wrong-shape JSON | Closed `bad_request`; no partial effect. |
| 1-PC and 4-PC | Same snapshot schema, roster counts 1 and 4, no party-size-specific state model. |
| Concurrent calls | No deadlock/partial write/duplicate; exact same-ID calls coalesce; conflicting call is `busy`/`conflict`. |
| Non-owned PID/altered instance restart | No PID request field; no signal reaches a non-owned PID. |
| Response and log scan | No canary marker values, credentials, either token, raw state, or action text. |

## Signed step-script schema and token lifecycle

The exact top-level keys are `schema_id`, `booking_id`, `run_id`, `source_sha`,
`manifest_sha256`, `cell`, `scenarios`, `party_shape`, `target_hostname`,
`not_before_utc`, `not_after_utc`, `script_sha256`, and ordered `steps`.
`schema_id` is `n4-operator-step-script.v1`; SHA fields are lowercase hex
(40 characters for source, 64 for manifest/script); scenario IDs are unique
S1-S8 values; party shape is `1pc` or `4pc`; steps number 1..128. UTC times
are canonical seconds within the approved booking. `target_hostname` has no
scheme/path/port/IP literal and must byte-match the booked `--target-url`
hostname.

Use UTF-8 RFC 8785 canonical JSON. Compute `script_sha256` over canonical
payload without that field or signature; sign canonical payload with the
computed digest present and detached signature omitted. Use detached Ed25519
via Node `node:crypto` (`verify(null, canonicalBytes, publicKey, signature)`).
The operator's out-of-band sheet pins the public-key SHA-256. Key rotation or
revocation requires owner approval. Reject unknown/duplicate fields and verify
signature, digest, time, and all booking/run/source/manifest/cell/scenario/
party/target bindings before any network request.

Every step has exact `{step_id,type,params}` keys, a unique ordered printable
ASCII ID at most 64 characters, and no URL, host control path, credential,
token, cookie, header, marker value, signing key, shell command, or arbitrary
browser script.

| Type | Allowed parameters | Agent observation |
|---|---|---|
| `login` | `{credential_ref:"valid"|"invalid"}`; separately delivered credential. | `{accepted,status}` only. |
| `snapshot` | `{after_event_cursor?:nonnegative integer}`. | Exact client snapshot digests, revisions, receipts, enum, and counts. |
| `select_pc` | `{character_key:ASCII 1..64}`. | Active-character hash and revision. |
| `submit` | `{action:ASCII 1..4096,request_id:ASCII 1..128}`. | Exact `SubmissionReceipt`. |
| `await_condition` | `{condition,timeout_ms:1..60000}`; condition: `public_ready`, `player_connected`, `event_cursor_at_least`, `processing_state`, `request_receipt`, `access_denied`, `snapshot_changed`, `snapshot_resynchronized`. `event_cursor_at_least` needs `event_cursor>=0`; `processing_state` needs `state:"idle"|"processing"|"busy"`; `request_receipt` needs `request_id:ASCII 1..128`; `snapshot_changed` needs `prior_sha256:hex64`; `snapshot_resynchronized` needs `prior_snapshot_step_id`. | Condition, observed bool, elapsed count, evidence SHA-256; timeout is BLOCKED. |
| `reconnect` | `{max_attempts:1..5,backoff_ms:100..5000}`. | Outcome, cursor, snapshot hashes; never resubmits. |
| `stale_session_probe` | `{prior_identity_ref:"captured-session"}`. | `refused`, `reauth_required`, or `stale_accepted`. |
| `stale_asset_probe` | `{prior_identity_ref:"captured-assets"}`. | `refused`, `reload_required`, or `stale_accepted`. |
| `host_surface_probe` | `{operation_ids:1..32 N1 inventory IDs}`. | Per-ID deny enum, status, response digest. |
| `canary_scan` | `{canary_handle_ref:opaque,scope:"snapshot"|"broadcast"}`. | `{sha256,count,canary_found}` only; no raw body/marker. |
| `collect` | `{scenario_id:"S1".."S8",assertion_ids:1..64}`. | Redacted row/bundle digests, counts, leak-scan enum. |
| `disconnect` | `{}`. | `{disconnected:boolean}`; no host effect. |

For `await_condition`, only the condition-specific field is allowed. A value
may be a literal of its declared type or an exact
`{"from_step":"prior-step-id","field":"approved-output-field"}` reference.
References resolve named typed fields only; no JSONPath, expressions, URLs, or
arbitrary template evaluation are permitted.

The primary creates a 256-bit CSPRNG agent secret, encodes it as unpadded
base64url, and delivers it once with primary-signed canonical claims through
the approved private channel. Claims include a random token ID, `token_sha256`,
booking, run, source, manifest, script digest, cell, scenario set, party shape,
exact hostname, enrolled agent-key hash, and `issued_at_utc`/`not_after_utc`.
The issuer stores only the secret hash and claims in a mode-0600 run-private
ledger. The operator enters the secret through a no-echo prompt; the agent
verifies the claims signature and bindings, compares the supplied secret hash
in constant time, holds the secret only in memory, consumes it before network
activity, and stores only hash/consumed state in an OS-private local replay
ledger (mode 0600 on Unix; current-user-only ACL on Windows). The issuer marks
it consumed when the signed private bundle returns. The agent checks expiry
before each step. The secret is never in argv, env, logs, script, or evidence.
The player credential remains separate.

### Worked S5 coordination

1. The agent logs in through the public booked URL, submits the declared action,
   and records its `SubmissionReceipt`; it does not know a host-control route.
2. The local host orchestrator interrupts only the positively identified owned
   tunnel companion and starts the manifest-bounded recovery timer (proposed
   maximum 60 seconds).
3. The agent's signed `await_condition` observes public-client recovery through
   that same HTTPS URL; no callback, localhost/LAN probe, or alternate hostname
   is allowed.
4. The agent reconnects, waits for the authoritative cursor and snapshot
   hashes, and proves the accepted request was not replayed. The host stores
   interruption/ownership evidence separately from the agent's redacted row.

The signed step fragment is `login(valid) -> snapshot(before) ->
submit(request_id=s5-submit-01) -> await_condition(public_ready, 60s) ->
reconnect(max_attempts=5) -> await_condition(snapshot_resynchronized,
prior_snapshot_step_id=s5-before, 30s) -> collect(S5)`. The local scheduler's
interrupt runs between submit and public-ready wait. Both waits use only the
booked public URL; the second compares the new snapshot with the prior snapshot
and proves the event cursor did not regress.

Neither an agent timeout nor host-side recovery observation alone proves S5;
missing evidence is BLOCKED, and an observed unmet assertion is FAIL.

## Asynchronous feasibility by scenario

All eight scenarios are feasible as asynchronous operator-agent flows, provided
the external agent and R2 host controls are implemented and the waits are
bounded. This is an assessment of the existing scenario sequence and adapter
seams, not evidence that production integrations currently exist.

| Scenario | Async feasibility | Required sequence and boundary |
|---|---|---|
| S1 - External join/login | Feasible | Submit invalid then valid login serially; await each status; compare the resulting public-client snapshot to host canonical evidence. Credentials stay in memory and out of evidence. |
| S2 - Shared exploration/combat | Feasible | Await ordered transcript/event-cursor and active-PC barriers after each exploration/combat step; compare multiple external clients with host canonical state. |
| S3 - Party-size floor/primary | Feasible | Run the isolated 1-PC and 4-PC sessions sequentially or as separately bounded parts; collect exact roster and shared-state observations from the assigned clients. |
| S4 - Concurrent/repeated input | Feasible with a barrier | Start the selection/input race and duplicate/busy submissions concurrently from a declared barrier; await all receipts and final state. No retry may obscure the original request identity. |
| S5 - Reconnect/tunnel interruption | Feasible with host orchestration | The host-side runner interrupts only its positively identified owned tunnel companion. The external agent waits on the public target within the declared deadline, reconnects, and records authoritative resynchronization without replay. |
| S6 - Uncertain restart/stale identity | Feasible with host orchestration | The runner arms one acknowledgement cut and restarts only its owned host PID. The external agent waits for the exact public target to recover, then tests reauthentication/stale session and asset behavior without resubmitting the accepted action. |
| S7 - Revoke/host continues | Feasible | The host revokes sharing and independently submits its continuation action. The agent awaits denial for prior remote access and disconnects; host process/instance and canonical action receipt remain host-side evidence. |
| S8 - Host-surface denial/leak check | Feasible | For both 1-PC and 4-PC, derive the operation set from the N1 inventory, probe only through the external player surface, and return denial tokens and canary summaries without raw snapshots, broadcasts, or marker values. |

For S5-S7, host-only actions stay with the local host controller; the external
agent does not acquire a private control channel. Each asynchronous operation
must have a declared deadline, and the live manifest remains authoritative for
timeouts and scenario coverage.

## Ordered PR plan and provider-free verification

| Order | Work | Required verification and boundary |
|---|---|---|
| PR-0 | Review and approve this planning change, amended N4 requirements, matrix depth, endpoint contract, agent trust/token policy, and open owner decisions. | `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict`. Planning only. |
| PR-1 | Implement R2 guard/conditional registration, each of the five endpoints, N1 inventory integration, and the full negative matrix. Add `# TABLETOP MODE:` markers. | `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_n4_host_controls scripts.test_player_route_inventory scripts.test_player_sharing_controls scripts.test_player_sharing_lifecycle`. Provider-free only. SECURITY REVIEW BY OVERSEER is a blocking checkpoint before merge. |
| PR-2 | Implement the signed operator-run Node agent: exact script schema, Ed25519 verifier, token lifecycle, bounded async runner, private bundle return/verification, and per-booking instruction sheet. | `node --test web/frontend/e2e/n4-run/external-client-schema.node-test.mjs web/frontend/e2e/n4-run/external-client-agent.node-test.mjs web/frontend/e2e/n4-run/external-client-runner.node-test.mjs web/frontend/e2e/n4-run/external-client-handoff.node-test.mjs web/frontend/e2e/n4-run/external-client-instructions.node-test.mjs`; `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_n4_gate_client_bundle`. Provider-free only. SECURITY REVIEW BY OVERSEER is a blocking checkpoint before merge. |
| PR-3 | Complete task 3.2 docs-sync coverage after the approved agent contract and packaging quickstarts are available. | `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_n4_gameplay_docs`. Provider-free; no operator dry run or live handoff. |
| PR-4 | Complete real-port/adaptor wiring only after PR-1 and PR-2; preserve fail-closed provider identity until the route ruling. | `node --test web/frontend/e2e/n4-run/run-gate.node-test.mjs web/frontend/e2e/n4-run/drivers.node-test.mjs web/frontend/e2e/n4-run/finalize.node-test.mjs web/frontend/e2e/n4-run/drivers/*.node-test.mjs web/frontend/e2e/n4-run/live/*.node-test.mjs`; `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_n4_run_drivers scripts.test_n4_gate_runner scripts.test_n4_gate_client_bundle`. Provider-free fakes/spies only; no dispatch, tunnel, browser, or gameplay. |
| PR-5 | Primary-only exact-SHA preflight, Overseer booking, live run, evidence review, and verdict after all prior PRs and prerequisites. | Existing tasks 4.4 and 5.1-5.3 govern. Not builder work and not part of this planning change. Require judged N3 PASS, a zero-infrastructure-failure provider-free preflight at the exact SHA, reviewed matrix/caps/manifest, approved route, booking, and private external operators. |

The later docs and implementation PRs are not included in this planning edit.
Task status outside the decomposed open tasks 7.2-7.3 is unchanged; all new
subtasks are unchecked, and 7.4-7.6 retain their existing numbering and status.

Task 7.2 is split into guard/registration (7.2.1), snapshot (7.2.2),
canary-seeding (7.2.3), submit-action (7.2.4), acknowledgement cut (7.2.5),
owned restart (7.2.6), N1 classification/dispatch (7.2.7), negative matrix
(7.2.8), and the blocking Overseer review (7.2.9). Task 7.3 is split into
schema/signature/token verifier (7.3.1), async runner (7.3.2), bundle
return/verification (7.3.3), per-booking instruction sheet (7.3.4), and
blocking Overseer review (7.3.5). Every new task is unchecked and security-
sensitive builder work is assigned `sonnet` as the heavy-builder tier.

## Overseer questions and recommendations

1. **Which matrix cells and scenario depths are approved?** Recommendation:
   retain both host lanes crossed with all six client lanes, full S1-S8 on
   Windows Chrome/Edge, and approve or explicitly replace the proposed
   S1/S2/S5/S8 depth for the other lanes. Any unapproved required cell remains
   BLOCKED.
2. **What exact browser does the operator agent exercise?** Recommendation:
   require the assigned real external device/browser for each matrix row; the
   Node agent may coordinate and capture evidence but cannot replace
   browser-specific proof with a host-launched browser or a synthetic client.
3. **Who controls the script signing key and trust root?** Recommendation:
   keep signing authority with the primary, pin a reviewed verification key in
   the agent distribution, define rotation/revocation before rollout, and sign
   canonical per-cell script bytes with all identity fields included.
4. **How is the one-time token issued and consumed?** Recommendation:
   issue it out of band for one booking/cell/scenario/script digest, expire it
   with the booked window, keep it in memory only, reject replay, and keep it
   distinct from player credentials.
5. **What exact R2 endpoints and harness flag are approved?** Recommendation:
   restrict them to the five adapter-required operations named above; reuse the
   existing host listener on loopback, require the dedicated flag plus
   Capture_Arena-copy identity guards, and reject every other interface or
   caller. Do not add a separate listener.
6. **What is the booking-time model/provider route?** Recommendation:
   leave `ProviderPort.identity` fail-closed until a named route and model are
   ruled, priced, and frozen in the manifest/booking. Never infer a default and
   do not dispatch during identity lookup.
7. **What are the async wait limits and human checkpoints?** Recommendation:
   keep the proposed S5 interruption ceiling at 60 seconds subject to approval,
   set explicit per-step deadlines in the manifest, and require operator
   confirmation before any irreversible or player-visible step.
8. **Which remaining N3/N4 prerequisites are current?** Recommendation:
   revalidate the full matrix, N3 PASS at the exact SHA, provider-free
   preflight, tunnel/certificate caps, private evidence-return channel, and
   packaging quickstarts before booking. No prior synthetic/fake result waives
   a live prerequisite.

## Planning validation record

This record is refreshed after splitting the detailed delta requirements into
short, scenario-backed contracts. The companion erratum statement is recorded
above; this planning edit does not modify the sharing-lifecycle report.

Commands and final result summaries:

```text
$ OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict
Change 'v2-internet-gameplay-verification' is valid

$ OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs
Totals: 481 passed, 0 failed (481 items)
Warnings: 336; errors: 0; exit code 0

$ git diff --check
No output; exit code 0

$ ASCII byte scan of the five N4 planning files
PASS: 5 N4 planning files are ASCII-only; no trailing whitespace

$ git status --short
 M openspec/changes/v2-internet-gameplay-verification/design.md
 M openspec/changes/v2-internet-gameplay-verification/proposal.md
 M openspec/changes/v2-internet-gameplay-verification/specs/network-gameplay-acceptance/spec.md
 M openspec/changes/v2-internet-gameplay-verification/tasks.md
 M openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-l02-diagnosis.md
?? openspec/changes/v2-internet-gameplay-verification/reports/n4-operator-lanes-r2-plan.md
```

The spec validator's 336 warnings are repository-wide diagnostics; it reports
zero failed specs. The N3 diagnosis path in the status output is concurrently
modified by the other agent and is not edited by this planning change. No
product or live tests were run because this change is planning-only.

