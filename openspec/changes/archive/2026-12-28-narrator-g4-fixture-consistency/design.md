# Design

## Context

See `proposal.md` for the incident and scope. The G4 script in `scripts/combat_latency_fixtures.py:376-382` fixes the route and dialogue steps. `scripts/seed_combat_capture.py:616-652` currently edits only CA02's description, DM instructions, and monster list in the sandbox's BU/live area files, returns basename-keyed hashes, and its caller at lines 1593-1594 discards that map. Authored counter-cues also exist in tracked area, plot, and module-context inputs: `module_context.json:23,35,38` and `module_context_BU.json` contain CA02 aliases and entry summaries; `module_plot_BU.json:3,8` contains PP001 and objective cues. Validation remains outside scope at `main.py:2257-2290` and `utils/narrator_location_exclusivity_guard.py:611-655`. The seed flow already copies the Capture_Arena module, hydrates missing live area data, and prints a preparation record; no new service or state model is needed.

## Goals / Non-Goals

**Goals:**

- Normalize only the G4 `narrator-dialogue-travel` sandbox's story-facing area, plot, and module-context inputs for the fixed path.
- Make every changed sandbox artifact auditable by path and SHA-256 while preserving canonical source bytes.
- Prove the positive and negative cases without provider access or a live server.

**Non-Goals:**

- Fix startup response shape (a) or missing `transitionLocation` (c); those require separate diagnosis and rulings.
- Change narrator behavior, prompts, model routing, combat rules, location validation, retry limits, driver readiness, or timeouts.
- Normalize `combat-smoke` or any other scenario, edit canonical Capture_Arena source data, or claim a live G4 verdict from unit tests.

## Decisions

1. **Run one scenario-gated transform on the copied module.** Extend the existing G4 transform at the seeder boundary, after module copy/hydration and before party seeding. Keep the existing `narrator-dialogue-travel` profile check as the sole entry point. Preserve authored topology and CA03's Warden Mira record; normalize only story-facing cues about the scripted CA01/CA02/CA03 path and PP001 in the sandbox area, plot, and module-context runtime/BU inputs. Do not modify module monster definitions or unrelated locations. The simpler alternative, editing only CA02's three current fields, is rejected because CA01/plot/context fields continue to inject contradictory cues; editing canonical module sources is rejected because it affects other scenarios and installed content.

2. **Keep the transformation isolated and auditable.** Continue to resolve and validate the sandbox root before writing. Return a SHA-256 map keyed by sandbox-relative path for every changed area, plot, or module-context file, and print each path/digest in the existing seeder preparation output so the captured preparation record retains it. Tests SHALL compare each digest to the exact sandbox bytes and compare source hashes before/after. This avoids a separate manifest/schema for a single preparation step.

3. **Reproduce locally from authored fixture copies.** Add focused tests to `scripts/test_capture_drive.py`. In a directory under repository `tmp/`, copy the tracked BU inputs and materialize the live variants from those bytes when the clean worktree has no live runtime file. Run the real transform and inspect only scenario-facing CA01/CA02 area fields, PP001/main plot fields, and CA02/module-entry context fields. Assert zero hostile/goblin/scuffle cue matches, intact CA01-to-CA02-to-CA03 connectivity, Warden Mira presence, complete hash coverage, and unchanged sources. A separate negative test exercises G4 `combat-smoke` and a non-G4 Capture_Arena profile and asserts the G4 transform is not invoked and fixture hashes/cues remain unchanged. The simplest alternative, provider-backed repro, is rejected because the defect is reproducible from authored fixture data alone and must not spend live attempts.

4. **Separate software verification from live evidence.** After provider-free tests pass, the primary orchestrator may request a fresh Overseer booking and rerun G4 narrator-dialogue-travel for 1-PC and 4-PC under the established Capture_Arena live-capture workflow. Builders do not run live captures; no booking is inferred from this change or from the old baseline.

## Risks / Trade-offs

- [Risk] A cue outside the tested area/plot/context surface could remain contradictory. -> Keep the audited field inventory aligned with the inputs copied into the sandbox and test both BU and live variants.
- [Risk] A broad rewrite could alter unrelated scenario context. -> Gate on the exact narrator scenario, transform only the sandbox copy, and retain negative byte-hash checks for `combat-smoke` and another scenario.

## Migration Plan

No migration is required. Canonical files and runtime rules remain unchanged; the transform affects only a newly prepared G4 sandbox. Reverting the tool change restores the prior sandbox preparation behavior; existing campaign/module state is not migrated.
