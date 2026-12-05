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
