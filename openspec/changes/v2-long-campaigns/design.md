## Context

Read at main d74ff896. Line numbers below are for that commit.

### Live path today

1. Every save runs incremental compression (`main.py:4732-4761`). At 15
   exchanges since the last location transition it summarises all but the last
   5 (`core/ai/incremental_compression.py:34-35,101`). The saved file is what
   the next turn uses (`main.py:7936`). The summary is tagged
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

Goals: the three PRs in the proposal. Non-goals: as listed there.

## Decisions

### D1. Remove in-room compression

Delete the call in `save_conversation_history`, the module and its tests. The
exchange with a pending roll, an open choice or a scene fact then survives
because Python never removes it, with no record to maintain and no model asked
to remember.

Rejected: letting the existing summary through (it is model memory); keeping
exchanges from the oldest unanswered roll (needs new state, and open choices
have no structured form).

### D2. One past record for earlier visits

In the hygiene step, instead of discarding derived summaries and chronicles,
collect them in history order into one system message:
`=== EARLIER VISITS (past record, oldest first; not the present scene) ===`,
with provenance lines and headers that claim present truth removed. It is
inserted before the first non-system message, on normal turns and retries.
Stored history is unchanged. Reconciliation keeps excluding these blocks.

This partly reverses commit 6c72ef07 (2026-03-20), which hid them because stale
summaries were read as the current scene. The risk was their presentation as
assistant turns; one labelled system record is the smallest answer. History is
already per module (cleared on module transition), so no module filter.

At-location summaries in existing saves are included the same way.

### D3. Hooks fade by place, decided in Python

"The party has left this place" means `journal.json` holds a transition
checkpoint for this module and location name
(`cumulative_summary.py:140-197`). It is already written on departure and saved
with the game. `adventureSummary` is not usable: 118 of 207 authored locations
ship with one.

In the current location packet only:

- left before: omit `plotHooks`;
- first visit: add `sideQuests`, the unstarted side quests whose
  `involvedLocations` include this location (title and description).

In the compact plot block: recognise `UPCOMING OBJECTIVES:` and label it
"later beats in the module, not a route", and add one line: hooks are offers;
do not raise a declined or passed-by hook again; follow what the players chose.

A journal that failed to write leaves hooks as today. Module files and plot
status are never changed.

### D4. Changing hooks is the weaver's job

The weaver (#282/#284) reads the departed visit, including the offer and the
players' answer, and develops, pays off or drops threads. That covers "changes"
with no edit here. It does not cover D1-D3: its threads are possibilities about
a departed place, not a record of the session, and it cannot stop Python from
re-sending a hook. No new background agent.

## Risks / Trade-offs

- [A very long stay in one room makes large requests] -> accepted; no budget is
  invented. The live session records payload size.
- [A past record is read as the present] -> label, separate system message, and
  the current location packet stays authoritative; live check.
- [Refusal during the same visit] -> Python cannot detect it; the players' own
  words now stay in the transcript and the plot line tells the Narrator what to
  do. No guarantee beyond that.
- [Two rooms share a name] -> both fade together; fails toward fewer hooks.
- [After 12 visits, 6 become one short chronicle] -> detail is lost there.
  Unchanged; measured in the live session before anyone adds machinery.
- [PR1 before PR2] -> leaving a room still drops its talk until PR2.

## Migration Plan

No data migration. PR1 then PR2; PR3 is independent. Rollback is a revert.

PR1 edits `main.py`, so pinned preflight call-site lines and hashes need
re-characterising before the next booked run. PR2 and PR3 touch no measured
file but change outbound bytes, so goldens are regenerated deliberately. None
of the three touches `combat_manager.py`, `action_handler.py`,
`module_stitcher.py` or `action_predictor.py`.

Stream A: #282 adds a compose step and block names in `prompt_assembly.py` and
an import and call in `main.py`. Rebase on it. `world_weaver.py` is not edited.

## Open Questions

For the owner; recommendation in brackets.

1. Reverse the March rule for earlier visits (D2)? [Yes, as labelled record.]
2. Accept larger requests in long single-room stays (D1)? [Yes.]
3. Is an instruction enough for refusal within one visit, or should refusals be
   recorded as a new fact? [Instruction; revisit after the live session.]
