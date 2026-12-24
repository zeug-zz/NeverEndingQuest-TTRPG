# Design

## Context

- `core/memory/narrator_continuity.py:19-20,48-91,156-190`: 24 events and 4096 characters; keeping order is newest life event, oaths, introductions, decisions, older life events. Each tier is windowed in SQL to its newest 25, so an older relevant event is never read.
- `core/ai/prompt_assembly.py:111-113`: the block is built with no scene input, although `compose_narrator_prompt` has the history and party tracker.
- `core/memory/story_moments.py:181-195`: events keep `words`, `about`, `hearers` and unresolved names, but no place.
- `updates/save_game_manager.py:544-568,997-1024,591-623`: the memory database is packaged into saves and imported on restore. `:212-273` omits `data/companion_memories/`. `:1643-1655` does not clean chronicle or archive directories. `:1681-1738` copies gameplay files before importing memory.
- `utils/reset_campaign.py:98-105` copies only the main database file; nothing removes it. `core/memory/memory_retrieval.py` timeline queries have no campaign filter, and `session_diary_entries` has no campaign column.
- `core/ai/prompt_assembly.py:129-133`: milestones attach only to a system message containing `@DUNGEON_MASTER`; `prompts/system_prompt_compressed.txt` has none. Left alone here.

## Goals / Non-Goals

Goals: relevant recall and no foreign or later memory. Non-goals are in the proposal.

## Decisions

1. **Scene cues are a pure value** built from: the text after the last `Player: ` in the latest real user message (not the retry note), with the leading `[Name]:` tag removed; companion names from the tracker; NPC names at the current location in the area file; module, area and location IDs; the words of every player character and companion name, since the party is in nearly every event.
2. **Terms per event:** linked character display names, `about` (resolved or not), speaker, hearers, and `place`. A term matches as a whole phrase, case-folded, leading article dropped, at least three characters. Stored words are not fuzzy-matched.
3. **Place is captured going forward:** add `place` to the accepted-utterance payload from the turn's tracker snapshot. Older events simply lack it; no migration or backfill.
4. **One extra bounded read:** scan the newest 2000 committed events of the campaign in the same read-only snapshot, score in Python, and put up to 12 matches after the newest life events and before the existing order. Match order, strongest first, newest within each: (0) full non-party name typed; (1) one distinctive word of it typed (4+ letters, not on a small common-word list, not part of a party name); (2) an NPC of this location; (3) this place; (4) a party member typed, or a companion present. A rendered line over 1024 characters counts as unrenderable. With no match the existing path is unchanged, which gives the byte guarantee without a second renderer.
5. **Restore:** import memory first (after preflight), then clean and copy. Add the companion memory directory to essential files, and add chronicles and archives to the cleaned directories; the companion directory is cleaned only when the save carries companion memory (Overseer ruling). The existing pre-restore backup covers them, plus a SQLite-backup copy of the memory database; a later restore failure copies it back.
6. **Reset:** back up with SQLite's backup call, then delete the database and `-wal`/`-shm`. Clear `_life_transitions` on surviving sheets through the canonical sheet writer, otherwise startup delivery would re-record old deaths under the new campaign. The world seed bootstrap already recreates a missing database at next start.
7. **Lookup** reuses the PR1 matcher and line renderer.

**Simpler alternative considered:** raise the 24 and 4096 limits. It grows every request and still loses old events in a long campaign. **Deferred until after the release line (owner ruling), not cancelled:** Hindsight or embeddings; name and place matching covers the release-line gap without a service, cost or latency.

## Risks / Trade-offs

- Paraphrase ("the boat lady") will not match; lookup and recency still apply.
- A title-like name can over-match; the effect is reordering within a bounded block only.
- Events older than the newest 2000 are not considered; far above current history.
- A save that carries no companion memory (made before PR2, or before any companion had one) keeps the current ones, so later memories can survive such a restore.
- The scan runs before the request is sent. PR1 measures it at 2000 events; it must stay under 50 ms locally or the scan limit is lowered.

## Rollback

Each PR reverts on its own. `place` in old payloads is ignored by reverted code.
