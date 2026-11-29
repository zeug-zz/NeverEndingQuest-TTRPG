# Design

## Context

See [proposal.md - Why](proposal.md#why) and the two capability deltas. ADR-0032 is the accepted authority; FR-16 in `plans/v2-fable-review.md` refreshes its dated inventory and requires this work before the FR-12 baseline capture and worktree R (`plans/v2-fable-review.md:400-422`).

The source inventory was re-read on branch `feature/fr16-single-runtime-unification` at `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, matching `origin/main`.

### Runtime flag inventory

The current tracked runtime has **42 textual `MULTIPLAYER_MODE` references across nine files**. The count includes comments and docstrings, not just reads:

| File and current lines | Current role and planned treatment |
|---|---|
| `config_template.py:86` | Remove the default key from the template. |
| `core/ai/action_handler.py:115,1296-1306,1705-1710` | Line 115 is a stale comment; encounter ownership/manager initialization calls the manager activation API. Remove flag-based activation, but retain the `len(party_members) > 1` action-ownership guard as a multi-PC semantic guard (see below). |
| `core/combat/multi_pc/manager.py:10,24,54-58,347,2402` | Comments, config import/fallback, and two activation accessors. Make the tabletop manager available independent of the legacy value; retain import-availability handling rather than turning an import failure into a flag decision. |
| `core/generators/combat_builder.py:164-165,191-195` | `False` currently selects the legacy monster auto-creation fallback. Always use the tabletop authorized-monster hydration path; missing authored monsters continue to fail closed under `tt-tabletop-monster-resolution-contract`. |
| `main.py:2820-2832,5115-5127` | Two validation/conversation compressor dispatches. Remove the flag check; retain the existing active-PC-tag signal that identifies histories needing multi-PC compression. |
| `main.py:8023-8028,8069-8073` | The DM-note tail and active-PC tagging still read the flag. Remove those reads; retain group-size checks for prompt layout and tags only where they distinguish multiple active PCs. |
| `utils/compression/multi_pc_conversation_compressor.py:42,584-609` | Update the flag description and remove the config read. Keep the `> 1` eligibility check as a group-compression semantic, not as runtime activation. |
| `utils/multi_pc_dm_note.py:45-57` | The flag is mentioned only in the delegated helper's docstring. Update the description; the helper continues to delegate to character-state access. |
| `utils/pc_manager.py:88-174` | Remove the dual-check documentation, cached flag, and config import. Use the canonical abstraction for a non-empty one-PC or multi-PC party; an empty party remains invalid. |
| `web/web_interface.py:1092-1126` | Remove the config read and `multiplayer_mode` template context. Keep startup-recovery state; its one-PC condition is recovery-specific, not runtime activation. Defer this host-web edit until N coordination. |

The indirect combat selection is in `core/combat/bootstrap.py:231-256,422-430`: the injected manager-enabled result currently controls initialization and fresh-history selection, independently of party size. With `MULTIPLAYER_MODE=False`, both fresh 1-PC and 4-PC combats currently select `combat/combat_sim_prompt.txt`; with the shipped-template default `True`, both select `combat/combat_sim_prompt_multipc_compressed.txt`. After unification, both sizes select the compressed asset regardless of the legacy flag. This means flag-false installs change prompt assets at both sizes, while default flag-true installs change neither.

The compressed asset contains no literal `[PC_LIST]` token. `build_fresh_combat_history` currently attempts `.replace("[PC_LIST]", ...)` on it, but that call is a harmless no-op; PC identity reaches the model through combat context and roster messages. Keep the existing no-op out of scope; removing it is only a possible later cleanup.

### Party-size gate inventory and disposition

ADR-0032 names eight gates, but its line numbers are stale (`adrs/0032-single-tabletop-runtime.md:49-62`). The refreshed locations are the first eight rows below; `core/combat/multi_pc/sync.py:35-47` is an additional one-PC-excluding initialization gate.

| Current gate | Decision |
|---|---|
| `core/ai/action_handler.py:1296-1306` | Retain `> 1` for the duplicate-encounter ownership check: it is explicitly a multi-PC ownership guard, not activation of the combat runtime. Remove the separate `is_multi_pc_combat_enabled()` mode condition so the same manager is used by the tabletop runtime. |
| `core/generators/combat_builder.py:343-355` | Remove `> 1`; iterate the canonical party roster for every party shape and de-duplicate the triggering PC. This preserves a normal one-PC roster while preventing a missing one-PC roster entry from being excluded by a size gate. |
| `utils/pc_manager.py:151-174` | Remove `> 1`; the canonical access abstraction is used for any non-empty party. |
| `utils/compression/multi_pc_conversation_compressor.py:584-609` | Retain `> 1` as eligibility for multi-PC-specific compression. Remove only the legacy global flag check. |
| `main.py:7317-7326` | Retain `> 1` for `active_pc` on deterministic-inventory history entries: the tag disambiguates multiple possible actors and is redundant for one PC. |
| `main.py:7943-7965` | Retain `> 1` for the roster-oriented DM Note format. It selects group context, not a separate runtime. |
| `main.py:8019-8050` | Retain `> 1` for the compact multi-PC prompt layout that omits the common instruction tail. Remove `MULTIPLAYER_MODE` from `is_multi_pc_mode`; the size predicate remains a formatting choice. |
| `main.py:8066-8085` | Retain `> 1` for active-PC tags on ordinary history entries because they disambiguate which PC acted; remove `should_tag_messages = MULTIPLAYER_MODE` at `8067-8075`. |
| `core/combat/multi_pc/sync.py:35-47` | Remove `<= 1`. The existing roster contract requires backfill for any missing party PC, including a one-PC party (`openspec/specs/tt-combat-roster-coherence/spec.md:20-36`). Keep normalization and identity de-duplication. |

Other party cardinality checks are not runtime activation gates and stay: the non-empty party preflight (`web/extensions/start_game_preflight.py:188`); one-PC startup-recovery visibility (`web/web_interface.py:1108-1112`); the six-PC state limit (`core/combat/multi_pc/manager.py:196`, `core/combat/multi_pc/state.py:160,185-187`); and multi-match disambiguation in ally prefetch (`core/combat/ally_prefetch.py:167`). The prefetch state bound at `core/combat/ally_prefetch.py:122` and unrelated character-sheet empty-list check at `web/routes/character_sheet_routes.py:332` are not party-mode selectors. This change does not raise the existing six-PC limit.

The server-rendered UI has five additional `multiplayer_mode` template conditions: `web/templates/game_interface.html:9,5210,7892,10975` and `web/templates/partials/character_tabs.html:1`. After N coordination, make the stylesheet (line 9) and tabletop JavaScript (line 10975) load for every valid tabletop party, and expose the character edit control (line 7892) for the one-PC tabletop case. Keep the character-tabs include/display conditions at `game_interface.html:5210` and `partials/character_tabs.html:1` based on `party_members|length > 1` or `show_one_pc_tabletop_recovery`; those are group-navigation and recovery visibility rules, not runtime activation.

### Tests and documentation inventory

- **Prompt byte baselines:** `scripts/test_combat_decomposition_contract.py:34-83,333-378` freezes static combat-prompt hashes and reviewed 1-PC/4-PC context prompts. The current reviewed `one-pc-pc-phase` user prompt is 1,842 bytes (`74ddf6085ae97c6cdf4db1f6e9c44efbf1215b9f686c8e69f5f5186df55c1abc`); `four-pc-active-rotation` is 1,925 bytes (`d8a918288a02bc0bf0ad438ed6956774cbe54f33bcde658ae6ca46fc98813a6b`); `four-pc-enemy-phase-resume-ledger` is 1,976 bytes (`6b8e0ca216870084f87f23d284142b460bdb5529c871d2f34d9287874538bba4`). These context prompts are existing reviewed baselines and should remain stable unless a documented prompt-contract change requires otherwise.
- **Combat system prompt:** `scripts/test_combat_bootstrap.py:224-235` currently covers compressed-asset selection but has no legacy-false selection cases. PC identity comes from combat context and roster messages, not prompt-token replacement; the compressed asset contains no `[PC_LIST]` token. `scripts/test_combat_decomposition_contract.py:34-43` pins all nine static combat prompt assets: the standard asset `combat_sim_prompt.txt` is 74,726 bytes with SHA-256 `148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b`; the compressed asset is 36,270 bytes with SHA-256 `b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e`. The assets themselves are not in scope for editing.
- **Source-contract tests:** `scripts/c5_regression_combat.py:753-765,1098-1115` asserts current multi-PC helper and size gates; `scripts/test_validation_loop_clarity.py:144-175` asserts the legacy DM-note condition; `scripts/test_character_sheet_edit.py:655-689` asserts flag-gated one-PC recovery visibility. Update these assertions to test behavior and retained semantics rather than old source strings.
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

**Proposed choice for owner approval:** perform one compatibility read at application initialization. If an existing config explicitly sets `MULTIPLAYER_MODE=False`, emit one warning for the process and continue in tabletop mode. A missing key is not an error; `True` and `False` have no runtime-selection effect. Remove the key from `config_template.py` so new configurations no longer suggest it is supported.

This keeps old local config files loadable and makes the configuration migration observable without preserving a second runtime. The simplest alternative is silent ignore; the warning is preferred because otherwise an owner may believe the old switch still controls behavior. Preserving the `False` branch is rejected because it contradicts ADR-0032.

### 2. Remove only runtime-mode gates; retain true cardinality semantics

The exact line-level disposition is in the inventories above. In summary:

- Always activate the tabletop combat manager and authorized monster hydration; always use the canonical character access abstraction for a non-empty party.
- Let one-PC rosters pass through canonical roster iteration and backfill, removing the `combat_builder.py` and `sync.py` size short-circuits.
- Retain `> 1` checks only where two or more identities change behavior: active-PC disambiguation, multi-PC-specific compression, roster-oriented DM-note layout, and compact group prompt formatting. Retain the empty-party rejection and hard six-PC state bound.
- Remove `multiplayer_mode` as a template input. After N coordination, keep only the tab-display and one-PC-recovery conditions that express UI needs, not runtime activation.

This is smaller and safer than replacing all party-size predicates with unconditional branches: genuinely group-specific data stays group-specific, while 1-PC parties stop selecting a legacy runtime.

### 3. Capture before/after prompt bytes without provider calls

Before the first product edit, record:

1. The current static prompt hashes/byte lengths and the existing `assemble_combat_context` 1-PC and 4-PC reviewed prompt/state hashes and lengths. Preserve the three current values listed above.
2. The exact selected first system-message bytes and canonical ordered combat-history message-list bytes for fresh 1-PC and 4-PC combats with both `MULTIPLAYER_MODE=False` and `True`. Record SHA-256 and byte length. Use UTF-8 bytes and a deterministic JSON encoding (`ensure_ascii=False`, compact separators) for the ordered message list.
3. The selected source prompt path and whether the asset contains the `[PC_LIST]` placeholder. The pre-edit baseline confirms that both false-flag party sizes select the 74,726-byte standard asset (system-message SHA-256 `148d4211474c9189ec54b43ee5fa39eb505a3d1a8d284d7d42581e25ccc7e54b`; ordered-message-list SHA-256 `2c41319458806ae97fedd66e4a94d5ab5494c6b70a25707fb6c443b6b06b1af7`, 76,853 bytes). Both true-flag sizes select the 36,270-byte compressed asset (system-message SHA-256 `b31ad6960e340d8b05eb76849f983533044f503eb88cf82714beb6526412647e`; ordered-message-list SHA-256 `9561c20409da63171e1109cb579f24b7d8bdbd7a03c1faecf2f4983f0ace0347`, 38,110 bytes). The compressed asset has no literal placeholder, so its existing `.replace` attempt is a no-op; PC identity comes from combat context and roster messages. After unification, both party sizes must select the compressed asset for either flag value.

The existing bootstrap test uses a stub prompt reader and does not produce this complete baseline by itself. The provider-free helper `scripts/capture_single_runtime_prompt_baseline.py` calls the existing bootstrap builder with injected prompt/history dependencies and writes a JSON report under the specified project-local `tmp/` path; run it for both flag values and both party sizes. Do not alter product code before the report is captured.

After implementation, golden tests must pin post-change selection of the compressed asset for both 1-PC and 4-PC cases. For each party size, assert that the default flag-true first system-message and ordered-message-list bytes are identical before and after unification; this is the regression proof for default installs. The flag-false selection changes from standard to compressed at both sizes. Preserve the existing reviewed context-prompt bytes, and verify PC identity through context/roster messages rather than prompt-token substitution. Never compare provider-generated prose literally; this gate is prompt-assembly byte identity only.

### 4. Coordinate web ownership with N

The FR-16 plan assigns host web to N until N2 merges (`plans/v2-fable-review.md:395-398,417,600-605`). At this planning snapshot, `git worktree list` still shows `/Users/zeug/Projects/neq-v2-network` on `fix/n3-socket-duplicate-origin`; therefore do not infer that host-web files are free. Before changing `web/web_interface.py` or either template, confirm N2 is merged into the FR-16 base, notify the N owner, and receive an explicit coordination/release. Rebase only as authorized; do not move or edit N's worktree.

### 5. Primary-owned live minimum and ordering

**Proposed live minimum for owner approval:** two distinct named `combat-smoke` runs, one 1-PC and one 4-PC, both using a sandbox config with legacy `MULTIPLAYER_MODE=False`. This directly tests the prompt change at both party sizes and the flag's loss of control at both supported regression shapes. It is deliberately narrower than the full Capture Arena G3 matrix; any expansion requires owner ruling, not an implementer assumption.

After focused provider-free tests pass, the primary orchestrator must obtain the exact-SHA provider-free preflight with zero provider requests and zero infrastructure failures, obtain the live-window authorization, execute captures through the `neq-capture-arena` workflow, preserve evidence under `tmp/router-rollout/<gate>/<run-id>/`, and record the verdict. Use a real `tmp/combat_capture/` copy, repository `.venv`, `NEQ_OPEN_BROWSER=0`, port 8360, and the required shared-window lock/teardown checks. A builder test, driver exit code, or preflight readiness is not a live PASS.

FR-16 must independently pass and land before FR-12 captures its baseline and before worktree R opens (`plans/v2-fable-review.md:418-422`). Neither later activity is authorized by this change's unit-test results.

## Open Questions for Owner

- Approve or reject the proposed one-time warning when an existing configuration has `MULTIPLAYER_MODE=False`; both legacy values remain non-gating either way.
- Approve or revise the site-by-site disposition above, especially retaining the listed `> 1` predicates where they express group-specific compression, formatting, or active-PC identity rather than runtime activation. ADR-0032 lists these locations as deferred retirement work, so the semantic-retention distinction needs owner confirmation.
- Review and accept the intentional flag-false prompt-byte change from `combat_sim_prompt.txt` to `combat_sim_prompt_multipc_compressed.txt` for both 1-PC and 4-PC parties after the pre-edit baseline is captured; verify that default flag-true outputs are unchanged at both sizes.
- Confirm that two `combat-smoke` runs (1-PC and 4-PC, both with the legacy flag false) are the complete FR-16 live minimum, rather than the broader Capture Arena matrix.
- Confirm N2 merge and explicit N-owner release before any host-web implementation.

## Risks / Trade-offs

- **[Prompt bytes change for both party sizes on legacy-false installs]** -> Record pre-edit and post-edit static/generated prompt identities and lengths for both sizes; have the owner review the exact delta, and prove default flag-true output identity before the live gate.
- **[Legacy config warning is noisy or read more than once]** -> Centralize the sole read at initialization; test that `False` warns once, `True` does not warn, and a missing key is not an error.
- **[Monster fallback behavior changes for legacy-false installs]** -> Always honor the existing tabletop authored-monster contract; run module/monster-focused regressions and stop on unresolved authored references rather than re-enabling legacy auto-creation.
- **[Party roster backfill or prompt formatting regresses at one PC]** -> Add behavioral 1-PC and 4-PC roster tests and keep group-only branches explicitly justified in the inventory.
- **[Host-web changes conflict with N3]** -> Keep web files untouched until N2 merge and explicit coordination; if unavailable, stop without moving the web work to another owner.
- **[Live provider, infrastructure, or shared-window failure]** -> Record FAIL or BLOCKED with evidence; do not start FR-12 baseline capture or open R.

## Migration Plan

1. **Owner checkpoint:** record approval for the legacy-false warning policy, the per-site gate dispositions, and the two-run live minimum; coordinate host-web timing with N. If any are not approved, stop and revise this proposal/spec/design before implementation.
2. **Baseline checkpoint:** before any product-code edit, run the existing combat-bootstrap and combat-context fixtures and use a provider-free capture helper with injected dependencies to preserve selected system-prompt and ordered-message-list hashes/byte lengths for both flag values and both party sizes. The report at `tmp/router-rollout/fr16/baseline-pre-edit/prompt_baseline.json` (source SHA `b9219fdf1d83681f4be44ba713856d3ee28e02a3`) confirms that both false-flag sizes still select the standard asset and both true-flag sizes select the compressed asset.
3. **Core implementation:** remove direct runtime flag reads, remove the template setting, unify combat prompt/manager selection, make authored monster hydration and canonical access unconditional, update one-PC roster initialization/backfill, and revise the associated provider-free tests in the same work group.
4. **Web implementation:** only after N2 merge and explicit coordination, update the route/template conditions and their recovery/UI contract tests.
5. **Focused verification:** run the combat bootstrap, prompt context, combat roster/source-contract, web recovery, validation-loop, and install/update fixture suites; run ASCII compliance and compile checks for touched Python files. Resolve all failures before any live booking.
6. **Primary live gate:** at the exact candidate SHA, satisfy provider-free preflight and owner booking, then run the two declared captures, preserve the complete evidence bundle, and record the primary PASS/FAIL/BLOCKED ruling.
7. **Ordering stop:** only after FR-16's independent review and required live PASS may the owner proceed to FR-12 baseline capture; worktree R remains closed until FR-16 has landed.

### Stop points

- No owner approval for the compatibility policy or live scenario scope: stop before product edits.
- N2 not merged or N owner has not released host-web coordination: stop before any `web/` edit.
- Baseline hashes cannot be captured before edits, or baseline identity is ambiguous: stop before implementation.
- Focused tests fail, the exact-SHA preflight is missing/degraded, provider-free checks issue upstream calls, or required live evidence is missing: do not book/run or do not declare PASS, as applicable.
- Live verdict is FAIL/BLOCKED, or the legacy-false prompt change at either party size is not accepted: stop; FR-12 baseline capture and worktree R remain blocked.

### Rollback

Keep the pre-change source SHA, exact baseline bundle, and FR-16-owned file list with the change evidence. If the live gate fails before merge, restore only the isolated FR-16 edits with a reviewed inverse patch; do not reset the worktree or discard unrelated changes. If already merged, use an owner-approved, isolated revert rather than history rewriting. Re-run the affected focused tests and verify the old flag-false standard-prompt path is restored for both party sizes before considering a retry. A rollback does not waive the capture or ordering gates.
