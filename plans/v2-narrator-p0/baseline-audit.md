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

No reference prompt, transcript, provider/model identity, usage, latency, or
cost capture was produced by this documentation audit. Candidate measurement
and 1-PC/4-PC captures remain gated on FR-16 as applicable, a clean FR-11
preflight at the exact run SHA, owner-ratified budgets/rubric, and a booked
live window (`openspec/changes/narrator-p0-contracts/tasks.md:20-22`). OD-3
approval alone does not satisfy those prerequisites. The eventual evidence
index belongs here when the primary-run capture tasks are authorized.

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
