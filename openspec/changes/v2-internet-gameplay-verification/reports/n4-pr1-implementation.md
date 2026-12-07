# PR-1 R2 Guarded Host Controls and PR-1b S6 Follow-up Evidence

> **PR-1b review pending:** PR-1 intentionally delivered the host-only cut-arm
> endpoint without player-side receipt interception. The PR-1b follow-up below
> wires the accepted-submission receipt cut through a host-injected, guarded
> consumer. This report does not assign an independent security-review verdict.

## Scope and status

The first part retains provider-free implementation evidence for PR-1 tasks
7.2.1-7.2.8; their completion and the blocking 7.2.9 review were later recorded
under PR #253 and ruling `neq-n-pr253-secreview-20261206`. Task 7.1 is approved
under ruling `neq-n-pr252-plan-approved-20261206`. The final section records the
separate PR-1b S6 follow-up; tasks 7.2.10 and 7.2.11 remain unchecked.

No provider, tunnel, browser, public listener, booking, gameplay run, installed
campaign, commit, or push was used.

## Delivered

- Added the exact five D16 routes in `web/extensions/n4_host_controls/`.
  Process-start flag and booking bindings are captured at module import.
  Registration refuses an invalid Capture_Arena copy; enabled requests follow
  the D17 order: copy marker, direct loopback listener/peer/Host/proxy checks,
  mode-0600 token, bounded strict JSON, then run-scoped request-ID admission.
  Guard refusals use one body/status and do not expose the failed guard.
- Snapshot hashes canonical party, character, and encounter state, uses opaque
  ordinal map keys, and returns only the D16 fields. Its encounter reader derives
  the active module from the canonical party tracker, uses
  `ModulePathManager.get_encounter_path_from_id()`, resolves that relative path
  against the guarded booked runtime root, and reads it through `safe_read_json`.
- The player projection's extracted encounter reader retains the original strict
  ID validation and exact `resolve_repository_path("modules/encounters/encounter_<id>.json",
  root=INSTALL_ROOT, allow_missing=False)` logic. A static AST regression test
  asserts the ID-validation clauses, exact f-string path, root/options,
  `safe_read_json(str(encounter_path))`, non-dict `ValueError`, and absence of
  `ModulePathManager`/`Capture_Arena` from the player reader. A separate N4 test
  uses the non-`Capture_Arena` active module `Booked Test Adventure`, verifies
  the path manager receives `Booked_Test_Adventure`, and checks the encounter
  is read from the booked copy. The CI eval-injection finding was fixed by
  removing the test's dynamic function compilation/execution; the regression
  is now structural AST inspection only.
- Canary seeding uses `pc_manager.update_party_tracker()` and returns only an
  opaque handle. Action input enters the existing `user_input_queue`; a
  serialized in-process ledger deduplicates exact request IDs and refuses
  changed-body replay.
- The cut endpoint is in-memory, exact-replay-safe, and permits one arm per
  process run. In PR-1, `player/app.py` and `player/runtime_gateway.py` were
  intentionally left unchanged by its scope restriction. PR-1b now wires the
  one-shot consumer through the host factory into the gateway and suppresses
  only an accepted submission receipt; see the dedicated follow-up evidence
  below.
- The inspected player-file diff added an accepted-receipt drop branch and an
  optional runtime-gateway callback. Neither is needed for N1 inventory dispatch,
  so both files were restored with `git checkout --`; the matching `web_interface.py`
  callback wiring was removed. Only `_HOST_ONLY_HTTP_ROUTES` changed on the
  player side.
- Restart rejects caller-supplied process fields, revalidates the run marker
  and captured current host PID, returns only the D16 digest/count projection,
  and schedules SIGTERM for that PID after response close. The local HostPort
  ownership-registry comparison and conversion to its existing
  `{instanceId,pids,stoppedPids}` shape remain adapter responsibilities; the
  real HostPort is still deferred by the approved PR order.
- Added the five routes to the N1-derived host-only classification. The
  inventory test discovers the actual host registration and dispatches each
  registered method with a bounded body to the player ASGI app, requiring 404.
  `PLAYER_HTTP_ALLOWLIST` and the N1 positive spec were not changed.
- Added `# TABLETOP MODE:` markers to the core host/runtime integration edits.

## Verification

Passed:

```text
PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_host_controls scripts.test_player_route_inventory scripts.test_player_sharing_controls scripts.test_player_sharing_lifecycle
Ran 74 tests in 4.136s
OK

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_player_runtime_integration
Ran 11 tests in 0.155s
OK

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_run_drivers
Ran 1 test in 18.770s
OK

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_gate_runner
Ran 1 test in 2.146s
OK

PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_gameplay_docs
Ran 14 tests in 0.171s
OK

../../.venv/bin/python -m py_compile web/extensions/n4_host_controls/__init__.py web/extensions/n4_host_controls/actions.py web/extensions/n4_host_controls/canaries.py web/extensions/n4_host_controls/guards.py web/extensions/n4_host_controls/ledger.py web/extensions/n4_host_controls/routes.py web/extensions/n4_host_controls/snapshot.py web/extensions/n4_host_controls/types.py web/extensions/player/capabilities.py web/web_interface.py scripts/test_n4_host_controls.py scripts/test_player_route_inventory.py
py_compile: PASS

git diff --check
git diff --check: PASS

Added Python/JavaScript diff scan for builtin exec/eval/compile calls
No added dynamic-execution calls; only re.compile regular-expression constants matched the broad token search.

python3 -m json.tool scripts/test_manifest.json
manifest JSON parse: PASS
```

The explicitly requested player-capability suite was run with:

```text
PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_player_capabilities
```

It executed 13 tests and had one known asset failure:

```text
FAIL: test_public_login_shell_assets_are_unauthenticated_and_game_data_free
Player client assets failed preflight (missing_bundle)
Ran 13 tests
FAILED (failures=1)
```

The worktree has no `web/frontend/dist`; no frontend build was run.

```text
python3 scripts/check_ascii_compliance.py --summary-only
ASCII_CHECK scanned_files=0 files_with_violations=0 violations=0 fixed_files=0 fixed_chars=0
```

The ASCII utility scanned zero files because the worktree resides beneath the
policy-excluded `tmp` path. A direct ASCII byte check of all 12 changed Python
files passed. Test fixtures use project-local `tmp/` and clean themselves up;
no persistent scratch fixture was retained.

```text
OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict
Change 'v2-internet-gameplay-verification' is valid
```

The direct ASCII byte scan covered all 12 changed Python files. A path/source
inspection confirmed that `origin/main`'s player reader used the same
`modules/encounters/encounter_<id>.json` relative path and `INSTALL_ROOT`.
`ModulePathManager.ENCOUNTERS_DIR` is `modules/encounters`, and
`get_encounter_path_from_id()` returns that centralized path; the normal combat
commit path also calls this API (`core/combat/combat_manager.py`). Thus the
original player path is not wrong for real encounters, and it was preserved.
The N4 reader uses that same API but resolves against `services.runtime_root`,
which is the guarded booked copy, rather than the repository checkout.
The changed-source path/URL scan found no developer-home absolute paths or
URL-substring checks.

`scripts/test_manifest.json` parses and contains the exact core, provider-free
entry for `scripts/test_n4_host_controls.py`. The test-runner candidate lister
omits this new untracked test unless it is staged; no staging was done.

## Historical PR-1 review handoff

The endpoint restart boundary can signal only the host process captured when
the guarded routes were registered; the request cannot select a PID. The
adapter-side process-registry binding is not exercised until the real HostPort
is implemented. The run-scoped request ledger is in-process, so the independent
review should confirm the restart/replay lifecycle across a newly started host
process and the HostPort one-restart-per-run enforcement before PR-1 merge.
The local HostPort adapter mapping remains deferred; D16 requires that bridge
to validate the safe digest/count response against its own PID registry before
returning the `{instanceId,pids,stoppedPids}` contract. Player receipt
interception was not wired in PR-1. That historical S6 deviation is addressed
by the PR-1b implementation recorded below. Task 7.2.9 review passed under
`neq-n-pr253-secreview-20261206`; PR-1b has its own blocking review in task
7.2.11.

## PR-1b S6 acknowledgement-cut follow-up

### Implementation

- `web/extensions/n4_host_controls/__init__.py` publishes the registered
  `HostControlState` and validated copy identity only after successful R2
  registration. Its process-local consumer checks the startup flag, current
  copy identity, and both ledger cut flags under the registration and ledger
  locks. Disabled, unregistered, invalid-copy, or exceptional cases do not
  consume the cut.
- `web/web_interface.py` injects that host-owned callback into
  `PlayerRuntimeGateway`; `web/extensions/player/app.py` does not import R2 and
  calls the gateway's private consumer only for accepted receipts after the
  submission admission and authorization checks.
- A cut drops only that accepted receipt emission. The player queue and retained
  deduplicated receipt are unchanged, so same-request-ID retries return the
  original receipt without reapplying the action. Later accepted submissions
  deliver their normal receipt.
- `scripts/test_n4_ack_cut.py` covers disabled/unregistered and invalid-copy
  behavior, one-shot and concurrent consumption, accepted-only suppression,
  subsequent receipt delivery, same-ID retry, action application, 1-PC/4-PC
  shapes, separate-client receipt scoping, log/receipt secret absence, and the
  absence of a player-controlled cut surface. It also asserts the production
  host factory injects the R2 consumer.
- Added the core provider-free suite to `scripts/test_manifest.json`.

### Verification

```text
TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_ack_cut scripts.test_n4_host_controls scripts.test_player_route_inventory scripts.test_player_sharing_controls scripts.test_player_sharing_lifecycle scripts.test_player_runtime_integration
Ran 93 tests in 5.004s
OK

TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_player_active_pc_revision scripts.test_gameplay_sync
Ran 64 tests in 1.158s
OK

TMPDIR=tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_player_capabilities
Ran 13 tests
FAILED (failures=1): test_public_login_shell_assets_are_unauthenticated_and_game_data_free
Player client assets failed preflight (missing_bundle); web/frontend/dist is absent.

OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs
Totals: 481 passed, 0 failed (existing unrelated warnings).

OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict
Change 'v2-internet-gameplay-verification' is valid.

python3 scripts/check_ascii_compliance.py --summary-only
ASCII_CHECK scanned_files=0 files_with_violations=0 violations=0 fixed_files=0 fixed_chars=0
Direct ASCII byte scan of all 5 changed Python files: PASS.

git diff --check
PASS.

Added-line security scan for dynamic execution tokens, absolute home/tmp paths,
and embedded URLs: 0 findings. scripts/test_manifest.json parses successfully.
```

The ASCII utility scanned zero files because this worktree is beneath the
policy-excluded `tmp/` path; the direct byte scan covered every changed Python
source. The player-capability failure is the previously known local
`missing_bundle` condition, not caused by this change.

Task 7.2.10 remains unchecked for planner verification; task 7.2.11 remains
unchecked pending the independent Overseer security review. No live gameplay,
provider, tunnel, browser, listener, or installed campaign was used.
