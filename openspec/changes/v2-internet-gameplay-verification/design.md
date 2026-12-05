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

Add `web/frontend/e2e/n4-gate.mjs` and `test:n4-gate` with `--help`, provider-free preflight, approved manifest input, and public-HTTPS-only gameplay. A host collector binds remote bundles to run/SHA/manifest/cell/scenario and writes the run bundle. Reuse N2 assertions only where URL-independent; keep `n2-gate.mjs` loopback-only. Never treat the host Socket.IO driver as browser evidence.

### D4 - External-client protocol

The primary supplies a run/cell/scenario sheet and one-run invitation/credential out of band. The tester records exact build/run/browser/OS identity, UTC times, external-network proof, and observed assertion IDs, then returns only a redacted bundle through an approved private channel. No credentials, raw invitation, cookies, auth headers, or session IDs enter evidence.

### D5 - Bounded provider and relay use

**PROPOSED starting values; owner ruling required:** per scenario per host run, at most 4 provider attempts and USD 0.25; per host run, at most 32 attempts and USD 2.00; both host runs together, at most 64 attempts and USD 4.00. Attempts include retries/fallbacks; reserve before dispatch and refuse before transport if the next reservation exceeds a cap. Unknown/unpriced cost blocks PASS; an overrun is FAIL.

**PROPOSED starting values; owner ruling required:** at most 2 tunnel creations per host run and 4 across both hosts; at most 4 certificate issuances per tunnel/day. N0 research recorded relay limits of 30 creates/hour/IP (burst 10) and 5 certificates/day/tunnel; revalidate current limits before booking. The N3 `n3-luna` low-cost route is an open model-quality question, not an approved N4 route.

### D6 - Evidence and verdict

Each immutable bundle binds run ID, clean exact SHA, N4 manifest digest, booking, host/client/browser versions, party/seed/scenario, external proof, expected/observed assertions, provider reservations/receipts, state snapshots, artifact hashes, and teardown. Automated results are only `READY_FOR_PRIMARY_REVIEW`, FAIL, or BLOCKED. Missing proof is BLOCKED; observed failure is FAIL; no waiver creates PASS.

### D7 - Tester handoff

Provide facilitator quickstart, player join/reconnect, supported matrix, privacy/network limits, recovery, and private issue-reporting guidance. Index the exact tested identity and N3/N4 verdicts. Incomplete evidence is visibly incomplete, never tester-ready.

### D8 - External-network proof

For each client, record redacted or hashed client and host public-egress identities, the host's LAN CIDRs, and client route evidence showing no path to those ranges; the operator attests the client uses a different network. Record DNS A/AAAA resolution of the exact public tunnel hostname to public addresses, successful TLS chain/validity and SAN match for that hostname, and the certificate fingerprint. The client records that no hosts-file or OS/browser proxy override was used and that the request had no loopback/RFC1918 target or direct route to host LAN ranges. The host access record shows only the configured tunnel ingress peer; do not trust forwarded client-IP headers.

The owner/tester, not the orchestrator, must supply a Windows device with current Chrome and Edge, an operator able to run both from a network outside the host LAN, and private evidence return. Missing any of those or any required proof field means BLOCKED, never a localhost/LAN substitute.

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
