## Why

Release-line slice 6 ("A living world"): players should notice that things
change while the party is away, for reasons they can discover. Today a place
they leave is frozen until they return. The goal is to engage human
imagination: the world answers what players did and invented.

## What Changes

- One bounded background job, the world weaver. When the party leaves a
  location it reads that visit (player input and narration) and writes up to
  three conditional threads: who, what they want, a sign the party can notice,
  and how the reason can be discovered.
- On return, the Narrator alone receives those threads through the prompt seam
  and may show the signs, scaled to the game time that has passed.
- On the next departure, earlier threads are input to the next weave, so a
  thread develops, pays off or is dropped instead of being reinvented.
- Word can travel by an optional plausible carrier, as one unconfirmed
  Narrator-only hearsay item on a later arrival, without another call.
  Go-ahead: Overseer ruling `neq-a-frozen-word-travels-20261228`.
- No mechanics, HP, items, quests or deaths. Python stays authoritative. The
  only canon apply is the move below (ADR-0035, accepted).
- A thread may name a room its person walks to; Python moves the record after
  one game hour under a blunt stay rule. Ruling
  `neq-a-people-move-reading-20261229`.
- A room may hold a change (threat or good) that grows over two game days and
  can be stopped by a deed. Stored in the weaver file only (ADR-0035).
- On by default; one off switch; a per-campaign cap of 500 calls; any failure or
  timeout does nothing.
- One router option so a background failure makes no fallback call and raises
  no provider-switch notice to players.

Non-goals: further agents, TITAN P0-P4, Pilot P1-P3, Narrator P5 agenda
records, idle or wall-clock simulation,
memory.db or core/memory changes, player-visible UI, new dependencies or
harnesses.

## Capabilities

### New Capabilities

- `world-weaver`: bounded, derived, Narrator-only threads for places the party
  has left.

### Modified Capabilities

None.

## Impact

- New `core/managers/world_weaver.py`, because prompt_assembly owns no state,
  core/memory holds committed evidence (stream B) and the summary compilers
  rewrite history synchronously.
- Extended: prompt_assembly, llm_router, model_config, save/restore, reset,
  `.gitignore`, one `main.py` call site, preflight stub responses.
- core/memory/narrator_continuity.py gains a read-only helper; no
  canonical-writer edit. Coordinate `main.py` and
  save/restore with stream B; Narrator P2 fencing will supersede restore
  handling. No party-size branch (verified 1-PC and four-PC). On provider
  outage or quota the job is skipped; play is unaffected.
