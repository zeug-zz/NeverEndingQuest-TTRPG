# Spec Delta

## Purpose

Defines the evidence and release-acceptance contract for proving invited players can safely play through the packaged public tunnel from supported external browsers and networks.

## ADDED Requirements

### Requirement: N4 live execution SHALL be gated by N3 and booking prerequisites
An N4 live run SHALL require an independently judged N3 PASS, a provider-free preflight with zero infrastructure failures at the exact source SHA, and an Overseer-approved booking. The primary orchestrator alone SHALL run and judge the live gate.

#### Scenario: N3, preflight, or booking prerequisite is absent
- **WHEN** an N4 live-run request is made without the judged N3 PASS, exact-SHA preflight, or approved booking
- **THEN** the live run is refused and recorded as BLOCKED without starting N4 gameplay or contacting a gameplay provider

#### Scenario: Prerequisites are satisfied
- **WHEN** the primary orchestrator begins an approved N4 run after all prerequisites pass
- **THEN** the run is bound to the booked source SHA and unique run identity, and only the primary orchestrator may assign the final gate verdict

### Requirement: N4 SHALL account for every supported host and client platform pairing
The N4 matrix SHALL enumerate supported host OS/architecture and client OS/browser pairs, assign a reviewed coverage level to each pairing, and record its result and evidence. No required pairing may be silently omitted.

#### Scenario: Matrix is frozen before booking
- **WHEN** the N4 run manifest is reviewed for booking
- **THEN** it lists macOS arm64 and native Linux arm64 host lanes, and Windows Chrome, Windows Edge, Linux Chrome, Linux Firefox, macOS Safari, and macOS Chrome client lanes, with a coverage level for every host/client pairing

#### Scenario: A pairing or its coverage level is unapproved or missing
- **WHEN** a required matrix pairing lacks owner-approved coverage or a result
- **THEN** the gate cannot PASS and the affected coverage is BLOCKED

### Requirement: N4 SHALL exercise all eight required gameplay scenarios
N4 SHALL retain S1-S8 as separate, reviewable scenario rows and SHALL judge observable gameplay and persisted state rather than URL availability or narration text alone.

#### Scenario: S1 - External join and login
- **WHEN** an external client attempts an invalid login and then joins through the public invitation URL with the issued credential
- **THEN** the invalid login is rejected, the valid join succeeds, and both outcomes are evidenced without recording the credential

#### Scenario: S2 - Shared exploration and combat
- **WHEN** one facilitator and multiple external clients play exploration and a normal combat sequence
- **THEN** transcript order, active-PC selection, sheets, combat state, and processing state remain coherent between host and clients

#### Scenario: S3 - Party-size coverage
- **WHEN** the N4 suite runs its 1-PC regression session and 4-PC primary session with concurrent clients
- **THEN** both party shapes complete their declared gameplay checks and the 4-PC session preserves one shared authoritative state

#### Scenario: S4 - Concurrent and repeated input
- **WHEN** clients race PC selection and input, repeat a request ID, or submit while processing is busy
- **THEN** the specified deterministic result is observed and no mechanical mutation is duplicated

#### Scenario: S5 - Refresh, disconnect, and tunnel interruption
- **WHEN** a client refreshes, disconnects, or loses the tunnel temporarily during play
- **THEN** it resynchronizes transcript, active PC, combat, and busy state without manual repair or replaying an accepted action

#### Scenario: S6 - Server restart and stale identity
- **WHEN** the server restarts after an uncertain submission
- **THEN** the client safely resynchronizes and stale authorization, server-instance identity, or assets cannot silently continue

#### Scenario: S7 - Revoke sharing while connected
- **WHEN** the facilitator stops sharing or revokes access while a player is connected
- **THEN** existing player access is removed, host play continues, and player disconnect does not stop or restart the game

#### Scenario: S8 - Host-surface and unsafe-request rejection
- **WHEN** a client sends crafted host-only HTTP/socket operations or unsafe rendering/media requests
- **THEN** the requests are rejected and unauthorized data is absent from snapshots and broadcasts

### Requirement: N4 gameplay provider usage SHALL have enforced run and scenario bounds
Before booking, the reviewed N4 manifest SHALL set finite per-scenario and aggregate provider-attempt and cost caps. The run SHALL record actual provider usage and SHALL stop dispatch before exceeding either cap.

#### Scenario: Provider budget is available and usage is complete
- **WHEN** a required gameplay call is dispatched within the frozen caps
- **THEN** the ledger records the scenario, task, attempt, actual model/provider, retry or fallback status, and priced cost or explicit unknown-cost state

#### Scenario: A call would exceed a cap or its cost cannot be evaluated
- **WHEN** a call cannot be reserved within the remaining attempt and cost caps
- **THEN** the dispatch is refused before transport and the affected scenario cannot be reported as PASS

#### Scenario: Actual provider cost is unavailable
- **WHEN** a completed call has unknown or incomplete cost evidence
- **THEN** the run records that cost as unknown and the affected scenario is BLOCKED from PASS until the cap can be verified

### Requirement: N4 SHALL use an isolated Capture_Arena and a genuinely external public-URL client
N4 live gameplay SHALL use a fresh isolated Capture_Arena copy and the packaged HTTPS tunnel invitation from a client on a genuinely external network. The installed campaign and ordinary local port 8357 SHALL NOT be used as test fixtures.

#### Scenario: External client exercises the public invitation
- **WHEN** a required client runs an N4 scenario
- **THEN** its recorded target is the public tunnel URL, its network is external to the facilitator host's LAN, and no localhost or direct-LAN fallback is used

#### Scenario: Run isolation or teardown cannot be established
- **WHEN** the isolated copy, owned listeners, shared live-window lock, or teardown state cannot be positively verified
- **THEN** the run is BLOCKED and no evidence is treated as a gate PASS

### Requirement: N4 evidence SHALL be complete, secret-safe, and primary-judged
Each N4 run SHALL preserve immutable evidence under `tmp/router-rollout/v2-network/<run-id>/`, including exact build and manifest identity, scenario and party/seed identity, host/client/browser versions, expected and observed checks, provider accounting, and artifact references. Secrets SHALL be redacted.

#### Scenario: Automated evidence is ready for review
- **WHEN** the driver completes a run with all required artifacts
- **THEN** it reports readiness for primary review without claiming or assigning N4 PASS

#### Scenario: Required evidence is absent or an assertion fails
- **WHEN** a required scenario, matrix result, artifact assertion, or prerequisite is missing, or an observed assertion fails
- **THEN** the primary records BLOCKED for unavailable evidence or prerequisites and FAIL for an observed unmet assertion; neither outcome may be waived into PASS

### Requirement: Tester handoff SHALL match the judged release evidence
Before testers are invited, the release handoff SHALL include facilitator quickstart, player join/reconnect guidance, the supported-platform matrix, network/privacy limitations, failure recovery, private issue-reporting guidance, and a concise evidence index tied to the tested build identity.

#### Scenario: N4 evidence is accepted for tester handoff
- **WHEN** the primary orchestrator and owner approve a release candidate after N4 passes
- **THEN** the handoff identifies the exact tested build, N3/N4 verdicts, supported matrix, evidence locations, and known limitations

#### Scenario: N4 is incomplete or not passed
- **WHEN** any required N4 row or handoff artifact is BLOCKED, FAIL, or missing
- **THEN** the release evidence index marks tester readiness as incomplete and the build is not presented as N4-accepted

### Requirement: N4 live manifest SHALL be frozen and digest-bound to the booking
Before booking, the N4 manifest SHALL freeze the approved matrix, S1-S8 assertions, seed/fixture, browser policy, provider route/caps, evidence schema, timeouts, and safety/teardown rules. Booking and exact-SHA preflight SHALL bind to its version and SHA-256 digest. Runners SHALL reject missing or mismatched digests before side effects.

#### Scenario: Booking matches the frozen manifest
- **WHEN** the primary prepares an N4 run from a reviewed manifest
- **THEN** the booking, preflight, and run evidence identify the same version and SHA-256 digest, and the runner accepts only those exact bytes

#### Scenario: Manifest differs from booking or changes after review
- **WHEN** the runner sees a different, missing, or modified manifest digest than the booking names
- **THEN** it refuses before starting a listener, tunnel, provider call, or gameplay and records the run as BLOCKED until a newly reviewed digest, Overseer ruling, and booking exist

### Requirement: External-network proof SHALL be recorded per client
Each client bundle SHALL prove use of the public tunnel from outside the host LAN. Evidence SHALL bind public DNS and hostname-matched TLS, redacted client/host egress identity, host-LAN route checks, and absence of overrides. Host access evidence SHALL identify only the configured tunnel ingress and SHALL NOT trust forwarded client-IP headers.

#### Scenario: Client proves use of the public tunnel from an external network
- **WHEN** a client completes a required N4 scenario
- **THEN** its bundle binds the run, cell, scenario, and timestamp to the public hostname's DNS A/AAAA address classes, valid TLS chain/hostname SAN/certificate fingerprint, redacted client and host public-egress identities, host LAN CIDRs, client routes showing no path to those ranges, operator confirmation of a different network, and no hosts-file or OS/browser proxy override; host access identifies only the expected tunnel ingress peer

#### Scenario: External-network proof is absent or incomplete
- **WHEN** any required client proof field, external Windows operator/device, or private evidence handoff is unavailable
- **THEN** that client cell is BLOCKED and cannot contribute to an N4 PASS

#### Scenario: Evidence shows a direct, overridden, or invalid route
- **WHEN** evidence shows a loopback/RFC1918/direct-LAN target, hosts-file/proxy override, non-public tunnel resolution, or TLS hostname/certificate mismatch
- **THEN** the affected cell is FAIL and its evidence is not accepted as public-tunnel gameplay

### Requirement: N4 client lanes SHALL be operated externally
Every approved lane SHALL be operated by an operator on a network outside the host LAN. The agent SHALL run on the operator's device. The host SHALL NOT launch the client browser or count a host-launched browser as external evidence.

#### Scenario: Operator uses an external client lane
- **WHEN** an operator runs an approved lane from outside the host LAN
- **THEN** the lane records the assigned external device/browser and no host-launched browser contributes evidence

### Requirement: N4 client instructions SHALL be signed and booking-bound
Before network activity, the agent SHALL verify a primary-signed per-cell script and a one-time token bound to booking, run, source, manifest, script digest, cell, scenario, and target. The agent SHALL use public HTTPS only, expose no inbound listener or callback, and return redacted evidence through the approved private channel.

#### Scenario: Signed lane instructions match the approved booking
- **WHEN** an operator starts a client lane with a signed step script and one-time token
- **THEN** the agent verifies the signature and all booking/run/source/manifest/cell/scenario/target bindings before making a request and returns only a verified, redacted bundle

#### Scenario: Instructions, token, or target do not match
- **WHEN** the script signature, token scope, booking identity, or public target is missing, expired, reused, or mismatched
- **THEN** the agent refuses before network activity, records a bounded BLOCKED result without secrets, and does not fall back to localhost, LAN, a host-launched browser, or another public hostname

#### Scenario: Agent return or coordination is unavailable
- **WHEN** the operator cannot return the signed agent bundle through the approved private channel
- **THEN** the affected cell is BLOCKED; the host does not create an inbound listener or additional public exposure to receive it

### Requirement: N4 host-control endpoints SHALL remain guarded and loopback-only
R2 host-control endpoints SHALL require the dedicated harness flag and a validated isolated Capture_Arena copy, accept loopback requests only, and fail closed without side effects if a guard fails. They SHALL NOT create a listener or public route or be registered in the player ASGI/Socket.IO application. New routes SHALL be added to N1 inventory and negative player-surface tests.

#### Scenario: R2 host controls run inside the guarded capture copy
- **WHEN** the approved N4 harness calls a required host-control endpoint on loopback with the harness flag enabled and validated Capture_Arena-copy identity
- **THEN** only the bounded N4 operation is performed, canonical state is read or mutated through canonical APIs, and the endpoint produces no public exposure

#### Scenario: A host-control guard fails
- **WHEN** the harness flag is absent, the copy/root/identity check fails, or a request arrives through a non-loopback interface
- **THEN** the endpoint is unavailable and refuses without changing canonical state, signaling a process, or starting another listener

#### Scenario: Player surface probes an N4 host-control route
- **WHEN** the N1-derived route inventory or an external player probes a host-control route
- **THEN** the route is classified host-only and is unreachable through the player ASGI/Socket.IO surface

### Requirement: N4 host-side writes and restart controls SHALL preserve canonical ownership
Host controls SHALL read canonical character, party, and encounter state and SHALL route all state changes through the repository's canonical mutation APIs. They SHALL NOT write direct SQL or ad hoc state files. A restart operation SHALL revalidate and signal only the server PID positively created and owned by the current N4 run; caller-supplied PIDs, process-name matching, and port-owner signaling are forbidden.

#### Scenario: Host state is observed or changed for an N4 scenario
- **WHEN** a guarded host control reads a snapshot or submits an approved host action
- **THEN** evidence reflects canonical state and every write follows the canonical API without exposing secrets or canary values

#### Scenario: N4 restarts its owned host
- **WHEN** S6 requests a restart after acknowledgement loss
- **THEN** only the current run's positively identified owned PID is restarted, and the new instance identity is observed before the client reconnects

### Requirement: Tunnel hostname SHALL match the booked public target exactly
The public tunnel hostname used by the N4 lane SHALL exactly match the hostname in the booked `--target-url`. `ProviderPort.identity` SHALL remain fail-closed until an Overseer ruling selects the booking-time model/provider route and the exact route is frozen in the approved manifest and booking.

#### Scenario: Tunnel and booked target match
- **WHEN** the primary starts the approved tunnel for a booked public target and the operator agent executes its signed steps
- **THEN** the tunnel route and client target use the exact booked hostname and the provider identity is read only from the explicitly approved route without dispatching a provider call

#### Scenario: Tunnel hostname or provider route is not approved
- **WHEN** the observed tunnel hostname differs from the booked target or the booking-time provider route is missing or differs from the frozen manifest
- **THEN** the runner refuses before gameplay/provider dispatch, preserves a BLOCKED result, and does not retarget or infer an identity

### Requirement: N4 scenario drivers SHALL support asynchronous external-client execution
The operator agent SHALL execute signed, bounded per-cell steps asynchronously while preserving the existing separate S1-S8 assertions and primary-owned evidence judgment. Waits and barriers SHALL be bounded; the agent SHALL not call guarded host endpoints, and a missing observation or timeout SHALL not be treated as success.

#### Scenario: Asynchronous scenario step completes with required observation
- **WHEN** the external agent runs a signed S1-S8 step and receives its expected public-client observation before the declared deadline
- **THEN** the result is attached to its exact cell/scenario/party-shape row and the corresponding existing assertion is evaluated

#### Scenario: Asynchronous step times out or lacks evidence
- **WHEN** a public-client wait/barrier times out or a required observation is absent
- **THEN** the row is BLOCKED, and the agent neither fabricates a successful assertion nor substitutes a host-side observation

### Requirement: R2 host-control HTTP contracts SHALL be narrow and exact
The host service SHALL expose only the five method/path pairs and exact request
schemas defined in D16 of `design.md`. It SHALL reject unknown routes, query
parameters, duplicate JSON keys, and invalid UTF-8.

#### Scenario: A bounded host operation succeeds
- **WHEN** the authorized local harness submits one exact, in-bound request
- **THEN** the endpoint returns only its declared response shape and performs
  no operation outside its row's listed state effect

#### Scenario: R2 request is oversized, malformed, or replayed with new content
- **WHEN** the authenticated harness exceeds the body bound, supplies malformed
  or duplicate-key JSON, or reuses an ID with a different body
- **THEN** the endpoint returns the D16 closed error response and does not
  partially write canonical state or signal a process

### Requirement: R2 success responses SHALL be bounded and redacted
Success and error responses SHALL match D16's exact schemas, projections,
status mapping, size limits, and replay behavior. The snapshot SHALL omit
`failure_injection`; no response SHALL expose raw state, action text, process
lists, credentials, or canary markers.

#### Scenario: Bounded response contains only approved fields
- **WHEN** an R2 operation succeeds or returns a closed error
- **THEN** its status and body match D16 and contain no forbidden values

### Requirement: R2 host operations SHALL preserve canonical ownership
R2 handlers SHALL use D16's canonical readers and mutation paths. Only
canary-seeding and action submission may write game state; acknowledgement cut
is in-memory only, and restart may signal only the run-owned PID.

#### Scenario: Each R2 operation stays within its allowed effect
- **WHEN** an authorized host operation runs
- **THEN** canonical writes and process signals are limited to its D16 contract

### Requirement: R2 registration SHALL require process and copy identity
Route registration SHALL require D17's exact process-start flag and validated
Capture_Arena copy identity. The flag cannot be set by request traffic, and no
route SHALL register when either prerequisite fails.

#### Scenario: Opt-in or copy identity is absent
- **WHEN** the exact flag or validated isolated-copy identity is missing
- **THEN** no R2 route is registered and no operation can run

### Requirement: R2 host controls SHALL reject non-host network paths
R2 SHALL accept only the D17 numeric-loopback host listener and peer/Host
authorities. It SHALL reject player/tunnel ingress and all forwarded or proxy
headers before body processing.

#### Scenario: A request arrives through a disallowed network path
- **WHEN** the peer, Host authority, listener, or headers fail D17 checks
- **THEN** the request is refused before parsing or side effects

### Requirement: R2 authentication SHALL precede body and replay processing
After process, copy, and network guards, R2 SHALL verify the per-run
host-harness token before applying D16 body/schema checks and request-ID
replay/admission. No side effect may occur before all applicable guards pass.

#### Scenario: Authentication or later admission fails
- **WHEN** token, schema, body, or replay validation fails
- **THEN** no state write, acknowledgement cut, restart, or listener change occurs

### Requirement: R2 guard refusals SHALL be uniform
Every D17 guard refusal, including an unknown path on the enabled host
listener, SHALL return HTTP 404 with exactly `{"error":"unavailable"}` and
shall not disclose the failed guard.

#### Scenario: Different guards fail with indistinguishable responses
- **WHEN** requests fail different D17 guards
- **THEN** each receives the same 404 status and exact unavailable body

### Requirement: N1 inventory SHALL classify every R2 route as host-only
The five D16 routes SHALL be classified `HOST_ONLY` by the existing
N1-derived inventory. The positive player allowlist and N1 player spec SHALL
remain unchanged, as specified in D18.

#### Scenario: Inventory discovers all host-only R2 routes
- **WHEN** the N1 inventory enumerates host routes
- **THEN** it classifies each D16 route as host-only without changing player
  allowlists

### Requirement: Player dispatch SHALL deny every R2 route
The N1 route-inventory test SHALL dispatch each actual D16 method/path and a
bounded request to the player ASGI app. Every dispatch SHALL return 404 without
secret or marker text.

#### Scenario: Player application denies each R2 method and path
- **WHEN** the inventory sends each R2 request to the player ASGI application
- **THEN** every request returns 404 and leaks no secret or marker

### Requirement: R2 negative tests SHALL cover the D18 guard matrix
Provider-free tests SHALL cover every guard, malformed/replay/concurrent
request, restart-ownership, and response/log leak case listed in D18.

#### Scenario: A D18 negative case violates its required outcome
- **WHEN** any required negative-matrix case is exercised
- **THEN** its D18 refusal, side-effect, or leak-scan assertion is verified

### Requirement: R2 SHALL preserve shared 1-PC and 4-PC behavior
The same canonical schema SHALL support both party sizes; D18 tests SHALL
verify roster counts of 1 and 4 without party-size-specific gates or state.

#### Scenario: Snapshot supports both party-size regression shapes
- **WHEN** equivalent 1-PC and 4-PC host snapshots are collected
- **THEN** they use one schema and report the corresponding roster counts

### Requirement: Signed operator scripts SHALL bind bounded public-client steps
Scripts SHALL follow D19's exact schema, RFC 8785 digest/signature protocol,
pinned key, booking window, target, and identity bindings. The agent SHALL
verify them before any network request.

#### Scenario: A valid script matches the booked cell
- **WHEN** an operator starts a cell with a correctly signed, current script
- **THEN** the agent verifies every D19 binding before network activity

#### Scenario: Script signature or booking binding is invalid
- **WHEN** signature, digest, time, target, or identity verification fails
- **THEN** the agent refuses before network activity

### Requirement: Agent steps SHALL use the bounded public-client allowlist
Steps SHALL match D19's exact typed allowlist and condition-specific fields.
Waits SHALL be bounded; requests SHALL use only the booked public HTTPS
origin, never host controls, callbacks, listeners, alternate hosts, or a
host-launched browser.

#### Scenario: An unapproved step or target is supplied
- **WHEN** a script contains an unknown step, field, URL, or host-control path
- **THEN** the agent refuses without contacting that destination

#### Scenario: S5 recovers without replay
- **WHEN** the owned tunnel companion is interrupted during S5
- **THEN** the agent waits and reconnects through the booked public URL without
  replaying the accepted action or calling a host-control route

### Requirement: Agent secrets SHALL be scoped and single-use
The one-time secret SHALL follow D19's signed claim, hash-binding, expiry,
replay, and private-ledger lifecycle. It SHALL be separate from player and
host tokens and never enter argv, environment, logs, script, or evidence.

#### Scenario: The scoped secret is valid and unexpired
- **WHEN** the agent receives the matching secret and signed claims
- **THEN** it consumes the secret before its first request and checks expiry
  before every step

#### Scenario: The secret is wrong, expired, or replayed
- **WHEN** secret-hash, scope, expiry, or consumed-state validation fails
- **THEN** the agent refuses before network activity without disclosing it

### Requirement: Agent evidence SHALL be bounded and redacted
Agent observations SHALL follow D19's exact typed output schemas and contain
only approved hashes, statuses, enums, booleans, counters, and bounded evidence
references. Raw state and secrets SHALL remain excluded.

#### Scenario: A cell produces its evidence bundle
- **WHEN** the agent collects observations for a signed cell
- **THEN** it returns only the bounded, redacted outputs defined by D19
