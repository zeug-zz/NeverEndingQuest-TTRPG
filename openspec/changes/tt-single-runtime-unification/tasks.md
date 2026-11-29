# Tasks

## 1. Owner Approval and Pre-Edit Baselines

- [x] 1.1 Record owner approval for the legacy-false policy (ignore `MULTIPLAYER_MODE=False`, warn once at startup), the site-by-site disposition of ADR-0032 party-size gates, acceptance in principle of the intentional flag-false prompt-byte change for both 1-PC and 4-PC parties after baseline review, confirmation that default flag-true outputs remain byte-identical at both sizes, and the two-run live minimum (`combat-smoke` at 1-PC and 4-PC with the legacy flag false). Verify by recording the ruling in the change artifacts.

  Evidence: ruling `neq-w1-fr16-decisions-20261129` — (1) approved one compatibility read at startup; explicit `MULTIPLAYER_MODE=False` logs one warning per process and has no runtime effect; remove the key from `config_template.py`; (2) all five ADR-0032 Deferred Cleanup Inventory gates are RETIRED, as is `core/combat/multi_pc/sync.py:35-47`: make action ownership correct for any party size; include and deduplicate roster PCs; use the canonical PC abstraction for every non-empty party; make the multi-PC compressor handle a 1-PC party with no second compressor path by party size; tag `active_pc` for histories at every party size; backfill missing roster PCs at any party size. Retain only the six-PC cap, empty-party rejection, and roster DM-note / compact group prompt layouts where they change formatting only; if retirement provably breaks behavior, stop at that site and pause for the owner because retaining an inventory gate would amend ADR-0032. (3) approved in principle the flag-false prompt move to the compressed asset at both sizes, with flag-true output byte-identical at both sizes; final acceptance follows the Overseer review of pre/post baselines in the PR. (4) approved and authorized two `combat-smoke` captures (1-PC and 4-PC, flag false) via `neq-capture-arena`, one run each at the exact PR head after clean exact-SHA provider-free preflight and during the calm window; the primary orchestrator runs and reports them in the PR. (5) this PR is core-only; `web/web_interface.py` and the five templates remain N-owned while N3 is in progress and move to a coordinated follow-up PR after N3 completes or N releases them.
- [x] 1.2 Before any product-code edit, run `PYTHONPATH=. .venv/bin/python scripts/test_combat_bootstrap.py` and `PYTHONPATH=. .venv/bin/python scripts/test_combat_decomposition_contract.py`; use `scripts/capture_single_runtime_prompt_baseline.py` with injected `build_fresh_combat_history` dependencies for both legacy flag values and both 1-PC/4-PC starts. Preserve the JSON report under `tmp/router-rollout/fr16/<baseline-id>/`; verify the two existing suites pass and the report records source prompt paths, placeholder presence/no-op substitution status, system-prompt and ordered-message-list hashes/byte lengths, and reviewed context-prompt hashes. The pre-edit baseline must show both false-flag sizes selecting `combat_sim_prompt.txt` and both true-flag sizes selecting the compressed asset.

  Evidence: `scripts/capture_single_runtime_prompt_baseline.py` captured source SHA `b9219fdf1d83681f4be44ba713856d3ee28e02a3` in `tmp/router-rollout/fr16/baseline-pre-edit/prompt_baseline.json`; both false-flag sizes select the 74,726-byte standard asset and both true-flag sizes select the 36,270-byte compressed asset, which contains no `[PC_LIST]` token. `scripts/test_combat_bootstrap.py` passed 30 tests, `scripts/test_combat_decomposition_contract.py` passed 9 tests, and `scripts/test_capture_single_runtime_prompt_baseline.py` passed 3 tests.

## 2. Core Runtime and Party Roster Unification

- [x] 2.1 Remove runtime-mode selection from the combat manager/bootstrap, character-access abstraction, conversation compression dispatch, monster hydration, and `config_template.py`; add provider-free coverage in `scripts/test_single_tabletop_runtime_compatibility.py` proving legacy `False` is ignored with one warning, `True` does not warn, and a missing legacy key is harmless. Verify with `PYTHONPATH=. .venv/bin/python scripts/test_combat_bootstrap.py`, `PYTHONPATH=. .venv/bin/python scripts/test_combat_manager_decomposition_contract.py`, and `PYTHONPATH=. .venv/bin/python scripts/test_single_tabletop_runtime_compatibility.py`.

  Evidence: commit e7ef6d13; `utils/legacy_config_compat.py` is the sole non-web runtime read (warn once) called from `main.py`; combat bootstrap 31 tests, manager decomposition 36, compatibility 9.
- [x] 2.2 Apply the party-size inventory decisions: allow one-PC roster iteration and missing-PC backfill, preserve PC/NPC identity and deduplication, retain only the documented semantic multi-PC guards/formatters and the existing six-PC cap, and use authored-only monster hydration regardless of the legacy flag. Update the associated behavioral/source-contract tests. Verify with `PYTHONPATH=. .venv/bin/python scripts/c5_regression_combat.py`, `PYTHONPATH=. .venv/bin/python scripts/test_module_authorized_monster_hydration.py`, and `PYTHONPATH=. .venv/bin/python scripts/step_5_3_smoke_validation.py`.

  Evidence: commit ce00c9b8; five ADR-0032 inventory gates plus `sync.py` retired; new `scripts/test_single_runtime_party_size_gates.py` (8 tests, 1-PC and 4-PC); C5 60, hydration 19, validation-loop 6; tripwire regression found and fixed by moving identity normalization to `utils/character_identity.py` (no provider import).
- [x] 2.3 Update fresh-combat prompt selection and provider-free golden tests so both 1-PC and 4-PC cases pin the compressed tabletop asset after unification. Verify that flag-true first-system-message and ordered-message-list bytes remain identical before/after for each size (the default-install regression proof), and record that flag-false selection changes from standard to compressed at both sizes. PC identity must remain available through context/roster messages, not `[PC_LIST]` prompt substitution; preserve phase control and reviewed context-prompt bytes. Verify with `PYTHONPATH=. .venv/bin/python scripts/test_combat_bootstrap.py` and `PYTHONPATH=. .venv/bin/python scripts/test_combat_decomposition_contract.py`; compare post-change outputs with Task 1.2.

  Evidence: commit 3f3bebc8; pre vs post prompt baseline comparison (`tmp/router-rollout/fr16/baseline-pre-edit` and `baseline-post-edit`): flag-true 1-PC and 4-PC IDENTICAL (first system message b31ad696 / 36,270 bytes; ordered list 9561c204 / 38,110 bytes), flag-false both sizes moved from 148d4211 / 74,726 to the compressed asset; no prompt asset or `[PC_LIST]` code changed; bootstrap 32 tests, decomposition 9, comparison 3.

## 4. Integrated Verification and Primary Live Gate

- [ ] 4.1 Run the integrated focused provider-free suite after core and web work; verify every command passes, the final runtime search has no flag-based gate in non-web runtime files; web files are the documented follow-up exceptions; and retained party-size checks match the design inventory.

  ```sh
  PYTHONPATH=. .venv/bin/python scripts/test_combat_bootstrap.py
  PYTHONPATH=. .venv/bin/python scripts/test_combat_decomposition_contract.py
  PYTHONPATH=. .venv/bin/python scripts/test_combat_manager_decomposition_contract.py
  PYTHONPATH=. .venv/bin/python scripts/c5_regression_combat.py
  PYTHONPATH=. .venv/bin/python scripts/test_module_authorized_monster_hydration.py
  PYTHONPATH=. .venv/bin/python scripts/test_character_sheet_edit.py
  PYTHONPATH=. .venv/bin/python scripts/test_validation_loop_clarity.py
  PYTHONPATH=. .venv/bin/python scripts/test_git_install_runtime_cleanliness.py
  PYTHONPATH=. .venv/bin/python scripts/test_git_update_workflow_ready.py
  PYTHONPATH=. .venv/bin/python scripts/test_capture_drive.py
  PYTHONPATH=. .venv/bin/python scripts/test_n3_start_game_offline_proof.py
  python3 scripts/check_ascii_compliance.py --summary-only
  OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate tt-single-runtime-unification --strict
  ```

  Also run `.venv/bin/python -m py_compile` with every changed Python source path; verify all touched Python files compile.
- [ ] 4.2 The ruling `neq-w1-fr16-decisions-20261129` authorizes the two live captures. After focused tests pass, the primary orchestrator obtains a provider-free preflight at the exact candidate SHA with zero provider requests and zero infrastructure failures, waits for the calm window, and runs the approved 1-PC and 4-PC `combat-smoke` captures with the legacy flag false through `neq-capture-arena` (one run each). Preserve the complete per-run evidence bundle and primary PASS/FAIL/BLOCKED ruling under `tmp/router-rollout/<gate>/<run-id>/`; verify expected roster, active-PC identity, deterministic state/phase assertions, prompt identity, clean teardown, and no missing evidence. A FAIL or BLOCKED verdict stops the change and keeps FR-12 baseline capture and worktree R closed.

## 5. Follow-up PR (NOT part of this PR)

- [ ] 5.1 Before editing host web, confirm N2 is merged into the FR-16 base and obtain explicit coordination/release from the N owner; then remove the config-backed template context, make tabletop CSS/JavaScript/edit controls available without the flag, and retain only the multi-tab and one-PC-recovery UI conditions. Update the web recovery contract tests in the same task. Verify the handoff against `git worktree list` and run `PYTHONPATH=. .venv/bin/python scripts/test_character_sheet_edit.py`.

## Workflow Follow-Up

- Do not begin FR-12 baseline capture until FR-16 has independently passed, its required live verdict is PASS, and the change has landed.
- Do not open worktree R until after FR-16 has landed.
- FR-16 is complete only after the coordinated web follow-up PR meets the acceptance criterion "no runtime reference outside the compat read."
- If rollback is required, use the reviewed FR-16-only inverse patch or an owner-approved isolated revert; never reset the worktree or discard unrelated changes.
