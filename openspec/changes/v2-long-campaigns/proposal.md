## Why

In a long evening the Narrator loses the conversation, not by forgetting but
because Python takes it away. History compression replaces real exchanges with
a summary, and the outbound filter then removes every such summary before the
model sees it (evidence in design.md). Separately, module hooks are sent again
on every turn and every return as if new.

## What Changes

Two PRs, as approved by the owner.

- PR1, the talk reaches the Narrator: in-room compression stays but triggers at
  60 exchanges and keeps the last 40; location summaries and chronicles,
  including the in-room summary, reach the Narrator as one labelled past record;
  older Dungeon Master notes are sent as the players' words only. Players
  notice: questions, promises and pending rolls survive, and what happened two
  rooms ago is still known.
- PR2, hooks follow the players: on a return visit the place's hooks and
  unstarted side quests are kept but marked as already offered; a first visit
  offers that place's unstarted side quests; later plot beats are no longer
  presented as a route.

Non-goals: Archivist worker or packets (Narrator P4), agenda records, review
triggers or agenda storage (P5), any second background agent, new memory
tables, services, models or harnesses, numeric token budgets, new story-moment
kinds or plot statuses, changes to chunked chronicles, outbound compressors,
validator, combat or `core/managers/world_weaver.py`.

## Capabilities

### New Capabilities

- `narrator-long-session-context`: what of a long session reaches the Narrator.
- `narrator-story-hooks`: how module hooks are offered and marked.

### Modified Capabilities

- `tt-narrator-scene-context-hygiene`: earlier records are no longer dropped;
  they are relabelled as past record.
- `tt-location-summary-provenance-guard`: scene mismatch still blocks
  reconciliation and present-scene use, but not the labelled past record.

The last two are existing rules that PR1 reverses in part.

## Impact

- PR1: `core/ai/incremental_compression.py` (two constants),
  `core/ai/prompt_assembly.py`, goldens and pinned assembly digest. No measured
  preflight file changes; `core/combat/` is not touched and does not use either
  module.
- PR2: `core/ai/conversation_utils.py`, `core/ai/prompt_assembly.py`, goldens.
- One path for 1 PC and four PCs; no party-size branch.
- Cost: more exchanges stay verbatim; older four-PC notes are no longer sent in
  full. No provider, outage or quota behaviour changes.
- Open PRs #282/#284 also edit `prompt_assembly.py`; the diff is kept local.
