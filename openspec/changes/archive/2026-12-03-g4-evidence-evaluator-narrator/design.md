# Design

## Context

See `proposal.md` for the incident and authority. In `scripts/capture_evidence.py`, `evaluate_evidence()` derives the local key at lines 11704-11708, then checks it against the G3 `REQUIRED_KEYS` at lines 11718-11721; G4's narrator keys are separately declared in `G4_REQUIRED_KEYS` at lines 59-62. The writer records the derived key in `artifacts.matrix_keys` in `scripts/capture_drive.py:3172-3175`, so the retained G4 P1/P4 keys match their manifests.

The required numeric count and bound fields in the retained P1/P4 manifests are present and finite. `malformed_counts_or_bounds` is instead caused by `malformed_bounds` adding `timeout_policy` at `capture_evidence.py:11770-11773`: the G4 narrator profile declares a 300-second timeout in `combat_latency_fixtures.py:1413-1446` and the driver records that bound at `capture_drive.py:3379-3384`, while the shared timeout helper's 300-second allowlist excludes this scenario at `combat_latency_fixtures.py:386-407`.

The G3 reproductions confirm that prompt identity is a shared G3/G4 evaluator defect, not an absent manifest field or an asset-path mismatch. `_prompt_identity()` at `capture_evidence.py:5048-5055` enumerates every non-symlink `*.txt` file under `PROJECT_ROOT/prompts/combat`, maps each repository-relative path to its SHA-256, and the manifest builder stores that map at line 5390. Both retained G3 P4 bundles (`hit-enemy-hit-p4-01` / `combat-smoke-enemy-hit` and `hp-trace-combat-smoke-p4-02` / `combat-smoke`) have 13/13 required checks PASS and 12 prompt entries whose keys and hashes exactly match the current `_prompt_identity()` map. Both evaluate as `BLOCKED` with only `prompt_identity_missing`; the same 12-entry mismatch was reproduced for G4 narrator bundles.

The cause is `evaluate_evidence()` at `capture_evidence.py:11812-11819`: it expects 9 entries for every gate except G9/G5A, then marks the identity missing when the map length differs, even though the entries are present and valid. It does not compare the manifest inventory to a selected runtime prompt path. FR-16 did change fresh-combat selection to the compressed multi-PC asset (`openspec/changes/tt-single-runtime-unification/design.md:120`; `core/combat/bootstrap.py:424-435, 722-729`), but the `7df55618` commit did not change `prompts/combat` assets, and the manifest builder still records the complete prompt directory inventory. Therefore the fix is to align G3/G4 validation with that writer inventory, not to change capture paths or add absent fields.

For G4 narrator runs, the required numeric count and bound fields in the retained P1/P4 manifests are present and finite. `malformed_counts_or_bounds` is instead caused by `malformed_bounds` adding `timeout_policy` at `capture_evidence.py:11770-11773`: the G4 narrator profile declares a 300-second timeout in `combat_latency_fixtures.py:1413-1446` and the driver records that bound at `capture_drive.py:3379-3384`, while the shared timeout helper's 300-second allowlist excludes this scenario at `combat_latency_fixtures.py:386-407`. The evaluator's G4 matrix key check likewise consults G3 `REQUIRED_KEYS` instead of `G4_REQUIRED_KEYS`.

The per-run return fixes `primary_verdict` to `PENDING` at `capture_evidence.py:11840-11845`, and G4 matrix evaluation also retains `PENDING` at lines 12591-12600.

The retained G4 P4 narrator bundle's required `g4_narrator_route_and_actor_observations` check is `BLOCKED`; that evidence must continue to block P4 after the compatibility correction. The active `narrator-g4-fixture-consistency` delta says G4 evaluators remain unchanged. This change's modified requirement creates the ruling-authorized G4 narrator timeout/key exception and the narrowly shared G3/G4 prompt-inventory correction; it does not change that change's fixture or gameplay contracts.

## Goals / Non-Goals

**Goals:**

- Correct the timeout and matrix-key assumptions only for an exact G4 `narrator-dialogue-travel` profile, and correct prompt-inventory validation for G3 and G4 profiles.
- Preserve fail-closed validation for missing counts/bounds, incorrect keys or prompt identities, required-check failures, and evidence integrity.
- Keep per-run readiness separate from the primary-owned gate verdict.

**Non-Goals:**

- Change the writer, timeout helper, G4 profile or script, required checks, or any live evidence.
- Change non-prompt evaluator behavior for G3/G4, or change any G5, G7, G9, or G10 evaluator output.

## Decisions

1. **Recognize the profile's existing G4 timeout at the evaluator boundary.** Accept 300 seconds only when the manifest and supplied profile both identify gate `g4`, scenario `narrator-dialogue-travel`, the same supported party size (1 or 4), and the same profile-authorized timeout. Keep the shared `capture_turn_timeout_allowed()` policy unchanged. The simpler alternative, broadening that shared helper or accepting any G4 300-second run, is rejected because it changes policy beyond the named narrator profile.

2. **Use the G4 narrator key contract without relaxing exact matching.** For the exact G4 narrator profile, validate that the sole artifact matrix key equals the key derived from manifest scenario and party identity and belongs to `G4_REQUIRED_KEYS`. Missing, extra, or wrong keys remain blocked. Leave generic `REQUIRED_KEYS` handling unchanged for every other case.

3. **Validate the prompt inventory against the manifest writer for G3/G4.** For every G3/G4 profile, require `prompt_identity_sha256` to be a mapping with exactly the keys returned by the current `_prompt_identity()` inventory and valid SHA-256 strings for all values. This accepts the current complete 12-entry inventory, while absent, empty, incomplete, extra/wrong-keyed, or malformed identities remain blocked. Keep existing behavior for G5/G7/G9/G10 unchanged; G9/G5A retain their existing dynamic-count handling.

4. **Keep the result a per-run readiness result.** Change only `evaluate_evidence()` compatibility checks; do not promote the matrix, change `evaluate_g4_matrix()`, or modify `primary_verdict`. The simplest alternative, treating a completed driver run or passing synthetic test as a G4 PASS, is rejected because only primary review may issue the gate verdict.

5. **Prove the shared prompt fix and G4-only exceptions with existing capture tests.** Extend the provider-free cases in `scripts/test_capture_drive.py`, reusing its synthetic G3/G4 bundle construction. Test complete G3 P4 prompt identities, G4 combat-smoke and narrator inventories, absent/incomplete/wrong-keyed/malformed identity negatives for G3 and G4, the G4 narrator timeout/key cases, a blocked P4 route/actor check, and byte-identical G5/G7/G9/G10 serialized outputs captured before the evaluator edit. For retained-bundle replay, copy both named G3 P4 bundles plus `fr12-narr-p1-06` and `fr12-narr-p4-05` into this change's `tmp/` scratch; never edit the source evidence in the main checkout, and do not treat replay readiness as a live gate verdict.

## Risks / Trade-offs

- [Risk] A broad exception could make unrelated or incomplete rows appear ready. -> Apply prompt-inventory handling only to G3/G4, limit timeout/key handling to the exact G4 narrator profile, and retain negatives for missing, incomplete, wrong-keyed, or malformed identity plus each required count/bound and blocked check.
- [Risk] Readiness could be mistaken for a gate verdict. -> Keep `primary_verdict` `PENDING`, assert it in tests, and leave matrix adjudication unchanged.

## Migration Plan

No data migration is needed. Existing manifests remain unchanged and can be replayed read-only. Rollback is limited to reverting the evaluator and its tests; no runtime state or evidence bundle is rewritten.
