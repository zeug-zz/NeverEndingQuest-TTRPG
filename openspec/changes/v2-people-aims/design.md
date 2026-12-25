# Design

## Context

Baseline: `0cdc4249` (#293). See [slice 8](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24)
and ADR-0032 and ADR-0034. The room context already carries `wants`, `secret`
and `revealedWhen` on people. Keep it as it is, including for modules without
those fields. Companion characterization, recent exchanges and the earlier-room
past record remain available to the Narrator without becoming hearing evidence.

## PR 1 - What the people here have heard

- The accepted-decision recorder already saves the quote, speaker, raw hearer
  names, module (in `place`) and individual witness links for resolvable names
  on the pre-action roster. Keep the recorder and event shape unchanged.
  Ask the Narrator to name everyone able to hear, including room occupants;
  a whisper reaches only its listener. No special player wording is needed.
- At the outbound prompt seam, use the current canonical area's room and
  combine `npcs` and `monsters`, using each entry's name. The current room list
  is enough evidence of presence. Compare a committed, non-superseded
  decision's reported hearer by campaign, module and exact name, ignoring case
  and outer spaces in the name. Neither the earlier room nor its area is
  needed; do not infer how someone moved or whether they died. Skip duplicated
  names in the current room, including across the two lists, not elsewhere.
  The Thornwood Watch uses named monster objects with a `quantity` field;
  a name also listed in `npcs` in the same room is a duplicate.
- A traveling companion can remember through an existing individual witness
  link to their current character ID in the same campaign and module. A raw
  name, current roster membership or journal mention alone does not supply
  companion hearing. Keep reported words as speech, not truth or a current
  commitment. Don't guess who heard from other history or a later arrival.
- Send one read-only system block with quote, speaker and hearer, newest first,
  up to three recent quotes per person within the existing scan and text
  budgets. No usable evidence means no block. If the memory or current area
  cannot be read, or the decision data is malformed, log and omit the block
  without interrupting the turn. No new calls, writes, events or stores.
- Aims are openings, not outcomes or player choices. A person acts only on
  what they saw, heard or were told. All other history is the Narrator's
  knowledge; secrets only come out by their conditions. This guides free-form
  portrayal; Python does not adjudicate speech semantics or verify audibility.
  The rule is identical for one and four PCs.

## PR 2 - Departed room (planned only)

After the existing weaver integrates, add the departed room's "what these
people heard" block to its present request, and one instruction that a person
acts only on what they saw, heard or were told. Keep its present input,
triggers, records and return behavior. Do not add source references, a record
marker, or suppression of older threads. Signs remain discoverable
possibilities, not changes to canonical state.

## Integration and review

Keep PR 1 changes localized to the existing continuity and outbound prompt
seams and story-moment text. Do not wait for or merge #290; stream A reconciles
the overlap. Keep #291 history intact, and do not edit `conversation_utils.py`,
`main.py`, `core/combat/`, `core/ai/action_handler.py`,
`core/generators/module_stitcher.py`, or `utils/action_predictor.py`.

Use provider-free outbound tests before the planner's verification. Spoken
aloud vs whisper and late arrival are cases in the single existing
owner-approved live session, not a separate gate. Observe a companion pursuing
an aim without overriding the players, and a villain using a heard plan after
moving without borrowing a private one. No runtime live run in the builder.
