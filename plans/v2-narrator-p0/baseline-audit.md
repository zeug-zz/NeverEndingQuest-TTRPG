# Narrator P0 Baseline Audit

Audit date: 2026-11-30

## OD-3 approval and disposition

**Narrator P0 in the main checkout: RATIFIED.** Ruling
`neq-od3-narrator-p0-ratified-20261129`, recorded 2026-11-29 15:14:14Z by the
Overseer under the owner's standing instruction to act on Overseer
recommendations, explicitly ratifies the OD-3 portion needed by FR-12. Record
this as an approval, not as pending (`.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:671-673`).

This does not decide the remainder of OD-3: naming the Firelight G1 toolchain
and release download, or the Firelight G0 latency budget, remains FR-13 scope.
OD-8 is also not decided by this ruling. Do not infer authorization to rename
Narrator gates N0-N6, measure Firelight G1, or take a live capture. The FR-12
extensions and those boundaries are recorded in `plans/v2-fable-review.md:316-361`
and `:364-379`.

## Baseline identity and dirty-tree ownership

The source baseline is tree-base commit
`ce6fdccde2b5df38cfef94a85e4a1c4d04518189` (2026-11-26,
`test: retain safe player snapshot diagnostics (#179)`). On branch
`docs/fr12-narrator-p0`, `HEAD=df742880df71ad910969cc0239e0f794b638fe0b`
(2026-11-29, `openspec: add narrator-p0-contracts change (FR-12)`) and
`git merge-base HEAD origin/main` returns the source baseline SHA. The change
artifacts are committed on top of the base; HEAD is not expected to equal the
source baseline.

The amended source check
`git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core updates utils web main.py scripts`
returns exit 0. `git diff --stat` across the two commits shows only the five
`openspec/changes/narrator-p0-contracts/` scaffold files. Thus the runtime roots
used by this audit are unchanged from the requested tree base.

The status below was captured before this audit file was created. There were no
modified tracked files. These pre-existing untracked paths belong to relay or
watcher tooling and are outside this task; they were not edited:

| Status path | Ownership |
| --- | --- |
| `plans/references/` | Pre-existing relay/reference work |
| `plans/relay-plan.md` | Pre-existing relay tooling |
| `plans/skill.md` | Pre-existing relay tooling |
| `scripts/run_overseer_watcher.py` | Pre-existing watcher tooling |
| `scripts/test_overseer_watcher.py` | Pre-existing watcher tooling |

The final verification status also includes this task's edits to `tasks.md` and
`design.md`, plus the new `plans/v2-narrator-p0/baseline-audit.md`; these are
owned by this task, not pre-existing dirty work.

## Reproducible source inventory

The required `rg -c` searches were run in the audited checkout. Counts are
aggregate matching lines across the per-file `rg -c` output, not counts of
provider requests:

| Command | Scope | Result |
| --- | --- | --- |
| `rg -c 'llm\.call|retry|attempt|provider' main.py core/ai core/memory --glob '*.py'` | `main.py`, `core/ai/`, `core/memory/` Python | 10 files, 162 matching lines |
| `rg -c -i 'memory|context|save|export|restore|switch' main.py core/ai core/memory updates web --glob '*.py'` | `main.py`, `core/ai/`, `core/memory/`, `updates/`, `web/` Python | 65 files, 2,632 matching lines |

For the call-site inventory, the direct search was:

```bash
rg -n 'llm\.call\(' main.py core/ai core/memory --glob '*.py'
```

It found 23 source locations in 10 files. Fallback branches are counted as
separate source locations; these are not 23 guaranteed network requests.

| Surface | Call locations | Role in current flow |
| --- | --- | --- |
| `main.py` | 446, 539, 2922, 3629, 5300 | Arrival and transition narration, response validation, module summary, and primary DM response |
| `core/ai/action_handler.py` | 1179, 2326, 4696 | Action handling, transition narration, and background NPC movement |
| `core/ai/adv_summary.py` | 239, 472 | Location JSON update and adventure summary |
| `core/ai/combat_compression_engine.py` | 163 | Combat text compression |
| `core/ai/cumulative_summary.py` | 316, 583 | Journal enhancement and location summary |
| `core/ai/incremental_compression.py` | 191 | Conversation compression |
| `core/ai/transition_validator.py` | 169 | Location-transition validation |
| `core/memory/session_diary.py` | 891, 919, 1508, 1536 | Chapter and checkpoint summaries, including fallback call sites |
| `core/memory/players_diary.py` | 313, 347 | Player diary generation and fallback |
| `core/memory/story_so_far_compiler.py` | 272, 304 | Story compilation and fallback |

### Retry and fallback layers

- The main gameplay loop permits up to five narrator response attempts for a
  player input (`main.py:8101-8125, 8234-8248`). Validation retries carry a
  retry-local correction note, which is appended to that request but not saved
  to conversation history (`main.py:5217-5226`).
- Response validation has its own loop of up to three `dm_validation` calls per
  `validate_ai_response` invocation (`main.py:2898-2929`). Do not conflate
  validator calls, gameplay retries, router transport attempts, and the `rg`
  line counts.
- The primary DM call sets `empty_retry_limit=2` (`main.py:5298-5308`).
  `utils/provider_response_recovery.py:32-34` defines two empty-transient
  retries. The router disables SDK-internal retries (`utils/llm_router.py:691-696`),
  can use one configured provider fallback (`:699-711, 1000-1026`), and bounds
  auto-profile empty-response SDK invocations to twice the per-provider
  attempts (`:882-913`). With the two-retry setting and one fallback, that cap
  is six SDK invocations; actual attempts depend on response and provider
  outcomes.
- `core/ai/adv_summary.py:229-245` makes up to three attempts for its location
  JSON update. Session diary and Story compilation have separate fallback
  `llm.call` branches when provider recovery allows fallback
  (`core/memory/session_diary.py:915-933`;
  `core/memory/story_so_far_compiler.py:300-318`).
- Campaign milestones are injected into the primary DM system message only
  when `validation_retry_count == 0` (`main.py:5198-5215`). The retry receives
  transient correction, but not a fresh milestone block through this guarded
  injection path. This is a baseline seam to evaluate against the plan's
  requirement that retries retain continuity context, not a causal diagnosis.

## Memory, context, save, export, restore, and switch paths

### Memory and prompt context

- Current durable local memory is SQLite at `data/memory.db`
  (`core/memory/memory_db.py:24`), with entities, aliases, memory events,
  provenance, and diary tables (`:138-163, 198-224, 327-335, 420-437`).
- `build_campaign_milestones` ranks and bounds the event pack (default maximum
  15), and `get_entity_timeline` provides ranked entity history
  (`core/memory/memory_retrieval.py:111-167, 170-190`). `main.py:5198-5210`
  adds the milestone block to the DM system message on the initial attempt.
- `get_context_memories` provides a scene-aware, bounded SQLite retrieval API
  (`core/memory/memory_retrieval.py:317-405`). It is used for social continuity
  in `build_return_memory_pack` (`core/memory/party_transition_memory.py:554-625`),
  which the returning-PC route uses to build narration context
  (`web/routes/tabletop_party_routes.py:598-626`). The scoped search found no
  direct call from `main.py` or `core/ai/`.
- `lookupMemory` is dispatched in `core/ai/action_handler.py:158, 1356,
  3616-3617`. It reads entity names, fetches up to five timeline rows per
  entity, deduplicates, then returns up to eight events (`:1366-1400`); this
  function does not consume query text. The planning audit also identifies
  query-sensitive lookup as unfinished work (`plans/v2-narrator.md:117-120`).
- Companion memory has a projection path in
  `core/ai/conversation_utils.py:509`; projected companion packets are
  assembled at `:689`. Campaign summaries are injected as system messages from
  `modules/campaign_summaries/` (`:96-154`).
- Conversation history is stored at
  `modules/conversation_history/conversation_history.json`
  (`main.py:228`). `save_conversation_history` applies incremental
  compression when its trigger is met and writes through `safe_json_dump`
  (`main.py:4786-4813`). Session/player diaries and Story compilation are
  additional summary paths under `core/memory/`.

### Save, export, restore, and module transition

- `SaveGameManager` uses the local SQLite memory portability helpers and
  confirms a session-diary checkpoint (`updates/save_game_manager.py:82-96,
  166-204`). A save copies selected files, exports `memory_db_package/`, then
  confirms the diary and refreshes the package after a successful checkpoint
  (`:907-1025`).
- `core/memory/memory_portability.py:67-121` copies `memory.db` into a
  package and writes a manifest with hash, row counts, migrations, campaign
  metadata, and `source_db_path`. Validation checks the manifest and database
  hash (`:137-180`); import begins at `:195`.
- Restore preflights the memory package before delegating to the shared restore
  path (`updates/save_game_manager.py:569-622, 1097-1134`). Full-save archives
  include the memory package (`:737-858`); archive restore validates, stages,
  then delegates to module-aware restore (`:1483-1539`). The web action handler
  exposes save, restore, archive listing, and archive restore
  (`web/web_interface.py:3529-3664`).
- Current module travel is distinct from the planned campaign-instance
  switch. `CampaignManager.transition_module` changes `currentModule`
  (`core/managers/campaign_manager.py:780-790`); cross-module travel summarizes
  and records the module being left (`:862-916`). The scoped runtime search
  found no separate campaign-instance switch API in `core/`, `updates/`, `web/`,
  or `main.py`. Global save discovery and restore routing are module-aware, not
  proof of independent campaign switching.
- The future campaign switch/export contract is owned by the Narrator plan:
  campaign identity, scoped runtime ownership, and sequential A/B/A switching
  are specified at `plans/v2-narrator.md:175-222`; portability requirements
  are at `:472-513`. Existing SQLite package parity does not by itself
  implement the future Hindsight bank, worker, agenda, generation, or clean-host
  contracts.

## ADR and OpenSpec ownership

`plans/v2-narrator.md:50-57` leaves accepted ADRs and active OpenSpec
requirements authoritative; the plan is planning input, not implementation
authorization. Relevant ADR boundaries are:

| ADR | Owned contract |
| --- | --- |
| `adrs/0005-canonical-state-ownership-by-domain.md` | Party, character, and combat canonical persistence owners |
| `adrs/0007-python-mechanical-truth-llm-narrative-boundary.md` | Python mechanical truth; LLM narrative must not contradict it |
| `adrs/0008-head-body-tail-prompt-architecture.md` | Authoritative head, compressible history body, recent raw tail |
| `adrs/0016-two-plane-memory-architecture.md` | Additive SQLite history and bounded retrieval prompt lens |
| `adrs/0017-deterministic-memory-retrieval-and-idempotent-ingest.md` | Deterministic retrieval and idempotent ingestion |
| `adrs/0018-identity-first-role-lifecycle-continuity.md` | Stable identity through PC/NPC role changes |
| `adrs/0019-memory-portability-and-source-gated-backfill-safety-contract.md` | Memory package portability and source-gated backfill |
| `adrs/0025-provider-factory-and-transparent-fallback-strategy.md` | Provider factory and fallback boundary |
| `adrs/0029-archive-save-restore-portability-and-routing-contract.md` | Archive portability and restore routing |

`adrs/0026-capability-based-llm-router-facade.md` is still marked Planned;
the current `llm.call` implementation is inventoried from code, but this audit
does not treat the planned ADR as accepted authority.

Existing main capability specs continue to own their specific contracts,
including `memory-foundation-schema`, `memory-retrieval-ranking`,
`narrator-memory-lookup-*`, `narrator-memory-milestone-*`,
`memory-save-restore-parity`, `memory-db-portability`,
`memory-worldline-branching`, `campaign-save-zip-portability`, and
`campaign-reset-memory-backup-parity`. `narrator-p0-contracts` is the active
documentation change (`openspec list --json`: in-progress, 0/15 tasks). This
audit creates no replacement runtime schema and does not edit ADRs, main specs,
or source plans.

## Provider, deployment, and platform assumptions

### Current runtime evidence

- `model_config.py:149-204` selects `LLM_PROVIDER="openrouter"` and the active
  `production-auto` profile uses `openrouter/auto` for simple and complex chat.
  An `openai/fallback` profile is also defined. `utils/ai_client_factory.py`
  owns provider construction and fallback handling.
- Client timeout configuration is 120 seconds total and 10 seconds to connect;
  narrator-specific values are also 120/10 seconds
  (`model_config.py:44-47, 73-75`). Session-diary LLM generation is enabled
  with deterministic fallback (`:91-93`).
- `rg -n -i 'hindsight|postgres' core main.py web utils --glob '*.py' --glob '*.txt' --glob '*.toml'`
  returned no matches (exit 1). Current code evidence is therefore the local
  SQLite memory system, not an integrated Hindsight/PostgreSQL service.

### Planned target, not a deployed fact

`plans/v2-narrator.md:312-344` proposes one managed Hindsight service with
PostgreSQL alongside the dedicated authoritative server; separate service
supervision is preferred, and embedded Python is conditional on equivalent
storage, upgrade, lifecycle, and recovery contracts. The service must not
expose a player-facing database/API port. Version pinning follows a platform
smoke test (`:316-323`); the plan does not yet name an approved server-platform
matrix.

The proposed initial Hindsight LLM candidate is
`openai/gpt-oss-20b` via OpenRouter, not a ratified or implemented model
selection. Embedding and reranking choices remain separate questions.
Hindsight-internal extraction/compaction usage is distinct from NEQ
`llm.call()` usage and requires separate accounting (`:325-344`). This target
does not change the current application provider configuration or authorize
credential/config edits.

## Deferred reference evidence

At the time of the original documentation audit, no reference prompt,
transcript, provider/model identity, usage, latency, or cost capture had been
produced. The later Part D captures `fr12-narr-p1-06` and `fr12-narr-p4-06`
now provide reference observations for their respective party sizes. They are
baseline references, not candidate measurements or G4 gate PASSes. Candidate
measurement remains gated on owner-ratified budgets and the other prerequisites
recorded in `openspec/changes/narrator-p0-contracts/tasks.md:17`. OD-3 approval
alone does not satisfy those prerequisites.

## Task 1.1 verification record

| Check | Result |
| --- | --- |
| `test "$(git merge-base HEAD origin/main)" = "ce6fdccde2b5df38cfef94a85e4a1c4d04518189" && git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core updates utils web main.py scripts && git status --short --branch` | PASS: merge-base equals the source SHA, runtime-root diff is empty, and status was reported |
| `git status --short --branch` | Branch `docs/fr12-narrator-p0...origin/docs/fr12-narrator-p0`; five pre-existing untracked paths listed above, modified `design.md` and `tasks.md`, and the task-owned untracked `plans/v2-narrator-p0/` |
| Required narrator/retry `rg -c` inventory | 10 files, 162 matching lines |
| Required memory/context/save `rg -c` inventory | 65 files, 2,632 matching lines |
| `rg -n 'OD-3|approval|disposition' plans/v2-narrator-p0/baseline-audit.md` | Ruling and disposition recorded above |

Task 1.1's amended merge-base and runtime-root checks pass; HEAD is correctly
recorded as a descendant of the source baseline rather than being equated to it.

## Part D baseline reference capture attempts (2026-11-30)

### Authorization and capture identity

The three G4 `narrator-dialogue-travel` attempts used source SHA
`f9a3b4e5bda59a398c9216b003265e2261b3f5d5`, matching
`tmp/router-rollout/live-gate-preflight/fr12-samesha-01/preflight/preflight.json`
(`preflight_status=READY_FOR_BOOKING`, `pf_status=PASS`,
`infrastructure_failure_count=0`, source SHA matched). This was a preflight
only; it does not report a live-gate pass. The booked window was authorized by
`neq-w1-batch-20261130b`; the 1-PC retry was additionally authorized by
`neq-w1-fr12-p1-retry-20261130`.

The scratch orchestrator was
`tmp/fr12-evidence/run_capture.py`. It ran gate `g4` and preserved each capture
bundle under `tmp/router-rollout/g4/`; this is required by
`scripts/capture_evidence.py:183-197`. The bundle path below is the manifest's
`capture_run_dir`. Each orchestrator evidence directory contains its own
`manifest.json`, `driver-exit.json`, `driver.log`, and preparation evidence.

| Run | Party; booking ID; manifest/driver timestamps (UTC) | Capture bundle; orchestrator evidence | Outcome |
| --- | --- | --- | --- |
| `fr12-narr-p1-01` | 1-PC; `fr12-narrator-dialogue-travel-p1-20261130T013320Z`; orchestrator start 01:33:20, driver 01:33:23-01:36:24, evidence preserved 01:36:24 | `tmp/router-rollout/g4/fr12-narr-p1-01/`; `tmp/router-rollout/g4/fr12-narr-p1-01-orchestrator/` | manifest `blocked`; driver 3; automated/primary `BLOCKED`; abort `capture driver exited non-zero (3)` |
| `fr12-narr-p4-01` | 4-PC; `fr12-narrator-dialogue-travel-p4-20261130T014125Z`; orchestrator start 01:41:25, driver 01:41:29-01:47:40, evidence preserved 01:47:40 | `tmp/router-rollout/g4/fr12-narr-p4-01/`; `tmp/router-rollout/g4/fr12-narr-p4-01-orchestrator/` | manifest `blocked`; driver 3; automated/primary `BLOCKED`; abort `capture driver exited non-zero (3)` |
| `fr12-narr-p1-02` | 1-PC retry; `fr12-narrator-dialogue-travel-p1-20261130T020156Z`; orchestrator start 02:01:56, driver 02:01:59-02:02:24, evidence preserved 02:02:24 | `tmp/router-rollout/g4/fr12-narr-p1-02/`; `tmp/router-rollout/g4/fr12-narr-p1-02-orchestrator/` | manifest `blocked`; driver 3; automated/primary `BLOCKED`; abort `capture driver exited non-zero (3)` |

All three booking records name the same source SHA and scenario. Each driver
exit code was 3; the overall `automated_status` and this primary review's
`primary_verdict` are both `BLOCKED`. The capture `checks.json` files still
show their automated primary field as `PENDING`; that is not a PASS. No complete
baseline was obtained, none of these runs is a G4 PASS, and none is a candidate
measurement.

### Run findings

#### `fr12-narr-p1-01` - 1-PC startup

The server booted and answered its health probe, then made the startup
`primary_game_response` call. The driver stopped at startup with
`session not ready within 180s`; the startup trace span is missing and no
`game_output` readiness event was observed.

The first API capture at
`tmp/fr12-evidence/sandbox-retained-p1-01/debug/api_captures/api_calls_master.jsonl`
records model `deepseek/deepseek-v4.1-flash-1017`, 10,042 prompt tokens and
235 completion tokens. Its 586-character response content parses as a JSON
object with these 26 top-level keys and value types (key/type classification
only; response values are intentionally omitted):

```text
abilities: object; ac: integer; alignment: string; background: string;
class: string; conditions: array; currency: object; currentLocation: string;
darkvision: integer; displayName: string; equipment: array; features: array;
hitDice: integer; hp: integer; level: integer; maxHp: integer; name: string;
passivePerception: integer; proficiencyBonus: integer; race: string;
saves: object; skills: object; speed: integer; spells: object; status: string;
xp: integer
```

It is a character-state JSON object, not the expected `{narration, actions}`
response: neither `narration` nor `actions` is a top-level key. The retained
request structure at
`tmp/fr12-evidence/sandbox-retained-p1-01/main_conversation_messages_to_api.json`
contains five system messages and no player-role message. At the recorded SHA,
normal startup calls `get_ai_response(conversation_history)` and then processes
the result at `main.py:6573-6582` (call at `main.py:6575`).

#### `fr12-narr-p4-01` - 4-PC travel

Startup was ready. Step 1, travel to CA02, completed in 50.92 seconds. Step 2,
travel to CA03, produced no new `game_output` for 300 seconds and the named
scenario fail-stopped (`tmp/router-rollout/g4/fr12-narr-p4-01-orchestrator/driver.log:247-250`).
The server log records the authored-exit grounding rejection at line 863 and
the five-attempt exhaustion at line 1299 of
`tmp/router-rollout/g4/server-fr12-narr-p4-01.log`. The rejected claim described
a blocked route from CA03 while authored adjacent exits CA02 and CA04 remained
available; the retry budget then ended with `Failed to generate a valid
response after 5 attempts. STOPPING to prevent desync`.

At this SHA, the guard call is in `main.py:2212-2291`; its implementation is
`utils/narrator_location_exclusivity_guard.py:611-655`. A search of `core/ai/`
does not locate this guard, so that requested source path is not where the
verified implementation resides.

#### `fr12-narr-p1-02` - authorized 1-PC retry

Startup was ready, so the prior startup failure did not reproduce: one of two
1-PC startups failed readiness. Step 1, travel to CA02, completed in 10.74
seconds, but the driver stopped with `G4 persisted location mismatch or missing
projection` (`tmp/router-rollout/g4/fr12-narr-p1-02-orchestrator/driver.log:39-40`).

The main-DM response's action names were only `updatePlot` and `updateTime`;
there was no `transitionLocation`. The validation response was invalid and its
reason referenced `transitionLocation` with `newLocation=CA02`. The before and
after step snapshots both retained `currentLocationId=CA01`. The structure and
action names only were read from
`tmp/fr12-evidence/sandbox-retained-p1-02/debug/api_captures/api_calls_master.jsonl`;
no response prose is reproduced.

### P0 interpretation and baseline data limits

These findings are product/model/runtime-validation behavior, not evidence of
an infrastructure failure:

- Startup can return character-state JSON rather than the opening
  narration/actions contract, preventing the readiness event.
- A travel narration can omit the authoritative location transition, leaving
  persisted location unchanged.
- The authored-exit guard can reject a response and exhaust the bounded retry
  attempts.

The Overseer direction is to propose a separate fix change for these defects.
Do not relax the driver startup-readiness condition to accept a missing
`game_output` event.

Partial measurements available to inform a future task 1.10b decision are:

- API captures contain per-call model and prompt/completion/cached-token usage.
  The 1-PC startup call above has 10,042/235 prompt/completion tokens. In the
  retry capture, the travel main-DM call records 10,431/314 and the validation
  call records 8,734/90. The 4-PC API capture contains 16 call records (12
  `dm_main`, 4 `dm_validation`), including retries; these must not be treated
  as a completed-step total without call-to-step attribution.
- Completed-step wall times are 50.92 seconds for the 4-PC CA02 step and 10.74
  seconds for the retried 1-PC CA02 step. The associated driver logs and
  before/after snapshots are retained in each bundle.
- `trace.jsonl` is present with 1 record for `fr12-narr-p1-01`, 12 for
  `fr12-narr-p4-01`, and 3 for `fr12-narr-p1-02`. These records provide
  call-level usage/timing metadata; their presence does not make a run complete.

Per-block byte counts were **not captured**. In all three retained sandboxes,
`debug_config.py:63` sets `narrator_prompt_metrics` to `False`, and a search of
their `debug/` trees finds no output for that category. Before any further
baseline attempt, the orchestrator must enable `narrator_prompt_metrics` in the
isolated sandbox configuration.

### Overseer decisions still open

1. Approve a separate fix change covering startup response shape, travel
   transition emission, and authored-exit grounding/retry behavior.
2. Decide whether to re-attempt both party-shape baselines after those fixes.
3. Decide whether task 1.10b may use this partial token/latency/trace evidence.
   Until an explicit decision changes the evidence requirement, task 1.10b
   remains blocked: these attempts did not obtain complete reference captures
   for tasks 2.2 and 2.3.

### Attempts 4-7 at the final head

The later ruling `neq-w1-fr12-baseline-plan-20261130` authorized up to four
additional attempts at final head
`87129572ce31b437bfb20760609913fce1d12300`, with FR-11 profile
characterization evidence bound to that SHA and a clean same-SHA preflight,
narrator metrics enabled, and alternating 1-PC/4-PC parties. The clean
preflight's E11 profile evidence records that source SHA and authorization
ruling `neq-w1-fr11-profiles-characterization-20261112` at
`tmp/router-rollout/live-gate-preflight/fr12-samesha-03-1/preflight/rows/pf-fr12-samesha-03-1-E11/profile-evidence.json`.
The ruling required each run to be recorded and stopping once a complete run
existed for each party size. The first three attempts in the consolidated
table below used source SHA `f9a3b4e5bda59a398c9216b003265e2261b3f5d5`;
attempts 4-7 used the final head.

Preflight `fr12-samesha-02` was `BLOCKED` / `FAIL` at E11 with
`preflight_boundary_failed_CharacterizationError:shared_live_window_lock_unavailable`.
The shared-lock evidence identifies the holder as `N agent-run` under booking
`live-gate-preflight-N-20261130T023338Z`; E12 and later rows were not run. This
was the N3 live-window lock conflict, not a product failure. The subsequent
`tmp/router-rollout/live-gate-preflight/fr12-samesha-03-1/preflight/preflight.json`
was `READY_FOR_BOOKING` / `PASS`, had zero infrastructure failures, and matched
the final source SHA. The earlier blocked preflight is recorded at
`tmp/router-rollout/live-gate-preflight/fr12-samesha-02/preflight/preflight.json`.

The four final-head runs alternated 1-PC, 4-PC, 1-PC, 4-PC:
`fr12-narr-p1-03`, `fr12-narr-p4-02`, `fr12-narr-p1-04`, and
`fr12-narr-p4-03`. Each orchestrator manifest records the exact final source
SHA, a blocked status, driver return code 3, and a metrics patch to
`tmp/combat_capture/debug_config.py` setting `narrator_prompt_metrics` to
`True`. The recorded patch SHA256 values were
`4ca4f0cc2908eb442a7ec3c79e3b0e5f634b0cd8bd3ed2dadf3e0c0dea676c4d` before
and `4a6491f8563bd03d92e6ac7af4ba48d803cccee0cfc7d087d5482d8372a40f6a`
after. Each run's evidence is retained under
`tmp/router-rollout/g4/<run-id>/` and
`tmp/router-rollout/g4/<run-id>-orchestrator/`, with driver/server logs under
`tmp/router-rollout/g4/` and retained API captures under
`tmp/fr12-evidence/sandbox-retained-<run-id>/debug/api_captures/`.

The cumulative twelve-attempt record includes attempts 8-11, which are
detailed in the later subsection below, and attempt 12, detailed after them:

| Run | Party | Startup ready | Steps with observed output | Terminal outcome |
| --- | --- | --- | --- | --- |
| `fr12-narr-p1-01` | 1-PC | No | 0 | Startup state-JSON instead of narration |
| `fr12-narr-p4-01` | 4-PC | Yes | 1: CA02 (50.92s) | CA03 travel validation loop; step 2 timed out at 301.09s after retry exhaustion |
| `fr12-narr-p1-02` | 1-PC | Yes | 1: CA02 (10.74s; projection failed) | Persisted-location mismatch (expected CA02, observed CA01) |
| `fr12-narr-p1-03` | 1-PC | Yes | 1: CA02 (54.71s) | CA03 travel validation loop; step 2 timed out at 301.08s after retry exhaustion |
| `fr12-narr-p4-02` | 4-PC | Yes | 3: CA02 (63.72s), CA03 (58.36s), `mira_dialogue` (71.22s; projection failed) | Persisted-location mismatch (expected CA03, observed CA02; final main-DM action sequence had no `transitionLocation`) |
| `fr12-narr-p1-04` | 1-PC | Yes | 1: CA02 (60.69s) | CA03 travel validation loop; step 2 timed out at 301.17s after retry exhaustion |
| `fr12-narr-p4-03` | 4-PC | Yes | 1: CA02 (10.90s; projection failed) | Persisted-location mismatch (expected CA02, observed CA01; response action name was `updatePlot` only) |
| `fr12-narr-p1-05` | 1-PC | Yes | 1: CA02 (68.29s), 2: CA03 (73.23s); step 3 timed out at 301.07s | Class (b'): deterministic mechanics-precheck guard loop; final two main-DM API records emitted only `updatePlot` |
| `fr12-narr-p4-04` | 4-PC | Yes | 1: CA02 (58.89s); step 2 timed out at 301.16s | Class (b'): authored-exit grounding guard loop; two main-DM responses emitted `transitionLocation` to CA03 |
| `fr12-narr-p1-06` | 1-PC | Yes | 1: CA02 (41.77s), 2: CA03 (48.01s), 3: CA03 (12.13s), 4: CA02 (96.53s), 5: CA01 (94.36s) | COMPLETE-with-caveat; required checks PASS; not a G4 gate PASS |
| `fr12-narr-p4-05` | 4-PC | Yes | 1: CA02 (35.50s), 2: CA03 (55.40s), 3: CA03 (12.15s), 4: CA02 (53.91s), 5: CA01 (4.56s; projection mismatch) | Class (c): persisted-location mismatch; final main-DM response had no `transitionLocation` |
| `fr12-narr-p4-06` | 4-PC | Yes | 1: CA02 (57.39s), 2: CA03 (50.84s), 3: CA03 (7.73s), 4: CA02 (221.60s), 5: CA01 (85.54s) | COMPLETE baseline reference; required checks PASS; not a G4 gate PASS |

At the end of attempts 1-7, there were no complete runs (0/4 1-PC and 0/3
4-PC). The updated failure-class count across attempts 1-12 is:

| Class | Run(s) | Count | Classification |
| --- | --- | --- | --- |
| (a) | `fr12-narr-p1-01` | 1 | Startup state-JSON instead of narration |
| (b) | `fr12-narr-p4-01`, `fr12-narr-p1-03`, `fr12-narr-p1-04` | 3 | Fixture-consistency validation loop; did not recur in attempts 8-11 after change #196 |
| (b') | `fr12-narr-p4-04`, `fr12-narr-p1-05` | 2 | Deterministic guard loops after the fixture fix: authored-exit grounding (1), mechanics precheck (1) |
| (c) | `fr12-narr-p1-02`, `fr12-narr-p4-02` step 3, `fr12-narr-p4-03`, `fr12-narr-p4-05` | 4 | Persisted-location or projection mismatch / missing `transitionLocation` |
| Complete reference | `fr12-narr-p1-06`, `fr12-narr-p4-06` | 2 | Completed 1-PC and 4-PC baseline references; neither is a G4 gate PASS |

These rows account for 10 non-complete runs and two complete references. The
p4-02 projection is directly observed as CA02 where CA03 was expected; whether
its underlying issue is strictly a missing transition or another projection
defect is not established by the driver label. Each party size now has one
complete reference in six attempts (1/6 1-PC and 1/6 4-PC). These counts do not
establish a G4 matrix PASS.

API metadata below covers attempts 4-7 at the final head only, summarized from
each retained `api_calls_master.jsonl`. Token totals are
prompt/completion/cached; action entries are names only. They are incomplete-run
call totals, not completed baseline measurements.

| Run | Calls by endpoint | Models by call count | Prompt / completion / cached tokens | Response action names | Validator `valid:false` |
| --- | --- | --- | --- | --- | --- |
| `fr12-narr-p1-03` | `main_dm` 7; `transition_agent` 6; `validation` 6 (19 total) | `deepseek/deepseek-v4.1-flash-1017` 1; `minimax/minimax-m3.1-flash` 18 | 154218 / 3039 / 84155 | `transitionLocation`, `updateTime`, `updatePlot` | 5/6 |
| `fr12-narr-p4-02` | `main_dm` 7; `transition_agent` 3; `validation` 4 (14 total) | `deepseek/deepseek-v4.1-flash-1017` 3; `minimax/minimax-m3.1-flash` 11 | 136778 / 4297 / 80620 | `transitionLocation`, `updateTime`, `updatePlot` | 2/4 |
| `fr12-narr-p1-04` | `main_dm` 8; `transition_agent` 6; `validation` 3 (17 total) | `deepseek/deepseek-v4.1-flash-1017` 1; `minimax/minimax-m3.1-flash` 16 | 134736 / 3800 / 107401 | `transitionLocation`, `updateTime`, `updatePlot` | 2/3 |
| `fr12-narr-p4-03` | `main_dm` 2; `validation` 1 (3 total) | `deepseek/deepseek-v4.1-flash-1017` 1; `minimax/minimax-m3.1-flash` 2 | 31445 / 1171 / 6330 | `updatePlot` | 1/1 |

In `fr12-narr-p1-03`, five `transitionLocation` responses targeted CA03 and
each was followed by a validator response with `valid:false`. Across those
five rejection records, reason fields matched the terms `goblin` twice,
`alcove` four times, and `CA02` four times; no reason text is reproduced.
This describes reason-term counts, not mutually exclusive categories.

`NARRATOR_PROMPT_METRICS` records are present in the four corresponding
`tmp/router-rollout/g4/server-<run-id>.log` files: 28 lines for p1-03, 28 for
p4-02, 32 for p1-04, and 8 for p4-03. The `narrator_prompt_bytes` records
provide per-message UTF-8 byte counts and a total; the
`narrator_prompt_usage` records include provider `prompt_tokens` and
`cached_tokens` where available. Cached-token fields are present. One p1-03
byte record contains five message blocks sized 36,920, 50, 490, 1,329, and 686
bytes (39,475 total); its usage record reports 10,069 prompt tokens and 0
cached tokens. The metric records contain counts and metadata, not prompt
content.

### Leading fixture-consistency hypothesis

At `scripts/seed_combat_capture.py:635-650`, the narrator fixture transform
rewrites only the CA02 `description`, `dmInstructions`, and `monsters`. In the
retained p1-03 sandbox copy of `modules/Capture_Arena/areas/CTR001.json`,
12 lines still match `goblin`: `areaDescription`;
`locations[CA01].description`, `dmInstructions`, `plotHooks[1]`,
`features[2].description`, `dcChecks[0]`, `encounters[0].summary`,
`adventureSummary`; and `locations[CA02].aliases[2]`,
`features[1].description`, `dcChecks[0]`, `dcChecks[1]`. In the same
sandbox's `modules/Capture_Arena/module_plot.json`, 3 lines match:
`mainObjective`, `plotPoints[0].description`, and `plotPoints[0].plotImpact`.
These are counts and authored keys only; no game text is copied here.

The `narrator-dialogue-travel` fixture routes the PC to CA02, while the
authoritative CA02 data used by validation and residual area/plot fields are
not fully reconciled by that transform. The five rejected p1-03 CA03
transitions and the recorded validator reason terms support a fixture
consistency defect as the leading explanation for the dominant travel-timeout
class, rather than pure model quality. This is a hypothesis supported by the
captured reasons, not a proven cause.

### Final ruling and disposition

At that point, Overseer ruling item 3 directed STOP after these four additional
attempts because no complete run was obtained, and PAUSE for a separate
reliability change `fix/narrator-g4-fixture-consistency`, to be opened by the
primary from `main`. The fixture-consistency change was subsequently merged as
#196. The no-further-baseline direction was later superseded by the
authorization and runs recorded below. At the end of attempts 1-7, task 1.10b
remained pending because neither party size had a complete reference run.

### Attempts 8-11: fixture-consistent re-run (2026-11-30)

#### Authorization, preflight, and run identity

The later Overseer rulings `neq-w1-pr196-186-merged-20261130` and
`neq-w1-fr12-asks-20261130` authorized a G4 re-run at `origin/main` source SHA
`db0b2575e96260432f06c67c7c2fcde86cdd10c2`, with up to two runs per party
size, narrator prompt metrics enabled, and a stop after one complete run per
size. The clean same-SHA preflight
`tmp/router-rollout/live-gate-preflight/fr12-samesha-04-1/preflight/preflight.json`
records `READY_FOR_BOOKING`, `PASS`, zero infrastructure failures, and the
matching source SHA. Each of the four orchestrator manifests records that same
source SHA, party size, the authorizing `neq-w1-pr196-186-merged-20261130`
ruling, and a narrator-metrics patch.

#### Run outcomes and evidence

- `fr12-narr-p1-05` (1-PC): startup was ready; steps 1 and 2 completed in
  68.29 and 73.23 seconds, and step 3 timed out at 301.07 seconds. The server
  log records a deterministic mechanics-precheck guard loop and five-attempt
  exhaustion. The final two `main_dm` API records emitted only `updatePlot`.
  Driver exit was 3 and the route/actor and backend assertions were BLOCKED.
  Evidence: `tmp/router-rollout/g4/fr12-narr-p1-05/`,
  `tmp/router-rollout/g4/fr12-narr-p1-05-orchestrator/`,
  `tmp/router-rollout/g4/driver-fr12-narr-p1-05.log`,
  `tmp/router-rollout/g4/server-fr12-narr-p1-05.log`, and retained sandbox
  `tmp/fr12-evidence/sandbox-retained-fr12-narr-p1-05/`.

- `fr12-narr-p4-04` (4-PC): startup was ready; step 1 completed in 58.89
  seconds, and step 2 timed out at 301.16 seconds. The server log records an
  authored-exit grounding guard loop and five-attempt exhaustion. Two main-DM
  responses emitted `transitionLocation` to CA03. Driver exit was 3 and the
  route/actor and backend assertions were BLOCKED. Evidence:
  `tmp/router-rollout/g4/fr12-narr-p4-04/`,
  `tmp/router-rollout/g4/fr12-narr-p4-04-orchestrator/`,
  `tmp/router-rollout/g4/driver-fr12-narr-p4-04.log`,
  `tmp/router-rollout/g4/server-fr12-narr-p4-04.log`, and retained sandbox
  `tmp/fr12-evidence/sandbox-retained-fr12-narr-p4-04/`.

- `fr12-narr-p1-06` (1-PC): startup was ready and all five scripted steps
  completed without timeout in 41.77, 48.01, 12.13, 96.53, and 94.36 seconds.
  Total run time was 305.5 seconds; driver exit was 0 and the orchestrator
  status was `driver_exit_0`. The required checks
  `party_roster_identity`, `required_trace`,
  `g4_narrator_route_and_actor_observations`, and
  `g4_narrator_mira_backend_response` all PASS.

  **Primary disposition: COMPLETE-with-caveat.** This is the completed 1-PC
  baseline reference for task 2.2, not a G4 gate PASS. The profile-aware
  per-run evaluation using
  `combat_latency_fixtures.build_gate_profile("g4", "narrator-dialogue-travel", 1, "", "", "", "")`
  and `capture_evidence.evaluate_evidence` returned
  `READY_FOR_PRIMARY_REVIEW`, with `problems=[]` and
  `failed_required_checks=[]`. The retained `checks.json` still records
  `primary_verdict=PENDING`; the evaluator result is not a gate PASS.

  The applicable per-run path recognizes the narrator profile through
  `g4_narrator_profile` (`scripts/capture_evidence.py:11717-11727`) and accepts
  these OpenRouter receipts. The OpenAI-only identity assertion at
  `scripts/capture_evidence.py:12523` is in the separate
  `_evaluate_g4_bundle` helper used by `evaluate_g4_matrix`; it is not part of
  this profile-aware per-run evaluation. The earlier
  `actual_receipt_identity_mismatch` came from that separate evaluator path and
  is not the per-run narrator verdict.

  Preserved evidence:
  `tmp/router-rollout/g4/fr12-narr-p1-06/manifest.json`,
  `tmp/router-rollout/g4/fr12-narr-p1-06/transcript.log`,
  `tmp/router-rollout/g4/fr12-narr-p1-06/server.log`,
  `tmp/router-rollout/g4/server-fr12-narr-p1-06.log`,
  `tmp/router-rollout/g4/fr12-narr-p1-06/snapshots/` (before-run, after-run,
  and all ten step snapshots),
  `tmp/router-rollout/g4/fr12-narr-p1-06/checks.json`,
  `tmp/router-rollout/g4/fr12-narr-p1-06/report.json`,
  `tmp/router-rollout/g4/fr12-narr-p1-06-orchestrator/manifest.json`,
  `tmp/router-rollout/g4/fr12-narr-p1-06-orchestrator/driver-exit.json`, and
  `tmp/router-rollout/g4/fr12-narr-p1-06-orchestrator/driver.log`.

#### P1-06 baseline measurements

The manifest records 24 provider calls and 24 provider receipts. From those
receipts, per-call prompt-token min/median/max is 216/10,945.5/12,755;
cached-token min/median/max is 0/9,047.5/12,678, with cached tokens above zero
on 19/24 calls (79.2%); completion-token min/median/max is
21/268.5/5,105. Resolved model IDs by receipt endpoint/site were:
`main_dm` - `minimax/minimax-m3.1-flash` (13 calls);
`validation` - `minimax/minimax-m3.1-flash` (5) and
`deepseek/deepseek-v4.1-flash-1017` (2); and `transition_narration` site
(`transition_agent` in API captures; endpoint field absent in receipts) -
`minimax/minimax-m3.1-flash` (4).

The server log contains 52 `NARRATOR_PROMPT_METRICS` records: 26 byte records
and 26 usage records. The records occur in adjacent identical pairs; the metric
payload has no call ID, so the per-prompt byte summary below uses one copy of
each exact adjacent duplicate and is not treated as a one-to-one join to all 24
provider receipts. Across the resulting 13 distinct byte observations, total
message UTF-8 bytes per observation have min/median/max 39,421/49,524/53,004;
the largest individual message block was 36,920 bytes. The audit records
counts only and contains no prompt content.

- `fr12-narr-p4-05` (4-PC): startup was ready and all five scripted steps
  executed in 35.50, 55.40, 12.15, 53.91, and 4.56 seconds. After step 5, the
  persisted-location projection mismatched. The final main-DM response had no
  actions and no `transitionLocation`; no validation call followed it. The
  route/actor assertion was BLOCKED and driver exit was 3. Evidence:
  `tmp/router-rollout/g4/fr12-narr-p4-05/`,
  `tmp/router-rollout/g4/fr12-narr-p4-05-orchestrator/`,
  `tmp/router-rollout/g4/driver-fr12-narr-p4-05.log`,
  `tmp/router-rollout/g4/server-fr12-narr-p4-05.log`, and retained sandbox
  `tmp/fr12-evidence/sandbox-retained-fr12-narr-p4-05/`.

Class (c) recurred in `fr12-narr-p4-05`. At that point, the primary was opening
a separate reliability change,
`fix/narrator-travel-transition-reliability`, before another baseline attempt.
The authorized post-fix attempt below supersedes that status. Task 1.10b remains
unchecked pending derivations where evidence permits and Overseer ratification.

### Attempt 12: post-#203/#204 4-PC baseline reference (2026-11-30)

#### Authorization, preflight, and run identity

Overseer ruling `neq-w1-203-204-od3-firelight-20261130`, item 1, authorized
the 4-PC G4 re-run after a clean same-SHA preflight, with Narrator metrics
enabled and a stop after one complete run. The ruling records the merge of
#203 travel-transition reliability and #204 G4 evidence evaluator. The source
SHA is `84c097e5b53349dcc54a434ea29956a6425ef3c6`.

The preflight
`tmp/router-rollout/live-gate-preflight/fr12-samesha-05-1/preflight/preflight.json`
records `preflight_status=READY_FOR_BOOKING`, `pf_status=PASS`, zero
infrastructure failures, and the nested identity `source_sha` equal to
`84c097e5b53349dcc54a434ea29956a6425ef3c6`. The orchestrator manifest for
`fr12-narr-p4-06` independently records that same source SHA in its
`source_sha` and booking identity. The capture manifest records scenario
`narrator-dialogue-travel`, party size 4, and the same SHA in `source.head`.

#### Outcome, evaluation, and disposition

`fr12-narr-p4-06` completed all five scripted steps in 57.39, 50.84, 7.73,
221.60, and 85.54 seconds. The driver reports 0 timeouts, a total elapsed
time of 434.2 seconds, and exit code 0. The four required checks
`party_roster_identity`, `required_trace`,
`g4_narrator_route_and_actor_observations`, and
`g4_narrator_mira_backend_response` all PASS.

The profile-aware per-run evaluation used
`combat_latency_fixtures.build_gate_profile("g4", "narrator-dialogue-travel", 4, "", "", "", "")`
with `capture_evidence.evaluate_evidence`. It returned
`READY_FOR_PRIMARY_REVIEW`, `problems=[]`, and
`failed_required_checks=[]`. The preserved `checks.json` still records
`primary_verdict=PENDING`; the primary disposition for task 2.3 is
**COMPLETE as a baseline reference**, not a G4 gate PASS.

The manifest's `evidence_kind=live-candidate` is the capture schema's label
for this live evidence bundle. For this task, the primary disposition assigns
the run its role as a P0 baseline reference; no candidate comparison was
performed. This disposition does not replace the pending gate-verdict field or
claim that the full G4 matrix passed.

The per-run evaluation recognizes the narrator scenario through
`g4_narrator_profile` (`scripts/capture_evidence.py:11717-11727`) and accepts
the captured OpenRouter receipts. The OpenAI-only identity assertion at
`scripts/capture_evidence.py:12523` is in the separate
`_evaluate_g4_bundle` helper invoked by `evaluate_g4_matrix`, not the
profile-aware per-run evaluation used here. Its earlier
`actual_receipt_identity_mismatch` result came from a different evaluator
entry point and is not the per-run narrator verdict.

The specified guard-failure search
`grounding guard failed|short-circuiting|STOPPING to prevent desync|Travel state sync guard failed`
returns zero hits in `tmp/router-rollout/g4/server-fr12-narr-p4-06.log`.
The passing route/actor, backend, trace, and party-roster checks likewise
show no required travel-guard regression in this run.

#### P4-06 measurements and step-4 timing limit

The capture manifest records 15 provider receipts: 10 `dm_main` and 5
`dm_validation`; all 15 have `retry=false`. Totals are 132,705 prompt tokens,
54,507 cached prompt tokens (41.0738%), 12,189 completion tokens, and
$0.0157370745 provider-reported cost. Per-receipt prompt-token min/median/max
is 216/11,576/15,211. The maximum of three provider calls in a gameplay step
was in step 4.

The server log contains 24 `NARRATOR_PROMPT_METRICS` lines: 12 byte records
and 12 usage records. Each record occurs in an adjacent identical pair; after
removing one copy of each exact adjacent duplicate there are six byte and six
usage observations. The byte observations have total message UTF-8 bytes
min/median/max 41,439/51,613.5/62,011; the largest individual message block
is 36,920 bytes. Metric records have no call ID and are not a one-to-one
projection of all 15 receipts. Only counts and sizes are recorded here; prompt
content is not copied.

Step 4 took 221.60 seconds. Its three linked provider receipts report 3.932,
2.575, and 7.825 seconds (14.331 seconds total), all with `retry=false`.
The remaining approximately 207.27 seconds is unattributed by the retained
per-call timings. Do not assign it to provider latency or retries. Explaining
it would require correlated monotonic start/end spans for the step and each
server operation, request/call IDs linking those spans to provider request
and response timings, and timing spans for validation, transition, summary,
and local post-processing work.

Preserved evidence:

- `tmp/router-rollout/g4/fr12-narr-p4-06/manifest.json`,
  `transcript.log`, `server.log`, `trace.jsonl`, `checks.json`, and
  `report.json`;
- `tmp/router-rollout/g4/fr12-narr-p4-06/snapshots/` (before-run,
  after-run, and all ten step snapshots);
- `tmp/router-rollout/g4/server-fr12-narr-p4-06.log` and
  `tmp/router-rollout/g4/driver-fr12-narr-p4-06.log`;
- `tmp/router-rollout/g4/fr12-narr-p4-06-orchestrator/manifest.json`,
  `driver-exit.json`, and `driver.log`.

The existing 1-PC baseline remains `fr12-narr-p1-06` at source SHA
`db0b2575e96260432f06c67c7c2fcde86cdd10c2`; it is not replaced by this
4-PC run. Re-measuring the 1-PC case at
`84c097e5b53349dcc54a434ea29956a6425ef3c6` is an option for same-SHA
comparison, but was not part of task 2.3.
