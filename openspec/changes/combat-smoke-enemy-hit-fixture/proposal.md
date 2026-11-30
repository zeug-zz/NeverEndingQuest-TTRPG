# Proposal

## Why

The recent provider-backed combat-smoke rows reached the enemy phase but the Goblins missed, leaving the normal-commit HP evidence path unexercised. Overseer ruling `neq-w1-batch-20261130b` item 2 authorizes one fixture-only follow-up and one 4-PC provider-backed run after a clean exact-SHA preflight.

## What Changes

- Add a selectable `combat-smoke-enemy-hit` capture variant that reuses the existing combat-smoke steps and provider path while supplying seeded round-one natural-20 Goblin attack prerolls through the existing sandbox-only preroll seed hook.
- Keep the existing PC AC 14, Goblin attack bonus +4, combat rules, model call path, and all existing scenario behavior unchanged.
- Teach the capture evidence checker to evaluate the new named variant with the same 13 required combat-smoke checks without adding rows to the existing 18-row required matrix.
- Keep the only live run primary-owned: one 4-PC row at its exact SHA after clean provider-free preflight. The existing ruling authorizes it; no fresh booking is required. A missing enemy-phase PC HP change is NOT EXERCISED, not a pass.

The scope is capture fixtures, seeding, driver/checker tooling, focused provider-free tests, and capture instructions only. Do not edit combat rules, the provider/model call path, `core/generators/generate_prerolls.py`, or the preflight-profile-bound files `core/ai/action_handler.py`, `core/combat/combat_manager.py`, `core/generators/module_stitcher.py`, `main.py`, and `utils/action_predictor.py`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `combat-latency-smoke-fixtures`: Add an isolated named variant for exercising a real enemy-phase HP commit while preserving existing capture contracts.

## Impact

Expected tooling and test surfaces are `scripts/combat_latency_fixtures.py`, `scripts/seed_combat_capture.py`, `scripts/capture_drive.py`, `scripts/capture_evidence.py`, `scripts/test_capture_drive.py`, and the Capture Arena instructions. No product runtime behavior or shared combat path changes.
