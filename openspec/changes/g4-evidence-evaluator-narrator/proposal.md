# Proposal

## Why

Complete G4 `narrator-dialogue-travel` runs and complete G3 combat runs can be recorded `BLOCKED` solely because the evaluator expects nine prompt hashes while the capture manifest records the complete 12-entry current prompt inventory. The Overseer ruling `neq-w1-g4-rerun-asks-20261130`, item 4, authorizes the G4 correction; read-only replays of two complete G3 P4 combat bundles reproduce the same prompt-inventory defect. Correct the shared G3/G4 prompt validation as well as the G4 narrator-only timeout and matrix-key assumptions, without turning evaluator readiness into a gate verdict.

## What Changes

- Align per-run prompt-identity validation for all G3 and G4 profiles with the current inventory emitted by the capture manifest builder. A missing, incomplete, wrong-keyed, or malformed identity MUST block.
- Correct the G4 narrator per-run checks for its profile-declared 300-second timeout and exact G4 narrator matrix key. Continue to block missing or malformed counts/bounds, wrong keys, failed checks, and incomplete evidence.
- Add provider-free regression coverage using the existing capture-bundle test helpers, including complete synthetic G3/G4 P1/P4 shapes, negative cases, and read-only replay of retained G3/G4 bundles copied into this change's untracked `tmp/` scratch.
- Preserve `READY_FOR_PRIMARY_REVIEW` as per-run readiness only; keep `primary_verdict` `PENDING` and do not issue or imply a G4 gate PASS.
- Make no live captures and do not edit the five FR-11 profile-hash-bound files: `core/ai/action_handler.py`, `core/combat/combat_manager.py`, `core/generators/module_stitcher.py`, `main.py`, or `utils/action_predictor.py`.

For G3 and G4, the only general output change is that a complete bundle with the full valid prompt inventory is no longer blocked for `prompt_identity_missing`; all other G3/G4 behavior remains unchanged except the separately specified G4 narrator corrections. G5, G7, G9, and G10 evaluator outputs remain byte-for-byte unchanged.

Non-goals: changing gameplay, fixtures, scripted actions, or required checks; changing the bundle writer or combat prompt selection; weakening missing-evidence checks; changing non-prompt G3/G4 behavior or G5/G7/G9/G10 behavior; or adjudicating a live gate.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `combat-latency-smoke-fixtures`: define complete-inventory prompt validation for G3/G4 and the narrow G4 narrator timeout/matrix-key exception while keeping unrelated gate behavior unchanged.

## Impact

The planned implementation is limited to `scripts/capture_evidence.py` and provider-free tests in `scripts/test_capture_drive.py`; neither `capture_drive.py` nor core prompt-asset selection changes. The retained G3 and G4 bundles will be copied read-only into `openspec/changes/g4-evidence-evaluator-narrator/tmp/` for replay and will not be tracked. There is no production runtime, dependency, API, persistence, or migration change. The active `narrator-g4-fixture-consistency` delta broadly preserves G4 evaluator behavior; this change makes the authorized G4 narrator exception and the shared G3/G4 prompt-inventory correction explicit.
