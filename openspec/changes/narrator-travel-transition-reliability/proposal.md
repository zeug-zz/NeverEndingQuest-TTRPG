# Proposal

## Why

After the Capture_Arena fixture correction at `db0b2575`, the G4 4-PC `p4-05` return-to-CA01 step still ended with a persisted-location mismatch: the recorded `main_dm` response had no action names, no validator call followed, and the canonical location remained CA02. Overseer ruling `neq-w1-fr12-asks-20261130` requires this class-(c) travel-transition reliability problem to have its own diagnosis and change before another baseline.

## What Changes

- Require a clearly narrated same-module move to be represented by a canonical location transition before the response can be accepted: infer a topology-safe, uniquely resolved transition, or reject unresolved movement before validation skip can accept it.
- Add a provider-free regression that feeds the recorded response shape (empty action-name list) through the real travel reconciliation and validation-routing functions. The test MUST author synthetic narration and MUST NOT copy game prose from capture logs.
- Preserve Python authority over persisted location and keep prompt/model changes out of scope unless provider-free diagnosis proves they are the only viable correction.
- Keep the p1-05 bookkeeping-correction loop and p4-04 authored-exit-grounding loop as separate follow-ups requiring their own diagnosis and ruling; they may join this change only if diagnosis proves the same root cause.
- Require any `main.py` edit to trigger FR-11 profile remeasurement and re-declaration. A primary-owned live G4 re-run requires a fresh Overseer booking; builders MUST NOT run captures.

**Non-goals:** startup response-shape failures, the p1-05 and p4-04 guard-loop failures, broad prompt/model tuning, and changes to unrelated travel, NPC, or party-size behavior.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `tt-travel-reconcile-first-autocommit`: ensure clear committed travel is reconciled to canonical location state or rejected, including travel wording missed by the current intent classifier.
- `tt-validation-efficiency-routing`: prevent narration-only skip from accepting a clear location change that remains unreconciled.

## Impact

Planned runtime review targets are `main.py` travel-intent and pre-validation handoff, `utils/travel_state_sync_guard.py`, and `utils/validation_routing.py`, with a focused provider-free test. Preserve 1-PC and 4-PC compatibility, including the active-PC switch in the G4 profile; do not add party-size gates. The authored-exit grounding guard remains unchanged unless the separate diagnosis demonstrates a shared root cause. No provider, model-routing, or prompt changes are authorized by the current diagnosis.
