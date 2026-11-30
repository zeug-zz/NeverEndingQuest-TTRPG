# Tasks

**MUST:** Keep the product-code fix in `utils/scene_follower_state.py`; do not change schemas, party-size gates, consumers, or FR-11 hash-bound files. Keep the existing narrator test quarantined unless the complete-file provider-free and clean-Linux gate below passes.

**SHOULD:** Reuse the existing deterministic follower fixtures and consumer test harnesses; add no live captures or provider dependencies.

## 1. Provider-Free Reproduction and Characterization

- [x] 1.1 Add `scripts/test_scene_follower_recursion.py::TestFollowerRecursionRepro` with real-helper tests for an identity/source record with `visible_in_strip: true` and no lifecycle/disposition, plus an identity-only record with those optional fields absent. Run `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_scene_follower_recursion.TestFollowerRecursionRepro` against the unchanged helper and confirm the targeted cases reproduce `RecursionError` at the cycle described in design.md.
  - Evidence: Against unchanged helper, the command ran 2 tests and failed with 2 `RecursionError: maximum recursion depth exceeded` errors; the repeated stack alternates `follower_is_scene_present` at `utils/scene_follower_state.py:301` and `follower_visible_in_strip` at `:249`. Full output: `tmp/scene-follower-recursion-fix/repro-before-fix.log`.
- [x] 1.2 In the same standalone suite, add `TestFollowerCharacterization` for current non-recursing outputs: `lifecycle_state: "present"` (present, not strip-visible), `disposition: "guarded_guide"` (present and strip-visible), and a cleanup state with explicit strip visibility (absent and not strip-visible). Verify the baseline with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_scene_follower_recursion.TestFollowerCharacterization`; these characterization tests must pass before the fix.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_scene_follower_recursion.TestFollowerCharacterization` passed 3 tests before the product fix.

## 2. Utility Fix

- [x] 2.1 Break the cycle in `utils/scene_follower_state.py` using one non-recursive field-based decision path, preserving the spec'd visibility and cleanup precedence. Register the standalone suite in `scripts/test_manifest.json` as core, provider-free, and not config-dependent. Verify with `PYTHONPATH=. .venv/bin/python -m py_compile utils/scene_follower_state.py` and `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_scene_follower_recursion scripts.test_narrator_location_exclusivity_guards.TestSceneFollowerStateModule.test_normalize_scene_follower_record_preserves_source_identity`.
  - Evidence: `py_compile` passed; focused unittest command passed 6 tests, including both repro cases, three pre-fix characterizations, and source-identity regression.

## 3. Consumer and Party-Shape Regressions

- [x] 3.1 Extend provider-free consumer tests for equivalent 1-PC and 4-PC parties, covering the web strip emission path and present-follower projections in the authoritative state packet and DM Note. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_scene_follower_transition_sync scripts.test_mechanical_followthrough_hardening.TestSceneFollowerStripEmission`; assertions must show identical follower inclusion for the same record and current location.
  - Evidence: The required command passed 20 tests; the added 1-PC/4-PC cases asserted identical follower inclusion in strip hostiles, authoritative packet `scene_followers`, and DM Note follower lines.

## 4. Quarantine Gate

- [x] 4.1 In a clean Linux CI checkout, run the complete `scripts/test_narrator_location_exclusivity_guards.py` file with provider calls blocked and its required test fixtures available. Remove its quarantine entry only if every test passes without provider or config/data dependency; otherwise leave it quarantined and report the failures or dependencies. Verify the full-file result with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_location_exclusivity_guards` and confirm the manifest tier agrees with the evidence. The baseline had 6 `ModuleNotFoundError: config` errors in addition to the target recursion error; retain quarantine while `needs_config: true`.
  - Evidence: Network-operation-blocked full-file runs passed all 44 tests with the existing `config.py` and with a fresh `config_template.py` copy. With config import blocked, 44 tests ran and 6 failed with `ModuleNotFoundError: config`; no recursion remained. The stricter core-chat tripwire also blocks `httpx.Client` construction at runtime import, causing 6 errors at `core/combat/combat_manager.py:413` without any network request. This is a macOS worktree, not Linux CI, and the clean-config dependency fails the gate; kept `tier: quarantine`, `needs_config: true`, cleared the false-positive `together` provider marker, and updated the reason to name the config dependency.

## 5. Integration Verification

- [x] 5.1 Run the focused helper and consumer regression commands from tasks 2.1 and 3.1, `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate scene-follower-recursion-fix --strict`, `python3 scripts/check_ascii_compliance.py --summary-only`, and `git diff --check`. Verify no live capture was run and `git diff --exit-code -- core/ai/action_handler.py core/combat/combat_manager.py core/generators/module_stitcher.py main.py utils/action_predictor.py` succeeds.
  - Evidence: Helper regression passed 6 tests; consumer regressions passed 20; `scripts.test_run_tests` passed 12. Strict OpenSpec validation, py_compile, direct ASCII rg, `git diff --check`, `git diff --cached --check`, and the five-file FR-11 diff check passed. Core listing selected the new core suite with `selected=396`, `not_selected=89`, `not_run=0`, and no unclassified files (the new test file remains staged solely so the manifest validator accepts it; no commit was made). No live capture was run.
