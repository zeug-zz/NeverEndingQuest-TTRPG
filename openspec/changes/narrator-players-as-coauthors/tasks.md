# Tasks

## 1. PR1 - The Narrator remembers player offers

- [x] 1.1 After P1 story_moments, P1 PR3, and FR-23 named blocks land, implement both `narrator-player-contributions` requirements in the existing validator, event path, and prompt blocks. Verify both kinds, normalized input matching, rejection and logging of ambiguous speakers, rejection of wrong-speaker or invented words, the cap, and fail-open behavior. Required regression: record a contribution, save and reload, then assert that the next Narrator prompt recalls it with attribution in the bounded block. Check one-PC and multi-PC play.

## 2. PR2 - The Diary keeps who added what

- [x] 2.1 Implement `Confirmed Diary preserves player contribution attribution` using one column and the existing save/exit and rebuild paths. Verify save/exit and checkpoint reuse in `scripts/test_session_diary_mvp.py`. Required regression in `scripts/test_session_diary_rebuild.py`: replace Diary rows from the journal and verify each contribution's kind, character name, words, and chapter placement survive.

## 3. PR3 - Story so far gives character credit

- [ ] 3.1 Implement the `campaign-storyteller-chronicle-generation` delta in the existing compiler. Verify in `scripts/test_story_so_far_pdf_mvp.py` that confirmed contributions reach the prose input, Python renders them under the right chapters in generated and fallback output, and changing only a contribution changes the fingerprint.

Run focused suites with `.venv/bin/python` and finish with `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate narrator-players-as-coauthors --strict`.
