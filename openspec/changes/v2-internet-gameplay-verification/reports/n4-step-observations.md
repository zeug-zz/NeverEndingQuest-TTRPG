# N4 Typed Step Observations

## Design

The signed per-cell script remains the source of truth for ordered step IDs and
types. The agent carries each validated step output into the single scenario
row, and the bundle writer writes the row observations as canonical
`neq.n4.step-observations.v1` JSON under
`artifacts/<scenario>/<party_shape>/step-observations.json`, covered by
`SHA256SUMS`. The live external-client boundary checks the artifact identity,
checksum, step order, IDs, types, output schemas, await-condition, and collect
scenario before exposing observations to PlayerPort.

The primary-side argv-only verifier wrapper requires `expectedSteps`, requires
the exact `READY_FOR_PRIMARY_REVIEW` CLI result with no reasons, rechecks
`SHA256SUMS` and row/artifact digests, and exposes rows only after cell,
scenario, party shape, step IDs/types, and typed outputs match expectations.
Missing observation artifacts fail closed when `expectedSteps` are supplied.

## Decisions and deviations

- `scripts/n4_gate/client_bundle.py` remains unchanged. Its generic artifact
  rules accept the JSON path and enforce checksums, expected-row association,
  ASCII, size caps, and sensitive-content scanning; they do not require a
  step-observation artifact to exist.
- Multi-scenario D19 scripts remain supported: the CLI and writer partition
  observations at each signed `collect` step and bind one group to each
  scenario row instead of adding a single-scenario restriction.
- Presence is therefore enforced by the JavaScript verifier wrapper for calls
  that supply `expectedSteps`. Provider-free Python tests cover acceptance of
  a sealed canonical artifact, tampering, deletion after sealing, an
  unexpected row, non-ASCII content, and the existing artifact size cap.
- Existing registered Node/Python suites were extended; no new test-file
  registration, CLI flag, digest manifest, network capability, or production
  external-client boundary was added.
- The instruction-sheet pin for `agent/agent-integrity.mjs` was refreshed
  after confirming the per-file pins match the changed launcher files and
  their imported graph remains covered.

## Verification

- The focused argv-only verifier tests pass 4/4, including missing-artifact
  refusal and checksum-resealed mismatches for signed `await_condition` and
  `collect` parameters. The real-port suite passes 21/21, including the default
  sys boundary and verified-observation projection checks. Four focused Python
  step-observation artifact tests pass.
- The seven-suite external-client Node command runs 82 tests: 80 pass; the two
  handoff failures (`the agent exports the existing client-bundle layout with
  primary-verifiable bindings` and `the verifier refuses an unbound script/key
  receipt after checksum re-sealing`) are blocked because the reused N3 scanner
  returns `bundle_scan_empty`/`bundle_scan_failed`. The tests and verifier
  remain fail-closed; scanner behavior was not bypassed or changed.
- The registered Python matrix runs 21 tests with three scanner-related
  failures: its nested Node-suite wrapper for those same two handoff cases and
  two secret-scan subcases that receive BLOCKED instead of the expected FAIL.
- Commands: `node --test --test-name-pattern='argv-only verifier'
  web/frontend/e2e/n4-run/external-client-handoff.node-test.mjs` (4/4);
  `node --test web/frontend/e2e/n4-run/external-client-real-ports.node-test.mjs`
  (21/21); `node --test
  web/frontend/e2e/n4-run/external-client-real-main.node-test.mjs` (10/10,
  including multi-scenario row grouping and Windows artifact writing); the four
  focused `scripts.test_n4_gate_client_bundle` observation tests (4/4); the
  seven external-client Node suites above (80/82); and
  `TMPDIR="$PWD/tmp" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.
  /Users/zeug/Projects/neq-v2-network/.venv/bin/python -m unittest -q
  scripts.test_n4_run_drivers scripts.test_n4_gate_client_bundle` (21 test
  methods run; three failure records: one nested Node-wrapper test and two
  secret-scan subtests). The worktree has no `.venv`, so the project venv from
  the parent checkout was used.
- `openspec validate --specs` reports 481 passed and 0 failed (with existing
  warnings); strict validation of this change, `git diff --check`, `py_compile`,
  Node syntax checks, and direct ASCII scans of all 12 changed `.mjs` files and
  the changed Python test pass. The repository ASCII checker enumerates zero
  files because the assigned worktree is beneath its excluded `tmp/` path, so
  the changed Python file was byte-scanned directly.

## Residual risks

All behavior here is provider-free and exercised with fakes/spies. A live
operator run must still establish that the actual external agent returns the
checksummed artifact through the approved private channel and that the primary
operator's environment, booked script, and returned bundle identity all match.
No booking, browser, network, host, provider, tunnel, or gameplay process was
used. Overseer security review remains a blocking pre-merge checkpoint.
