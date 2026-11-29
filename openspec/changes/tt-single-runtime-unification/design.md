# Design

## Context

See [proposal.md - Why](proposal.md#why) and the two capability deltas. ADR-0032 is the accepted authority; FR-16 in `plans/v2-fable-review.md` refreshes its dated inventory and requires this work before the FR-12 baseline capture and worktree R (`plans/v2-fable-review.md:400-422`).

The source inventory was re-read on branch `feature/fr16-single-runtime-unification` at `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, matching `origin/main`.

### Runtime flag inventory

The current tracked runtime has **42 textual `MULTIPLAYER_MODE` references across nine files**. The count includes comments and docstrings, not just reads. The only runtime read retained by this change is the one-time startup compatibility read; every other runtime selection read is removed.

| File and current lines | Current role and planned treatment |
|---|---|
| `config_template.py:86` | Remove the default key from the template. |
| `core/ai/action_handler.py:115,1296-1306,1705-1710` | Remove flag-based activation. Retire the `len(party_members) > 1` action-ownership gate; make the ownership check correct for any party size. |
| `core/combat/multi_pc/manager.py:10,24,54-58,347,2402` | Remove flag-based activation and config reads. The tabletop manager is available for every valid party; import-availability handling remains independent of the flag. |
| `core/generators/combat_builder.py:164-165,191-195` | Always use the tabletop authorized-monster hydration path. Missing authored monsters continue to fail closed under `tt-tabletop-monster-resolution-contract`. |
| `main.py:2820-2832,5115-5127` | Remove flag-based compressor dispatch. Use the same multi-PC conversation compressor for one-PC and multi-PC parties; do not select a second compressor path by party size. |
| `main.py:8023-8028,8069-8073` | Remove flag reads from DM-note and active-PC handling. Tag applicable active-PC history unconditionally; group-size differences may affect DM-note or compact prompt formatting only. |
| `utils/compression/multi_pc_conversation_compressor.py:42,584-609` | Remove the config read and `> 1` eligibility gate. The same compressor handles a one-PC party; no alternate compressor is selected by party size. |
| `utils/multi_pc_dm_note.py:45-57` | The flag is mentioned only in the delegated helper's docstring. Update the description; the helper continues to delegate to character-state access. |
| `utils/pc_manager.py:88-174` | Remove the dual-check documentation, cached flag, config import, and party-size gate. Use the canonical abstraction for every non-empty party. |
| `web/web_interface.py:1092-1126` and five templates | These host-web edits are outside this core-only PR. They remain N-owned while N3 is in progress and belong in a coordinated follow-up; they are not accepted as permanent runtime-flag references. |

The indirect combat selection is in `core/combat/bootstrap.py:231-256,422-430`: the injected manager-enabled result currently controls initialization and fresh-history selection, independently of party size. With `MULTIPLAYER_MODE=False`, both fresh 1-PC and 4-PC combats currently select `combat/combat_sim_prompt.txt`; with the shipped-template default `True`, both select `combat/combat_sim_prompt_multipc_compressed.txt`. After unification, both sizes select `prompts/combat/combat_sim_prompt_multipc_compressed.txt` regardless of the legacy flag. The false-flag move uses the compressed asset AS IS; no prompt asset is edited and no `[PC_LIST]` placeholder is added. The placeholder is absent, the existing bootstrap `.replace("[PC_LIST]", ...)` remains an unchanged no-op, and PC identity is supplied through combat context and roster messages.

### Party-size gate inventory and disposition

ADR-0032's Deferred Cleanup Inventory identifies five `len(party_members) > 1` gates to retire. Its line numbers are stale (`adrs/0032-single-tabletop-runtime.md:49-62`); the refreshed sites and replacement semantics are:

| Current gate | Decision |
|---|---|
| `core/ai/action_handler.py:1296-1306` | Retire the size gate and make the ownership check correct for any party size. Remove the separate mode-based manager activation condition. |
| `core/generators/combat_builder.py:343-355` | Retire the size gate; iterate the canonical roster for every party shape and de-duplicate the triggering PC. |
| `utils/pc_manager.py:151-174` | Retire the size gate; use the canonical access abstraction for every non-empty party. |
| `utils/compression/multi_pc_conversation_compressor.py:584-609` | Retire the size-based eligibility gate; the one shared multi-PC compressor must handle a one-PC party. Do not add or preserve a second compressor path selected by party size. |
| `main.py:7317-7326` and `8066-8085` | Retire the size gate for `active_pc` tagging. Tag applicable history entries unconditionally; tagging a one-PC history is acceptable. |
| `core/combat/multi_pc/sync.py:35-47` | Retire the one-PC backfill short-circuit. Normalize and backfill every missing party PC, including the sole PC in a one-PC party, with identity de-duplication. |

Also remove the combat-manager activation reads and every runtime flag read except the single startup compatibility read. Manager initialization, authorized monster hydration, canonical PC access, compressor dispatch, and fresh-combat prompt selection no longer depend on the legacy value.

**Retained (not in the ADR inventory):**

- The hard six-PC state cap.
- Empty-party rejection.
- Roster-oriented DM-note layout and compact group prompt layout only where they change formatting; they must not select a different runtime or prompt path.

No other party-size gate in the ADR-0032 inventory is retained. If retiring any inventory gate provably breaks behavior (a failing one-PC test or a byte diff that cannot be justified), stop at that site and pause for the owner. Retaining that gate would amend ADR-0032 and is not authorized by this change.

The five host-web templates and `web/web_interface.py` are the explicit scope exception for this core-only PR: N owns them while N3 is in progress. A coordinated follow-up must complete the web migration, and FR-16 is not complete until no runtime `MULTIPLAYER_MODE` reference remains outside the compatibility read.

### Tests and documentation inventory

- **Prompt byte baselines:** `scripts/test_combat_decomposition_contract.py:34-83,333-378` freezes static combat-prompt hashes and reviewed 1-PC/4-PC context prompts. The current reviewed `one-pc-pc-phase` user prompt is 1,842 bytes (`74ddf6085ae97c6cdf4db1f6e9c44efbf1215b9f686c8e69f5f5186df55c1abc`); `four-pc-active-rotation` is 1,925 bytes (`d8a918288a02bc0bf0ad438ed6956774cbe54f33bcde658ae6ca46fc98813a6b`); `four-pc-enemy-phase-resume-ledger` is 1,976 bytes (`6b8e0ca216870084f87f23d284142b460bdb5529c871d2f34d9287874538bba4`). These context prompts are existing reviewed baselines and should remain stable unless a documented prompt-contract change requires otherwise.
- **Combat system prompt:** `scripts/test_combat_bootstrap.py:224-235` currently covers compressed-asset selection but has no legacy-false selection cases. PC identity comes from combat context and roster messages. The compressed asset has no `[PC_LIST]` token; baselines record `placeholder_absent`, prompt assets are not edited, and the existing bootstrap replacement remains a no-op. `scripts/test_combat_decomposition_contract.py:34-43` pins all nine static combat prompt assets: the standard asset `combat_sim_prompt.txt` is 74,726 bytes with SHA-256 `148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b`; the compressed asset is 36,270 bytes with SHA-256 `b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e`. The assets themselves are not in scope for editing.
- **Source-contract tests:** `scripts/c5_regression_combat.py:753-765,1098-1115` asserts current multi-PC helper and size gates; `scripts/test_validation_loop_clarity.py:144-175` asserts the legacy DM-note condition; `scripts/test_character_sheet_edit.py:655-689` covers flag-gated one-PC recovery visibility, which belongs to the N-owned web follow-up and is not an additional retained party-size gate. Update assertions to test behavior and the approved retained semantics rather than old source strings.
- **Configuration/capture fixtures:** There are **11 test-only `MULTIPLAYER_MODE` references across 10 script files**: `scripts/live_gate_preflight_sandbox.py:108`; `scripts/n3_start_game_offline_proof.py:1328`; `scripts/test_capture_drive.py:156,299`; `scripts/test_character_sheet_edit.py:672`; `scripts/test_git_install_runtime_cleanliness.py:95`; `scripts/test_git_update_workflow_ready.py:138`; `scripts/test_n3_start_game_offline_proof.py:927`; `scripts/test_player_bundle_scan.py:41`; `scripts/test_scene_follower_transition_sync.py:35`; and `scripts/test_validation_loop_clarity.py:167`. These are fixtures, config-generation assertions, or a player-bundle exclusion marker; do not bulk-delete them. Keep or revise each according to whether it intentionally models a legacy config or asserts removed behavior. `scripts/c5_regression_combat.py` has four additional source assertions for gate names/conditions at lines 755, 765, 1105, and 1112.
- **Authority and planning documents:** `AGENTS.md:9,94`; `openspec/config.yaml:31-34`; ADR-0032 (`adrs/0032-single-tabletop-runtime.md:14-36,49-72`); and `plans/v2-fable-review.md:100,400-422,612-626,635` govern this work. `plans/v2-narrative-overview.md:1026-1027,1070-1072` contains plan-specific no-touch instructions for other work. Existing contracts to preserve or reconcile are `openspec/specs/tt-combat-runtime-prompt-authority/spec.md:6-25`, `tt-combat-roster-coherence/spec.md:7-36`, `tt-tabletop-monster-resolution-contract/spec.md:7-19`, and `tt-combat-single-active-session/spec.md:52-63`. The Capture Arena ownership and preflight contract is `.opencode/skills/neq-capture-arena/SKILL.md:42-54,67-77,81-106,109-151`.
- **Documentation boundary:** these files are inventory and authority references, not implementation edit targets for this planning request. Do not edit an ADR, `AGENTS.md`, plans, main specs, capture skill, or any file outside `openspec/changes/tt-single-runtime-unification/`.

## Goals / Non-Goals

**Goals:**

- Make the legacy flag irrelevant to runtime, prompt, monster hydration, and canonical character-access selection.
- Preserve the existing PC/NPC distinction, combat state authority, party schemas, and explicitly retained cardinality semantics.
- Produce deterministic provider-free 1-PC and 4-PC prompt evidence, then require an orchestrator-owned live regression.
- Keep host-web changes behind worktree N coordination.

**Non-Goals:**

- Raising or removing the existing six-PC state limit; changing party, encounter, or character schemas; changing mechanics or combat phase rules; changing prompt asset text; changing provider routing; editing docs outside this change directory; or doing broad terminology cleanup.
- Starting FR-12 baseline capture, opening worktree R, running a live capture in this planning phase, or implementing product changes.

## Decisions

### 1. Legacy `False` is ignored, with one compatibility warning

Per ruling `neq-w1-fr16-decisions-20261129`, perform one compatibility read at application initialization. If an existing config explicitly sets `MULTIPLAYER_MODE=False`, emit one warning for the process and continue in tabletop mode. A missing key is not an error; `True` and `False` have no runtime-selection effect. Remove the key from `config_template.py` so new configurations no longer suggest it is supported. No other runtime read is allowed.

This keeps old local config files loadable and makes the configuration migration observable without preserving a second runtime. Preserving the `False` branch is rejected because it contradicts ADR-0032.

### 2. Retire every ADR-0032 inventory gate

The five inventory gates and the additional `core/combat/multi_pc/sync.py:35-47` one-PC backfill gate are retired, with the replacement semantics recorded above. The action ownership check applies at every party size; canonical roster hydration/backfill and PC access work for one or more PCs; the same compressor handles one-PC and multi-PC conversations; and active-PC tags are unconditional. Combat manager activation, monster hydration, and compressor/prompt selection no longer depend on the legacy flag.

The retained list is intentionally limited to the six-PC cap, empty-party rejection, and the roster DM-note/compact group prompt layouts only when they change formatting and select no different runtime or prompt path. If a retired inventory gate provably breaks behavior, stop at that site and pause for the owner rather than retaining it, because retention would amend ADR-0032.

The web server and five templates remain outside this core-only PR while N3 is in progress. A coordinated follow-up completes those edits after N3 finishes or N releases them. The FR-16 acceptance remains open until that follow-up leaves no runtime `MULTIPLAYER_MODE` reference outside the startup compatibility read.

### 3. Capture before/after prompt bytes without provider calls

The pre-edit baselines are already captured. Preserve their values and record the post-change bytes:

1. The current static prompt hashes/byte lengths and the existing `assemble_combat_context` 1-PC and 4-PC reviewed prompt/state hashes and lengths. Preserve the three current values listed above.
2. The exact selected first system-message bytes and canonical ordered combat-history message-list bytes for fresh 1-PC and 4-PC combats with both `MULTIPLAYER_MODE=False` and `True`. Record SHA-256 and byte length. Use UTF-8 bytes and a deterministic JSON encoding (`ensure_ascii=False`, compact separators) for the ordered message list.
3. The selected source prompt path and a `placeholder_absent` result for the compressed asset. The pre-edit baseline confirms that both false-flag party sizes select the 74,726-byte standard asset (system-message SHA-256 `148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b`; ordered-message-list SHA-256 `2c41319458806ae97fedd66e4a94d5ab5494c6b70a25707fb6c443b6b06b1af7`, 76,853 bytes). Both true-flag sizes select the 36,270-byte compressed asset (system-message SHA-256 `b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e`; ordered-message-list SHA-256 `9561c20409da63171e1109cb579f24b7d8bdbd7a03c1faecf2f4983f0ace0347`, 38,110 bytes). The assets contain no `[PC_LIST]` placeholder; do not edit an asset, add a placeholder, or change the bootstrap replacement code.

The provider-free helper `scripts/capture_single_runtime_prompt_baseline.py` calls the existing bootstrap builder with injected prompt/history dependencies and writes a JSON report under the specified project-local `tmp/` path. Use it to record the post-change result for both flag values and both party sizes.

After implementation, golden tests must pin post-change selection of the compressed asset for both 1-PC and 4-PC cases. For each party size, assert that flag-true first system-message and ordered-message-list bytes are identical before and after unification. For flag-false installs, assert the intentional standard-to-compressed move at both sizes. Preserve the existing reviewed context-prompt bytes and verify PC identity through context/roster messages. Baselines record `placeholder_absent`; there is no prompt-token substitution. Never compare provider-generated prose literally; this gate is prompt-assembly byte identity only.

### 4. Keep web ownership with N for this PR

This PR is core-only. `web/web_interface.py` and the five templates remain N-owned while N3 is in progress. Make those changes only in a coordinated follow-up after N3 completes or N releases them. FR-16 is complete only after that follow-up satisfies the requirement of no runtime `MULTIPLAYER_MODE` reference outside the startup compatibility read.

### 5. Primary-owned live minimum and ordering

Per ruling `neq-w1-fr16-decisions-20261129`, the authorized live minimum is two distinct named `combat-smoke` runs via `neq-capture-arena`: one 1-PC and one 4-PC, both using a sandbox config with legacy `MULTIPLAYER_MODE=False`. The ruling authorizes one run each; this is not a request for additional owner approval.

After focused provider-free tests pass, the primary orchestrator must first obtain a clean exact-SHA provider-free preflight with zero provider requests and zero infrastructure failures, and use the calm window, then run the two captures through the `neq-capture-arena` workflow. Preserve evidence under `tmp/router-rollout/<gate>/<run-id>/` and record the verdict. Use a real `tmp/combat_capture/` copy, repository `.venv`, `NEQ_OPEN_BROWSER=0`, port 8360, and the required shared-window lock/teardown checks. A builder test, driver exit code, or preflight readiness is not a live PASS.

FR-16 must independently pass and land before FR-12 captures its baseline and before worktree R opens (`plans/v2-fable-review.md:418-422`). Neither later activity is authorized by this change's unit-test results.

## Resolved by rulings neq-w1-fr16-decisions-20261129 and neq-w1-fr16-pclist-clarify-20261129

- Read the legacy flag once at startup; `False` emits one warning per process and has no runtime effect. Remove the key from `config_template.py`.
- Retire all five ADR-0032 Deferred Cleanup Inventory gates plus the one-PC backfill gate in `core/combat/multi_pc/sync.py:35-47`. Retain only the six-PC cap, empty-party rejection, and group layouts that change formatting without selecting another runtime or prompt path. Stop at a site and pause if retirement provably breaks behavior; retaining it would amend ADR-0032.
- Move flag-false 1-PC and 4-PC fresh combat to the compressed prompt AS IS. Flag-true outputs stay byte-identical at both sizes. Do not edit prompt assets, add `[PC_LIST]`, change bootstrap replacement code, or describe PC names as substituted; record `placeholder_absent`.
- Run two primary-owned `combat-smoke` captures (1-PC and 4-PC, flag false) via `neq-capture-arena`, at exact PR head after a clean exact-SHA provider-free preflight and during the calm window. Booking is authorized by the ruling.
- Keep this PR core-only. N owns `web/web_interface.py` and the five templates during N3; handle them in a coordinated follow-up. FR-16 remains incomplete until no runtime flag reference remains outside the startup compatibility read.

## Risks / Trade-offs

- **[Prompt bytes change for both party sizes on legacy-false installs]** -> Preserve the existing pre-edit baseline, record post-edit identities and lengths with `placeholder_absent`, and prove default flag-true output identity before the live gate.
- **[Legacy config warning is noisy or read more than once]** -> Centralize the sole read at initialization; test that `False` warns once, `True` does not warn, and a missing key is not an error.
- **[Monster fallback behavior changes for legacy-false installs]** -> Always honor the existing tabletop authored-monster contract; run module/monster-focused regressions and stop on unresolved authored references rather than re-enabling legacy auto-creation.
- **[Retiring an ADR-0032 inventory gate exposes a behavior regression]** -> Stop at that site and pause for the owner; do not retain the gate or amend ADR-0032 within this change.
- **[Party roster backfill or prompt formatting regresses at one PC]** -> Add behavioral 1-PC and 4-PC roster tests; group layout branches may change formatting only and must not select a different runtime or prompt path.
- **[Host-web changes conflict with N3]** -> Keep `web/web_interface.py` and the five templates out of this PR; complete the coordinated follow-up after N3 finishes or N releases them.
- **[Live provider, infrastructure, or shared-window failure]** -> Record FAIL or BLOCKED with evidence; do not start FR-12 baseline capture or open R.

## Migration Plan

1. **Baseline checkpoint:** preserve the existing provider-free capture at `tmp/router-rollout/fr16/baseline-pre-edit/prompt_baseline.json` (source SHA `b9219fdf1d83681f4be44ba713856d3ee28e02a3`), which confirms both false-flag sizes select the standard asset and both true-flag sizes select the compressed asset. Add post-change byte evidence for both flags and party sizes with `placeholder_absent`.
2. **Core implementation:** perform the single startup compatibility read, remove the template setting and all other runtime flag reads, unify combat prompt/manager selection, make authored monster hydration and canonical access unconditional, retire every inventory gate, and revise the associated provider-free tests.
3. **Web follow-up:** after N3 completes or N releases the work, coordinate a follow-up for `web/web_interface.py` and the five templates. FR-16 completion requires no runtime flag reference outside the compatibility read.
4. **Focused verification:** run the core-focused combat bootstrap, prompt context, combat roster/source-contract, validation-loop, and install/update fixture suites; run ASCII compliance. Run web recovery/template suites with the coordinated follow-up. Resolve failures before live booking.
5. **Primary live gate:** at the exact PR head, obtain the clean provider-free preflight and use the calm window, then run the two authorized captures, preserve the complete evidence bundle, and record the primary PASS/FAIL/BLOCKED ruling.
6. **Ordering stop:** only after the coordinated web follow-up, independent review, and required live PASS may FR-16 be considered complete; FR-12 baseline capture and worktree R remain blocked until then.

### Stop points

- If retiring an inventory gate provably breaks behavior, stop at that site and pause for the owner; do not retain it as an in-scope exception.
- N3 is active and no N release has been given: keep the web server and five templates out of this PR.
- Focused tests fail, the exact-SHA preflight is missing/degraded, provider-free checks issue upstream calls, or required live evidence is missing: do not book/run or do not declare PASS, as applicable.
- Live verdict is FAIL/BLOCKED: stop; FR-12 baseline capture and worktree R remain blocked.

### Rollback

Keep the pre-change source SHA, exact baseline bundle, and FR-16-owned file list with the change evidence. If the live gate fails before merge, restore only the isolated FR-16 edits with a reviewed inverse patch; do not reset the worktree or discard unrelated changes. If already merged, use an owner-approved, isolated revert rather than history rewriting. Re-run the affected focused tests and verify the old flag-false standard-prompt path is restored for both party sizes before considering a retry. A rollback does not waive the capture or ordering gates.
