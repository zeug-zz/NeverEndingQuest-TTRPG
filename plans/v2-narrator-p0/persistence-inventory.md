# Narrator P0 Persistence Inventory

Inventory date: 2026-11-30

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`
(`git merge-base HEAD origin/main`). The runtime roots in scope are unchanged
from that baseline.

## Totals and scope

The required `rg` command returns 84 textual matches. AST inspection confirms
82 executable `json.dump(...)` calls; two matches are non-executable examples.
The inventory accounts for all 84 matches below rather than presenting the
regex count as 84 executable calls.

| Classification | Count |
| --- | ---: |
| persisted-state | 45 |
| debug-or-log-output | 32 |
| temp-file | 5 |
| unclassified (regex-only, not executable calls) | 2 |
| Total required `rg` matches | 84 |
| AST-confirmed executable calls (subset of the rows above) | 82 |

Of the 45 persisted-state calls, 44 bypass `safe_write_json()` /
`update_character_info()` and one is the `safe_write_json()` implementation
itself. No executable runtime call remains unclassified. The two
non-executable regex matches are separately identified below.

This is an audit-only deliverable. FR-24 says persisted-state sites are to move
to `safe_write_json()` or the record's canonical writer, while debug dumps,
JSONL logs, and temporary files stay with a one-line reason; it also requires
an allowlist guard test and file-by-file sequencing, with `core/combat/` waiting
for the SC owner (`plans/v2-fable-review.md:489-503`). No runtime remediation
is performed here.

Classification follows the final destination and use, not just the temporary
staging mechanism. A dump written to a temporary file and then replaced into a
durable state/artifact path is persisted-state. Such a site still bypasses the
canonical writer unless it is the `safe_write_json()` implementation. Reports
and request captures are debug-or-log-output; files confined to request temp
storage or an adaptation staging workspace are temp-file.

## Runtime call-site inventory

### Persisted state

| Source | Enclosing function | Destination path expression | Classification | Bypasses canonical writer? | Owner / track affected | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `core/ai/combat_compression_engine.py:128` | `_save_cache` | `modules/conversation_history/combat_compression_cache.json` | persisted-state | yes | FR-24; Narrator P1 compression cache | Cache is loaded by `_load_cache()` and reused; direct open/write. |
| `core/ai/combat_compressor.py:61` | `save_cache` | `self.cache_file` (default `modules/conversation_history/combat_user_message_cache.json`) | persisted-state | yes | FR-24; Narrator P1 compression cache | Cache is loaded and reused across compressor runs; direct open/write. |
| `core/ai/conversation_utils.py:1256` | `generate_chat_history` | `modules/conversation_history/chat_history.json` | persisted-state | yes | FR-24; Narrator P1 conversation/history context | Writes the filtered conversation projection consumed as history; direct open/write. |
| `core/generators/area_generator.py:1012` | `save_area` | `filename` (ModulePathManager area path) | persisted-state | yes | FR-24; Spatial S1 area overlay | Writes authored area data directly to its module area file. |
| `core/generators/area_generator.py:1015` | `save_area` | `map_filename` (ModulePathManager map path for `areaId`) | persisted-state | yes | FR-24; Spatial S1 map/overlay | Writes authored map data directly to its module map file. |
| `core/generators/chat_history_generator.py:58` | `generate_chat_history` | `modules/conversation_history/chat_history.json` | persisted-state | yes | FR-24; Narrator P1 conversation/history context | Script creates the shared chat-history file, which is read by character creation and session cleanup. |
| `core/generators/combat_builder.py:30` | `clear_json_file` | `file_path`: one of `modules/conversation_history/combat_conversation_history.json`, `second_model_history.json`, or `third_model_history.json` | persisted-state | yes | FR-24; Narrator P1 combat conversation history | Caller explicitly resets these stored conversation-history files to an empty list. |
| `core/generators/combat_builder.py:75` | `save_json` | `modules/encounters/encounter_{encounterId}.json` at the encounter-builder caller | persisted-state | yes | FR-24; Firelight G2 encounter projection / receipt consumer | Caller saves the newly generated canonical encounter; direct open/write. |
| `core/generators/combat_history_generator.py:58` | `generate_combat_chat_history` | `modules/conversation_history/chat_history.json` | persisted-state | yes | FR-24; Narrator P1 conversation/history context | Despite the script's `combat_chat_history.json` description, its actual target is shared `chat_history.json`, which is read by character creation. |
| `core/generators/location_generator.py:882` | `save_locations` | `filename` from `ModulePathManager.get_area_path(area_id)` | persisted-state | yes | FR-24; Spatial S1 area/location overlay | Updates the persisted area's `locations` field directly. |
| `core/generators/location_generator.py:890` | `save_locations` | `filename` from `ModulePathManager.get_area_path(area_id)` | persisted-state | yes | FR-24; Spatial S1 area/location overlay | Creates the area data file directly when it does not already exist. |
| `core/generators/module_builder.py:135` | `save_json` | `output_directory / filename` (module-local `party_tracker.json` fallback) | persisted-state | yes | FR-24; ModuleBuilder artifact; track depends on generated file | This branch is used when the path is not the canonical root party tracker; direct file write. |
| `core/generators/module_builder.py:138` | `save_json` | `output_directory / filename` | persisted-state | yes | FR-24; ModuleBuilder artifacts (S1 area/map and Narrator P1 plot/context, depending on caller) | Generic module artifact branch writes generated JSON directly; callers include areas, maps, plot, and reports. |
| `core/generators/module_builder.py:1812` | `ai_driven_module_creation` | `plot_file_path` (`module_plot.json` in the module output directory) | persisted-state | yes | FR-24; module plot / Narrator P1 narrative context | Writes the unified module plot directly to the output file. |
| `core/generators/monster_builder.py:108` | `save_json` | `file_name` (resolved module monster output path) | persisted-state | yes | FR-24; module monster artifact / identity contract consumers | Saves generated monster data to its resolved output path with direct open/write. |
| `core/generators/npc_builder.py:88` | `save_json` | `full_path` from `ModulePathManager.get_character_unified_path()` | persisted-state | yes | FR-24; character JSON / shared identity contract | Creates the NPC character record directly rather than using the character mutation API. |
| `core/generators/plot_generator.py:637` | `save_plot` | `filename` (default `plot_<sanitized-title>.json`) | persisted-state | yes | FR-24; module plot / Narrator P1 narrative context | Saves generated plot data for later module use; direct open/write. |
| `core/memory/memory_portability.py:121` | `export_memory_db_package` | `output_dir / "manifest.json"` | persisted-state | yes | FR-24; Narrator P2 portability seam (existing SQLite package only) | Manifest records the exported database hash, row counts, migrations, and campaign metadata. |
| `core/toolkit/monster_generator.py:439` | `_update_pack_manifest` | `manifest_path` | persisted-state | yes | FR-24; module toolkit pack metadata | Updates the pack manifest used by the toolkit. |
| `core/toolkit/pack_manager.py:64` | `_save_active_pack` | `data/active_pack.json` | persisted-state | yes | FR-24; module toolkit active-pack configuration | The manager loads this file at startup and rewrites the selected pack. |
| `core/toolkit/pack_manager.py:265` | `snapshot_live_static_media` | `backup_dir / "manifest.json"` | persisted-state | yes | FR-24; module toolkit static-media backup | Manifest is retained with the copied backup assets for later identification/restore. |
| `core/toolkit/pack_manager.py:415` | `create_pack` | `pack_dir / "manifest.json"` | persisted-state | yes | FR-24; module toolkit pack metadata | Creates a durable pack manifest alongside the pack contents. |
| `core/toolkit/pack_manager.py:568` | `import_pack` | `pack_dir / "manifest.json"` | persisted-state | yes | FR-24; module toolkit pack metadata | Persists source/import metadata after pack extraction. |
| `core/toolkit/pack_manager.py:719` | `activate_pack` | `backup_manifest_path` (`backup_dir / "manifest.json"`) | persisted-state | yes | FR-24; module toolkit pack backup | Persists backup identity/date in the copied pack manifest. |
| `core/toolkit/style_manager.py:47` | `_save_templates` | `data/style_templates.json` | persisted-state | yes | FR-24; module toolkit style configuration | The style manager loads these templates later; direct open/write. |
| `core/toolkit/video_processor.py:485` | `_update_pack_manifest` | `manifest_path` | persisted-state | yes | FR-24; module toolkit pack metadata | Updates the persistent pack manifest after video processing. |
| `core/validation/validate_module_files.py:1681` | `save_report` | `output_file` (default `module_path / "validation_report.json"`) | persisted-state | yes | FR-24; module publication validation artifact | The default is the module's `validation_report.json`, listed as a canonical publication artifact in `AGENTS.md`. |
| `updates/update_encounter.py:384` | `_finalize_encounter_update` | `modules/encounters/encounter_{encounter_id}.json` | persisted-state | yes | FR-24; Firelight G2 encounter projection / receipt consumer | Persists the updated canonical encounter directly before player publication. |
| `utils/compression/character_sheet_conversation_compressor.py:200` | `process_file` | `output_path` (`output_file` or, by default, the input conversation file) | persisted-state | yes | FR-24; Narrator P1 conversation context | Default behavior overwrites the selected conversation JSON with the compressed version. |
| `utils/compression/conversation_compressor_parallel.py:57` | `save_cache` | `self.cache_file` (default `modules/conversation_history/compression_cache.json`) | persisted-state | yes | FR-24; Narrator P1 compression cache | Cache is loaded and reused by the compressor; direct open/write. |
| `utils/file_operations.py:345` | `write_json` | `temp_path` (`f"{filepath}.tmp"`) then `filepath` via `_atomic_replace` | persisted-state | no | FR-24 canonical persistence boundary | This is the `safe_write_json()` implementation: it writes the temp file, flushes/fsyncs, then atomically replaces the destination. |
| `utils/location_path_finder.py:317` | `_process_external_connections` | `node_info["area_file"]` | persisted-state | yes | FR-24; Spatial S1 area/overlay | Writes modified area connectivity directly to the area file. |
| `utils/location_path_finder.py:323` | `_process_external_connections` | `backup_file` (`area_file` with `.json` replaced by `_BU.json`) | persisted-state | yes | FR-24; Spatial S1 authored area backup | Rewrites the matching backup area file directly when present. |
| `utils/module_context.py:291` | `save` | `filepath` (module context JSON) | persisted-state | yes | FR-24; ModuleBuilder module-context artifact | Serializes the module context to its persistent JSON path using direct open/write. |
| `utils/module_monster_authority.py:477` | `_write_json_atomic` | `file_path` (temp file in destination parent, then `os.replace` to `file_path`) | persisted-state | yes | FR-24; canonical module monster authority | It has its own temp-and-replace sequence, but does not use `safe_write_json()` or the record's canonical writer. |
| `utils/reset_campaign.py:277` | `reset_global_state` | `current_location.json` | persisted-state | yes | FR-24; campaign reset state | Reset routine writes the starting location as durable campaign state. |
| `utils/reset_campaign.py:286` | `reset_global_state` | `journal.json` | persisted-state | yes | FR-24; campaign reset state | Reset routine creates the empty journal as durable campaign state. |
| `utils/runtime_hydration.py:36` | `_write_json` | `path` (`live_file` in the hydration callers) | persisted-state | yes | FR-24; Spatial S1 live-area hydration | Startup hydration writes the merged live area payload directly to its runtime area file. |
| `utils/toolkit_final_reconciliation.py:379` | `persist_final_reconciliation_brief` | `workspace_dir / "final_reconciliation_brief.json"` (written via temp file and `os.replace`) | persisted-state | yes | FR-24; module toolkit adaptation report state | The named report is persisted in the adaptation workspace; its custom atomic writer is not the canonical JSON writer. |
| `utils/toolkit_final_reconciliation.py:431` | `persist_final_reconciliation_report` | `workspace_dir / "final_reconciliation_report.json"` (written via temp file and `os.replace`) | persisted-state | yes | FR-24; module toolkit adaptation report state | The report is retained for the workspace pipeline; its custom atomic writer is not the canonical JSON writer. |
| `web/web_interface.py:515` | `save_message_cache` | `MESSAGE_CACHE_FILE` (`modules/conversation_history/game_interface_cache.json`) | persisted-state | yes | FR-24; Network/player-web cache | Code explicitly loads the cache across server restarts; direct open/write. |
| `web/web_interface.py:2048` | `export_monsters_to_pack` | `manifest_path` (`pack_dir / "manifest.json"`) | persisted-state | yes | FR-24; module toolkit pack metadata | Persists the exported monster pack manifest. |
| `web/web_interface.py:2624` | `update_monster_description` | `compendium_path` | persisted-state | yes | FR-24; monster compendium / module content | Saves the updated compendium after a monster description change. |
| `web/web_interface.py:2688` | `promote_to_bestiary` | `compendium_path` | persisted-state | yes | FR-24; monster compendium / module content | Saves the promoted bestiary entry into the compendium. |
| `web/web_interface.py:5617` | `create_live_assets_backup_pack` | `manifest_path` (`backup_dir / "manifest.json"`) | persisted-state | yes | FR-24; module toolkit live-assets backup | Manifest is retained with the copied backup pack. |

### Debug or log output

| Source | Enclosing function | Destination path expression | Classification | Bypasses canonical writer? | Owner / track affected | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `core/ai/chunked_compression.py:213` | `chunked_compression` | `conversation_history_chunked_{timestamp}.json` | debug-or-log-output | - | Compression diagnostic output | Timestamped review export is paired with a generated compression summary; it does not replace canonical conversation history. |
| `core/ai/combat_compression_engine.py:399` | module `__main__` | `combat_compression_final_output.json` | debug-or-log-output | - | Compression diagnostic output | The test harness saves a full result for review. |
| `core/ai/combat_compressor.py:399` | `main` | `combat_conversation_compressed_test.json` | debug-or-log-output | - | Compression test output | Source labels this as a test output, not the stored conversation history. |
| `core/combat/bootstrap.py:918` | `_startup_provider_call` | `debug/api_captures/combat_messages_to_api.json` | debug-or-log-output | - | Combat request diagnostics | Gated by `debug_dumps_enabled()` and explicitly emitted as an export for debugging. |
| `core/combat/bootstrap.py:1144` | `_run_initial_scene_generation` | `debug/api_captures/combat_messages_to_api.json` | debug-or-log-output | - | Combat request diagnostics | Gated debug capture of the outgoing prompt messages. |
| `core/combat/combat_manager.py:754` | `write_debug_output` | `filename` (default `debug_second_model.json`) | debug-or-log-output | - | Combat diagnostics | Function is explicitly named debug output and catches/logs write failures. |
| `core/combat/combat_manager.py:2277` | `generate_chat_history` | `combat_logs/all_combat_latest.json` | debug-or-log-output | - | Combat history log | Destination is a combined combat log, not canonical encounter state. |
| `core/combat/combat_manager.py:3734` | `_run_combat_simulation_internal` | `debug/combat/validation_session_{timestamp}_{encounter}_attempts{count}.json` | debug-or-log-output | - | Combat validation diagnostics | Timestamped validation attempts are written under `debug/combat/`. |
| `core/combat/initiative_tracker_ai.py:164` | `generate_live_initiative_tracker` | `debug/api_captures/initiative_messages_to_api.json` | debug-or-log-output | - | Combat request diagnostics | Source explicitly describes this as an initiative request debugging export. |
| `core/combat/initiative_tracker_ai.py:193` | `generate_live_initiative_tracker` | `debug/api_captures/initiative_messages_to_api.json` | debug-or-log-output | - | Combat request diagnostics | Appends the assistant response to the same debug capture under the debug flag. |
| `core/combat/turn.py:1001` | `run_combat_provider_retry_stage` | `debug/debug_ai_response.json` | debug-or-log-output | - | Combat response diagnostics | Gated debug dump of the raw AI response. |
| `core/combat/validation.py:771` | `validate_combat_response` | `validation_messages_to_api.json` via `dependencies.export_open` | debug-or-log-output | - | Combat validation diagnostics | Written only when `debug_dumps_enabled()` is true and explicitly described as an export. |
| `core/combat/validation.py:825` | `validate_combat_response` | `debug/combat/validation_{timestamp}_{encounter}_attempt{n}.json` | debug-or-log-output | - | Combat validation log | Sanitized attempt data is written to the generated debug/combat log path and newline-terminated. |
| `core/generators/location_summarizer.py:672` | `save_summarization_report` | `output_file` (default `summarization_report.json`) | debug-or-log-output | - | Summarization report output | Stores summarization statistics/history as a report, not area or campaign state. |
| `core/validation/dm_complex_validator.py:229` | `main` | `response_file` with `.json` replaced by `_validation_report.json` | debug-or-log-output | - | Validator diagnostic report | Report describes a validation run against a response file. |
| `updates/update_encounter.py:528` | `_update_encounter_impl` | `debug/debug_encounter_update.json` | debug-or-log-output | - | Encounter update diagnostics | Contents are explicitly the raw AI response, written under `debug/`. |
| `utils/api_logger.py:76` | `log_api_call` | `MASTER_LOG_FILE` (JSONL append) | debug-or-log-output | - | API call log | Appends one JSON record and newline to the API log. |
| `utils/chat_monitor.py:169` | `export_entries` | `output_file` | debug-or-log-output | - | Chat-monitor export | Exports filtered monitor entries; destination is caller-selected, not a canonical state owner. |
| `utils/chat_monitor.py:263` | `main` | `args.file` | debug-or-log-output | - | Chat-monitor log | Explicit user-confirmed clear operation empties the selected chat log. |
| `utils/compression/agnostic_conglomerator.py:129` | `save_json` | `path` (CLI `--out-path` or `--report-path`) | debug-or-log-output | - | Offline compression output/report | Its callers write compressed outputs and analysis reports from the command-line tool, not canonical runtime records. |
| `utils/compression/ai_narrative_compressor_agentic.py:346` | `main` | `ai_compression_agentic_response.json` | debug-or-log-output | - | Compression analysis output | Saves the full model response for analysis. |
| `utils/compression/conversation_compressor_parallel.py:458` | `main` | `conversation_history_compressed_parallel.json` | debug-or-log-output | - | Compression review output | CLI output is saved separately for review and does not replace the stored history. |
| `utils/telemetry_logger.py:275` | `export_summary` | `filename` | debug-or-log-output | - | Telemetry report | Function exports collected telemetry statistics as a report. |
| `web/extensions/live_chat_monitor.py:48` | `setup_live_chat_monitor._init_live_chat_log` | `LIVE_CHAT_LOG_FILE` | debug-or-log-output | - | Live-chat log | Initializes an empty logger file only when it does not exist. |
| `web/extensions/live_chat_monitor.py:75` | `setup_live_chat_monitor.log_chat_event` | `LIVE_CHAT_LOG_FILE` | debug-or-log-output | - | Live-chat log | Appends bounded chat-monitor events to the log file. |
| `main.py:2893` | `validate_ai_response` | `debug/api_captures/main_validation_messages_to_api.json` | debug-or-log-output | - | Narrator request diagnostics | Source explicitly logs this as an exported validation request capture. |
| `main.py:2973` | `validate_ai_response` | `debug/quality_control/validation_pairs.jsonl` | debug-or-log-output | - | Validation JSONL log | Appends a validation pair and newline to the quality-control log. |
| `main.py:3041` | `validate_ai_response` | `debug/logs/prompt_validation.json` (append, newline-delimited) | debug-or-log-output | - | Prompt-validation log | Appends a prompt-validation record and newline. |
| `main.py:5092` | `get_ai_response` | `debug/quality_control/model_selection.jsonl` | debug-or-log-output | - | Model-selection log | Appends the model selection record and newline to a QC log. |
| `main.py:5230` | `get_ai_response` | `main_conversation_messages_to_api.json` | debug-or-log-output | - | Narrator request diagnostics | Source labels this root-level export as conversation messages for debugging. |
| `main.py:5359` | `get_ai_response` | `debug/quality_control/model_results.jsonl` | debug-or-log-output | - | Model-result log | Appends the model result record and newline to a QC log. |
| `main.py:5997` | `log_rejected_narrator_turn` | `debug/quality_control/rejected_narrator_turns.jsonl` | debug-or-log-output | - | Narrator validation log | Appends a rejected-turn record and newline to a QC log. |

### Temporary files

| Source | Enclosing function | Destination path expression | Classification | Bypasses canonical writer? | Owner / track affected | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `main.py:2814` | `validate_ai_response` | `Path(tempfile.gettempdir()) / "temp_validation_for_api.json"` | temp-file | - | Request staging only | Source labels it a temp file for API processing; it is not a canonical state destination. |
| `main.py:5109` | `get_ai_response` | `Path(tempfile.gettempdir()) / "temp_conversation_for_api.json"` | temp-file | - | Request staging only | Source labels it a temp conversation file for API processing. |
| `utils/module_monster_authority.py:886` | `materialize_authorized_monster_file` | `temp_context.name` from `NamedTemporaryFile(prefix="monster_context_", suffix=".json")` | temp-file | - | Module-generation subprocess input | Temporary context file is passed to the subprocess and is not the canonical monster output. |
| `utils/toolkit_adaptation_monster_guardrail.py:520` | `_write_staging_artifact` | `target_path + ".tmp"` then `os.replace` to `target_path` in the staging workspace | temp-file | - | Adaptation staging only | The guarded writer writes a staged artifact and replaces it within the build staging tree. |
| `utils/toolkit_adaptation_monster_guardrail.py:601` | `_generate_canonical_monster_in_staging` | `staging_path / ".adaptation_monster_context.json"` | temp-file | - | Adaptation staging only | Context is created in the staging tree for canonical monster generation, not in the live campaign owner. |

### Regex-only matches, not executable calls

These two rows account for the difference between the required regex count and
the AST call count. They are `unclassified` because no runtime destination is
written at either source location.

| Source | Enclosing context | Destination text | Classification | Bypasses canonical writer? | Owner / track affected | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `main.py:8737` | Commented-out setup snippet | `party_tracker_path` in commented code | unclassified (commented-out example; no executable call) | - | None | The complete line is commented out, so it cannot write party state. |
| `utils/file_operations.py:586` | Printed migration-guide example | `"file.json"` in the displayed sample | unclassified (string printed as example; no executable call) | - | None | The text is an argument inside `print(...)`, not a call expression. |

The `combat_history_generator.py:58` destination merits a follow-up in the
separately owned implementation review: its module docstring says
`combat_chat_history.json`, but the function writes the shared
`modules/conversation_history/chat_history.json`. This inventory records actual
behavior and does not change that code.

## Reproduction

The source baseline is `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
`git merge-base HEAD origin/main` returned that SHA, and
`git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core updates utils web main.py`
passed, confirming the in-scope runtime roots have no baseline delta.

Required count command (84):

```bash
rg -c 'json\.dump\(' --glob '*.py' core updates utils web main.py | awk -F: '{ n += $NF } END { print n }'
```

Per-file counts from the matching `rg -c` search (raw regex lines):

| File | Matches | File | Matches |
| --- | ---: | --- | ---: |
| `main.py` | 10 | `core/validation/validate_module_files.py` | 1 |
| `utils/api_logger.py` | 1 | `updates/update_encounter.py` | 2 |
| `core/validation/dm_complex_validator.py` | 1 | `web/web_interface.py` | 5 |
| `utils/telemetry_logger.py` | 1 | `utils/file_operations.py` | 2 |
| `utils/module_monster_authority.py` | 2 | `utils/chat_monitor.py` | 2 |
| `core/toolkit/style_manager.py` | 1 | `core/toolkit/pack_manager.py` | 5 |
| `utils/toolkit_adaptation_monster_guardrail.py` | 2 | `core/toolkit/monster_generator.py` | 1 |
| `utils/runtime_hydration.py` | 1 | `core/toolkit/video_processor.py` | 1 |
| `utils/module_context.py` | 1 | `core/generators/location_summarizer.py` | 1 |
| `core/generators/chat_history_generator.py` | 1 | `utils/reset_campaign.py` | 2 |
| `core/generators/area_generator.py` | 2 | `core/generators/plot_generator.py` | 1 |
| `core/generators/monster_builder.py` | 1 | `utils/toolkit_final_reconciliation.py` | 2 |
| `core/generators/npc_builder.py` | 1 | `core/generators/module_builder.py` | 3 |
| `core/combat/validation.py` | 2 | `utils/compression/ai_narrative_compressor_agentic.py` | 1 |
| `core/generators/combat_history_generator.py` | 1 | `utils/location_path_finder.py` | 2 |
| `utils/compression/agnostic_conglomerator.py` | 1 | `utils/compression/conversation_compressor_parallel.py` | 2 |
| `utils/compression/character_sheet_conversation_compressor.py` | 1 | `core/generators/combat_builder.py` | 2 |
| `core/combat/combat_manager.py` | 3 | `core/generators/location_generator.py` | 2 |
| `core/combat/turn.py` | 1 | `web/extensions/live_chat_monitor.py` | 2 |
| `core/ai/conversation_utils.py` | 1 | `core/combat/initiative_tracker_ai.py` | 2 |
| `core/combat/bootstrap.py` | 2 | `core/ai/chunked_compression.py` | 1 |
| `core/ai/combat_compression_engine.py` | 2 | `core/ai/combat_compressor.py` | 2 |
| `core/memory/memory_portability.py` | 1 |  |  |

`rg -n 'json\.dump\(' --glob '*.py' core updates utils web main.py` was also
run to inspect each matching source location. AST parsing of the scoped Python
files reports 82 executable `json.dump(...)` call expressions. The two
regex-only hits are `main.py:8737` (comment) and `utils/file_operations.py:586`
(printed example).

## Out-of-scope `scripts/` and root Python matches

The out-of-scope command
`rg -c 'json\.dump\(' --glob '*.py' scripts` reports 194 raw matches in 55
files. Per-file counts:

| File | Matches | File | Matches |
| --- | ---: | --- | ---: |
| `scripts/test_story_so_far_pdf_mvp.py` | 1 | `scripts/check_critical_narrative_evidence.py` | 1 |
| `scripts/test_step_2_1_trigger_integration.py` | 9 | `scripts/test_combat_surrender_exit_flow.py` | 1 |
| `scripts/test_remediate_background_feature_placeholders.py` | 6 | `scripts/test_static_media_strict_cache.py` | 2 |
| `scripts/test_ingest_optimizations.py` | 3 | `scripts/test_area_connectivity_validator_resolution.py` | 1 |
| `scripts/capture_evidence.py` | 2 | `scripts/test_player_quests_regeneration.py` | 2 |
| `scripts/test_runtime_area_hydration.py` | 2 | `scripts/test_session_diary_mvp.py` | 1 |
| `scripts/test_update_encounter_ops_runtime.py` | 3 | `scripts/test_accurate_ingest_monster_materialization.py` | 1 |
| `scripts/test_monster_reference_closure.py` | 9 | `scripts/test_party_npc_recruitment_identity_hardening.py` | 1 |
| `scripts/prepare_builder_from_backstage_audit.py` | 1 | `scripts/homebrew_materialize_monsters.py` | 1 |
| `scripts/test_players_diary_append_markdown.py` | 4 | `scripts/run_backstage_agent.py` | 1 |
| `scripts/test_toolkit_blueprint_seed_writer.py` | 4 | `scripts/test_session_diary_rebuild.py` | 4 |
| `scripts/test_step_4_3_negative_archive_failure.py` | 6 | `scripts/test_validator_monster_reference_hygiene.py` | 13 |
| `scripts/test_session_diary_runtime_hooks.py` | 1 | `scripts/homebrew_ingest_dev.py` | 1 |
| `scripts/test_turn_time_sync.py` | 2 | `scripts/test_toolkit_llm_final_reconciliation.py` | 3 |
| `scripts/test_module_semantic_authority.py` | 5 | `scripts/test_accurate_ingest_backstage_audit.py` | 3 |
| `scripts/test_ingest_reference_integrity_quarantine.py` | 4 | `scripts/test_audit_module_gameplay.py` | 19 |
| `scripts/test_module_sidebar_audit_failure_signals.py` | 1 | `scripts/test_memory_save_restore_worldlines.py` | 7 |
| `scripts/test_accurate_ingest_numillian_benchmark.py` | 1 | `scripts/test_journal_cadence_hardening.py` | 1 |
| `scripts/test_toolkit_blueprint_enrichment_patches.py` | 19 | `scripts/test_step_2_2_payload_integration.py` | 9 |
| `scripts/test_step_2_3_essential_preservation.py` | 6 | `scripts/test_memory_backfill_portability.py` | 4 |
| `scripts/test_module_authorized_monster_hydration.py` | 4 | `scripts/test_calendar_normalization.py` | 2 |
| `scripts/verify_world_narrative_routes.py` | 3 | `scripts/test_structural_blocker_routing.py` | 1 |
| `scripts/test_monster_reference_integrity.py` | 3 | `scripts/build_source_anonymous_atoms.py` | 1 |
| `scripts/test_module_semantic_probe_harness.py` | 2 | `scripts/extract_book_pdf_for_ingestion.py` | 1 |
| `scripts/test_spatial_coordinate_grounding.py` | 6 | `scripts/test_duplicate_return_narration_fix.py` | 1 |
| `scripts/test_runtime_playable_state_recovery.py` | 1 | `scripts/test_module_runtime_progression_validation.py` | 1 |
| `scripts/memory_management/compress_memories.py` | 1 | `scripts/homebrew_media_extract.py` | 1 |
| `scripts/step_players_diary_cadence_smoke.py` | 1 |  |  |

No root-level `*.py` file other than the in-scope `main.py` has a
`json.dump(` match.
