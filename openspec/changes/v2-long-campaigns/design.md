## Context

Read at main d74ff896. Line numbers below are for that commit.

### Live path today

1. Every save runs incremental compression (`main.py:4732-4761`). At 15
   exchanges since the last location transition it summarises all but the last
   5 (`core/ai/incremental_compression.py:34-35,101`; PR1 makes this 60 and 40).
   The saved file is what the next turn uses (`main.py:7936`). The summary is tagged
   `[SUMMARY OF EVENTS AT THIS LOCATION]` (`incremental_compression.py:200-222`).
2. On leaving a location the whole visit is replaced by a
   `=== LOCATION SUMMARY ===` message (`main.py:6696-6707,3264-3270`,
   `core/ai/cumulative_summary.py:736-794`).
3. At 12 such summaries the oldest 6 become one chronicle of at most 650 output
   tokens (`core/ai/chunked_compression_config.py`,
   `core/generators/location_summarizer.py:538`).
4. The outbound compressors (`main.py:4880-4935`) shorten summaries and sheets.
5. `compose_narrator_prompt` then drops every summary and chronicle: both
   branches of the check end in `continue`
   (`core/ai/prompt_assembly.py:320-328`, matched by
   `utils/location_context_hygiene.py:54-77`).

So steps 1-3 write text the Narrator never reads. After step 1 it has only the
last 5 to 14 exchanges of the current room; after step 2 nothing said in the
room left behind.

What still reaches it: the committed continuity block (oaths, introductions,
decisions, deaths and returns; 24 lines, `core/memory/narrator_continuity.py:24-25`),
companion memories, milestones, current location and plot packets, sheets, and
chronicles of *other* modules (`prompt_assembly.py:527-534`). Ordinary speech,
what an NPC told the party, unsworn agreements and unanswered questions do not.

Pending rolls have no record: `requestRoll` is only shape-checked
(`core/ai/action_handler.py:2569-2600`). The request lives in the transcript.

### Hooks today

- The current location JSON, `plotHooks` included, is sent every turn and every
  return (`core/ai/conversation_utils.py:884-891`).
- Side quests not yet started never appear in the plot block
  (`utils/plot_formatting.py:58-77`).
- The formatter writes `UPCOMING OBJECTIVES:` but the compactor looks for
  `[UPCOMING]:`, so the Narrator gets the objectives and then "No upcoming plot
  beats listed" (`plot_formatting.py:79-84`, `prompt_assembly.py:237-307`).

## Goals / Non-Goals

Goals: the two PRs in the proposal. Non-goals: as listed there.

## Decisions

### D1. Keep in-room compression, much later

Trigger at 60 exchanges and keep the last 40; only the two constants change.
`main.py` is untouched. Its comment at the save call still says 15+; it is a
measured file, so the comment is left.

### D2. One past record

In the hygiene step, derived summaries and chronicles are collected in history
order into one system message,
`=== PAST RECORD (already happened, oldest first; not the present scene) ===`,
with provenance lines and headers that claim present truth removed. The in-room
summary of the active location is labelled as this same place, earlier in the
current visit; everything else as earlier in the story. It is inserted before
the first non-system message, on normal turns and retries. Stored history is
unchanged. Reconciliation keeps excluding these blocks.

This deliberately reverses commit 6c72ef07 (2026-03-20), which hid them because
stale summaries were read as the current scene. The risk was their presentation
as assistant turns; one labelled system record is the smallest answer.

### D3. Older Dungeon Master notes carry the players' words only

`main.py` already trims the single-PC note (`truncate_dm_notes`,
`main.py:3133-3147`, run at `main.py:6670` and `3083`). It matches only content
starting `Dungeon Master Note:`. The roster note used by groups starts
`--- WORLD STATE ---` (`utils/multi_pc_dm_note.py:590`, chosen at
`main.py:7453-7463`), so every older four-PC note was sent in full. The
outbound compressors skip notes. The hygiene step now rewrites every roster
note but the latest to the same short form, outbound only.

### D4. Hooks are marked, not removed (PR2)

"The party has left this place" means `journal.json` holds a transition
checkpoint for this module and location name
(`cumulative_summary.py:140-197`). `adventureSummary` is not usable: 118 of 207
authored locations ship with one.

In the current location packet only:

- left before: keep `plotHooks`, marked by Python as already offered on an
  earlier visit (use only if the players ask or act on it);
- this place's unstarted side quests (`involvedLocations` naming this location
  or its area) show title and description until the party has left any place
  they are tied to (for an area, any of its locations); then title and mark only.

Project the plot in `conversation_utils.py` before formatting. Keep active
beats and show only direct `nextPoints` of active or completed beats (or entry
beats with no predecessor), subject to completed prerequisites. An entry beat
is eligible at the start, or later if its explicit prerequisites are met.
Also keep unstarted beats tied by `location` to the current location or area,
even if their prerequisites are not met; this is context, not permission to
advance the plot. There is no second line cap that can hide a selected beat.
The compact block keeps the completed count, the later-beats label, and the
hooks-are-offers line. Missing or malformed input omits plot context when it
cannot be rendered safely; malformed links retain active beats and the count
only. The shared formatter and earlier disk reads are unchanged. Module files
and plot status never change. A journal that failed to write leaves hooks unmarked.

### D5. Changing hooks is the weaver's job

The weaver (#282/#284) reads the departed visit and develops, pays off or drops
threads. No edit here and no new background agent.

## Risks / Trade-offs

- [A long stay in one room makes larger requests] -> accepted; bounded by 60.
- [A past record is read as the present] -> label, separate system message, and
  the current location packet stays authoritative; live check.
- [Refusal during the same visit] -> instruction only until the live session.
- [Two rooms share a name] -> both are marked; fails toward fewer pushes.
- [After 12 visits, 6 become one short chronicle] -> detail is lost there.
  Unchanged.
- [Summary calls read more text] -> the in-room and departure summaries see up
  to 60 stored exchanges, with full roster notes.

## Migration Plan

No data migration. PR1 then PR2. Rollback is a revert. Neither PR edits a
measured preflight file. Outbound bytes change, so goldens are regenerated
deliberately.

## Open Questions

Answered by the owner: earlier visits reach the Narrator (yes); larger requests
are bounded by 60/40 instead of removing compression; an instruction is enough
for same-visit refusal until the live session.
