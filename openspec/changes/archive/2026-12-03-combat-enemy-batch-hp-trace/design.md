# Design

## Context

See `proposal.md` - Why. At `ce6fdccd`, `process_combat_action_batch()` queues normal-path `updateCharacterInfo` changes, and `_commit_normal_combat_turn()` sends those changes to `commit_combat_turn()`. The commit coordinator already has canonical original and staged character payloads and writes characters before the receipt-bearing encounter projection. The normal path does not call `apply_final_character_updates()`, where the existing character `combat_apply_result` events are emitted.

The existing `updateEncounter` evidence in `core/combat/persistence.py` is trace-gated and bounded; archived `combat-manager-decomposition` Task 4.10 intentionally scoped its HP projection to that operation. `scripts/capture_evidence.py` currently requires applied structured operations or the narrowly accepted zero-HP encounter projection, then fails unrepresented deltas. The existing action-batch observation describes accepted action types and affected names, while `combat_turn_success_publication` carries only the applied ID; neither provides the canonical HP values persisted by the normal commit.

The retained bundles show the same checker failure in both party shapes: `tmp/router-rollout/g3/fr16-combat-smoke-p1-07/checks.json` reports unexplained Acheron character and encounter HP deltas at step 4, and `tmp/router-rollout/g3/fr16-combat-smoke-p4-01/checks.json` reports them at step 7. Deterministic enemy resolution remains disabled at this baseline, so this work targets the normal commit route.

## Goals / Non-Goals

**Goals:**

- Make a successful normal turn commit's actual HP writes attributable to one accepted logical turn and applied ID.
- Let the existing capture check reconcile only complete, positioned evidence that agrees with canonical snapshots and mirror state.
- Keep tracing opt-in, bounded, provider-free, and mechanically inert.

**Non-Goals:**

- Do not alter damage rules, FR-16 behavior, action batching, prompts, commit ordering, or persistence semantics.
- Do not enable or expand deterministic enemy resolution.
- Do not infer expected HP from candidate actions, narration, or final run totals.
- Do not waive any existing required capture check or claim the live gate from software tests.

## Decisions

### Emit evidence at the successful normal commit boundary

Add an optional post-commit observation seam to `core/combat/turn_commit.py`, wired only by the normal path in `core/combat/combat_manager.py`. The manager SHALL consult the existing `trace_enabled()` gate and supply the observer only when tracing is enabled. After all character writes and the receipt-bearing encounter write succeed, the observer can use the coordinator's already-loaded `durable_encounter` and `original_payloads`, plus `staged_payloads` and `final_projection`, to construct compact before/after HP rows. It SHALL not reread state or include prompts, provider data, or unbounded action payloads.

The observation SHALL be emitted only for actual HP changes and SHALL correlate `logical_turn`, `turn_id`, and `applied_id`. Use the existing `combat_apply_result` observation shape with a commit-specific domain/operation discriminator, or an equivalent bounded observation recognized explicitly by the checker. Mark incomplete projections as incomplete; never truncate an identity or value into proof. Emit after the complete receipt-bearing commit succeeds and before narration publication. A failed or replayed commit emits no new success evidence. Trace-writer failure remains fail-open for gameplay and leaves the HP change unproven to the checker.

This is preferred over changing the commit result's normal return payload: trace-off must not construct additional projections. The optional observer keeps projection work behind the trace gate and preserves existing result and callback shapes.

### Extend the checker to consume proof, not infer it

Update `scripts/capture_evidence.py` to recognize the commit-specific event, require its unique source-byte position inside the step, match its `logical_turn` to the accepted `combat_action_batch`, and match its `applied_id` to the successful `combat_turn_success_publication`. Validate complete identities and before/after rows against the canonical per-step character and encounter snapshots. Reconcile a mirrored character/encounter change once. Keep `hp_delta_snapshot_reconciliation` required; missing evidence and incomplete or ambiguous evidence remain BLOCKED, while a proven mismatch or unexplained mutation remains FAIL.

The alternative was to teach the checker to attribute HP from the existing `combat_action_batch` and commit-publication observations. It would avoid a runtime trace change and reduce event-writer work, but those observations do not contain the actual persisted HP projection. The action batch is accepted proposal context, not proof of the commit's exact writes, and the applied-ID publication does not identify HP outcomes. Using them to clear a delta could attribute a rejected, omitted, or differently applied change. That conflicts with Python's mechanical authority and the existing fail-closed evidence contract, so this design is rejected.

### Scope the new event to the existing trace gate

With tracing off, the normal commit SHALL take no evidence callback path and construct no HP projection. With tracing on, the event SHALL use the existing bounded writer (`MAX_RECORD_BYTES` is 8192 bytes) and existing JSONL location. The event adds no persistence, provider call, new configuration flag, or gameplay branch. Existing `updateEncounter` tracing and its checker rules remain unchanged.

### Files and tests

Expected implementation and test files:

- `core/combat/turn_commit.py` - optional post-success observer over canonical pre/post commit inputs.
- `core/combat/combat_manager.py` - trace-gated observer wiring at the normal commit call site, marked `# TABLETOP MODE:`.
- `scripts/capture_evidence.py` - commit evidence correlation and HP ledger reconciliation.
- `scripts/test_combat_turn_commit.py` - successful commit, failure/replay, trace on/off, and 1-PC/4-PC provider-free commit coverage.
- `scripts/test_combat_manager_decomposition_contract.py` - caller/gate wiring contract where needed.
- `scripts/test_combat_trace_observation_writer.py` - real-writer bounds and trace-off evidence behavior.
- `scripts/test_capture_drive.py` - actual parser/checker positive and fail-closed cases.

For evidence-tool regression, treat the retained FR-16 bundles as read-only sources. When present, copy the needed files into `tmp/combat-enemy-batch-hp-trace/fixtures/` and add only explicitly synthetic commit observations to those copies to exercise the new checker path. If either source bundle is unavailable, construct equivalent minimal synthetic snapshots and trace records. Never edit the retained bundles or treat modified fixtures as live evidence.

## Risks / Trade-offs

- [Trace write or projection failure] -> Gameplay remains available, but the checker receives no complete proof and must retain FAIL/BLOCKED rather than clearing the HP delta.
- [Projection exceeds bounds or contains an ambiguous identity] -> Mark it incomplete and reject it as attribution; preserve strict unexplained-HP behavior.
- [Trace-enabled serialization adds work] -> Keep one compact event per normal commit with actual HP changes only; test record bounds, provider-call counts, and unchanged gameplay output/state. Trace-off performs no projection work.
- [Commit observer error could affect turn delivery] -> The observer MUST be best-effort and MUST NOT change the commit result, persistence order, or narration publication.

## Migration Plan

No persistent schema or configuration migration is required. Implement the gated observer and checker support, run the focused provider-free suites, strict OpenSpec validation, and ASCII compliance. Keep the two live combat-smoke reruns outside builder tasks.

**Rollback:** Remove the normal-commit observer wiring and commit-specific checker branch, together with their tests. Retain the pre-existing `updateEncounter` trace/projection and all existing strict HP-reconciliation behavior. No persisted game state or retained evidence requires migration or cleanup.

The primary owner may re-run the 1-PC and 4-PC `combat-smoke` captures only after a clean provider-free preflight report for the exact source SHA and an explicit Overseer booking. Run them in the isolated `tmp/combat_capture/` sandbox on port 8360; preserve each run under `tmp/router-rollout/g3/`. This is a separate primary-owned live gate, not builder verification.

## Open Questions

None. The commit-emission design is selected over checker-only inference because the latter lacks actual persisted HP values.
