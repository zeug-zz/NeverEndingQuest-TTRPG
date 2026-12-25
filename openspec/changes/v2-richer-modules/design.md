## Context

The current room is already sent to the Narrator as raw JSON, so new fields inside it need no prompt-assembly code. Area-level text is absent. See [V2 narrative overview, slice 9](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24).

## Goals / Non-Goals

Goals and non-goals are as in the proposal.

## Decisions

1. **First PR: secrets carry their own condition** (`secret` plus `revealedWhen`). They are intended as Narrator-only knowledge; no per-character model is added and published modules are not rewritten.
2. **Generator changes are prompt text and two removed templates.** No new call, model or schema version; `npcs` items already allow extra keys (`schemas/loca_schema.json`). The prompt says wants and secrets are openings for the players, not a script.
3. **Later PR, after #292: authored area detail nests in the location message** as a trailing `area` key. This keeps the `Current Location:\n{"locationId` prefix the compressor relies on (`utils/compression/conversation_compressor_parallel.py:182`), needs no new removal rule or block name, and never adds another area. Do not forward all non-empty area data: exclude the known template and random filler for features and notes (`core/generators/area_generator.py:869-894, 981-992` at the planning baseline).

Pure formatting functions; file reads stay where they are. No new error, retry or timeout surface. Rollback is reverting the PR; generated modules with extra keys stay valid.

## Risks / Trade-offs

- A secret may be blurted -> condition travels with it; judged in ordinary play, not a new gate.
- Task 3.1 blocker: `core/ai/adv_summary.py:200-214` asks the model to rewrite `npcs`; lists are replaced, not merged (`:113-129, 311-325`). The caller also saves the model-returned room wholesale (`:329, 571-588`). A schema-valid response containing only the existing required NPC keys loses the added fields. Generator implementation stays blocked pending a preservation decision.
- Player projections must not carry room secrets -> verify in task 3.1.
