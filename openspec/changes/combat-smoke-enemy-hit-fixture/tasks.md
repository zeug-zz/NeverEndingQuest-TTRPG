# Tasks

## 1. Seeded Enemy-Hit Fixture

- [x] 1.1 Add `combat-smoke-enemy-hit` profile and sandbox-only party seed selection (P1: 39; P4: 852) while reusing the existing smoke steps; verify provider-free tests show AC 14, Goblin Scimitar attack bonus +4, and natural-20 first-round prerolls for the named party shape.
  - Evidence: focused provider-free tests (2 passed) verified sandbox-only activation, P1/P4 seeds 39/852, AC 14, Scimitar +4, and natural-20 first-round prerolls.
- [x] 1.2 Extend provider-free fixture tests to verify `combat-smoke` and `combat-smoke-allied-inactive` profiles and scripted steps remain unchanged; run the focused fixture/driver test suite.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest scripts.test_capture_drive` - 99 tests passed; regression assertions preserve the existing smoke profiles, scripted steps, and 18-row required matrix.

## 2. Candidate Selection and Evidence Checks

- [x] 2.1 Allow the driver and evidence checker to select `combat-smoke-enemy-hit` as an optional named combat-smoke candidate; verify provider-free tests select it for P1/P4 and retain the existing combat-smoke action sequence.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest scripts.test_capture_drive` - 100 tests passed; provider-free P1/P4 checks select the G3 candidate, confirm the existing smoke inputs, and accept its optional checker key.
- [x] 2.2 Apply the same 13 required checks, including `hp_delta_snapshot_reconciliation`, to the new candidate without changing the existing 18-row `REQUIRED_KEYS` matrix; verify checker tests assert the full check set and unchanged matrix.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest scripts.test_capture_drive` - 101 tests passed; P1/P4 checks.json tests confirm candidate/base required IDs match (13, all required, including HP reconciliation), the exact 18-row `REQUIRED_KEYS` tuple remains unchanged, and base smoke retains its required checks. `py_compile`, direct ASCII rg, `git diff --check`, protected-file diff, and strict OpenSpec validation passed.
- [x] 2.3 Update Capture Arena instructions with the party-specific seed, sandbox-only fault-injection gate, unset `NEQ_COMBAT_FAULT_POINT`, and the one-shot primary-owned live procedure; verify the documented procedure preserves the provider-backed G3 path and exact-SHA preflight requirement.
  - Evidence: Provider-free documentation assertions passed for P1/P4 seeds and printed start commands, sandbox-only gate, unset fault point, primary-only one-shot G3 acceptance, and exact-SHA/lock preflight. Strict OpenSpec validation, direct ASCII rg, `git diff --check`, and protected-file/AGENTS diff checks passed.

## 3. Live Acceptance and Integration Validation

- [ ] 3.1 After implementation, run the exact-SHA provider-free preflight and, only if it is clean with zero infrastructure failures and matching dependency-lock identity, have the primary perform the single authorized 4-PC provider-backed run; verify all 13 checks and an enemy-phase PC HP change reconciled entirely by successful `normal_commit_hp` evidence, or record NOT EXERCISED/FAIL/BLOCKED without closing either parent task.
- [x] 3.2 Verify the five preflight-profile-bound files remain unchanged and run `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate combat-smoke-enemy-hit-fixture --strict`, `! rg -n '[^\x00-\x7F]' openspec/changes/combat-smoke-enemy-hit-fixture`, and `git diff --check`; record each command's result.
  - Evidence: Primary verified 2026-11-30 at the merged head: `git diff origin/main --stat -- core main.py utils/action_predictor.py core/generators scripts/live_gate_preflight_profiles.json` empty (five profile-bound files unchanged); strict `openspec validate combat-smoke-enemy-hit-fixture --strict` valid; `! rg -n '[^\\x00-\\x7F]' openspec/changes/combat-smoke-enemy-hit-fixture` clean; `git diff --check origin/main` clean; scripts.test_capture_drive + scripts.test_run_tests 113 OK.
