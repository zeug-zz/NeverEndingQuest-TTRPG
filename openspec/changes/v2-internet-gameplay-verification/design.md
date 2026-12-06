# Design

## Context

Phase 4 requires real S1-S8 gameplay through the packaged public tunnel, current Windows Chrome/Edge against supported macOS/Linux hosts, remaining-matrix evidence, tester documentation, and a release evidence index. N3 is still pending: its v6 contract requires matching macOS-arm64 and native-Linux-arm64 runs at the same full SHA and the same live/OD-6 digests. The old v5 macOS attempt cannot carry forward.

N2's `web/frontend/e2e/n2-gate.mjs` is fixed to loopback ports 8360/8370 and is not an external runner. `scripts/capture_drive.py` drives the host over Socket.IO, not a remote player browser. Keep both boundaries intact.

## Owner-review items

- Ratify or revise coverage depth for Linux/macOS client lanes; approve every matrix cell.
- Approve finite attempt/USD caps and the model/provider route; do not assume the cheap N3 `n3-luna` route is adequate for real gameplay.
- Supply a named external Windows operator, current Chrome and Edge, a non-host-LAN network, and private evidence return.
- Confirm native Linux arm64 host availability and supported packaged host lanes.
- Ratify tunnel-creation/certificate budget and recheck relay limits before booking.
- Keep N3 PASS as a hard prerequisite; it is not passed today.
- Confirm docs/network paths and the owner-created release tag responsibility.
- Freeze the N4 manifest version and digest before preflight/booking.
- Approve the external-client signing-key trust/rotation policy, the one-time token's booking/cell/scenario scope, and how the signed agent operates the actual lane browser without host-side browser launch.
- Approve the exact R2 host-control operation allowlist and harness flag. Keep registration and use loopback-only, fail closed unless the isolated Capture_Arena-copy checks pass, and include every route in N1 inventory and player-negative coverage.
- Keep `ProviderPort.identity` unavailable until a booking-time ruling selects the model/provider route and that route is frozen into the manifest and booking.

## Goals / Non-Goals

**Goals:** primary-owned live verdict; owner-approved complete matrix; N4-only external runner; checkable Python-state evidence; bounded provider/tunnel use; secret-safe remote-client kit and release index.

**Non-goals:** no live run, preflight, booking, tunnel/provider call, listener, tag, push, or product implementation in this planning change. Do not alter N1-N3, widen N2 URLs, expose host/admin surfaces, add LAN fallback, or infer gameplay from localhost or narration text.

## Decisions

### D1 - Gate order and authority

Require N1-N3 PASS, focused checks, frozen matrix/caps/manifest, a fresh exact-SHA provider-free preflight with zero infrastructure failures, and an Overseer booking before the primary orchestrator runs N4. Missing prerequisites/evidence are BLOCKED; an observed unmet assertion is FAIL. Only the primary assigns PASS.

Run a fresh `tmp/combat_capture/` copy with repository venv, `NEQ_OPEN_BROWSER=0`, host port 8360, player port 8370, and the public HTTPS invitation. Never use the installed campaign or port 8357. Preserve artifacts under `tmp/router-rollout/v2-network/<run-id>/`; prove ownership and teardown.

### D2 - Platform matrix

Cross macOS arm64 and native Linux arm64 hosts with Windows Chrome, Windows Edge, Linux Chrome, Linux Firefox, macOS Safari, and macOS Chrome: 12 cells. Baseline: S1-S8 for Windows Chrome/Edge on each host; proposed S1/S2/S5/S8 for other cells. Owner approval and actual OS/browser versions are required for every cell; any omitted/unavailable required cell blocks PASS.

### D3 - Separate N4 runner; preserve N2

Add `web/frontend/e2e/n4-gate.mjs` and `test:n4-gate` with `--help`, provider-free preflight, approved manifest input, and public-HTTPS-only gameplay. A host collector binds remote bundles to run/SHA/manifest/cell/scenario and writes the run bundle. Reuse N2 assertions only where URL-independent; keep `n2-gate.mjs` loopback-only. Never treat the host Socket.IO driver or any browser launched by the host as external-client evidence.

### D4 - External-client protocol

Every approved lane is operated by a person on a non-host network. The primary supplies the operator with a signed per-cell step script and a one-time token bound to the booking, cell, scenario, run ID, manifest digest, script digest, and exact public target. The token is distinct from the player credential, is held only in agent memory, and is never written to argv, logs, or evidence. An operator-run Node agent verifies the script signature and binding before executing steps against public HTTPS; it opens no inbound listener, creates no callback path, and uses no host-launched browser. The player invitation and credential remain separately delivered out of band. The operator records exact build/run/browser/OS identity, UTC times, external-network proof, and observed assertion IDs, then returns only a verified, redacted bundle through an approved private channel. No credentials, raw invitation, cookies, auth headers, session IDs, execution token, or signing material enter evidence.

### D5 - Bounded provider and relay use

**PROPOSED starting values; owner ruling required:** per scenario per host run, at most 4 provider attempts and USD 0.25; per host run, at most 32 attempts and USD 2.00; both host runs together, at most 64 attempts and USD 4.00. Attempts include retries/fallbacks; reserve before dispatch and refuse before transport if the next reservation exceeds a cap. Unknown/unpriced cost blocks PASS; an overrun is FAIL.

**PROPOSED starting values; owner ruling required:** at most 2 tunnel creations per host run and 4 across both hosts; at most 4 certificate issuances per tunnel/day. N0 research recorded relay limits of 30 creates/hour/IP (burst 10) and 5 certificates/day/tunnel; revalidate current limits before booking. The N3 `n3-luna` low-cost route is an open model-quality question, not an approved N4 route.

### D6 - Evidence and verdict

Each immutable bundle binds run ID, clean exact SHA, N4 manifest digest, booking, host/client/browser versions, party/seed/scenario, external proof, expected/observed assertions, provider reservations/receipts, state snapshots, artifact hashes, and teardown. Automated results are only `READY_FOR_PRIMARY_REVIEW`, FAIL, or BLOCKED. Missing proof is BLOCKED; observed failure is FAIL; no waiver creates PASS.

### D7 - Tester handoff

Provide facilitator quickstart, player join/reconnect, supported matrix, privacy/network limits, recovery, and private issue-reporting guidance. Index the exact tested identity and N3/N4 verdicts. Incomplete evidence is visibly incomplete, never tester-ready.

### D8 - External-network proof

For each client, record redacted or hashed client and host public-egress identities, the host's LAN CIDRs, and client route evidence showing no path to those ranges; the operator attests the client uses a different network. Record DNS A/AAAA resolution of the exact public tunnel hostname to public addresses, successful TLS chain/validity and SAN match for that hostname, and the certificate fingerprint. The client records that no hosts-file or OS/browser proxy override was used and that the request had no loopback/RFC1918 target or direct route to host LAN ranges. The host access record shows only the configured tunnel ingress peer; do not trust forwarded client-IP headers.

The operator-run agent and the signed cell script SHALL use public HTTPS only. The hostname reported by the active tunnel SHALL exactly match the hostname in the booked `--target-url`; a mismatch is a refusal, not a retarget opportunity. No inbound listener, callback endpoint, or additional public exposure is permitted for agent coordination or host controls.

The owner/tester, not the orchestrator, must supply a Windows device with current Chrome and Edge, an operator able to run both from a network outside the host LAN, and private evidence return. The agent must run on that operator's device and must not launch a client browser on the host. Missing any of those or any required proof field means BLOCKED, never a localhost/LAN substitute.

### D9 - Per-scenario mechanics

Judge observable protocol and Python-owned state only; never narration content. Capture read-only before/after character JSON, `party_tracker.json`, and encounter JSON as applicable, plus receipts, `active_character_revision`, and server `instance_id`.

| Scenario | Preconditions, party shape, and induction | Checkable Python-owned outcome |
|---|---|---|
| S1 join/login | Sharing ready; 1-PC floor; external client tries bad then valid credential. | Reject/accept status and session epoch; snapshot equals canonical party state; no credential or unintended state mutation. |
| S2 shared play | Ready 4-PC primary session; host and multiple clients perform exploration then ordinary combat. | Ordered event cursor/receipts and active-PC revision agree with party/character/encounter JSON diffs and host state. |
| S3 party floor/primary | Separate seeded 1-PC floor and 4-PC primary sessions with concurrent clients. | Exact roster and same snapshot contract; canonical party/character/encounter state remains one shared authority. |
| S4 input races | 4-PC primary plus 1-PC dedup regression; race PC selection/input, repeat request ID, submit while busy. | Revision advances once; receipts deduplicate by request ID; canonical before/after files and mechanical applied receipt show exactly one mutation. |
| S5 reconnect/tunnel loss | 4-PC session with accepted and pending work; refresh/drop client, then orchestrator induces an owned tunnel-companion interruption and restart, bounded to 60 seconds (proposed). | Reconnect gets authoritative cursor/snapshot, active PC, combat and busy state; accepted action is not replayed. Reuse N3 contract row L05 and `L05RelayLossRecoveryExecutor`'s positively identified owned-companion SIGKILL/recovery mechanics, not arbitrary network/process killing. |
| S6 uncertain restart | 4-PC primary; cut acknowledgement after admission/commit, then restart the owned server. | No automatic resubmission; canonical diff and receipt prove at most one mutation; `instance_id` changes, prior authorization/session epoch is rejected or reauth is required, and stale `x-neq-client-build`/asset identity is refused or forces reload. |
| S7 revoke/continue | 4-PC primary with multiple authenticated connected clients; revoke/stop sharing, then continue host play and disconnect clients. | Remote sessions/sockets lose access; host process and instance remain live; host input produces the expected canonical JSON/receipt change; client disconnect neither stops nor restarts game. |
| S8 deny/leak | Run against both 1-PC and 4-PC projections. Reuse the N1 dynamic route/event classification and `scripts/test_player_route_inventory.py` plus `scripts/test_player_bundle_scan.py`; do not author a second surface list. | Crafted host-only routes/events are denied; canary scan of snapshots and broadcasts finds no host/admin/private data. The archived N1 change records this inventory in `openspec/changes/archive/2026-11-06-v2-player-security-contract/reports/n1-verdict.md`; it contains no separate static inventory file. |

### D10 - Booking and safety conditions

Follow `openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-procedure.md` and the Capture Arena isolation contract: N3 PASS; exact-SHA clean tree; fresh OD-6 provider-free preflight with zero infrastructure failures (FR-11 / owner decision 2026-11-10); seed guard and WebSocket availability prechecks; approved calm-window evidence; reviewed caps; and explicit Overseer booking. Bind the booking, preflight digest, SHA, run ID, manifest digest, window, and required cells in the shared `git-common-dir/neq-coordination/live-window.lock`.

Use only the isolated copy under `tmp/combat_capture/`, `NEQ_OPEN_BROWSER=0`, and loopback listeners on ports 8360/8370; no other game listener is allowed. The public HTTPS URL is the only client target. Stop on any identity/ownership mismatch, missing proof, budget refusal/overrun, or unsafe exposure. Teardown must stop owned processes, free both ports, revoke/delete only the gate identity, and independently prove the public URL is unreachable after the run.

### D11 - Manifest versioning

Freeze a versioned, SHA-256-pinned N4 live manifest covering matrix cells/depth, S1-S8 mechanics, seed, browser policy, model/provider route, budgets, evidence fields, timeouts, and safety/teardown. Mirror N3 v6's contract discipline: any change requires review and an Overseer ruling plus a new version/digest. The runner refuses before side effects unless the manifest digest exactly matches the digest named in the booking and preflight.

### D12 - Tester docs and release-index verification

Use the packaging-owned `docs/network/facilitator-quickstart.md`, `player-join-reconnect.md`, `supported-platforms.md`, `network-privacy.md`, and `failure-recovery.md` (declared in `openspec/changes/v2-network-packaging-release/tasks.md`), plus N4's `n4-external-client-owner-sheet.md` and `n4-release-evidence-index.md`. A docs-sync test follows the existing `scripts/test_n3_linux_leg_docs.py` pattern and checks docs against runner/manifest behavior.

Include a tester-style S1/S2 execution that follows the facilitator/player quickstarts verbatim and records their checksums and any deviation. The release index names the exact tested SHA and an owner-created tag that resolves to that SHA; the owner creates the tag. This change only prepares/verifies the index and never creates or pushes a tag.

### D13 - Guarded R2 host-control endpoints

R2 adds only the host controls required by the N4 adapter contract: canonical read-only snapshot, bounded host action, canary seeding, one-shot acknowledgement cut, and restart of the N4-owned host server. Endpoints SHALL be registered and callable only on loopback, only when the dedicated N4 harness flag is enabled, and only after the process proves it is serving a validated isolated `Capture_Arena` copy under the approved capture root. Failure of any guard means the endpoint is unavailable and produces no side effect. Do not add a listener, public route, general-purpose shell/process API, or host-control operation to the player ASGI/Socket.IO application.

Every added host route SHALL be added to the existing N1-derived route inventory and classified host-only. Provider-free negative tests SHALL prove the player application cannot reach each route and that remote/non-loopback calls, a missing flag, a non-Capture_Arena root, symlinked/invalid copies, and identity mismatches fail closed. State observations use canonical character, party, and encounter state. Any state write goes through the existing canonical APIs; no direct SQL or ad hoc file mutation is allowed. Restart rechecks the exact identity of the PID created and owned by this N4 run and may signal only that PID; process-name, port-owner, or caller-supplied PID killing is forbidden. Core host edits carry `# TABLETOP MODE:`.

### D14 - Signed operator agent and asynchronous scenario steps

The external-client implementation is an operator-run Node agent on the assigned external device. Before any request, it verifies a primary-signed per-cell step script against a reviewed trust key and checks the one-time booking-bound token and exact run/source/manifest/cell/scenario/target identity. It sends only public HTTPS requests and uses the actual assigned client lane. The script defines ordered asynchronous steps, bounded waits/deadlines, and explicit observation barriers; it never polls or calls host-only endpoints and never opens an inbound listener. The operator returns the agent-produced bundle through the approved private channel, and the primary verifies its signature/bindings/checksums/leak scan before import.

S1-S8 remain separate assertion rows. Async execution is feasible for every scenario: S1 is sequential login; S2 waits for shared-state/event-cursor barriers; S3 runs isolated 1-PC and 4-PC sessions; S4 starts concurrent actions behind a barrier and checks deduplication/busy receipts; S5 waits for tunnel recovery and then reconnects through the public URL; S6 waits for the owned host restart and performs fresh-auth/stale-identity checks; S7 checks revocation while the host continues independently; S8 probes the N1-derived host-only set and summarizes canary checks without exporting marker values. Any wait timeout, signature/binding failure, or missing observation is BLOCKED; an observed unmet assertion is FAIL.

### D15 - Route identity and ordered implementation

`ProviderPort.identity` remains fail-closed until the Overseer rules the booking-time model/provider route and the exact route is present in the frozen manifest and booking. Identity lookup is not provider dispatch. The tunnel route hostname must exactly equal the hostname in the booked `--target-url`; neither the agent nor host port may silently normalize to another target or continue on a mismatch.

Follow this PR order: (1) planning review and approval of this change; (2) R2 guarded host endpoints and N1 coverage; (3) signed operator-agent protocol and provider-free fake tests; (4) the task 3.2 quickstart/docs-sync follow-up; (5) real-port completion after both host controls and agent exist; (6) primary-only exact-SHA preflight, booking, live execution, and primary verdict under existing tasks 4.4 and 5.1-5.3. PRs 1-5 are provider-free and cannot authorize bookings or live execution. Only the primary orchestrator performs and judges the live gate.

### D16 - R2 endpoint contract

The following five routes are the complete R2 HTTP allowlist. Do not add a
`/status/guard-probe`: its output would reveal guard state, and registration,
negative dispatch, and side-effect assertions provide the required probes.
All requests carry the separate host-harness token in `Authorization`; it is
not the player credential or the external-agent token. All bodies use strict
UTF-8 JSON, exact keys, no duplicate keys, and no query parameters.

| Method and route | Request JSON | Success JSON | Replay, limits, and permitted state access |
|---|---|---|---|
| `GET /api/n4/host/snapshot` | Empty body; no query. | Exact `CanonicalSnapshot`: `party_sha256`, `character_sha256s`, `encounter_sha256s`, `receipts`, `revisions`, `instance_id`, `session_epoch_hash`, `active_character_hash`, `processing_state`, `event_order_hash`, `mutation_count`, `roster_count`. Map keys are stable opaque ordinals, not character names. | Naturally idempotent; 60/minute; response <=64 KiB. Read-only via `pc_manager.get_party_tracker()`, `read_active_pc_state()`, `get_party_character_states()`, and `get_character_state()`. Resolve encounter IDs through the existing `read_active_encounter()` reader and `safe_read_json()`; do not return raw JSON. |
| `POST /api/n4/host/seed-canaries` | Exactly `{"requestId": printable-ASCII 1..128, "partyShape": "1pc"|"4pc"}`. | Exact `CanaryHandle`: `{"kind":"canary-handle","handle":opaque-random-id-ASCII-1..128}`. The handle is not a marker or bearer credential; marker values never leave the fixture seeder. | Same request ID and body returns the same handle; same ID with different body is `replay`. At most once per party shape/run (two successful seeds total); 8 KiB request, 2/minute; response <=1 KiB. This is the only fixture-seeding write. |
| `POST /api/n4/host/submit-action` | Exactly `{"action": printable-ASCII-1..4096, "requestId": printable-ASCII-1..128}`. | Exact `SubmissionReceipt`: `accepted`, `applied`, `duplicate`, `busy`, `revision_after`, `mutation_count_after`. | Existing request-ID dedup applies: exact replay returns the original receipt; changed payload for an ID is `replay`. 8 KiB request, 30/minute, 120/run; response <=1 KiB. Submit only through the existing host action queue; no arbitrary patch or direct file write. |
| `POST /api/n4/host/cut-ack-next-submission` | Exactly `{"requestId": printable-ASCII-1..128}`. | Exact `{"cut": boolean}`, matching `HostPort.cutAckNextSubmission()`. | Arms one in-memory cut only; same ID returns its cached result and cannot arm twice. One successful arm/run; 1 KiB request, 1/minute; response <=256 B. |
| `POST /api/n4/host/restart-owned-server` | Exactly `{"requestId": printable-ASCII-1..128, "instanceId": printable-ASCII-1..256}`; no PID, path, command, or signal field. | Safe JSON projection `{"instance_id_sha256": hex64, "running_count": 1..16, "stopped_count": 1..16, "restarted": true}`. The local `HostPort` bridge verifies this against its ownership registry and returns its existing `{instanceId, pids, stoppedPids}` shape; `host-controller.mjs` then returns `{instanceId}`. | Same ID returns the cached result; a different ID cannot restart twice in one run. 1 KiB request, one restart/run; response <=256 B. The supervisor revalidates and signals only its recorded owned PID set. |

For all routes, the request body hard limit is 8 KiB (including JSON encoding)
and the success response hard limit is 64 KiB. The snapshot uses the base
`CanonicalSnapshot` fields; it omits the optional `failure_injection` extension.
The local `HostPort` bridge validates the seed JSON and freezes the exact
`{kind,handle}` object before `host-controller.mjs` validates it as a
`CanaryHandle`.
The snapshot and all evidence responses contain digests, revisions/counters,
closed enums/booleans, or the non-secret opaque identifiers required by the
existing typedefs; they contain no raw character, party, encounter, action,
credential, process list, or canary marker values. The HTTP restart projection
is deliberately narrower than the in-process `HostPort` shape. The adapter
must bind its verified counts/digest to the exact local owned PID set before it
constructs that shape.

Closed error codes are `unavailable`, `bad_request`, `too_large`, `replay`,
`conflict`, `busy`, `operation_refused`, and `internal`. Map them respectively
to HTTP 404, 400, 413, 409, 409, 409, 409, and 500. Every guard refusal,
including an unknown path on a control-enabled host listener, returns the same
404 status and exact body `{"error":"unavailable"}`; it never says which guard
failed. Authenticated schema, size, replay, and operation errors use only the
closed codes, with no exception, path, token, or state detail.

Canonical readers are `pc_manager.get_party_tracker()`,
`pc_manager.read_active_pc_state()`, `pc_manager.get_party_character_states()`,
and `pc_manager.get_character_state()`. `read_active_encounter()` is presently
a scoped reader inside the player-runtime setup in `web_interface.py`; the
implementation must reuse/extract that validated reader rather than invent a
second encounter owner. Encounter paths use
`ModulePathManager.get_encounter_path_from_id()` and
`utils.file_operations.safe_read_json()`. Character mutations use
`updates.update_character_info.update_character_info()`; party mutations use
`pc_manager.update_party_tracker()`; encounter updates use the established
`updates.update_encounter.update_encounter()` call path. `safe_write_json()`
is allowed only inside those canonical mutation/seeding helpers, never as a
route-level generic writer. Of the five endpoints, only `seed-canaries` and
`submit-action` may cause canonical game-state writes. Snapshot is read-only;
acknowledgement cut changes only a one-shot in-memory flag; restart signals
only the positively owned process and writes no game state.

### D17 - Fail-closed guard order

Run these checks in order and stop at the first failure. No step may perform a
state write, process signal, or listener change before all applicable guards
pass.

1. **Process-start opt-in.** Register R2 routes only when the host process was
   launched with `NEQ_N4_R2_HOST_CONTROLS=1`. Read this once at process start;
   request headers, body fields, player traffic, and tunnel traffic cannot set
   or change it. Without the exact value, no R2 route is registered.
2. **Copy identity.** Resolve real paths and require the exact
   `<this-checkout>/tmp/combat_capture` root, a non-symlink directory, and a
   valid `.n4-capture-arena.json` marker bound to the booked run, source SHA,
   and manifest digest. Reject the installed campaign, any symlink/alias, any
   other checkout/root, and any use of port 8357.
3. **Listener and peer.** Accept only on the host listener bound to numeric
   loopback (`127.0.0.1` or `::1`, port 8360); never register on the player
   ASGI/Socket.IO listener (port 8370) or tunnel. Check the socket peer and
   literal numeric-loopback `Host` authority with port 8360 (`127.0.0.1:8360`
   or `[::1]:8360`). Reject tunnel ingress, `Forwarded`, every
   `X-Forwarded-*`, `X-Real-IP`, `X-Original-*`, `Via`, and every `Proxy-*`
   header; the tunnel is configured for player port 8370 only. Do not derive
   identity from proxy metadata.
4. **Harness token.** Read a random per-run token from a non-symlink mode-0600
   file inside the booked copy. Compare the supplied authorization bytes in
   constant time. Never log, echo, persist in evidence, or include the token in
   an exception. This token is distinct from both player and agent tokens.
5. **Body and schema.** Enforce the 8 KiB streaming limit before JSON parsing;
   require the method-specific content type, exact keys and value bounds,
   reject duplicate keys, invalid UTF-8, body-on-GET, and query parameters.
6. **Replay/admission.** Validate the request ID against the run-scoped
   idempotency ledger. Same ID/same canonical body returns the cached receipt;
   same ID/different body is refused. Serialize state mutations and refuse
   conflicting one-shot/restart operations before side effects.

Guard failures have no information-bearing response body: use the same
`unavailable` response defined in D16. The flag is trusted process
configuration, not a remotely configurable control.

### D18 - N1 inventory and required negative matrix

Add exactly the five D16 paths to
`web/extensions/player/capabilities.py::_HOST_ONLY_HTTP_ROUTES`; the generated
`HOST_SURFACE_CLASSIFICATION` must classify each `http:<path>` as `HOST_ONLY`.
Do not change `PLAYER_HTTP_ALLOWLIST`, the N1 player capability spec, or its
pinned positive allowlist. `scripts/test_player_route_inventory.py` must verify
that the real R2 host-route registration is discovered and classified, extend
its HTTP dispatcher to send the actual GET/POST methods and bounded JSON bodies,
and dispatch every route/method against `create_app(...)`, requiring 404 and no
marker/secret text. R2 routes are registered only on the host listener; the
player app never imports or registers them. S8 derives operation IDs from this
same inventory, not a second route list.

| Probe | Required outcome |
|---|---|
| Flag unset at process start | No route registration; uniform unavailable; zero calls/writes/signals. |
| Wrong checkout/root or symlink | Uniform unavailable; no state or process side effect. |
| Installed-campaign root / port 8357 | Uniform unavailable; root and port untouched. |
| Any R2 method/path on player ASGI listener | 404; player allowlists unchanged; no side effect. |
| Non-loopback socket peer | Uniform unavailable before token/body processing. |
| Non-loopback or unexpected `Host` authority | Uniform unavailable before body parsing or side effects. |
| Tunnel request or forwarded/proxy headers | Uniform unavailable; ingress/forwarded identity is never trusted. |
| Missing or wrong harness token | Uniform unavailable; no token comparison detail or side effect. |
| Body over 8 KiB | Closed `too_large`; no JSON parse or partial operation. |
| Reused request ID | Exact replay returns cached result; changed body returns `replay`; at most one effect. |
| Malformed, duplicate-key, wrong-method, or wrong-shape JSON | Closed `bad_request`; no partial effect. |
| 1-PC and 4-PC seed/snapshot | Both succeed with exact roster counts 1 and 4; one shared canonical schema and no party-size-specific gate. |
| Concurrent state requests | No deadlock or duplicate mutation; same-ID submissions coalesce; distinct conflict returns `busy`/`conflict` without partial write. |
| Restart names a non-owned PID or altered instance | Request schema rejects PID input; no non-owned PID receives a signal. |
| Success/error response and captured logs | Canary marker values, credentials, harness/agent tokens, raw state, and action text are absent; only approved hashes, enums, counts, and opaque IDs appear. |

### D19 - Signed step-script and one-time agent protocol

The per-cell JSON document has exact top-level fields:
`schema_id="n4-operator-step-script.v1"`, `booking_id`, `run_id`,
`source_sha` (40 lowercase hex), `manifest_sha256` (64 lowercase hex), `cell`,
`scenarios` (1-8 distinct IDs from S1-S8), `party_shape` (`1pc` or `4pc`),
`target_hostname` (lowercase public DNS name only), `not_before_utc`,
`not_after_utc`, `script_sha256`, and ordered `steps` (1-128). Times are
canonical UTC seconds, and the interval must be inside the approved booking.
Reject unknown fields, duplicate JSON keys, non-canonical encodings, expired
scripts, target aliases, IP literals, paths, schemes, and a hostname that is
not byte-for-byte equal to the booked `--target-url` hostname.

Canonicalize the payload as UTF-8 RFC 8785 JSON. Define `script_sha256` as
SHA-256 of canonical bytes with `script_sha256` and the detached signature
omitted; then verify the detached Ed25519 signature over canonical bytes with
the computed `script_sha256` present and signature omitted. Node's built-in
`node:crypto` Ed25519 `verify(null, canonicalBytes, publicKey, signature)` is
the verification primitive. The out-of-band instruction sheet pins the
SHA-256 hash of the public key; rotation/revocation requires an owner-approved
key ID/hash update. Verify signature, digest, time, and every booking/run/SHA/
manifest/cell/scenario/party/target binding before network activity.

Each step has exact `{step_id, type, params}` keys. IDs are unique, ordered,
ASCII, and at most 64 characters. No step may contain a URL, host-control path,
credential, token, cookie, header, signing key, marker value, shell command,
or arbitrary browser script. Public observations are redacted and limited to
hashes, statuses/enums, booleans, counters, and bounded evidence references.

| Step type | Allowed parameter shape | Returned observation/evidence |
|---|---|---|
| `login` | `{credential_ref:"valid"|"invalid"}`; credential comes from separate operator handoff. | Exact `{accepted,status}` login result; no credential. |
| `snapshot` | `{after_event_cursor?: integer>=0}`. | Exact `ClientSnapshot`/`CanonicalSnapshot` digest, receipt, revision, enum, and count fields. |
| `select_pc` | `{character_key: ASCII 1..64}`. | Active-character hash and revision; no display name. |
| `submit` | `{action: ASCII 1..4096, request_id: ASCII 1..128}`. | Exact `SubmissionReceipt`; duplicates preserve the original receipt. |
| `await_condition` | `{condition, timeout_ms:1..60000}`; condition is `public_ready`, `player_connected`, `event_cursor_at_least`, `processing_state`, `request_receipt`, `access_denied`, `snapshot_changed`, or `snapshot_resynchronized`. Each condition has only its declared parameter: `event_cursor>=0`, `state:"idle"|"processing"|"busy"`, `request_id:ASCII 1..128`, `prior_sha256:hex64`, or prior `snapshot_step_id`. | `{condition, observed, elapsed_ms, evidence_sha256}`; timeout is BLOCKED. |
| `reconnect` | `{max_attempts:1..5, backoff_ms:100..5000}`; no resubmit. | Reconnect enum, event cursor, and snapshot hashes. |
| `stale_session_probe` | `{prior_identity_ref:"captured-session"}`. | `refused`, `reauth_required`, or `stale_accepted`; last result is FAIL. |
| `stale_asset_probe` | `{prior_identity_ref:"captured-assets"}`. | `refused`, `reload_required`, or `stale_accepted`; last result is FAIL. |
| `host_surface_probe` | `{operation_ids:1..32 N1-inventory IDs}`; no arbitrary path. | Per-ID `denied`/`not_denied`, status, and response digest only. |
| `canary_scan` | `{canary_handle_ref:"host-issued-opaque-handle", scope:"snapshot"|"broadcast"}`. | `BroadcastSummary` `{sha256,count,canary_found}` only; never raw body or marker. |
| `collect` | `{scenario_id:"S1".."S8", assertion_ids:1..64}`. | Redacted row/bundle digests, counts, and leak-scan enum. |
| `disconnect` | `{}`. | `{disconnected:boolean}`; cannot stop/restart the host. |

`await_condition` accepts only the condition-specific field shown in the
table: `event_cursor_at_least` requires `event_cursor`, `processing_state`
requires `state`, `request_receipt` requires `request_id`,
`snapshot_changed` requires `prior_sha256`, and
`snapshot_resynchronized` requires `prior_snapshot_step_id`; other conditions
accept no extra field. A value may be a literal of the declared type or an exact
`{"from_step":"prior-step-id","field":"approved-output-field"}` reference.
References resolve only the named typed output field; no JSONPath, expression,
URL, or arbitrary template evaluation is allowed.

The primary creates a 256-bit CSPRNG agent secret, distinct from the player
credential and host-harness token. Encode the secret as unpadded base64url and
deliver it once, alongside primary-signed canonical claims, through the
approved private channel. The claims include the random token ID,
`token_sha256` (SHA-256 of the secret), booking ID, run ID, source SHA,
manifest digest, script digest,
cell, scenario set, party shape, exact hostname, enrolled agent-key hash, and
`issued_at_utc`/`not_after_utc`. The issuer retains only the secret hash and
claims in the mode-0600 run-private control ledger. The operator enters the
secret through a no-echo prompt; the agent verifies the claims signature and
bindings, checks the supplied secret hash in constant time, holds the secret
only in memory, and consumes it atomically before the first network request.
It records only the secret hash and consumed status in an OS-private local
replay ledger (mode 0600 on Unix; current-user-only ACL on Windows). The
issuer marks it consumed when the signed private bundle is returned. The agent
checks expiry before every step and stops at `not_after_utc`. The secret is
never written to argv, env, logs, evidence, or the static script. A separate
player credential is required for login.

### D20 - S5 host/agent asynchronous coordination

For S5, the host orchestrator owns the tunnel companion and schedules the
interruption locally; the signed operator agent never receives a host-control
credential or target other than the public URL. The agent first logs in,
submits the declared action, and captures its request receipt. The host then
interrupts only the positively identified owned companion and begins its
manifest-bounded recovery timer (proposed maximum 60 seconds). The agent uses
`await_condition` against the booked public HTTPS URL and existing player
protocol only, then runs `reconnect`, waits for the authoritative event cursor
and snapshot hashes, and records that the accepted request was not replayed.
Host-side interruption identity and recovery evidence remain in the local
bundle; agent-side observations remain row-scoped. No callback, private route,
localhost/LAN probe, resubmission, or agent-to-host command is permitted.

Example step fragment for one booked S5 cell:

```json
{
  "steps": [
    {"step_id":"s5-login","type":"login","params":{"credential_ref":"valid"}},
    {"step_id":"s5-before","type":"snapshot","params":{}},
    {"step_id":"s5-submit","type":"submit","params":{"action":"Take cover at the stone pillar.","request_id":"s5-submit-01"}},
    {"step_id":"s5-recovery","type":"await_condition","params":{"condition":"public_ready","timeout_ms":60000}},
    {"step_id":"s5-reconnect","type":"reconnect","params":{"max_attempts":5,"backoff_ms":1000}},
    {"step_id":"s5-cursor","type":"await_condition","params":{"condition":"snapshot_resynchronized","prior_snapshot_step_id":"s5-before","timeout_ms":30000}},
    {"step_id":"s5-collect","type":"collect","params":{"scenario_id":"S5","assertion_ids":["s5-reconnect","s5-no-replay"]}}
  ]
}
```

Between `s5-submit` and `s5-recovery`, the local host scheduler interrupts
only the owned tunnel companion and waits for its bounded recovery observation.
The agent steps poll/reconnect only through the exact booked public HTTPS
origin; the resynchronization barrier compares the new public snapshot with the
typed `s5-before` snapshot and proves the cursor did not regress.

## s11 mapping

| s11 category | Exact existing command or planned command | Owner |
|---|---|---|
| Provider-free protocol/projection/auth/lifecycle | `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_player_access scripts.test_player_capabilities scripts.test_gameplay_sync scripts.test_player_active_pc_revision scripts.test_player_runtime_integration scripts.test_player_sharing_lifecycle scripts.test_player_sharing_controls scripts.test_player_sharing_cleanup scripts.test_player_sharing_supervisor` | Task 4.1 |
| Route/event inventory and negative leakage | `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_player_route_inventory scripts.test_player_capabilities scripts.test_player_bundle_scan` | Task 4.1 |
| React typecheck/build/component/store/safe rendering | `npm --prefix web/frontend run typecheck`; `npm --prefix web/frontend run test`; `npm --prefix web/frontend run test:manifest`; `npm --prefix web/frontend run build` | Task 4.1 |
| Browser integration; reconnect/revoke/stale assets/races | `npm --prefix web/frontend run test:e2e`; N4 external runner: TO BE CREATED by task 2.1 | Tasks 2.1, 4.1, 5.2 |
| Tunnel/process fault injection and install/update/rollback | Existing: `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_player_sharing_supervisor scripts.test_player_sharing_cleanup scripts.test_network_companion_installer`; packaging update/rollback target `scripts.test_network_installer_update` is planned by `openspec/changes/v2-network-packaging-release/tasks.md` 3.1-3.2 and is not present yet. N4 S5/S6 harness: TO BE CREATED by task 2.3 | Tasks 2.3, 4.1 |
| 1-PC/4-PC runtime regression | `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_combat_turn_commit`; `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_multi_pc_combat`; N1 party suites: `scripts.test_player_capabilities scripts.test_gameplay_sync scripts.test_player_active_pc_revision scripts.test_player_runtime_integration` | Task 4.2 |
| N4 public-tunnel gameplay | TO BE CREATED by task 2.1; only primary task 5.2 runs the frozen-manifest external gate | Tasks 2.1, 5.2 |
| Security scans | `bandit -r . -c pyproject.toml -lll -f json -o bandit-results.json`; `semgrep scan --config p/flask --config p/bandit --config p/python --config p/secrets --metrics=off --sarif > semgrep-results.sarif`; `pip-audit -r requirements.txt --strict`; `npm --prefix web/frontend audit --package-lock-only --omit=dev --audit-level=low` | Task 4.3 |

## Risks / Trade-offs

- Unapproved matrix depth, missing external operator/native host, unpriced usage, or missing proof -> BLOCKED.
- Tunnel interruptions can expose unsafe state or orphan processes -> bounded, identity-checked N3 L05 mechanics and mandatory teardown.
- Relay limits/model quality may differ from N0/N3 assumptions -> owner revalidates before booking; caps remain frozen after booking.
- Docs or tag identity drift -> docs-sync test and index verifier; owner alone creates the tag.

## Migration Plan

No product-state migration. Build only N4-specific tooling and docs in later implementation; preserve N2's loopback CLI. No booking/live work until all owner rulings, N3 PASS, exact-SHA preflight, and safety gates pass.
