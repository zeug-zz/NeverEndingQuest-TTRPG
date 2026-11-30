# Proposal

## Why

The FR-12 G4 reference had seven attempts and no complete run; the Overseer ruling identifies fixture-consistency failure class (b) as dominant (3/7), during scripted CA02-to-CA03 travel. In this worktree, `scripts/seed_combat_capture.py:616-652` transforms only CA02's description, DM instructions, and monster list; other authored CA02/approach cues remain in `modules/Capture_Arena/areas/CTR001_BU.json` (for example, lines 36, 47-60, and 79-81), and the plot source still describes a hostile pit at `modules/Capture_Arena/module_plot_BU.json:3,8`. This change makes the narrator-only sandbox fixture internally consistent without changing narrator or validator behavior.

## What Changes

- Specify the G4 `narrator-dialogue-travel` sandbox fixture contract for the scripted CA01-to-CA02-to-CA03 route and Warden Mira dialogue. Relevant authored area and plot fields MUST not contradict the scenario's peaceful, non-combat travel path.
- Require a sandbox-only transform whose SHA-256 records cover every transformed fixture file; canonical Capture_Arena files and non-G4 scenarios remain unchanged.
- Add provider-free tests that transform a fixture copy, assert no contradictory hostile/goblin cues remain in the relevant area and plot fields, and prove other scenarios retain their authored cues.
- Require a primary-owned live G4 re-run only after provider-free verification and a fresh Overseer booking. Builders do not run live captures.
- Keep failure classes (a) startup response shape and (c) narration without a location transition as separate follow-ups requiring their own diagnosis and rulings.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `combat-latency-smoke-fixtures`: define the narrator-only G4 fixture-consistency contract and preserve all unrelated scenario fixtures and capture behavior.

## Impact

- Planned tooling and tests: `scripts/seed_combat_capture.py`, `scripts/test_capture_drive.py` (or a focused sibling test module), and the `combat-latency-smoke-fixtures` spec.
- The scripted path is defined by `scripts/combat_latency_fixtures.py:376-382`; the G4 transform is selected only for `narrator-dialogue-travel` in `scripts/seed_combat_capture.py:1593-1594`.
- No changes to combat rules, narrator prompts or behavior, validation guards, retry budget, driver readiness/timeouts, or provider routing. The change retains the 1-PC and 4-PC G4 shapes; `combat-smoke` and other scenario fixtures remain unchanged.
- Live provider-backed verification is primary-owned and requires a fresh Overseer booking; this proposal does not authorize or perform a capture.
