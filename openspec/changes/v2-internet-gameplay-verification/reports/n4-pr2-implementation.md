# PR-2 Signed Operator Agent Implementation Evidence

## Scope and status

This report covers tasks 7.3.1-7.3.4. They remain unchecked for planner
verification. Task 7.3.3 has code and negative tests; its end-to-end positive
path is scanner-blocked in this local macOS sandbox, while a separate
binding-record unit check passes without invoking the scanner. Task 7.3.5
remains open as the required independent security review.

No network, tunnel, host, browser, provider, listener, booking, live request,
commit, or push was used. All runner tests use injected fakes and the Node.js
standard library.

## Planner ruling and S4 clarification

**Planner decision; deviation-free clarification for the 7.3.5 review:** D19's
signed schema is unchanged. The agent consumes the one-time token, then waits
with its injected clock until the signed `not_before_utc` before step 1. It
blocks when that instant is more than 120 seconds ahead, if the script expires
while waiting, or if the time window cannot be maintained. Agents for one cell
use the same script-wide start instant; the provider-free test confirms
independent same-cell fakes issue their first public-client action at that
instant. Wall-clock skew between operators remains an unverified live-run risk.

For S4, adjacent signed `submit` steps are dispatched as a burst without an
intervening `await_condition`, sleep, or wait for an earlier submit to finish.
A repeat uses the identical `request_id` and action, leaving deduplication to
the host. The agent does not automatically retry actions. Independent clients
align their start through the signed script's `not_before_utc`.

## Delivered

- Added an ordered runner for all D19 step types, validating each redacted
  observation against the schema's typed output fields.
- Bound client calls to the verified booked HTTPS origin and to an exact local
  OS/browser/version identity matching the signed lane. The runner has no
  host-control, listener, callback, arbitrary URL/script, or browser-launch
  capability.
- Added bounded injected-clock waits and reconnect backoff. A condition timeout
  returns BLOCKED and stops later steps; S5 reconnect never resubmits.
- Required a module-produced authorization record so caller-constructed
  objects cannot bypass signature verification or token consumption.
- Added `agent/bundle.mjs` to emit the existing `client.json`,
  `results/<scenario>/<party_shape>/result.json`, row-scoped artifact, and
  `SHA256SUMS` format. One bundle can combine independently consumed signed
  party-shape scripts while preserving per-row script digest, one-use, and
  enrolled agent-key bindings in redacted binding artifacts.
- Added `agent/verify-bundle.mjs`, which invokes the existing Python verifier
  through argv using `N4_GATE_TEST_PYTHON`, requires primary-supplied expected
  bindings and secret marker files, and refuses mismatched binding records.
- Exported a narrowly scoped binding-record subcheck so clean and mismatched
  row bindings can be asserted independently of the N3 scanner. It explicitly
  does not validate result payloads, run a leak scan, or produce an acceptance
  verdict.

## Verification

```text
node --test web/frontend/e2e/n4-run/external-client-schema.node-test.mjs
# tests 11
# pass 11
# fail 0

node --test web/frontend/e2e/n4-run/external-client-agent.node-test.mjs
# tests 11
# pass 11
# fail 0

node --test web/frontend/e2e/n4-run/external-client-runner.node-test.mjs
# tests 10
# pass 10
# fail 0

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_run_drivers
Ran 1 test
FAILED (failures=1)
# The registered handoff Node suite was discovered and ran 8 tests;
# its two scanner-dependent cases are listed below.

OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict
Change 'v2-internet-gameplay-verification' is valid

python3 scripts/check_ascii_compliance.py --summary-only
ASCII_CHECK scanned_files=0 files_with_violations=0 violations=0 fixed_files=0 fixed_chars=0
```

The repository ASCII scanner skipped this worktree because it is nested below
`tmp/`; direct ASCII/whitespace scans passed for the changed source and artifact
files. `git diff --check` passed. Node syntax checks passed for all agent
modules and the handoff test. Target parsing uses URL fields and exact
serialized-origin comparisons; source greps found no dynamic execution or
URL-substring hostname checks.

```text
N4_GATE_TEST_PYTHON="$PWD/../../.venv/bin/python" node --test web/frontend/e2e/n4-run/external-client-handoff.node-test.mjs
# tests 8
# pass 6
# fail 2

# Exact failing cases:
# the agent exports the existing client-bundle layout with primary-verifiable bindings
# the verifier refuses an unbound script/key receipt after checksum re-sealing
# Other 6 handoff cases pass; the clean and mismatched binding-record unit checks pass.

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_gate_client_bundle
# Ran 15 tests
# FAILED (failures=2)
```

The two Python subtest failures are the existing marker-scan cases for
`destination='artifact'` and `destination='client'`. The suite also failed in
the same two cases before these changes and fails on untouched `main` locally
for the same known sandbox limitation; CI, where the scanner works, is
authoritative.

The two Node failures share the same local cause: the existing
`scripts/n3_linux_leg/leak_check.py` performs a no-follow walk from `/` and
cannot open `/Users` under this sandbox. Reproduced diagnostic output:

```text
PermissionError: PermissionError(1, 'Operation not permitted')
```

`nono why --self --path /Users --op read` confirms `DENIED` with
`path_not_granted`.

The Python collector therefore returns `BLOCKED` with
`bundle_scan_empty`/`bundle_scan_failed` before the primary binding comparison
or clean-bundle readiness assertion. The independent binding-record check
passes for both clean and deliberately mismatched records. The scanner is
unchanged and is not bypassed; CI with the scanner working is authoritative.

`scripts.test_n4_run_drivers` now discovers the handoff suite; its single
wrapper test fails only because the nested Node suite has the same two known
scanner-dependent cases. Strict OpenSpec validation, syntax checks, direct
ASCII/whitespace scan, and `git diff --check` pass.

No live or network activity was performed.

## Task 7.3.4: instructions and argv-only agent CLI

`agent/instructions.mjs` generates a per-booking sheet only after verifying
the signed script and claims, the DER-SPKI public-key SHA-256 pin, digest,
expiry, target hostname, and booking bindings. The sheet gives the assigned
lane's external-network/browser proof checklist, no-echo one-time-token
instructions, private evidence return channel, and fail-closed stop rules. It
prints the exact hostname but no invitation URL, token, player credential, or
private key. Its verifier rechecks signatures and requires exact regenerated
sheet bytes.

`agent/agent-cli.mjs` accepts only `--script FILE --claims FILE --bundle-out
DIR`, rejects unknown/duplicate/secret-looking argv values, and obtains the
one-time token only through `readAgentTokenNoEcho`. It verifies the signed
material before opening the prompt, then authorizes/consumes the token, runs
the step runner, and hands redacted rows to the established bundle writer.
File, prompt, runner, and bundle operations are injected for provider-free
tests; this PR adds no real network/browser/host adapters or standalone
launcher. The generated sheet therefore directs operators to use only the
primary-supplied approved launcher and to stop if it is absent; it does not
advertise `node agent-cli.mjs` as an executable command.
Booked targets use the parsed URL hostname and exact accepted public HTTPS
origin forms; no hostname substring normalization is used.

The instruction/CLI suite has 8 tests. It checks key/script/booking binding,
secret sentinels, safe return-channel labels, argv refusal, no-echo prompt
ordering, token consumption before the runner, no bundle on refusal, and
zero external side effects. The test path is listed in
`scripts/test_n4_run_drivers.py` and the `scripts/test_manifest.json` entry.

## Full provider-free verification

`node --test web/frontend/e2e/n4-run/external-client-instructions.node-test.mjs`
passes 8/8. The five required agent suites ran 48 tests: 46 pass, 2 fail.
Running the 25 N4-related Node files under `web/frontend/e2e` likewise ran 354
tests: 352 pass, 2 fail. The only failures are `the agent exports the existing
client-bundle layout with primary-verifiable bindings` and `the verifier
refuses an unbound script/key receipt after checksum re-sealing`; both are
blocked by the unchanged N3 leak scanner's `/Users` `EPERM` in this sandbox.
The scanner was not bypassed or changed.

The requested Python wrapper ran 57 tests with one wrapper failure, solely
because those same two nested handoff cases fail. The collector/client-bundle/
release-index baselines ran 23/15/28 tests with 1/2/3 failures respectively;
all six failing Python cases are the existing scanner-dependent assertions.
Commands:

```text
PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_run_drivers scripts.test_n4_gate_runner scripts.test_n4_gameplay_docs scripts.test_n4_gate_manifest scripts.test_n4_gate_failure_injection
# Ran 57 tests; FAILED (failures=1; nested handoff suite has the two scanner failures)

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_gate_collector
# Ran 23 tests; FAILED (failures=1)
PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_gate_client_bundle
# Ran 15 tests; FAILED (failures=2)
PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_release_index
# Ran 28 tests; FAILED (failures=3)
```

`openspec validate --specs` passed 481 checks with 0 failures (pre-existing
spec warnings); strict change validation passed. The repository ASCII command
scanned 0 files because this worktree is nested under `tmp/`; the direct ASCII
byte scan found no non-ASCII bytes in 22 changed/new files. `git diff --check`
passed.

Tasks 7.2.1-7.2.9 are recorded complete under ruling
`neq-n-pr253-secreview-20261206` (PR #253 merged at 5c119f44; Overseer 7.2.9
security review PASS). Tasks 7.3.1-7.3.5 remain unchecked, including the
independent 7.3.5 security review.
