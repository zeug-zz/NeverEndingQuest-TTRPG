# N4 PR-4 Real HostPort R2 Bridge - Part A

## Scope

Part A implements the five `HostPort` operations backed by the R2 host-control
HTTP API: canary seeding, canonical snapshot, host action submission,
acknowledgement cut, and owned-server restart. `PlayerPort`,
`ExternalClientHandoffPort`, and provider dispatch remain unchanged and
fail-closed where not already available. The real external-client agent is not
wired through these ports by Part A; no live-run authorization is added.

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
`runBounded` boundary. PlayerPort results are read only from the injected
verified-bundle projection. Hostname comparison is parsed and exact. No direct
network client or process launcher was added.

`createNodeRealPortsSys` intentionally supplies no `externalClient` boundary,
key source, presenter, or bundle reader, so the ordinary real runtime remains
fail-closed. The production key-source, token-presenter, returned-bundle/
waiter, verifier-spawn, and verified-bundle-reader contracts are still an
explicit booking-time open gap; no production implementation was guessed.
Provider-free wiring tests inject fakes and cover absent/malformed boundaries,
successful handoff and verified PlayerPort reads, booking identity projection,
and token/private-key non-disclosure from returned outputs. The new Node suite
is registered in the Python wrapper and test manifest. Windows client lanes
remain blocked; no ACL workaround is introduced.

### Decisions and residual risks

- Any malformed verifier output, identity mismatch, missing method result,
  boundary failure, or wait timeout maps to the existing
  `external_client_agent_unavailable` code. The Python verifier's refusal is
  never converted into a new `N4RunError` code.
- Fake-only tests cover signing/token issuance, out-of-band delivery,
  argv/env allowlisting, timeout, bundle identity and verifier refusals,
  one-PC/four-PC shapes, Windows refusal, verified-lane reads, and real-port
  wiring. These tests do not establish a production booking-time boundary or
  the actual returned bundle's signed step-result projection.
- The registration and docs-sync discovery are now updated and tested.
- The production external-client trust, token presentation, return, and bundle
  reading integrations remain open. This is provider-free plumbing only; task
  7.5 remains unchecked and no live run is authorized.

### Verification

The focused external-client Node suite passed 15/15; the focused combined
external-client/real-ports/sys suites passed 51/51. The full requested Node
suite ran 403 tests: 401 passed and 2 failed, both known N3 handoff leak-scanner
cases, with `N4_GATE_TEST_PYTHON` set to the repository venv. The dedicated
`scripts.test_n4_run_drivers` wrapper ran 2 tests and failed only its nested
Node-suite wrapper for those same two cases. The combined Python command ran
18 tests and had 3 scanner-related failures: that wrapper failure plus two
`scripts.test_n4_gate_client_bundle` subtests blocked by the local
`bundle_scan_empty`/`bundle_scan_failed` behavior. `scripts.test_n4_gate_runner`
passes 1 test. `scripts.test_n4_gameplay_docs` passes 16 tests, including
anchored `_NODE_TEST_PATHS` discovery. Strict OpenSpec validation, syntax
checks, `git diff --check`, and forbidden-pattern greps pass. The repository
ASCII scanner reports zero files under `tmp/`; direct ASCII checks cover all
changed files. No live/network/tunnel/browser/provider/process/gameplay
activity was performed.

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
