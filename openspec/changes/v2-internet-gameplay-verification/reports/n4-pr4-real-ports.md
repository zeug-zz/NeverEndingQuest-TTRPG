# N4 PR-4 Real Ports - Part A and Part B

## Scope

Part A implements the five `HostPort` operations backed by the R2 host-control
HTTP API: canary seeding, canonical snapshot, host action submission,
acknowledgement cut, and owned-server restart. Part B wires the injected
external-client handoff and verified `PlayerPort` observations. Provider
dispatch remains fail-closed, and no live-run authorization is added.

No booking, live gameplay, provider call, tunnel, browser, or real server was
started.

## Implementation

- Host startup now binds R2 process-start configuration to the approved booking,
  run, source SHA, manifest digest, and a generated instance ID. The isolated
  copy receives a random 256-bit base64url harness token and a matching
  `.n4-capture-arena.json` marker. Both files are created privately; the token
  is checked as a regular, non-symlink file with exact mode `0600`.
- Host-control HTTP calls use only the fixed R2 paths on `127.0.0.1:8360`, a
  literal loopback `Host`, the separate bearer token, bounded time and response
  sizes, and no redirect following. Responses must be HTTP 200 JSON with
  canonical encoding and the exact operation schema.
- Snapshots are validated against the canonical snapshot contract and the
  current owned instance ID. Canary handles and submission receipts are
  validated and returned without exposing token, marker, process, or raw state
  values.
- Acknowledgement cutting first obtains and validates an authenticated snapshot
  for the owned server. It accepts only the exact `{ "cut": true }` response
  and refuses a second arm attempt.
- Restart sends exactly `{requestId, instanceId}` to R2. Before the request, it
  verifies the current instance, booking/run-derived owner registry key, exact
  process handle and PID set, and fixed 8360/8370 port contract. It validates
  the returned instance digest/count projection against that owned process,
  stops only the registered PID, rotates the instance marker, and starts a new
  server under the same owner registry key.
- Fake ports now expose a canonical snapshot whose `instance_id` follows the
  fake host lifecycle. Test spies model the guarded R2 routes and redact
  authorization/token values from recorded calls.

## Provider-free verification

Passed:

```text
node --test --test-reporter=dot \
  web/frontend/e2e/n4-run/live/real-ports.node-test.mjs \
  web/frontend/e2e/n4-run/live/real-ports-e2e.node-test.mjs

N4_GATE_TEST_PYTHON="$(cd ../.. && pwd)/.venv/bin/python" \
  node --test \
  web/frontend/e2e/n4-run/run-gate.node-test.mjs \
  web/frontend/e2e/n4-run/drivers.node-test.mjs \
  web/frontend/e2e/n4-run/finalize.node-test.mjs \
  web/frontend/e2e/n4-run/drivers/*.node-test.mjs \
  web/frontend/e2e/n4-run/live/*.node-test.mjs
  # 313 tests passed; 0 failed.

TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  ../../.venv/bin/python -m unittest -q scripts.test_n4_gate_runner
  # 1 test passed.
```

The requested combined Python wrapper was also run:

```text
TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  ../../.venv/bin/python -m unittest -q \
  scripts.test_n4_run_drivers scripts.test_n4_gate_runner \
  scripts.test_n4_gate_client_bundle
```

It ran 18 tests and failed in the existing N3 leak-scanner handoff cases. The
scanner returned `bundle_scan_empty`/`bundle_scan_failed`, leaving the bundle
`BLOCKED`; tests expecting `READY_FOR_PRIMARY_REVIEW` or `FAIL` therefore
observed `BLOCKED`. This is the same local scanner handoff limitation recorded
in `reports/n4-pr2b-real-boundary.md`; no scanner code was changed or bypassed.
The isolated `scripts.test_n4_gate_runner` suite passes.

Additional checks passed:

```text
node --check web/frontend/e2e/n4-run/live/real-ports.mjs
node --check web/frontend/e2e/n4-run/live/real-ports-sys.mjs
node --check web/frontend/e2e/n4-run/live/fake-ports.mjs
node --check web/frontend/e2e/n4-run/live/real-ports.node-test.mjs
node --check web/frontend/e2e/n4-run/live/real-ports-e2e.node-test.mjs
git diff --check
```

`python3 scripts/check_ascii_compliance.py --summary-only` reports zero scanned
files because this worktree is below the policy-excluded `tmp/` tree. A direct
ASCII byte scan of all changed files passed. The adapter tests use injected
fakes/spies; they do not create real network, tunnel, browser, provider,
gameplay, or server activity.

## Status

Provider-free Part A and Part B implementation evidence is recorded below.
Task 7.5 remains unchecked for planner verification.

## Part B - External-client ports

### Design and implementation status

Part B wires `live/real-external-client.mjs` into `createRealPorts` for
`PlayerPort` and `ExternalClientHandoffPort` only when `sys.externalClient`
matches the exact required boundary shape. Missing, malformed, or identity-
invalid inputs keep both ports on `createUnavailablePort(...,
"external_client_agent_unavailable")`. The adapter receives booking, run,
source SHA, manifest digest, booking/preflight digests, and target URL from the
already-validated `createRealPorts` input; supplemental booking fields and the
injected I/O boundaries come from `sys.externalClient`.

The adapter signs a canonical D19 script, issues the one-time token through the
existing token module, sends it only to the injected out-of-band presenter,
records only identifiers/digests, waits on the injected monotonic clock for a
returned bundle, and runs the Python verifier through the injected argv-only
`runBounded` boundary. It accepts only the exact successful verdict-line output
from the Python CLI, hashes `SHA256SUMS` before and after verification, and
independently reads the checksum-listed typed-observation artifact. The
artifact must be canonical ASCII JSON with exact cell/scenario/party identity,
one ordered observation per signed step, matching step IDs/types, and valid
D19 result shapes. The injected verified-bundle reader receives expected
identity/step bindings and must return an identical observation projection;
the adapter then uses the independently checked bytes as the authoritative
observations. PlayerPort enforces lane and signed-step bindings, returns only
the supported exact result mappings, and leaves unsupported result contracts
fail-closed. Hostname comparison is parsed and exact. No direct network client
or process launcher was added.

`createNodeRealPortsSys` intentionally supplies no `externalClient` boundary,
key source, presenter, or bundle reader, so the ordinary real runtime remains
fail-closed. The production key-source, token-presenter, returned-bundle/
waiter, verifier-spawn, and verified-bundle-reader contracts are still an
explicit booking-time open gap; no production implementation was guessed.
Provider-free wiring tests inject fakes and cover absent/malformed boundaries,
successful handoff and supported PlayerPort reads, missing or malformed
verifier output, manifest changes, tampered/wrong-identity observation
artifacts, mismatched reader projections, unsupported PlayerPort mappings,
booking identity projection, and token/private-key non-disclosure from returned
outputs. Agent bundle tests cover typed-observation transfer, canonical
checksummed writing, and verifier rejection of malformed CLI receipts. The
Node suite is registered in the Python wrapper and test manifest. Windows
client lanes remain blocked; no ACL workaround is introduced.

### Decisions and residual risks

- Any malformed verifier output, identity mismatch, missing method result,
  boundary failure, or wait timeout maps to the existing
  `external_client_agent_unavailable` code. The Python verifier's refusal is
  never converted into a new `N4RunError` code.
- Fake-only tests cover signing/token issuance, out-of-band delivery,
  argv/env allowlisting, timeout, bundle identity and verifier refusals,
  one-PC/four-PC shapes, Windows refusal, verified-lane reads, checksummed
  typed observations, and real-port wiring. The tests establish the injected
  projection contract only; they do not establish a production booking-time
  boundary.
- `identity`, `login`, `scanSnapshotCanaries`, `collectBroadcasts`, and
  `disconnect` are the only non-failing PlayerPort mappings. Other methods
  remain fail-closed until a typed D19 result exactly satisfies their broader
  `PlayerPort` result contracts.
- The registration and docs-sync discovery are now updated and tested.
- The production external-client trust, token presentation, return, and bundle
  reading integrations remain open. This is provider-free plumbing only; task
  7.5 remains unchecked and no live run is authorized.

### Verification

```text
set -o pipefail
N4_GATE_TEST_PYTHON="$(cd ../.. && pwd)/.venv/bin/python" \
  node --test --test-reporter=tap \
  web/frontend/e2e/n4-run/run-gate.node-test.mjs \
  web/frontend/e2e/n4-run/drivers.node-test.mjs \
  web/frontend/e2e/n4-run/finalize.node-test.mjs \
  web/frontend/e2e/n4-run/drivers/*.node-test.mjs \
  web/frontend/e2e/n4-run/live/*.node-test.mjs | tail -n 8
# 334 passed, 0 failed.

node --test --test-reporter=dot --test-name-pattern='argv-only verifier' \
  web/frontend/e2e/n4-run/external-client-handoff.node-test.mjs
node --test --test-reporter=dot \
  web/frontend/e2e/n4-run/external-client-real-ports.node-test.mjs \
  web/frontend/e2e/n4-run/external-client-real-main.node-test.mjs
# Focused changed-boundary tests pass.

TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 \
  N4_GATE_TEST_PYTHON="$(cd ../.. && pwd)/.venv/bin/python" PYTHONPATH=. \
  ../../.venv/bin/python -m unittest -q \
  scripts.test_n4_run_drivers scripts.test_n4_gate_runner \
  scripts.test_n4_gate_client_bundle
# 18 tests; 3 scanner-related failures.

TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  ../../.venv/bin/python -m unittest -q scripts.test_n4_gameplay_docs
# 16 passed.

OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 \
  openspec validate v2-internet-gameplay-verification --strict
# Change is valid.
OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs
# 481 passed, 0 failed; existing unrelated spec warnings remain.
python3 scripts/check_ascii_compliance.py --summary-only
# 0 files scanned under tmp/; direct ASCII scan: 12 changed files passed.
git diff --check
# Passed.
```

The Python failures are the registered Node-suite wrapper and two
`scripts.test_n4_gate_client_bundle` subtests, blocked by the known local N3
`bundle_scan_empty`/`bundle_scan_failed` behavior. `scripts.test_n4_gate_runner`
passes within that run. No scanner code was changed or bypassed. Focused
changed-boundary tests, JavaScript syntax checks, and the external-client
prohibited-pattern tests pass. No live/network/tunnel/browser/provider/process/
gameplay activity was performed.

### What still blocks the live gate

- Overseer ruling for the booking-time provider route, frozen into manifest and
  booking; `ProviderPort.identity` remains fail-closed.
- Windows operator lanes remain blocked pending the approved Windows ACL
  helper; no workaround is implemented.
- Owner-supplied matrix/caps/manifest approvals, external operator/devices,
  private return channel, tunnel/certificate budget, and native host support.
- Production booking-time key-source, token-ledger, out-of-band presenter,
  returned-bundle/waiter, verifier-spawn, and verified bundle-reader contracts;
  the injected wiring and test registration are implemented, but production
  boundaries remain absent and fail-closed.
- N3 PASS, fresh exact-SHA provider-free preflight with zero infrastructure
  failures, explicit Overseer booking, and the primary orchestrator's live
  evidence and verdict.
