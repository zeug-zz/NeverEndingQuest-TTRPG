# Proposal

## Why

FR-14 is approved as Stage 0 documentation, but the overview still records the fixture, rubric, and budget contracts as pending after the copy-only baseline audit. This change defines those contracts for evaluating the delivered 240-fragment pilot without turning documentation work into installed-campaign access, producer work, or runtime implementation.

## What Changes

- Define the later P0 deliverables under `plans/v2-memory-pilot-p0/` as `fixtures.md`, `rubric.md`, and `budgets.md`; keep the existing baseline audit and withdrawn producer request intact.
- Require a refreshed audit and each contract to record its reproducible commands, exact code-baseline SHA, disposable `tmp/` copy identities/hashes, measured scope, privacy rules, owners, pending decisions, and stop points.
- Define representative TITAN- and Module-Builder-shaped fixtures, an evaluation rubric, and resource-budget proposals. Every threshold remains `PENDING OWNER RATIFICATION` until the owner explicitly decides it, and no later measurement may retroactively relax a threshold to convert a failure into a pass.
- Limit evidence work to read-only inspection of disposable copies under `tmp/`. Do not query an installed database or campaign, make provider calls, interact with the producer, export the full corpus, or implement code.
- Leave overview section 10.3 unchanged. Include an owner-only handoff to request clarification and correction of its "scope correction follows" entry after the contracts are reviewed.

## Capabilities

### New Capabilities

- `memory-pilot-p0-contracts`: Reproducible, privacy-bounded documentation contracts for the Memory Pilot P0 fixtures, evaluation rubric, and budgets, including explicit ownership, pending ratification, and stop conditions.

### Modified Capabilities

None.

## Impact

This change adds one OpenSpec capability contract and plans documentation deliverables only. It changes no product code, runtime behavior, APIs, dependencies, database state, or existing OpenSpec capability. The planned evaluations may describe one-PC and four-PC scenarios, but this change itself has no party-compatibility impact.
