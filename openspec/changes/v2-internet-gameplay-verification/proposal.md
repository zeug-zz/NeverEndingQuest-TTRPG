# Proposal

## Why

The initial network release is not ready for invited testers until real gameplay is proven through the packaged public tunnel URL from clients on an external network. This change defines the N4 acceptance, evidence, safety, and tester-handoff contract without authorizing a live run; N3 remains pending until its matching v6 macOS arm64 and native Linux arm64 runs pass at the same full SHA and are judged under the two-run rule.

## What Changes

- Define N4 acceptance for scenarios S1-S8, the supported host/client platform matrix, public-URL gameplay, provider-use limits, evidence, verdicts, safety, and release handoff.
- Reuse N2 scenario assertions and evidence/provider-ledger helpers only where compatible. N2's fixed loopback-only driver is not the N4 external-network driver; keep its local-only guard intact and plan an N4-specific adapter or driver.
- Require a versioned, reviewed run manifest to freeze per-scenario and total provider-attempt/cost caps before booking. Record actual model, provider, attempts, and priced or explicitly unknown cost; stop before dispatch when a cap is exhausted.
- Specify facilitator/player tester documentation and a concise release evidence index.
- Keep every task unchecked. All live-run and live-verdict tasks are explicitly primary-orchestrator-only and stop if prerequisites, required platforms, scenarios, or evidence are missing.

### Scope and Non-goals

This change creates planning artifacts only. It does not authorize product changes, test/driver implementation, a booking, a tunnel or provider call, a live run, release, archive, commit, push, or PR. It does not change gameplay behavior, the N1-N3 contracts, the host-only boundary, party-size rules, or the declared deferrals such as Windows hosting and direct-LAN transport.

## Capabilities

### New Capabilities

- `network-gameplay-acceptance`: Defines how N4 internet gameplay is prepared, exercised, evidenced, judged, and handed off to testers.

### Modified Capabilities

None. Existing network, player-security, sync, and React capabilities remain unchanged; this change adds a gate-acceptance contract rather than changing runtime behavior.

## Impact

This planning-only work is limited to this change directory. A later approved apply may add N4-specific capture/browser tooling and tests under `web/frontend/e2e/` and `scripts/`, plus tester and release-evidence documentation. The existing `web/frontend/e2e/n2-gate.mjs` rejects non-loopback URLs and fixes the host/player ports at 8360/8370, so N4 must not weaken or repurpose that N2 boundary. No product runtime/API or dependency changes are proposed.
