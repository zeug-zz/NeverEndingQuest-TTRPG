# Proposal

## Why

Overseer ruling `neq-w1-fr16-control-fr12-inputs-20261130` A1 records that the retained 1-PC and 4-PC combat-smoke bundles fail the required `hp_delta_snapshot_reconciliation` check: normal turn commit lowers Acheron's HP without an applied-result trace. At `ce6fdccd`, the ordinary path queues `updateCharacterInfo` work and persists it through the receipt-bearing turn commit, while the existing bounded HP projection covers only `updateEncounter`; the checker correctly reports the unaccounted character and encounter deltas.

## What Changes

- Add opt-in, bounded trace evidence for HP changes actually persisted by a successful normal combat turn commit, covering queued character updates in both PC and enemy-phase turns. Correlate evidence to the logical turn and receipt-bearing commit.
- Extend capture reconciliation to accept only complete, source-positioned commit evidence that agrees with canonical per-step snapshots and character/encounter mirror state. Missing, malformed, mismatched, ambiguous, or failed evidence must continue to fail or block; action-batch intent alone is not proof.
- Add provider-free tests for the normal commit path with 1-PC and 4-PC parties, trace-on/off behavior, and evidence-checker positive and negative cases.
- Keep the primary-owned live re-verification of the two combat-smoke captures as a separate, unchecked gate. It requires a clean provider-free preflight at the exact SHA and an Overseer booking; it is not builder work.

The smallest capability set is one new capability: commit-path HP attribution is a distinct evidence behavior, while the checker is its consumer. No existing capability requirement needs modification.

## Capabilities

### New Capabilities

- `combat-hp-attribution-trace`: Attribute persisted HP mutations from the normal combat turn commit path in bounded, opt-in combat evidence.

### Modified Capabilities

None.

## Impact

Expected product files: `core/combat/turn_commit.py`, `core/combat/combat_manager.py`, and `scripts/capture_evidence.py`. Expected provider-free coverage: `scripts/test_combat_turn_commit.py`, a focused normal-turn trace test, and `scripts/test_capture_drive.py`. The focused test may use the retained bundles at `tmp/router-rollout/g3/fr16-combat-smoke-p1-07/` and `tmp/router-rollout/g3/fr16-combat-smoke-p4-01/` by copying fixtures under project-local `tmp/`; if a source bundle is unavailable, it must use explicitly synthetic evidence instead.

This shared runtime behavior must preserve both the 1-PC regression floor and multi-PC behavior. With tracing disabled, gameplay results, ordering, persistence, prompts, and public callback behavior must remain unchanged; tracing must add no provider calls and no material latency. Non-goals are changing damage rules, FR-16 behavior, the enemy-batch prompt, or enabling deterministic enemy resolution.
