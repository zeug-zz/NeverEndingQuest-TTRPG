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

`llm.call("world_weaver", ..., max_tokens=700, allow_fallback=False)`, simple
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
At most 1200 chars. The step runs on retries too, so a shown sign does not
vanish. It is never stored in conversation or chat history, journal or diary.
With no record or the switch off, outbound bytes are unchanged (goldens). Host
debug exports of the request do contain it.

### Limits and off switch

`ENABLE_WORLD_WEAVER` in `model_config.py` (off: no file read, call or block)
and `WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN = 500`. A job is counted before its
call. One job is one provider attempt. The cap counter is part of the state
file, so restoring a save restores its count.

Per turn: no added wait or call while the party stays put; about 300 extra
Narrator input tokens at a woven location; one background call of roughly 2k
input and at most 700 output tokens per departure.

### Preflight profiles

Startup and resume call counts do not change. Editing `main.py` moves the
pinned call-site line and hash, so profiles need re-characterisation before the
next booked run. A scripted departure now produces a `world_weaver` call:
the stub needs an explicit response for it, or the fail-closed stub marks the
run failed even though the game swallows the error.

## Risks

- The 1200-char block limit holds three short threads; with long fields later
  threads are left out whole (the first is always shown).
- A thread narrated as hard fact, then dropped: later contradiction. Mitigation:
  keep the record while the party is there and feed it to the next weave.
- Python cannot check prose for mechanical claims. Structure, the block wording
  and existing action validators are the guard; the live session checks it.
- The narrator validator may reject a sign that the module does not mention.
  Check in the first live session.
- Player text can steer the weaver (prompt injection). Effect is bounded to
  narrative possibilities with no write access.

## Rollback

Set the switch off, or revert and delete the file. No migration. Owner items
are recorded in task 1.1.
