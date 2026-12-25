# Proposal: People with their own aims

## Why

A companion often has tone and history but no reason to speak up. A villain can
appear to know a private plan because the Narrator sees the whole past record.
In [slice 8](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24),
players should notice a companion pursuing a want, a villain acting on a plan
actually told to them, and other people acting without that knowledge.

## What Changes

- PR 1: leave authored aims in the room context and give the Narrator a short
  block of what people here heard. Match existing decisions within the same
  campaign and module to current room NPCs and monsters or to current
  companions through their witness links. A room hearer needs no sheet, and
  the player needs no special wording.
- PR 2: add the departed room's hearing block and a knowledge instruction to
  stream A's existing departure request, retaining its input and records.
- Python MUST own attribution, scope, and mechanics. The Narrator and weaver
  choose plausible behavior; a want MUST be an opening players can change or
  ignore. Use one runtime and the same rules for one and four PCs.
- Existing modules without wants MUST remain playable without rewrites,
  backfill, or a required aim. Reuse what people already say and do.

Non-goals: TITAN dossiers, assignment, actor agents, stores, schedules, relays,
off-screen learning, tactical changes, new mechanical effects, and automated
judging of free-text narration. Take only the knowledge-limited portrayal
from [TITAN P5](../../../plans/v2-titan-game-engine.md#p5---personification-and-narrator-presentation)
and reuse the existing owners as in [Narrator P5](../../../plans/v2-narrator.md#p5---conditional-agendas-and-prompt-alignment).

## Capabilities

### New Capabilities

- `narrator-people-aims`: scene-local aims, attributable knowledge, and
  discoverable NPC activity through the existing Narrator and weaver.

### Modified Capabilities

None. This adds the actor-specific rules for what the existing consumers may
use without changing their triggers, mechanics, or history ownership.

## Impact

The Narrator's existing story-moment instructions and outbound request, and
stream A's departure request, are affected. #293 supplies
optional person fields; #290 supplies historical lookup, not character
knowledge. No new event, link, identity file, or recording path.
Neither consumer gains a model call. Existing provider failure and recovery
remain in place: normal Narrator routing; weaver keeps safe prior threads and
tries again only on a later eligible departure. Missing memory leaves play
running without an actor-specific claim.
