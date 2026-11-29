# Test runner CI tier baseline

- Baseline SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
- Candidate inventory: 476 tracked tests; the pre-existing untracked `scripts/test_overseer_watcher.py` was excluded and not run. Its companion `scripts/run_overseer_watcher.py` was also left untouched.
- Inventory evidence is retained at `tmp/test-runs/fr10-baseline-1/inventory.json`; source input and disposable harness are under `tmp/test-runs-tools/`.
- Static inventory: 440 unittest modules, 36 plain scripts, 61 tripwire-marked, 165 provider/network-marker hits, 0 browser-marker hits, and 95 tests whose direct or transitive import scan needs config.py.

## Worktree preparation

Both runs used disposable worktrees pinned to the baseline SHA rather than the owner's populated checkout. The test suite contains tests that create, delete, and rewrite untracked runtime/tmp evidence; disposable worktrees kept those side effects away from the owner's checkout.

- Clean worktree: `/private/tmp/r10c`; its own `.venv` was present, but `config.py`, `tmp/`, and Capture_Arena runtime areas were absent at start. No real config or provider key was copied.
- Populated worktree: `/private/tmp/r10p`; its own `.venv` was present, `tmp/` was created, and `config.py` was copied from tracked `config_template.py` (not from the owner's config). Provider keys were absent.
- Each suite file ran in a separate process, with `--jobs 1`. The harness child environment was allowlisted and the summary records `provider_secrets_absent: true` for both runs.
- Important clean-run side effect: `scripts/test_install_root_web_boundary.py::InstallRootEntrypointTests.test_run_web_child_preserves_pythonpath_and_imports_utils` calls `run_web.main()` without an existing config. At the baseline SHA, `run_web.main()` copies `config_template.py` to the worktree root before reaching interactive input. The final clean summary consequently reports `config_py_exists: true`; later files shared that mutated worktree. The generated file is template-derived and contains no owner credentials.

## Reproduce

To reproduce the setup from the repository root, create detached worktrees at the baseline SHA. Each worktree venv uses the main checkout's installed packages through `neq.pth`; the populated worktree additionally needs a `tmp/` directory and a template-derived `config.py`.

```sh
git worktree add --detach /private/tmp/r10c ce6fdccde2b5df38cfef94a85e4a1c4d04518189
git worktree add --detach /private/tmp/r10p ce6fdccde2b5df38cfef94a85e4a1c4d04518189
.venv/bin/python -m venv /private/tmp/r10c/.venv
printf '%s\n' '/Users/zeug/Projects/NeverEndingQuest/.venv/lib/python3.13/site-packages' > /private/tmp/r10c/.venv/lib/python3.13/site-packages/neq.pth
.venv/bin/python -m venv /private/tmp/r10p/.venv
printf '%s\n' '/Users/zeug/Projects/NeverEndingQuest/.venv/lib/python3.13/site-packages' > /private/tmp/r10p/.venv/lib/python3.13/site-packages/neq.pth
mkdir -p /private/tmp/r10p/tmp
cp /private/tmp/r10p/config_template.py /private/tmp/r10p/config.py
python3 tmp/test-runs-tools/inventory.py --repo /private/tmp/r10c --out tmp/test-runs-tools/inventory.json
cp tmp/test-runs-tools/inventory.json tmp/test-runs/fr10-baseline-1/inventory.json
```

Per-worktree one-command baseline invocations. Unittest entries use `python -m unittest scripts.<module>`; plain scripts use direct file invocation. Both invocations used `--jobs 1 --timeout 300`. The summaries record per-file durations but do not include the selected timeout value.

```sh
python3 tmp/test-runs-tools/baseline.py --repo /private/tmp/r10c --sha ce6fdccde2b5df38cfef94a85e4a1c4d04518189 --out tmp/test-runs/fr10-baseline-1/clean --jobs 1 --timeout 300
python3 tmp/test-runs-tools/baseline.py --repo /private/tmp/r10p --sha ce6fdccde2b5df38cfef94a85e4a1c4d04518189 --out tmp/test-runs/fr10-baseline-1/populated --jobs 1 --timeout 300
```

The populated harness replay copied the original `results.jsonl` and regenerated the report from those cached outcomes; it matched the original totals but did not re-execute test files. Manifest/report generation used:

```sh
mkdir -p tmp/test-runs/fr10-baseline-1/populated-replay
cp tmp/test-runs/fr10-baseline-1/populated/results.jsonl tmp/test-runs/fr10-baseline-1/populated-replay/results.jsonl
python3 tmp/test-runs-tools/baseline.py --repo /private/tmp/r10p --sha ce6fdccde2b5df38cfef94a85e4a1c4d04518189 --out tmp/test-runs/fr10-baseline-1/populated-replay --jobs 1 --timeout 300
python3 tmp/test-runs-tools/make_manifest.py
```

## Baseline totals

| Worktree | Pass | Fail | Error | Timeout | Skip | No collect | Selected | Wall time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| clean | 392 | 77 | 7 | 0 | 0 | 0 | 476 | 383.820s |
| populated | 400 | 70 | 6 | 0 | 0 | 0 | 476 | 381.986s |

- 76 files were non-pass in both worktrees (70 fail and 6 error in each).
- 8 files were non-pass only in clean; 0 were non-pass only in populated.
- 392 files passed in both.
- Clean-run caveat: `clean/results.jsonl` is path-ordered with `--jobs 1`. The seven other clean-only failures are at rows 68, 79, 85, 99, 111, 119, and 125, all before `scripts/test_install_root_web_boundary.py` at row 139. That eighth clean-only failure is the test that copies `config_template.py` to `config.py` and then fails while reaching interactive input instead of the expected child launch. Thus no other clean-only failure ran after the side effect, but the eighth failure is not independent of it; subsequent clean-run files ran with the template-derived config present.
- Longest duration among files passing in both: `scripts/test_n3_start_game_offline_proof.py` at 44.281s. Only this pass-in-both file meets the `>= 15s` slow threshold.

## Tier counts

- core: 391
- slow: 1
- manual: 0
- quarantine: 84

## Core-tier verification in a CI-like checkout

The follow-up candidate-tree checks used a fresh clean worktree at `b6fc41447fc90b55700edfdfa1b539cfd2dc1d25`, with provider keys absent and the Python environment available. The first run started without `tmp/` or `config.py`; the second copied only the tracked, credential-free `config_template.py` to `config.py`, matching the proposed CI setup.

| Checkout setup | Pass | Fail | Error | Report |
| --- | ---: | ---: | ---: | --- |
| No `tmp/` or `config.py` | 360 | 29 | 3 | `/private/tmp/r10c/tmp/test-runs/fr10-core-clean/report.json` |
| Template-derived `config.py` | 391 | 1 | 0 | `/private/tmp/r10c/tmp/test-runs/fr10-core-clean-cfg/report.json` |

The first run's 360 pass total includes three files with skipped unittest cases. The missing-config import errors are recorded in the report; other failures include four `test_live_gate_preflight_profiles.py` assertions, the Mapping Pilot diff-boundary assertion, failures in mechanical-followthrough and safe-slug reporting, and missing `core.generators.module_stitcher` attributes in the campaign and registry adaptation tests. With the template-derived config, the other reported failures cleared; `scripts/test_mapping_pilot_boundaries.py` remained the sole failure because it compares the branch diff against the Mapping Pilot allowlist.

The Mapping Pilot boundary test passes at the baseline SHA only because that checkout has no branch diff. In the CI-like candidate checkout it deterministically failed on out-of-allowlist changes, so it is quarantined with the observation SHA above rather than treated as a stable core test.

## Manual-tier stop point

No provider-key-, external-network-, browser-, or live-window-only pass requirement was identified, so the manual tier is empty. The static inventory has zero browser markers; provider/network marker hits are not treated as proof of external-resource dependence. The direct network call sites found in test sources are guarded/tripwire targets or local/in-process test fixtures. The failed baseline outputs did not show a test failing solely because a provider key or live service was absent. No secret-dependent test was silently assigned.

## Non-pass files and one-line causes

The list below includes every non-pass candidate. Statuses are recorded as `[clean, populated]`; the cause text is also used as the quarantine reason.

### Missing local data or fixtures (12)

- `scripts/test_accurate_ingest_numillian_benchmark.py` [fail, fail]: The replacement-proof workspace lacks builder_blueprint.json.
- `scripts/test_archive_zip_helper.py` [error, error]: Without party_tracker.json, archive naming falls back to archive_unknown and breaks the expected filename.
- `scripts/test_capture_drive.py` [fail, fail]: The Capture_Arena runtime file modules/Capture_Arena/areas/CTR001.json is absent.
- `scripts/test_capture_g10.py` [fail, fail]: The Capture_Arena sandbox areas directory is missing.
- `scripts/test_combat_ally_g5a.py` [fail, fail]: The Capture_Arena sandbox areas directory required by the G5A fixture is missing.
- `scripts/test_critical_narrative_evidence.py` [fail, fail]: The narrative evidence fixture cannot resolve its required source_path.
- `scripts/test_expanded_deterministic_guards_contract.py` [fail, fail]: The expected prompt-validator-expanded-deterministic-guards change fixture is absent at the baseline SHA.
- `scripts/test_homebrew_ingest_dev.py` [fail, fail]: The test requires the user-local modules/world_registry.json registry, which is absent.
- `scripts/test_restless_dead_module_semantics.py` [fail, fail]: The required user-local modules/world_registry.json registry is absent.
- `scripts/test_toolkit_adaptation_jeremys_magic_shop.py` [fail, fail]: The local Docs Jeremy's Magic Shop source module is absent at the expected path.
- `scripts/test_toolkit_adaptation_jeremys_upload_path.py` [fail, fail]: The local Docs Jeremy's Magic Shop upload fixture is absent at the expected path.
- `scripts/test_toolkit_homebrew_artifact_manifest.py` [fail, fail]: The artifact fixture lacks source_upload_original_pdf, which the manifest expects to exist.

### Missing project-local tmp evidence paths (3)

- `scripts/test_capture_area_hydration.py` [fail, fail]: Setup cannot create its scratch directory because tmp/n2 is absent.
- `scripts/test_combat_g5_trace.py` [fail, fail]: The required tmp/router-rollout/g5t trace parent directory is missing.
- `scripts/test_mise_en_scene_study3b_isolation.py` [fail, fail]: The required tmp/router-rollout/mapping-pilot Study 3b evidence directory is missing.

### Missing module or incompatible import root (11)

- `scripts/test_analyze_module_spatial_parity.py` [fail, fail]: The test imports scripts.analyze_module_spatial_parity, which is absent from the baseline tree.
- `scripts/test_continuity_cross_ref_enrichment.py` [fail, fail]: The test imports continuity_cross_ref_enrichment as a top-level module, but scripts/ is not on sys.path.
- `scripts/test_homebrew_ingest_media_pipeline.py` [fail, fail]: The test imports homebrew_ingest_dev as a top-level module, but scripts/ is not on sys.path.
- `scripts/test_homebrew_media_final.py` [fail, fail]: The test imports homebrew_media_extract as a top-level module, but scripts/ is not on sys.path.
- `scripts/test_mise_en_scene_authoring.py` [fail, fail]: The test imports mise_en_scene as a top-level module, but the package is under scripts/ and scripts/ is not on sys.path.
- `scripts/test_mise_en_scene_evaluation.py` [fail, fail]: The test imports mise_en_scene as a top-level module, but the package is under scripts/ and scripts/ is not on sys.path.
- `scripts/test_mise_en_scene_llm_staging.py` [fail, fail]: The test imports mise_en_scene as a top-level module, but the package is under scripts/ and scripts/ is not on sys.path.
- `scripts/test_mise_en_scene_llm_staging_study2.py` [fail, fail]: The test imports mise_en_scene as a top-level module, but the package is under scripts/ and scripts/ is not on sys.path.
- `scripts/test_mise_en_scene_projection.py` [fail, fail]: The test imports mise_en_scene as a top-level module, but the package is under scripts/ and scripts/ is not on sys.path.
- `scripts/test_module_ingest_watch.py` [fail, fail]: The test imports homebrew_preflight as a top-level module, but scripts/ is not on sys.path.
- `scripts/test_web_connect_nonblocking_version_check.py` [fail, fail]: The test imports homebrew_preflight as a top-level module, but scripts/ is not on sys.path.

### Config-dependent clean-checkout behavior (8)

- `scripts/test_character_update_model_params.py` [fail, fail]: The isolated model-parameter import context cannot resolve the config module.
- `scripts/test_combat_latency_hot_path.py` [fail, pass] [clean only]: The clean worktree has no config module when this test imports its provider-free contracts.
- `scripts/test_combat_retry_stage.py` [fail, pass] [clean only]: The clean worktree has no config module when this test imports its retry-stage contracts.
- `scripts/test_combat_surrender_exit_flow.py` [fail, pass] [clean only]: The clean worktree has no config module when this test imports its surrender-flow contracts.
- `scripts/test_combat_validation_stage.py` [fail, pass] [clean only]: The clean worktree has no config module when this test imports its validation-stage contracts.
- `scripts/test_gpt56_luna_direct_openai_contract.py` [fail, pass] [clean only]: The clean worktree has no config module when the direct-OpenAI contract imports its owners.
- `scripts/test_homebrew_materialize_monsters.py` [error, pass] [clean only]: The clean worktree has no config module when the materialization test imports its owners.
- `scripts/test_install_root_web_boundary.py` [fail, pass] [clean only]: The clean run enters run_web.py first-run setup, copies config_template.py, then reaches interactive input instead of the expected child launch.

### Import-order or isolation dependency (1)

- `scripts/test_duplicate_return_narration_fix.py` [fail, pass] [clean only]: The test patches web.routes.tabletop_party_routes before importing it; the clean process lacks the preloaded attribute.

### Missing or invalid preflight evidence (4)

- `scripts/test_live_gate_preflight.py` [fail, fail]: The test receives driver_stop_policy.status=MISSING instead of PASS, with two related evidence errors.
- `scripts/test_mise_en_scene_study3b_parity.py` [fail, fail]: Prior-study baseline metadata cannot be read because the required evidence is absent.
- `scripts/test_mise_en_scene_study3b_preflight.py` [fail, fail]: Study 3b preflight raises PRIOR_STUDY_BASELINE_UNAVAILABLE for missing baseline evidence.
- `scripts/test_mise_en_scene_study3b_runner.py` [fail, fail]: The Study 3b ledger cannot initialize because historical rate evidence is invalid.

### Source or structural contract mismatch (15)

- `scripts/test_character_creation_main_adapter.py` [error, error]: main.py lacks handle_character_creation_response, required by the adapter contract.
- `scripts/test_character_creation_shared_contract.py` [error, error]: The expected handle_character_creation_response signature marker is absent from main.py.
- `scripts/test_character_sheet_edit.py` [fail, fail]: The inspected character-sheet section has no Download PDF button.
- `scripts/test_homebrewery_style_definitions.py` [fail, fail]: Generated Homebrewery style output omits the expected {{pageNumber,auto}} layout token.
- `scripts/test_narrator_prompt_validation_refactor.py` [fail, fail]: Prompt-validation tests expect the old _sanitize_narrator_payload signature, which is absent.
- `scripts/test_scene_entity_contract.py` [fail, fail]: The expected scene success log is not emitted or found.
- `scripts/test_startup_creation_adapter.py` [error, error]: Startup tracker updates do not use the asserted atomic JSON writer.
- `scripts/test_streaming_ux_stabilization.py` [fail, fail]: The streaming UX source lacks the maxPending queue cap expected by the contract.
- `scripts/test_structural_blocker_routing.py` [fail, fail]: The packet-builder source lacks the monster_closure_unresolved blocker route.
- `scripts/test_supernatural_state_layer.py` [fail, fail]: The rendered supernatural-state template lacks data.creatureTypes.
- `scripts/test_toolkit_homebrew_cleanup.py` [fail, fail]: The cleanup path raises NameError because shutil is not imported.
- `scripts/test_toolkit_homebrew_gui_unified_flow.py` [fail, fail]: The GUI flow does not call _invoke_final_editor_or_fallback inside the accepted branch.
- `scripts/test_toolkit_mmg_authority_contract.py` [fail, fail]: The MMG authority contract assertion for its required binding is false.
- `scripts/test_toolkit_module_build_publication_parity.py` [fail, fail]: The publication-parity test expects return build_result, but the baseline source takes a fallback branch.
- `scripts/test_toolkit_text_description_publication.py` [fail, fail]: The text-description publication boundary still references toolkit_homebrew_packet_builder.

### Runtime assertion or API behavior mismatch (25)

- `scripts/test_authoritative_state_packet_foundation.py` [fail, fail]: State-packet capture returns 0 where the test expects both party and NPC lists (2).
- `scripts/test_authoritative_transition_inventory_runtime_reset.py` [fail, fail]: Fresh-module NIG04-to-NIG05 transition validation returns false.
- `scripts/test_combat_compression_params.py` [fail, fail]: The compression contract expects openrouter, while the baseline route resolves to openai.
- `scripts/test_hidden_npc_validation_context.py` [fail, fail]: The validation context emits NONE instead of Father Aldric for the current NIG04 location.
- `scripts/test_llm_router_remaining_callsite_contracts.py` [fail, fail]: The remaining-callsite contract expects openai while the baseline route resolves to openrouter.
- `scripts/test_mise_en_scene_llm_staging_study3.py` [fail, fail]: The fresh guarded Study 3 subprocess is rejected with SizingBlocked.
- `scripts/test_monster_reference_integrity.py` [fail, fail]: Monster-reference apostrophe normalization does not match the expected canonical form.
- `scripts/test_narrator_location_exclusivity_guards.py` [fail, fail]: Narrator location-exclusivity processing recurses until RecursionError.
- `scripts/test_npc_arrival_state_sync.py` [fail, fail]: Module-known NPC recruitment is rejected as absent from the party tracker.
- `scripts/test_packet_builder_blueprint_handoff.py` [fail, fail]: The packet handoff produces blueprint_required_not_ready instead of the expected ready handoff.
- `scripts/test_pc_image_create_mvp.py` [fail, fail]: The mocked promotion-apply API returns HTTP 500 where the test expects 200.
- `scripts/test_player_access.py` [fail, fail]: The provider-free player-access contract returns 403 where the test expects 200.
- `scripts/test_player_capabilities.py` [fail, fail]: The player-capabilities endpoint returns 503 where the test expects 200.
- `scripts/test_player_origin_binding.py` [fail, fail]: The player origin-binding request returns 503 where the test expects 200.
- `scripts/test_player_route_inventory.py` [fail, fail]: The player route-inventory request returns 503 where the test expects 200.
- `scripts/test_rest_action.py` [error, error]: All nine rest-action fuzzy character-name matching cases fail to resolve the expected character.
- `scripts/test_runtime_playable_state_recovery.py` [fail, fail]: State recovery returns a populated default-state object where the test expects an empty object.
- `scripts/test_toolkit_adaptation_semantic_failure_runtime.py` [fail, fail]: The semantic-failure runtime records 0 failed attempts where the test expects 1.
- `scripts/test_toolkit_homebrew_corpus_quality_gate.py` [fail, fail]: The Homebrew corpus quality gate returns failed for its baseline fixture.
- `scripts/test_toolkit_homebrew_md_upload_routes.py` [fail, fail]: All thirteen Markdown-upload route cases fail their expected route contract.
- `scripts/test_toolkit_homebrew_retry_from_packet.py` [fail, fail]: The retry-from-packet API returns 409 where the test expects 200.
- `scripts/test_toolkit_text_description_enabled_failure_guards.py` [fail, fail]: The failure guard returns adaptation_build_result_stale instead of text_description_publication_finisher_unavailable.
- `scripts/test_toolkit_text_description_socketio_path.py` [fail, fail]: The Socket.IO path emits 0 completions where exactly one is expected.
- `scripts/test_validation_payload_hygiene.py` [fail, fail]: The validation prompt is 26646 characters, exceeding the 20000-character budget.
- `scripts/test_validator_authority_deconfliction_contract.py` [fail, fail]: The validator authority assertion is false and three related fixture cases error.

### Local integration setup/output mismatch (2)

- `scripts/test_git_update_workflow_ready.py` [fail, fail]: The local bare-Git smoke setup fails while pushing HEAD:main; no external provider failure is shown.
- `scripts/test_step_2_1_trigger_integration.py` [error, error]: The Step 2.1 integration does not create an archive ZIP in modules/TestModule/saved_games.

### Path-confinement guard failure (1)

- `scripts/test_mise_en_scene_study3b_path_confinement.py` [fail, fail]: The path-confinement guard detects scandir escaping the granted roots.

### Dependency API mismatch (1)

- `scripts/test_npc_move_lookup_fallback.py` [fail, fail]: The OpenAI test stub/package does not expose APITimeoutError required by the test import.

### Test tripwire or isolation failure (1)

- `scripts/test_task_policy_sampling.py` [fail, fail]: The process tripwire blocks llm_usage_tracker telemetry writing outside the approved tmp root.

## Task verification notes

- Task 1.1 inventory evidence covers the exact 476-file tracked candidate set at the baseline SHA; the untracked watcher test remains excluded.
- Task 1.1 remains unchecked because the inventory is also retained as the harness input at `tmp/test-runs-tools/inventory.json`, outside the task's required `tmp/test-runs/<run-id>/`-only location.
- Task 2.1 is checked: the populated disposable worktree run records all 476 outcomes with provider secrets absent; the cached harness replay regenerated matching totals (400 pass, 70 fail, 6 error). The replay verified report aggregation, not a second execution of the 476 files.
- Task 2.2 records the required clean-start run and exact outcomes, but its skip acceptance is not met: the clean summary has 0 skips, and several missing-data/tmp cases fail or error instead of skipping with a named missing path. It also becomes config-populated mid-run as described above. Leave Task 2.2 unchecked for planner review.
- Task 3.1 is checked after the exact candidate-tree set and quarantine-metadata verification passed.
- At the recorded baseline, quarantine uses any non-pass outcome in either populated or clean run; those entries record the baseline SHA and owner `repo-owner`. `clean_only` is true only for the eight clean-only entries. The deterministic CI-context exception for `scripts/test_mapping_pilot_boundaries.py` records its separate observation SHA in the section above.

## Retained evidence

- `tmp/test-runs-tools/inventory.json` and `tmp/test-runs/fr10-baseline-1/inventory.json`.
- `tmp/test-runs/fr10-baseline-1/clean/results.jsonl`, `tmp/test-runs/fr10-baseline-1/clean/summary.json`.
- `tmp/test-runs/fr10-baseline-1/populated/results.jsonl`, `tmp/test-runs/fr10-baseline-1/populated/summary.json`.

## Final verification at 7b3727bb7b67ad8de4b9282d56082df36d3904b8

Primary-run evidence was read from `/private/tmp/r10c/tmp/test-runs/fr10-final-core/report.json`, `/private/tmp/r10p/tmp/test-runs/fr10-final-all/report.json`, and the logs `tmp/test-runs/fr10-final-core.log` and `tmp/test-runs/fr10-final-all.log`. Both reports identify source SHA `7b3727bb7b67ad8de4b9282d56082df36d3904b8`; both worktrees had their own `.venv`, no initial `tmp/` directory, and a `config.py` copied from `config_template.py`.

### Core tier

In fresh worktree `/private/tmp/r10c`, the command `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier core --jobs 1 --timeout 300 --run-id fr10-final-core` exited 0. Totals were 391 pass, 0 fail, 0 error, 0 timeout, and 86 not selected; wall time was 257.538 seconds. The report recorded `provider_calls: 0` and `provider_call_detection: env-keys-absent-and-tripwire-output-markers:core-chat-tripwire,provider-boundary-accessed`.

### All tiers

In fresh worktree `/private/tmp/r10p`, the command `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier all --jobs 1 --timeout 300 --run-id fr10-final-all` exited 1, as expected when quarantined failures remain visible. Totals were 401 pass, 70 fail, 6 error, and 0 timeout across 477 files; wall time was 396.502 seconds. The report recorded `provider_calls: 1` and the same `provider_call_detection` value as the core report.

### Comparison with the populated baseline

The populated baseline recorded 400 pass, 70 fail, and 6 error across 476 files. The final candidate has 477 files, including the added passing `scripts/test_run_tests.py`. The 6-error file sets are identical, but the failure sets are not: `scripts/test_git_update_workflow_ready.py` failed only in the baseline and passed in the final run; `scripts/test_mapping_pilot_boundaries.py` passed in the baseline and failed in the final all-tier report.

The final all-tier report records `scripts/test_mapping_pilot_boundaries.py` as `fail` (exit code 1, `skip_count: 0`), with `test_production_boundary_diff` failing on out-of-allowlist changes including `.github/workflows/python-tests.yml`, `.gitignore`, `AGENTS.md`, and test-runner OpenSpec files. Thus this report does not support the expected detached-worktree merge-base skip: the test reached its diff assertion. The earlier branch core report also recorded this test failing. Do not describe the final all-tier result as a pass or skip.

One-command all-tier reproduction:

```sh
PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier all --jobs 1 --timeout 300 --run-id fr10-final-all
```

## CI portability follow-up at 619e71928c0a7f81ddba0f0375be3f949bde9234

The Python core CI review identified path-sensitive scratch directories, an
optional dependency, a shallow-checkout dependency, and an incidental logger
write outside the Mapping Pilot seed test's tripwire-approved scratch root.
Socket-path-sensitive tests now select project `tmp/` only when their longest
expected Unix socket path is below the production 104-byte limit, otherwise
using a private short temporary directory. The Mapping Pilot test confines its
incidental log output to its scratch root without changing seed assertions, and
CI fetches full history for its historical `git show` lookup. The test requiring
`mitmproxy` moved from core to quarantine; after adding the four FR-16 test
files, the current manifest has 392 core, 1 slow, 0 manual, and 88 quarantine
entries (481 total), so 89 files are not selected by a core-only run.
