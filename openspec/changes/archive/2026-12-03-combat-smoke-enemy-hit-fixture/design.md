# Design

## Context

See `proposal.md` - Why. The named G3 smoke profiles are built in `scripts/combat_latency_fixtures.py`, prepared by `scripts/seed_combat_capture.py`, driven by `scripts/capture_drive.py`, and evaluated by `scripts/capture_evidence.py`. Round-one prerolls are generated and cached during combat startup; the cache is reused while combat remains in that round.

The existing `core/combat/preroll_determinism.py` accepts `NEQ_COMBAT_PREROLL_SEED` only when `COMBAT_TURN_COMMIT_FAULT_INJECTION_ENABLED` is true and the runtime is below `tmp/combat_capture/`. It supplies a local seeded RNG to the existing `generate_prerolls(..., rng=...)` seam and does not reseed process-wide randomness. The capture seeder already enables the flag in the disposable G7 sandbox. No change to `generate_prerolls.py` or combat runtime code is needed.

The Goblin authored Scimitar attack bonus is +4 and the named smoke PCs currently have AC 14. Existing combat rules treat a natural 20 as a critical hit. A local provider-free probe of the current preroll generator found seed 39 yields a P1 Goblin Attack[20], and seed 852 yields Attack[20] for both P4 Goblins in the startup round.

## Goals / Non-Goals

**Goals:**

- **MUST** add a distinct P1/P4 `combat-smoke-enemy-hit` selector that reuses the existing combat-smoke scripted turns and normal provider-backed G3 path.
- **MUST** seed only the isolated sandbox preroll RNG: seed 39 for P1 and seed 852 for P4. Preserve AC 14, authored Goblin attack bonus +4, and existing combat rules.
- **MUST** keep the new candidate out of the existing 18-row required matrix while requiring the same 13 checks as combat-smoke.
- **MUST** leave all five preflight-profile-bound source files unchanged. Their hashes therefore need no profile re-measure; the exact-SHA provider-free preflight remains required.
- **SHOULD** keep the variant in the existing Capture Arena seeder/driver/checker boundaries rather than add another runner.

**Non-Goals:**

- Do not change combat rules, prompts, model/provider selection, the enemy-resolution path, or `core/generators/generate_prerolls.py`.
- Do not alter existing `combat-smoke`, `combat-smoke-allied-inactive`, or other scenario profiles, scripted steps, or the historical 18-row required matrix.
- Do not claim a hit from the seed alone, provider-free tests, or driver exit status.

## Decisions

### Use the existing sandbox-scoped seeded-preroll seam

For the new scenario only, the seeder will enable `COMBAT_TURN_COMMIT_FAULT_INJECTION_ENABLED` in the disposable sandbox config and record the party-specific seed in the profile. The primary will start the sandbox server with `NEQ_COMBAT_PREROLL_SEED=39` for P1 or `NEQ_COMBAT_PREROLL_SEED=852` for P4. `NEQ_COMBAT_FAULT_POINT` MUST remain unset; the fault-injection flag is needed only because the existing local-RNG seam shares that safety gate. The shipped `model_config.py` and runtime source remain unchanged.

The P4 seed gives both round-one Goblins a natural 20, so the model may select either living Goblin without the fixture introducing a natural-1 miss. The same profile contract uses seed 39 for the single P1 Goblin. Provider-free tests will construct the exact seeded encounter shape and assert the generated preroll text, PC AC, and authored attack bonus.

### Prefer seeded natural 20s over minimum AC and inflated attack bonuses

The fixture-only alternative would lower PC AC and raise enemy attack bonuses until only a natural 1 misses. Even with two attacks, this retains a 1/400 chance that both rolls miss, and a 1/20 miss chance if the model selects only one attack; it also changes the PCs' seeded defenses and makes the Goblins' authored statistics misleading. The existing seeded-preroll seam removes that roll-miss risk while preserving the authored stats and rules, so it is the lower-risk choice for the one authorized P4 run.

The seed guarantees the available first-round attack rolls, not the provider's action choice. The model may decline, omit, or fail validation on an attack. Only a real enemy-phase PC HP change proves the live path was exercised; otherwise the primary records NOT EXERCISED.

### Treat the new run as an optional named candidate

The driver and checker will register the new scenario as a combat-smoke variant and apply the same 13 required check IDs. The single-run checker path will accept its distinct candidate key, but the global `REQUIRED_KEYS` list remains unchanged at 18 rows. Existing base and allied scenario profiles remain byte/data-identical.

### Keep live verification primary-owned and one-shot

Builders implement the fixture, checker, tests, and scenario instructions only; they never prepare or run the live capture. Under ruling `neq-w1-batch-20261130b` item 2, the primary may run exactly one provider-backed 4-PC candidate after a clean provider-free preflight at the candidate SHA with zero infrastructure failures and matching `requirements-lock.txt` identity. No fresh Overseer booking is required, and this ruling does not authorize a retry.

The run is accepted only if the enemy phase changes PC HP, all HP deltas reconcile to source-positioned successful `normal_commit_hp` evidence, and all 13 required checks pass. A missing hit is NOT EXERCISED; missing or contradictory HP evidence or failed checks are FAIL/BLOCKED. Only a full PASS supports closing HP-trace task 5.1 and FR-16 task 4.2.

## Risks / Trade-offs

- [The sandbox seed hook is gated and may not activate] -> Provider-free tests MUST assert the seeded roll using the exact capture fixture and existing RNG seam. The primary MUST preserve the seed identity and inspect the run evidence; absent a PC HP change, record NOT EXERCISED.
- [The provider-backed model may not choose or validate an attack] -> Keep the real provider path unchanged and make the HP change an explicit live acceptance condition; do not infer success from the natural-20 prerolls.
- [The fault-injection flag is enabled in the sandbox] -> Enable it only in the disposable `tmp/combat_capture/` copy, leave `NEQ_COMBAT_FAULT_POINT` unset, and do not change installed or shipped config.

## Migration Plan

No persistent schema migration is required. Add the scenario/profile and checker support, extend provider-free tests and capture instructions, then run the focused suites, ASCII check, strict OpenSpec validation, and diff checks. Verify the five protected files remain unchanged. The primary still runs the separate exact-SHA preflight before the one authorized live row; do not re-measure the unchanged preflight profiles.

Rollback consists of removing the new named scenario/profile, its sandbox-only config patch and checker allowance, and their tests/instructions. The sandbox and run evidence are disposable/retained capture artifacts; no production state or existing scenario needs migration.

## Open Questions

None.
