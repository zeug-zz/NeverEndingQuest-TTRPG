## Context

The current room is already sent to the Narrator as raw JSON, so new fields inside it need no prompt-assembly code. Area-level text is absent. See [V2 narrative overview, slice 9](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24).

## Goals / Non-Goals

Goals and non-goals are as in the proposal.

## Decisions

1. **First PR: secrets carry their own condition** (`secret` plus `revealedWhen`). They are intended as Narrator-only knowledge; no per-character model is added and published modules are not rewritten.
2. **Generator changes are prompt text and two removed templates.** No new call, model or schema version. The location generator and post-play updater use `schemas/loca_schema.json`, whose `npcs` items allow the extra keys; `schemas/locationfile_schema.json` also accepts them in saved areas. Modules without the keys remain valid. The prompt says wants and secrets are openings for the players, not a script.
3. **Later PR, after #292: authored area detail nests in the location message** as a trailing `area` key. This keeps the `Current Location:\n{"locationId` prefix the compressor relies on (`utils/compression/conversation_compressor_parallel.py:182`), needs no new removal rule or block name, and never adds another area. Do not forward all non-empty area data: exclude the known template and random filler for features and notes (`core/generators/area_generator.py:869-894, 981-992` at `98a7f0d3`, before template removal).

The summary updater asks the model to retain the three fields unless play changed them, and to record any such change in the field. After validation and before either write, Python fills only omitted fields for a still-present person matched by exact name ignoring case. Ambiguous old names are not matched. This avoids both silent loss from replacing the NPC list and undoing intentional edits or removals. File reads and writes stay where they are. No new error, retry or timeout surface. Rollback is reverting the PR; generated modules with extra keys stay valid.

## Risks / Trade-offs

- A secret may be blurted -> condition travels with it; judged in ordinary play, not a new gate.
- Verify before generation that player-facing surfaces do not carry raw person fields. Use an existing output filter if a small change is sufficient; stop if the boundary needs broader work. Operator saves remain full-fidelity.
