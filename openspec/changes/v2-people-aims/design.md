# Design

## Context

Baseline: `80b7b716`. References: [slice 8](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24),
[TITAN P5](../../../plans/v2-titan-game-engine.md#p5---personification-and-narrator-presentation),
[Narrator P5](../../../plans/v2-narrator.md#p5---conditional-agendas-and-prompt-alignment),
ADR-0032, ADR-0034 (audience and scene presence), and ADR-0027
(no canon promotion; ADR-0035 is still proposed).

### Today's inputs and gaps

| Path | What arrives and what that proves |
| --- | --- |
| Module locals, including villains | `core/ai/conversation_utils.py:915-925,969-1025` sends scoped plot prose and the current room minus `adventureSummary`, including its `npcs` records. The module, area, and location select the room, not a person entitled to read its contents. A villain is ordinary room/plot material; there is no villain knowledge view. Existing records such as `modules/A_Pottsfield_Burial/areas/THG001_BU.json` have name, description and attitude; normal portrayal already works without `wants`. |
| Companion | `core/memories/companion_memory.py:408-453,901-938` derives memories, tone, recent interactions and relationship edges from journal summaries which mention the NPC. `core/ai/conversation_utils.py:469-512,724-770` sends fresh compressed profiles, including the active PC's matching edge if present; this is characterization, not reliable hearing or a dedicated aim. `main.py:6955-6985` also reads roster/sheet stats for the DM note. |
| #293, `8f81f57c`, not baseline | `core/generators/location_generator.py:26-28,144` requests `wants` and optionally `secret` with `revealedWhen`. `core/ai/adv_summary.py:133-153,224-231,291` preserves omitted fields for a unique case-insensitive same-name survivor; a supplied rewrite value wins. Raw room context already carries these keys to the Narrator. This is authored guidance with a condition, not recipient evidence or enforced secret discovery. |
| Accepted memory | `main.py:4063-4066,4559-4565` supplies the pre-action tracker and confirmed transcript boundary. `core/memory/story_moments.py:77-110,137-195,225-240` checks the words against the source and writes `place` on accepted oaths, introductions and decisions when available. It retains the raw `hearers` array even when a name is unresolved; typed witness links are only made for names that resolve to sheets on the pre-action party roster. `core/memory/character_memory_identity.py:37-65,74-113` scopes typed identities to the campaign. |
| What place means | `core/memory/narrator_continuity.py:85-102` stores party `module`, `area` and `location` IDs plus display `name`; `:332-360` uses this to rank scene recall. It stores no room occupancy, exact speech audience, in-room position, or volume. Older/incomplete decisions can lack usable place. The pre-action tracker is not persisted per decision; for companions, individual witness links are the only surviving positive roster-at-the-time evidence this slice uses. |
| Outbound Narrator and #291 | `main.py:4943` calls `core/ai/prompt_assembly.py:48-76,131-136`; `core/memory/narrator_continuity.py:50-71,264-300` tells the Narrator to respect hearers, prints them for oaths and not for decision/introduction lines, and still gives it the words. #291's past record (`core/ai/prompt_assembly.py:29,257-272,374-410`) also passes earlier summaries/chronicles as one system message with time labels, no actor audience. Recent turns are shared too. All can lead to omniscient portrayal; there is no Python gate on what a person says in prose. |
| #290, `origin/feature/narrator-slice5-lookup`, not baseline | `core/ai/action_handler.py:1317-1362` blends attributed committed lines and generic entity timelines; `core/memory/narrator_continuity.py:446-485` filters the committed lookup by campaign and name/timeline match, not by recipient. `main.py:4527-4539` injects the result as transient system context. It is a Narrator reference even if an NPC name was used to look it up. |
| Weaver, `origin/feature/weaver-develop`, not baseline | `main.py:6700` calls the between-turn hook. `core/managers/world_weaver.py:141-183,268-311` sends departure time, prior suggestions, and raw player words/Narrator prose from the departed visit, with no room person records or hearer links. If a departure marker is absent, visit text can even come from the available history tail. `:41-53,206-224` asks the model for `who/wants/sign/discover` and rejects party-name matches, not misattributed knowledge. `:329-363` and `core/ai/prompt_assembly.py:38-46,132-140` offer the current room's threads to the Narrator as discoverable possibilities. Private plans can still fuel an invented villain reaction. |

## Goals / Non-Goals

Reuse the accepted-turn source and picture of a present person; do not create
a second record of knowledge. Keep general continuity and character viewpoint
distinct. Cut TITAN dossiers, assignment and routing, new agendas/mood/tactics,
off-scene learning, spy/rumor transfer, generic hearer inference, legacy
backfill and any new agent, service, store, model call, scheduler, or harness.

## Decisions

1. **Spoken aloud, present, and able to hear.** No address rule or player
   syntax. Reuse the existing decision and `hearers` field; clarify the
   existing story-moment instruction to list only people actually able to
   hear the words at that moment, including room NPCs. A whisper can have
   a hearer but isn't room-wide; out-of-character talk, private intent and
   someone's arrival afterward do not count. Preserve decisions without
   hearers as campaign history. No change to recording, event shape, links,
   identity persistence or historical backfill.

2. **Read only evidence that can be attributed.** Use the scoped committed
   memory snapshot for non-superseded `accepted_utterance` decisions with a
   valid place. Keep the quote as an attributed historical claim. Reuse the
   current canonical room and companion roster for the people who can be
   portrayed.

   - **Room NPCs (including villains):** Match module + location + normalized
     name; use the area ID to disambiguate location IDs that repeat.
     Require both the event's exact room and the NPC's unique exact name
     (ignoring case and surrounding spaces) in its existing reported
     `hearers` array. A room name can be unresolved by the sheet resolver;
     that alone is expected. Omit a match if the scene has a conflicting
     same-name person or evidence that the actor was absent, moved or dead.
     Never infer hearing from the room alone, a prior or current roster
     alone, `about`, or a name in prose. A current room entry does not
     reconstruct earlier presence; moved NPCs do not carry a room-keyed
     claim to a different location. Do not infer identity across a rename or
     replacement. Without a sheet, do not invent death status: use current
     canonical absence or known removal/death where available.
   - **Traveling companions:** Show eligible claims to a present companion
     with their unique existing character ID and a positive individual
     `witness` link on that decision, even if it happened in a different
     room. The writer checked membership of the pre-action party roster
     for that link; that is evidence of membership, not a saved roster
     snapshot, past role, or proof of audibility. If a room hearer was unresolved, a
     valid individual witness link still counts; a group tag does not.
     Current membership, a journal mention, or a raw hearer name without
     their link is insufficient.
   - **Missing evidence:** No claim for missing or malformed place, no
     positive hearer, a known contradiction, ambiguous identity, or
     unavailable memory. Current state wins. Keep old claims and newly
     heard revisions as historical speech; an unspoken change of plan
     does not reach an NPC.

   The same view carries eligible wants. Legacy companions may get a
   provisional want from temperament or an actual commitment without
   recording it; legacy locals play from existing characterization. An
   explicit authored want takes priority. Reuse existing bounded reads.

   Matching only the place would tell every later occupant about past
   whispers. Existing `hearers` gives a positive signal with no new write
   path, but it is model reported. If the party steps behind a pillar and
   whispers the route, an erroneous nomination can still let the villain
   use it when no contrary evidence was retained. Conversely, clearly
   spoken words give no durable claim if the model omitted the listener
   or the decision.

3. **Insert instructions at the existing outbound seam.** In
   `core/ai/conversation_utils.py`, remove the structured person fields from
   the generic room context copy only, preserving the `Current Location`
   prefix and serialized history contracts; read their current values from
   the canonical room for the actor view. Project a secret only with its
   nonblank condition, in a separate Narrator-only section, never as actor
   evidence. In `core/ai/prompt_assembly.py`, identify all other context
   (plot, raw transcript, #291 past record, #290 lookup, continuity,
   companion summaries, and away possibilities) as Narrator reference, not
   proof that any actor saw or heard something. Immediate reactions can
   follow what is plainly audible in the current scene; for earlier turns
   use only the scoped read. If live context shows the source was private,
   an actor arrived later, or another clear contradiction, skip that claim.
   Tell the Narrator to offer, speak, or act in character
   if fitting, yield to a player changing course, and reveal private
   content through in-world discovery. Retain the past record. Free-text
   dialogue, inference of a provisional want, and discovery are prompt
   instructions: Python does not verify the semantics of prose. A stronger
   claim would need a separate generation or adjudication path.

4. **Use the same view in the existing weaver.** Resolve the *departed*
   module/area/room from the weaver's existing `lastSeen`, so the destination
   and traveling companions do not become its cast. Take a read-only
   snapshot before the existing worker call, sending local actors' wants
   and eligible heard decisions (never their secrets, global history,
   companion summaries, or raw visit dialogue). This narrows the existing
   visit input to evidence attributable to the actors. Keep departure time;
   do not feed previous suggestions back in. If there is no eligible
   material, skip the weave. For each returned sign validate the local actor
   and its own source reference against the request snapshot. Discard the
   reference after validation; retain the existing thread fields in the
   existing record, with a marker meaning it was made from scoped input.
   Skip older unmarked records on return and skip any marked sign whose
   actor is no longer eligible in that room. No separate event lookup on
   return: these are hypothetical signs, not new evidence, and present
   state wins. Python checks the association at generation, not what
   free-form prose implies. The weaver can make an appropriate sign using
   a sheetless villain's reported hearing, but never changes knowledge,
   mechanics, or canon. The departure trigger, request count and save/reset
   fencing remain stream A's.

## Risks / Trade-offs

- The shared Narrator sees history and private author material, and weaver
  prose can still misuse facts even with references checked. Python
  enforces admission, audience-specific evidence and thread references;
  judge portrayal and unintended disclosure in live play. Keep publication
  and mechanics with their existing owners.
- A sheetless NPC can retain a reported plan in their home room, but
  knowledge does not follow a room identity on a move. Legacy modules need
  no edits and retain ordinary portrayal. A weaver with no eligible
  evidence offers no named sign under this slice.
- I/O remains with existing room, identity, memory and weaver owners.
  Use a pure projection/validation step over typed inputs; no writes in
  prompt assembly, no new dependencies, `Any`, or type ignores. Keep
  control flow shallow. Preserve existing timeout, cancellation, save/reset
  generation fencing, and no-fallback behavior. Retries keep the original
  event/source identity; no replay or writes to compensate for unavailable
  memory. No new provider scheduling or budget.

## Integration and rollback

PR 1 follows #293's field contract and should rebase on #290 before the
continuity/prompt work lands; those branches overlap in
`core/memory/narrator_continuity.py`,
`core/ai/prompt_assembly.py`, `scripts/test_narrator_p1_regression.py`, and
prompt goldens where touched. Keep #291 history and #290 lookup intact.
Merge/rebase stream A's weaver first for PR 2, then build on PR 1. With A,
the overlaps are `core/ai/prompt_assembly.py` and
`core/managers/world_weaver.py`; if exercising A's existing test suite,
`scripts/test_world_weaver.py` is shared too. Reconcile the shared prompt
steps with whichever merges first; PR 1 need not wait for A if it lands
first. Read #293's room format after integration, including later area text.

No measured preflight file is planned to change: `main.py`,
`core/combat/combat_manager.py`, `core/ai/action_handler.py`,
`core/generators/module_stitcher.py`, and `utils/action_predictor.py` stay
as supplied by the integration base. `main.py` has the needed hooks but
stream A changes it and A's `action_handler.py`; neither is a slice 8 edit.
If the seam cannot meet the contract without one, stop for owner review.

No schema migration or legacy backfill. Keep the existing committed decision
format and links. Revert PR 2 before PR 1 if needed. The optional weaver
record marker lives in A's existing payload, with no save-format or
restore/reset ordering change.

## Live review

The primary orchestrator should confirm one and four PCs with the same
paired heard/unheard setup: a companion asks for something and yields to a
changed route; an ordinary sheetless villain hears a route spoken aloud and
can leave a fitting sign. Try a whisper out of earshot, a later arrival and
a newly joined companion; they must not gain the plan from room or party
membership alone. A secret only comes out after discovery. Include a return
and a save/reload through the existing live session/capture path. Review
whether ordinary speech produces useful hearer evidence without prompting
players to address the villain, and whether prose respects that evidence.
Recommend starting with an ordinary room scene and keeping uncertain hearing
as a missed recall rather than guessing.
