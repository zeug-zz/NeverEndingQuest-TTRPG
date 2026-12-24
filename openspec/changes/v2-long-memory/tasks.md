# Tasks

Scope ruled by the owner: Hindsight, hybrid retrieval and bank fencing are deferred until after the release line. Each task is one builder task and one PR: characterize current behaviour, add a failing test, make it pass, run negative cases. The primary orchestrator verifies.

## 1. PR1 - Scene-relevant recall

- [x] 1.1 Implement `narrator-scene-relevant-recall` (design decisions 1-4). Verify in `scripts/test_narrator_p1_regression.py`, on the final outbound messages for one-PC and four-PC: old oath, old invention and same place return past a full block; non-hearer not credited; other campaign excluded; unchanged bytes with no match and with all events fitting; unreadable area file; party name ignored unless typed. Record the measured time at 2000 events.
  - Evidence: `test_narrator_p1_regression.py` 85 OK, goldens 4 OK, contracts 19 OK; scene recall at 2000 events 42.6 ms median, 47.6 ms max (local). After the match-order fix: 89 OK, 42.5 ms median, 43.8 ms max.

## 2. PR2 - Restore and reset leave no foreign memory

- [x] 2.1 Implement the `memory-save-restore-parity` delta. Verify in `scripts/test_memory_save_restore_worldlines.py` and `scripts/test_archive_zip_restore.py`: companion memory and chronicle added after a save are gone after restore, including archive-zip restores; an older save without companion memory keeps the current ones; a busy database leaves files unchanged.
- [x] 2.2 Implement the `campaign-reset-memory-backup-parity` delta on isolated data. Verify: backup holds uncheckpointed rows; database removed; same-named new campaign sees nothing old; surviving sheet records no old death; failed backup keeps memory.

## 3. PR3 - Explicit lookup agrees with recall

- [x] 3.1 After 1.1, implement the `narrator-memory-lookup-retrieval` delta. Verify: invented name found with attribution, other campaign excluded, duplicates merged, existing lookup tests still pass.
  - Evidence: `TestLookupRecall` (one-PC and four-PC) 6 OK; `test_narrator_memory_milestones.py` 63 OK; `test_narrator_p1_regression.py` 96 OK; goldens and request contracts OK after merging the recall ranking fix.

## Every PR

Run the focused tests, `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier core --jobs 1 --timeout 300`, `python3 scripts/check_ascii_compliance.py --summary-only` and `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-long-memory --strict`. No live gate is claimed; the two-session play check belongs to the orchestrator.
