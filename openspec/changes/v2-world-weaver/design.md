## Context

`compose_narrator_prompt` (FR-23 seam) is the only way in. There is no shared
background scheduler. The Narrator payload drops derived location summaries to
avoid poisoning, so weaver text must be labelled as possibility, not history.

## Decisions

### Trigger and flow

`main.py` calls `world_weaver.on_turn_end(party_tracker_data, history)` once,
in the between-turn cleanup BEFORE location-transition compression, so the raw
visit is still there. The function compares module + area + location id with the
last one it saw (room ids repeat across areas). No change, or first observation: no call (so startup and resume add
none). Change: copy the last 20 user/assistant messages (cap 6000 chars), the
departure world time and earlier threads, start one daemon thread and return.
A job already running means this departure is skipped. No queue, no retry, no
timer: time away never advances the world by itself.

### Storage

One JSON file, `modules/world_weaver.json`, written with `safe_write_json`:
campaign instance id, jobs used, last seen location, and records keyed by
module + area + location id (max 20, oldest dropped). Gitignored. Not `campaign.json`:
that is canonical state with a caching manager, and a background writer there
could overwrite it. Not `memory.db`: threads are not evidence, and stream B
owns that migration chain.

Isolation: a campaign id mismatch or missing id means no read, no write. Save
includes the file. Restore and reset delete it first and bump an in-process
generation, so a job started earlier cannot publish; restore then copies the
saved file back. This stops a future timeline leaking into a restored one until
Narrator P2 fencing exists.

### The weave

`llm.call("world_weaver", ..., allow_fallback=False)`, simple
tier, `low` Auto Router tier, with a `TASK_POLICY_SAMPLING` entry. Python parses
the text as JSON and accepts at most 3 threads with fields `who`, `wants`,
`sign`, `discover`, each a string of at most 200 chars. Threads whose `who`
matches a party member are dropped. Anything else invalid: keep the old record.

Instructions to the model: start from what players did, said and invented;
add to it and never revise it; never act for a player character; no death,
injury, loss of property, quest outcome or rules effect; no change to layout,
exits or routes and no settling of open facts (ADR-0034); change only what a
visitor could notice; every change has a discoverable reason.

`allow_fallback` (default True, existing callers unchanged) makes one provider
attempt, no empty-response retry, and re-raises instead of calling
`handle_provider_error` or a fallback provider. Without it, one background
timeout can tell players the AI provider switched. A plain skip in the weaver
is not enough: the router classifies the error, and arms the notice, before the
caller sees it, and no existing option avoids that.

### Narrator delivery

A new compose step inserts a system message before the latest player turn
(so the cached prompt prefix is unchanged) only when the current location has
a record: departure time, current time, the threads, and "possibilities,
not facts; Narrator-only; show signs, reveal reasons only when the characters
discover them; if player statements or game state disagree, they win; if
barely any time passed, show nothing; take no game action because of this".
At most 1200 chars. The step runs on retries too. Signs stay until the first
turn spent in the room ends (`signsShown`), then only who/wants/discover remain;
leaving clears the flag. It is never stored in conversation or chat history, journal or diary.
With no record or the switch off, outbound bytes are unchanged (goldens). Host
debug exports of the request do contain it.

### Limits and off switch

`ENABLE_WORLD_WEAVER` in `model_config.py` (off: no file read, call or block)
and `WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN = 500`. A job is counted before its
call. One job is one provider attempt. The cap counter is part of the state
file, so restoring a save restores its count.

Per turn: no added wait or call while the party stays put; about 300 extra
Narrator input tokens at a woven location; one background call of roughly 2k
input per departure. The call supplies no explicit output-token cap.

### Word travels

Ruling `neq-a-frozen-word-travels-20261228` permits an optional `carrier`
(same 200-char limit); invalid or party/companion-naming carriers alone are
dropped. The existing call asks for five short phrases instead of four; no
new call or tighter output budget is introduced (the old 700-token design
description did not match the current call).

Compare module/area/location identity and remember the display name separately.
Refresh each existing record's departure time/name when left, even without a
job. No moves or leftMove counters. On arrival, expire pending word and pick at
most one eligible thread: same module, another room, at least one game hour
since departure. Parse the tracker HH:MM:SS time and twelve named 28-day months
from `updates/update_world_time.py`; compare absolute calendar seconds, including
midnight, month and year rollovers. No existing elapsed-game-calendar helper was
found; unknown/unparsable dates do not travel. Pick longest-waiting record, key
as tie-break, then thread order. Re-weaving replaces threads and delivery marks.

Picking does not mark delivery. Rendering notes the offer; the next same-room
turn-end hook requires a new accepted assistant reply after the current user
turn, ignoring system notes and comparing the user/assistant transcript with
the previous hook. Refresh that baseline even when no word was offered. Mark
the unchanged source thread's index only in a successful atomic write, then
clear pending word. Failed/refused/exhausted turns have no new assistant reply
and keep offering. `main.py` appends accepted replies at 4424-4433 and appends
failure system notes after them (f033d12d); validation rejections go to the
separate rejected-turn log (7815 onward), not assistant history. No main.py edit.

Reuse the continuity module's room NPC/monster reader, committed life-event
ranking (newest died/resurrected per subject), and current mechanical sheet
state. A small read-only evidence helper adds no store/schema or canonical
mutation. Skip who matching room residents or known dead and exclude dead or
party carriers, at pick and render. Lookup failure suppresses only word.

Pending word lives only in-process, scoped to campaign and arrival room, and
leaving/invalidate/discard/Load/restore/restart clear it without delivery marks,
allowing a later pick. A failed arrival write installs no pending word.
Append a bounded 1200-char hearsay block (or show it alone): place, carrier,
who and sign, never wants/discover. Only a plausible present carrier may voice
it as unconfirmed hearsay; player statements/state win and it causes no action.
The existing local block remains unchanged; combined bound is 2402 chars.

### Preflight profiles

Startup and resume call counts do not change. Editing `main.py` moves the
pinned call-site line and hash, so profiles need re-characterisation before the
next booked run. A scripted departure now produces a `world_weaver` call:
the stub needs an explicit response for it, or the fail-closed stub marks the
run failed even though the game swallows the error.

### A person walks to another room

`goes_to` is an optional field of one thread; rooms are offered nearest first
(max 12) and only when the area lists named rooms, else the request is
unchanged. `utils/weaver_moves.py` holds the stay rule and the single write;
`on_turn_end` applies it on the game thread, so `main.py` is unchanged.

The thread waits in the record as `move` so the Narrator never hears of a walk
that has not happened; on success it joins `threads` and `moved` keeps the
reason for the destination while the person is there.

"Changed since the job started" compares who is listed in the two rooms, not
the file's bytes: the departure cleanup rewrites the left room's summary in the
same area file after nearly every departure. The pending cleanup is waited for,
since it skips a room that changed under it.

Name words that are trades, ranks or epithets are ignored by the plot check;
otherwise "Merchant's Dilemma" would pin every merchant. An unlisted title only
makes its bearer stay.

Left out: other areas or modules, leaving the map, re-description, prisoners,
`moveBackgroundNPC`. Known gaps: a promise made at the table but absent from
plot text rests on the prompt alone; Load restores only the saved module's
areas, as for all area state.

### Places change with game time

`utils/weaver_places.py`; `state["places"]`, keyed module:area:room, separate
from `records` so the 20-record cap and a re-weave never drop a held change.
One per room, two live per area, one of them a threat; 40 stored, ended ones
dropped first. No area file is written; area files are read for room names,
connectivity and residents.

Both later steps are written with the change, so time costs no call. `_pass_time`
runs in `on_turn_end` on the game thread, whether or not a job can run. One step
a turn and the next a day after it: a long rest does not jump to the end. While
the party is in the room the day restarts, so nothing changes as they step out,
and a deed done there reaches the weaver before the next step. A room without a
name is offered no change, as for moves.

The deed rule is the model's judgement; Python only requires `eased` or
`stopped` to carry a non-empty deed. An ended change stays stored (the model is
told never to restart it) until its room takes a new one; it is shown for three
game days. Both verdicts end the steps; only the wording differs.

Held signs share the weaver-signs news tier. News is marked told at the turn end
after it was rendered. The block is bounded to 1200 characters.

## Risks

- The 1200-char block limit holds three short threads; with long fields later
  threads are left out whole (the first is always shown).
- A thread narrated as hard fact, then dropped: later contradiction. Mitigation:
  keep the record while the party is there and feed it to the next weave.
- Python cannot check prose for mechanical claims. Structure, the block wording
  and existing action validators are the guard; the live session checks it.
- The narrator validator may reject a sign that the module does not mention.
  Check in the first live session.
- A deed is judged only by a job: if the worker is busy, capped or the call
  fails on that departure, the change goes on. The model may also call talk a deed.
- A proposal can repeat an ended change after its room is reused.
- Python does not check held lines for doors, quests, items or prices; the
  instruction and the existing action validators are the guard. The death check
  covers only a resident's name beside a death word.
- Player text can steer the weaver (prompt injection). Effect is bounded to
  narrative possibilities with no write access.

## Rollback

Set the switch off, or revert and delete the file. No migration. Owner items
are recorded in task 1.1.
