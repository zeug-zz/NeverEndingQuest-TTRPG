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

Part A evidence only. Task 7.5 remains unchecked for planner verification.
