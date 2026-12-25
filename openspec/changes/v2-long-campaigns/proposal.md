## Why

In a long evening the Narrator loses the conversation, not by forgetting but
because Python takes it away. History compression replaces real exchanges with
a summary, and the outbound filter then removes every such summary before the
model sees it (evidence in design.md). Separately, module hooks are sent again
on every turn and every return, whatever the players chose.

## What Changes

- PR1: the current visit stays word for word. The in-room compression that
  replaces all but the last 5 exchanges is removed. Players notice: a long talk
  in one place keeps its questions, promises, pending rolls and found facts.
- PR2: earlier visits reach the Narrator as one labelled past record, built by
  Python from the summaries the game already writes. Players notice: what
  happened two rooms or two hours ago is still known.
- PR3: hooks fade behind the players. A place the party has left no longer
  re-sends its hooks; a first visit offers that place's unstarted module side
  quests; later plot beats are no longer presented as a route. Players notice:
  the story follows where they went and stops pulling them back.

Non-goals: Archivist worker or packets (Narrator P4), agenda records, review
triggers or agenda storage (P5), any second background agent, new memory
tables, services, models or harnesses, numeric token budgets, new story-moment
kinds or plot statuses, changes to chunked chronicles, outbound compressors,
validator, combat or `core/managers/world_weaver.py`.

## Capabilities

### New Capabilities

- `narrator-long-session-context`: what of a long session reaches the Narrator.
- `narrator-story-hooks`: how module hooks are offered and fade.

### Modified Capabilities

- `tt-narrator-scene-context-hygiene`: earlier-visit records are no longer
  dropped; they are relabelled as past record.
- `tt-location-summary-provenance-guard`: scene mismatch still blocks
  reconciliation and present-scene use, but not the labelled past record.

Four, because the last two are existing rules that PR2 reverses in part.

## Impact

- PR1: `main.py` (measured preflight file), `core/ai/incremental_compression.py`
  and its tests. PR2: `core/ai/prompt_assembly.py`, goldens. PR3:
  `core/ai/conversation_utils.py`, `core/ai/prompt_assembly.py`, goldens.
  `core/combat/` is not touched.
- One path for 1 PC and four PCs; no party-size branch. Four PCs gain most: five
  kept exchanges is about one round for them.
- Cost: requests grow with the length of a single-room stay; one synchronous
  summary call per such compression disappears. No provider, outage or quota
  behaviour changes.
- Overlaps with open PRs #282/#284 in `main.py` and `prompt_assembly.py`; land
  this after them.
