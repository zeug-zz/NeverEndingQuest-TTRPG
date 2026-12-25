## Context

The current room is already sent to the Narrator as raw JSON, so new fields inside it need no prompt-assembly code. The waste is in the plot block and at area level.

## Goals / Non-Goals

Goals and non-goals are as in the proposal.

## Decisions

1. **Next beat chosen where plot text is built.** `format_plot_for_ai` marks next beats `[NEXT]:` using `status`, `nextPoints` and `prerequisites`; `_compact_plot_status_for_narrator` keeps `[ACTIVE]` and `[NEXT]` and stops collecting at the `UPCOMING OBJECTIVES:` header. Simplest alternative: only fix the header match - rejected, it sends up to 40 lines of later plot (about 11 KB in the largest published module) and invites steering. Bound: the existing 40-line cap.
2. **Area detail nests in the location message** as a trailing `area` key. This keeps the `Current Location:\n{"locationId` prefix the compressor relies on (`utils/compression/conversation_compressor_parallel.py:182`), needs no new removal rule or block name, and never adds another area. Published area text is about 460 bytes median, 1010 max.
3. **Secrets carry their own condition** (`secret` plus `revealedWhen`), so no prompt file changes and other modules' bytes are unchanged. They sit with `dmInstructions` as Narrator-only knowledge; no per-character model is added. Nothing instructs the Narrator to push the party toward them.
4. **Generator changes are prompt text and two removed templates.** No new call, model or schema version; `npcs` items already allow extra keys (`schemas/loca_schema.json`).

Pure formatting functions; file reads stay where they are. No new error, retry or timeout surface. Rollback is reverting the PR; generated modules with extra keys stay valid.

## Risks / Trade-offs

- A secret may be blurted -> condition travels with it; judged in ordinary play, not a new gate.
- Later room rewrites (`core/ai/adv_summary.py:206`) may drop the new keys -> verify in task 3.1 before changing the generator.
- Player projections must not carry room secrets -> verify in task 3.1.
