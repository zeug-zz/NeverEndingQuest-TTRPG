# Design

## Context

- `web/web_interface.py:3472-3492` (`handle_user_input`) reads the submitted character and tags the queued input `[Name]: text`; missing names and onboarding input remain untagged. The tag alone does not verify PC identity.
- In P1, `core/memory/committed_events.py:59-79` accepts only `oath` for `accepted_utterance`; `:157-187` requires canonical character IDs and puts evidence verification on the caller. The API also currently requires a subject (`:199-207`), which must not force a guessed entity for a player offer.
- `core/memory/session_diary.py:1863,1935-1939` (`confirm_diary_for_save`) and `:2107,2183` (`confirm_diary_for_exit`) use journal checkpoint windows. `:2535,2557-2582,2674-2681` (`rebuild_diary_from_journal`) groups `journal.json` entries and replaces rows; candidate IDs are journal positions (`:588,618-628`), not committed-event IDs.
- `core/memory/story_so_far_compiler.py:116` (`_load_confirmed_entries`) selects confirmed rows; `:166` (`_compute_confirmed_fingerprint`) fingerprints the loaded entries; `:207-240` passes entries to the storyteller. `:344` (`_build_fallback_story`) renders ordered diary summaries, while `:523-540` selects one generated or fallback prose body today.

## Goals / Non-Goals

Keep verification and recall in P1, chapter attribution in the existing Diary, and credit rendering in the Story so far compiler. Recording a statement cannot authorize canon changes (ADR-0027); no separate store or publication path.

## Decisions

1. **PR1:** Extend P1's validator and accepted-speech event path. Resolve the speaker to a PC from the originating typed input, then match normalized words against that input before recording. Extend the existing story-moments prompt block through FR-23 to invite building on offers. Recall verified records in P1 PR3's bounded block as what the PC said.
2. **PR2:** Add one contribution column to `session_diary_entries`, wired through `session_diary.py`; the schema is owned by `core/memory/memory_db.py:420`. Existing rows without contributions read as empty. Use verified P1 records with durable source linkage to the existing journal windows/groups so rebuilds can recover credit after replacing Diary rows. Do not equate journal positions with P1 event IDs or re-extract contributions from summaries.
3. **PR3:** Load contributions with each confirmed entry so the existing fingerprint includes them. Feed them into chapter prose as attributed statements, and preserve chapter-to-entry correspondence when assembling generated and fallback text so Python can place credits beneath the correct chapter.

**Simplest alternative considered:** Rely on existing narration and summary prose to remember and credit player ideas. That cannot verify the speaker, preserve attribution on rebuild, or guarantee visible credit when generated prose omits it.

## Risks / Trade-offs

Credit follows the active tab and uses the character name; the system does not correct a valid but unintended tab selection. Unverifiable attribution is dropped and ambiguous speakers are logged. Editing and veto are deferred until after New Year.
