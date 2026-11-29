# Narrator P0 Compression Inventory

Audit date: 2026-11-30

## Baseline and discovery

The runtime source baseline is `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
The audited checkout is `2b8c7df3d470b60c550278ddf28b5ea8b7f6f843`;
`git merge-base HEAD origin/main` equals the source baseline, and
`git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core updates utils web main.py scripts`
returns 0. The runtime roots in scope therefore match the requested pre-FR-16
tree. This inventory describes that tree, not a later FR-16 checkout.

Required discovery command:

```bash
rg -n -i 'compress|conglomerat|summary|diary|story' --glob '*.py' core/ai core/memory core/memories utils main.py
```

Result: 3,685 matching output lines in 108 Python files. This is a deliberately
broad lexical discovery count, not a count of mechanisms, calls, or runtime
requests. The scope is `core/ai/`, `core/memory/`, `core/memories/`, `utils/`,
and `main.py`. The companion-memory script below is included because a live
caller in this scope invokes it.

Candidate whole-tree symbol search:

```bash
rg -n 'conglomerate_active_history|drop_temp_conglomerates|compress_for_api_call|compress_location_encounters|core\.ai\.conversation_compression|utils\.compression\.agnostic_conglomerator|from (core\.ai|utils\.compression) import .*?(conversation_compression|agnostic_conglomerator)' --glob '*.py' .
```

This search finds only definitions and internal CLI/helper references in the
two candidate files. To check for references outside their own implementations:

```bash
rg -n 'agnostic_conglomerator|conglomerate_active_history|drop_temp_conglomerates|conversation_compression|compress_for_api_call|compress_location_encounters' --glob '*.py' --glob '!utils/compression/agnostic_conglomerator.py' --glob '!core/ai/conversation_compression.py' .
```

Result: no matches. Neither candidate has an external Python import or
production caller in the audited tree. Both files remain present;
"removal candidate" is a status, not a deletion.

## Mechanism inventory

`D` means the session-diary source reader; `P` means the Players Diary
markdown reader; `S` means the Story So Far PDF reader. Their source contracts
are detailed below.

| Mechanism and baseline status | Caller and trigger | Input -> output destination | Model call | D / P dependency | S dependency | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Incremental current-location history compression; live and canonical | `main.save_conversation_history` checks before every history save. The compressor requires at least 15 valid user/assistant pairs in the current-location segment and keeps the latest 5 raw. The caller's first gate counts the full history; the compression method then selects and rechecks the current segment. | Conversation messages since the last location marker -> a location-provenance assistant summary replaces the older segment; the possibly compressed list is then saved to `modules/conversation_history/conversation_history.json`. | `llm.call(task="compression")`; one generated summary per successful compression. | D: conditional history fallback after source backfill, not preferred over journal rows. P: no, it reads `journal.json`. | Indirect only if D builds a confirmed entry from this history fallback. | `main.py:4786-4813`; `core/ai/incremental_compression.py:83-133,135-223,225-295`; `core/memory/memory_ingest.py:652-687,800-823`; `core/memory/session_diary.py:1206-1262` |
| Location-transition conversation compaction; live and canonical | `main.check_and_process_location_transitions` handles an unprocessed location departure. | Messages between the prior transition/summary/system boundary and the departure marker -> one `=== LOCATION SUMMARY ===` assistant message in the returned history; main saves the resulting history. | `generate_location_summary` makes `llm.call(task="adventure_summary")`. | D: conditional history fallback after backfill. P: no. | Indirect only through a confirmed D entry sourced from the history fallback. | `main.py:3210-3216,3308-3358,7088-7098`; `core/ai/cumulative_summary.py:666-805`; `core/memory/memory_ingest.py:800-823` |
| Location-transition journal summary; live and journal-backed | The same transition handler calls `generate_enhanced_adventure_summary` before compacting history. | The location's conversation segment -> enhanced journal entry appended to `journal.json` by `update_journal_with_summary`. | First `generate_location_summary`, then `_enhance_summary_for_journal`; both use `llm.call(task="adventure_summary")`. The enhancer falls back to the first summary on failure. | D: yes, journal is the preferred source. P: yes, it reads journal entries. | Indirect through a confirmed D entry. | `main.py:3308-3327`; `core/ai/cumulative_summary.py:288-341,808-885,888-983`; `core/memory/memory_ingest.py:355-407`; `core/memory/players_diary.py:180-238` |
| Startup repair of missing location summaries; live | `main.py` calls `check_and_compact_missing_summaries` during startup. It processes completed location segments with a departure marker and no existing summary; the current active location is skipped. | Historical conversation segments -> inserted location summary in conversation history, plus an enhanced journal entry where generation succeeds. Main subsequently saves history. | `generate_location_summary` uses `task="adventure_summary"`; the journal side also calls the enhanced-summary path (up to two more summary calls). | D: yes through the journal write; history backfill is a fallback. P: yes through the journal write. | Indirect through a confirmed D entry. | `main.py:6543-6550`; `core/ai/cumulative_summary.py:1094-1235,1255-1360`; `core/memory/session_diary.py:1206-1262` |
| Long-rest journal checkpoint; live and journal-backed | `core.ai.action_handler` invokes it after a successful long rest with rest results; duplicate or empty deltas are skipped and failures are fail-open. | Unjournaled candidate conversation messages -> enhanced entry in `journal.json`. | `generate_enhanced_summary_from_messages` calls `generate_location_summary` and `_enhance_summary_for_journal`, both `llm.call(task="adventure_summary")`. | D: yes, journal is preferred. P: yes. | Indirect through a confirmed D entry. | `core/ai/action_handler.py:3507-3558`; `core/ai/cumulative_summary.py:986-1091,330-341,288-327,888-983` |
| Chunked location-chronicle compression; live and canonical | Main checks after location transitions (including processed older transitions). It requires `ENABLE_AUTO_COMPRESSION` and at least `COMPRESSION_TRIGGER=12` location summaries after the latest chronicle; it compresses `CHUNK_SIZE=6` oldest summaries. | The selected location-summary range and intervening messages -> one chronicle, first written to a timestamped output and then copied over canonical conversation history. A markdown report and optional backup are also written. | `LocationSummarizer.summarize_transition_group` calls `llm.call(task="location_summarizer")` with retry handling. | D: conditional history fallback after backfill. P: no. | Indirect only through a confirmed D entry made from history fallback. | `main.py:3334-3347,7100-7115`; `core/ai/chunked_compression_integration.py:26-107`; `core/ai/chunked_compression.py:102-213`; `core/ai/chunked_compression_config.py:10-17`; `core/generators/location_summarizer.py:55-109,455-540` |
| Standard parallel prompt compression; live and outbound-only | Main selects it when `COMPRESSION_ENABLED` and the multi-PC condition is false, both for the DM prompt and for validation payloads that pass `get_validation_compression_decision`. | Temporary copy of conversation history or validation messages -> outbound `messages_to_send` / `validation_messages_to_send`; a cache is saved under `modules/conversation_history/compression_cache.json`. It does not write the compressed copy back to canonical history. | Orchestrator has no direct model call; it delegates selected sections to the agentic narrative and location compressors below. | D: no; compressed copy is not persisted as diary input. P: no. | No. | `main.py:2764-2880,5098-5162`; `utils/compression/conversation_compressor_parallel.py:29-61,78-140,142-202,250-430` |
| Multi-PC prompt compressor; live in this baseline, outbound-only | Same DM and validation call paths as the standard compressor. In this baseline main selects it only when `MULTIPLAYER_MODE` is true and at least one message has an `active_pc` tag. It retains the latest 8 exchanges raw. | Temporary history/validation copy -> PC-tagged outbound messages and `multi_pc_compression_cache.json`; no write to canonical history. | Inherits the standard compressor's location and agentic narrative calls. | D: no. P: no. | No. | `main.py:2816-2858,5111-5150`; `utils/compression/multi_pc_conversation_compressor.py:32-49,84-202,353-564,584-609` |
| Character-sheet flatlist conversion; nested in the parallel compressors | Runs before section compression whenever either parallel compressor is selected. | Matching character-sheet system messages plus character JSON read from the character directory -> flatlist replacements in the outbound history copy. | No model call; `core.ai.character_sheet_compressor.format_flatlist` is deterministic. | D: no. P: no. | No. | `utils/compression/conversation_compressor_parallel.py:258-265`; `utils/compression/multi_pc_conversation_compressor.py:377-384`; `utils/compression/character_sheet_conversation_compressor.py:74-90,92-152,154-174`; `core/ai/character_sheet_compressor.py:101-120` |
| Agentic narrative section compression; live as a parallel-compressor helper | Called on extracted campaign-context and location-summary sections that are not classified as location JSON. | Section narrative -> cached replacement text in outbound history only. | `llm.call(task="compression")`; one format retry is allowed. | D: no. P: no. | No. | `utils/compression/conversation_compressor_parallel.py:97-140,155-178`; `utils/compression/ai_narrative_compressor_agentic.py:172-263` |
| Location JSON compression; live as a parallel-compressor helper | Called for extracted assistant messages containing `Current Location:` JSON; system-role current-location JSON is explicitly skipped by the standard extractor. | Location JSON string -> cached compressed text in outbound history only. | `llm.call(task="location_compression")`; `max_retries=2` permits up to 3 calls. | D: no. P: no. | No. | `utils/compression/conversation_compressor_parallel.py:97-109,180-199`; `utils/compression/location_compressor.py:102-169` |
| Companion-memory compact projection; live | `update_journal_with_summary` runs the script after a journal entry is written when party NPCs exist; `initialize_memories` also runs it after initial memory generation. | `data/companion_memories/*_memories.json` records -> compact abbreviated JSON at `data/companion_memories/memories_compressed.json`. | No model call; deterministic transformation. | D: no direct dependency. P: no direct dependency. | No direct dependency. | `core/ai/cumulative_summary.py:934-975`; `core/memories/initialize_memories.py:83-104`; `scripts/memory_management/compress_memories.py:67-116,176-221,223-366`; `core/ai/conversation_utils.py:466-534,650-705` |
| Combat user-message compression; implementation present but no production caller found | Explicit `process_combat_conversation` use in tests/fixtures and the module's own CLI only; no production import/call found outside those paths. | Copy of combat conversation messages -> compact combat-tag messages for AI use; source history is not modified. | `CombatCompressor` calls `llm.call(task="compression")`, with a format check and persistent cache. | D: no production dependency. P: no. | No. | `core/ai/combat_compressor.py:247-279,385-394`; `core/ai/combat_compression_engine.py:103-111,134-193`; `scripts/test_combat_turn_commit.py:2252-2263`; `scripts/combat_latency_fixtures.py:1885-1900` |
| Legacy `adv_summary.py` summary/update CLI; manual/standalone, no main-runtime caller found | Invoked only through its `__main__` argument path in the audited runtime search; tests exercise the functions. | Conversation and location inputs -> journal entry plus updated module area/location JSON; debug/intermediate summary files are also written. | `generate_adventure_summary` and `update_location_json` each use `llm.call(task="adventure_summary")`. | D: journal output can be ingested. P: journal output can be read. | Indirect through a confirmed D entry. | `core/ai/adv_summary.py:132-353,407-519,521-574`; `scripts/test_llm_router_remaining_callsite_contracts.py:1009-1094` |
| Cumulative current-session summary helper; no production caller found | `get_cumulative_adventure_summary` can be explicitly called; no live caller was found in the audited production roots. | Current conversation history -> formatted cumulative summary string returned in memory. | Calls `generate_location_summary` once per qualifying location segment (`task="adventure_summary"`). | D: no direct dependency; no journal write. P: no. | No. | `core/ai/cumulative_summary.py:444-525,528-595,598-636`; search for `get_cumulative_adventure_summary(` |
| `UltraCompressor`; offline deterministic utility | Module self-test/CLI only; no production caller found. | Narrative text or conversation list -> indexed `@C/@L/@S/@I/@R` and `EVT` text returned to its caller. | No model call. | D: no. P: no. | No. | `core/ai/ultra_compressor.py:70-141,480-525,528-564`; search for `compress_narrative(` and `batch_compress_conversations(` |
| `agnostic_conglomerator.py`; removal candidate only | No code import/caller found by the candidate search; its own CLI can explicitly analyze or write a supplied file. | Supplied conversation JSON -> deterministic temporary conglomerate pair in a supplied output file. | No model call. | No live dependency found. | No live dependency found. | `utils/compression/agnostic_conglomerator.py:7-16,279-416,488-564`; candidate search above |
| `conversation_compression.py`; removal candidate only | No code import/caller found by the candidate search; `compress_for_api_call` has no production caller. | Conversation history copy -> compressed copy if called manually; may delegate to `DynamicCompressor` or `block_location_compressor`. | No direct `llm.call` in this module; delegated implementation is not active in the current runtime call graph. | No live dependency found. | No live dependency found. | `core/ai/conversation_compression.py:13-27,53-65,101-171`; candidate search above |

### FR-16 baseline hazard

The current baseline has two multi-PC selection sites in `main.py`; both use
`MULTIPLAYER_MODE` plus presence of an `active_pc` tag. The separately defined
`should_use_multi_pc_compression` also checks party size, but main does not call
that helper. FR-16 targets a single tabletop runtime with one PC as the
regression floor and removes party-size gates; consequently, the compressor
eligibility and one-PC prompt path can change when FR-16 merges. Do not treat
this baseline selection as the post-FR-16 contract or alter it in this
documentation task. See `main.py:2816-2832,5111-5128`,
`utils/compression/multi_pc_conversation_compressor.py:584-609`, and
`plans/v2-fable-review.md:400-422,612-626`.

The effective chunked-compression settings are 12 summaries and 6 summaries
per chunk in `chunked_compression_config.py`. The module docstring and function
docstring still describe 15 and 8; those comments are stale relative to the
imported runtime constants. Re-run this inventory after the FR-16 baseline
changes, and resolve the chunked threshold/comment mismatch in its owning
runtime task rather than silently treating the comments as configuration.

## Diary and Story reader contracts

These are downstream readers, not additional conversation-history compressors:

| Reader | Source and precedence | Output / model | Consequence for this inventory | Evidence |
| --- | --- | --- | --- | --- |
| Session Diary | Before draft refresh, save confirmation, exit confirmation, and rebuild, `_refresh_diary_source_history` backfills journal, conversation, and combat history. A checkpoint source packet prefers journal rows; it falls back to conversation/combat history only when the journal window has no rows or its rows are all filtered. | `session_diary_entries` draft/confirmed rows. When enabled, `_generate_checkpoint_summary` uses `llm.call(task="summaries")`; otherwise/failure uses deterministic fallback. | Journal-writing mechanisms feed this reader directly. Persisted conversation-history compression can affect it only through history backfill fallback, not from prompt-only compression. | `core/memory/session_diary.py:167-181,1206-1262,1473-1569,1591-1652,2107-2120,2535-2558`; `core/memory/memory_ingest.py:690-823` |
| Players Diary | Reads `journal.json` entries and formats date/time/location/summary text; it does not read conversation history or compressed prompt payloads. | `data/players_diary.md` and bookmark. LLM generation is optional via `llm.call(task="summaries")`. | Journal output from transition, long-rest, startup-repair, and standalone legacy summary paths is eligible input; canonical history compaction alone is not. | `core/memory/players_diary.py:180-238,287-387,422-459`; `web/routes/memory_routes.py:120-128` |
| Story So Far PDF | Reads only `session_diary_entries` with `status='confirmed'`; it does not read conversation-history JSON or `journal.json` directly. It also reads current party/location/plot context. | Story text and cached PDF keyed by confirmed-entry fingerprint. Uses `llm.call(task="summaries")` with deterministic fallback. | Any compressor can affect Story only indirectly if its output enters a session-diary source, is summarized into a confirmed diary entry, and that entry is selected by the Story reader. | `core/memory/story_so_far_compiler.py:116-163,181-204,207-248,251-341,502-556,600-617`; `web/routes/memory_routes.py:143-147` |

## Verification record

| Check | Result |
| --- | --- |
| Required discovery command above | 3,685 matching output lines across 108 Python files |
| Baseline merge-base and runtime-root equality | PASS: merge-base is `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`; runtime-root diff against that SHA is empty |
| Candidate caller/import search above | No matches; both named files are present and only labeled removal candidates |
| Scope | Python discovery roots listed above, on the specified pre-FR-16 source baseline; no runtime files changed by this audit |
