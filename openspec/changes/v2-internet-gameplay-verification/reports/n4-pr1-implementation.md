# PR-1 R2 Guarded Host Controls Implementation Evidence

> **OVERSEER DECISION REQUIRED - S6 CUT-ACK DEVIATION:** The host endpoint
> successfully arms the one-shot in-memory acknowledgement cut, but receipt
> interception is **NOT wired**. Implementing interception requires player-side
> changes, which are forbidden in PR-1. This implementation therefore cannot
> claim actual S6 acknowledgement loss; the Overseer must decide the approved
> host-side interception design or a later scope that permits player changes.

## Scope and status

This report records provider-free implementation evidence for tasks 7.2.1-7.2.8.
Those task boxes remain unchecked pending planner verification and the blocking
independent security review in task 7.2.9. Task 7.1 is approved under ruling
`neq-n-pr252-plan-approved-20261206`.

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
  process run. Per the explicit PR-1 boundary, `player/app.py` and
  `player/runtime_gateway.py` were reverted; no player receipt suppression is
  wired here. This is a scope deviation for Overseer review: D16's arm contract
  is implemented, but actual S6 acknowledgement loss needs a separately
  approved host-side interception/design before the live adapter can claim it.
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

## Review handoff

The endpoint restart boundary can signal only the host process captured when
the guarded routes were registered; the request cannot select a PID. The
adapter-side process-registry binding is not exercised until the real HostPort
is implemented. The run-scoped request ledger is in-process, so the independent
review should confirm the restart/replay lifecycle across a newly started host
process and the HostPort one-restart-per-run enforcement before PR-1 merge.
The local HostPort adapter mapping remains deferred; D16 requires that bridge
to validate the safe digest/count response against its own PID registry before
returning the `{instanceId,pids,stoppedPids}` contract. Player receipt
interception is also not wired in this PR, so task 7.2.9 must resolve the
host-side S6 acknowledgement-cut integration before live S6 can claim coverage.
Task 7.2.9 remains a blocking independent review; no security finding is waived.
