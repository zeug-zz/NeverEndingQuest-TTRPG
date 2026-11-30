# V2 Memory Pilot P0 Baseline Audit

Status: Refreshed read-only consumer audit; this is not implementation approval.
Initial audit date: 2026-11-05. Refresh date: 2026-11-30.
Code-baseline SHA: ce6fdccde2b5df38cfef94a85e4a1c4d04518189.

## 1. Scope and method

This refresh follows `plans/v2-memory-pilot.md` P0 and preserves the findings
from the 2026-11-05 audit below, updating code observations to the exact
baseline SHA above. It reviews the named memory-pilot, handover, TITAN, Narrator,
and FR-14 planning references; baseline source through read-only `git show` and
`git grep`; and only the immutable SQLite copies under
`tmp/memory-pilot-p0/`. Both copies were opened with the Python sqlite3 URI
`mode=ro&immutable=1`, with `PRAGMA query_only=ON`.

This refresh did not open, query, copy, or modify `data/memory.db`,
`data/world_narrative_seed.db`, any installed campaign, or any other database.
No runtime bootstrap, import, save, restore, gameplay, provider, or network
operation was run. Git was used only to identify the baseline and inspect source
at that commit. No private campaign/player text, entity names, identifiers, or
raw seed detail is reproduced here; evidence is limited to schema, counts,
hashes, and code references.

`plans/v2-narrative-overview.md` was not opened or edited. Any older statement
below about its index or health-check wording remains dated 2026-11-05 audit
history and is not asserted as a current overview status.

The copies' SHA-256 values and sizes were recorded before and after SQL queries;
the values were asserted identical. SQLite `quick_check`, foreign-key checks,
table counts, and schema metadata were read from the copies. Source-file hashes
and source sidecar sizes below remain historical values from snapshot
acquisition; neither source database was re-read in this refresh.

## 2. Snapshot provenance and integrity

### Runtime memory

- Recorded source main-file SHA-256:
  `7a9e5df9e4c80e763724baf79c940da15f17e43835df2ecc13073f7fcc731855`
- Immutable copy: `tmp/memory-pilot-p0/memory.db`
- Copy size: 137,379,840 bytes
- Copy SHA-256:
  `fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5`
- Copy sidecars: `-wal` absent; `-shm` absent
- Copy checks: `quick_check=ok`; 0 foreign-key violations
- Current refresh: `PRAGMA user_version=0`; six applied migration rows, IDs
  `001_initial_schema`, `002_readiness_tables`,
  `003_world_narrative_tables`, `004_session_diary_tables`,
  `005_session_diary_checkpoint_identity`, and
  `006_session_diary_worldline_stamps`.

### World seed

- Recorded source main-file SHA-256:
  `6dbefe49f72733d11cc1ae6c15c41f9ce97435235842192effd9295ab56bb66e`
- Immutable copy: `tmp/memory-pilot-p0/world_narrative_seed.db`
- Copy size: 26,296,320 bytes
- Copy SHA-256:
  `d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6`
- Copy sidecars: `-wal` absent; `-shm` absent
- Copy checks: `quick_check=ok`; 0 foreign-key violations
- Current refresh: `PRAGMA user_version=0`; `schema_version.version=1.0.0`.

At acquisition, the recorded runtime source had no `-wal` or `-shm`; the seed
source had a zero-byte `-wal` and a 32,768-byte `-shm`. These are historical
sidecar observations, not current source inspection. Both SQLite-backup copies
have different byte hashes from their recorded source main files. The copies
are not byte-identical; the digest difference alone does not establish missing
logical rows. Since source databases were not queried, this audit does not claim
a row-by-row source/copy equivalence proof. P1 fixtures must bind to the copy
hashes above and must independently verify the final delivered seed hash.

## 3. Data and schema findings

### Delivered seed copy

The immutable seed copy contains 17 user tables. Counts are:

| Table | Rows |
| --- | ---: |
| `schema_version` | 1 |
| `inspiration_profiles` | 95 |
| `inspiration_atoms` | 41,216 |
| `atom_relations` | 0 |
| `atom_statistics` | 41,216 |
| `alignment_profiles` | 3,944 |
| `cosmological_domains` | 188 |
| `mythic_conflicts` | 190 |
| `conflict_alignments` | 558 |
| `deity_archetypes` | 246 |
| `deity_manifestations` | 602 |
| `campaign_world_model` | 0 |
| `campaign_world_delta` | 0 |
| `narrative_threads` | 0 |
| `narrative_thread_events` | 0 |
| `narrative_actor_state` | 0 |
| `module_narrative_seeds` | 0 |

The seed has 4,060 non-null `seed_detail_json` cells. Ordinary JSON parsing
failed for 229; 240 cells have a JSON object with integer `schema_version: 1`.
That is a shape count, not independent validation of every v1 rule or semantic
claim. The remaining populated cells are legacy or another format and must
fall back to the base atom unless a consumer validator accepts them. The seed
has `entity_kind` and `seed_detail_json`; its SQLite metadata version is `1.0.0`,
distinct from the detail envelope's integer version 1. Its six campaign/runtime
tables are empty, as expected for a reusable catalogue. `source_book_count=0`
is source-anonymous metadata, not proof that source material did not exist.

The handover reports 364 unresolved public references and 13 ambiguous
polymorphic references outside the selected pilot scope. These are producer
inventory findings, not consumer-verified full-corpus results. The pilot has
zero relation rows; no relations should be inferred from labels, textual
similarity, ordering, or fixture composition. Publication and rights clearance
remain explicitly uncertified.

### Runtime memory copy

The runtime copy contains 23 user tables and six applied migrations. Its full
row-count inventory, re-read during the 2026-11-30 refresh, is:

| Table | Rows |
| --- | ---: |
| `atom_relations` | 0 |
| `atom_statistics` | 0 |
| `campaign_world_delta` | 0 |
| `campaign_world_model` | 0 |
| `companion_memory_state` | 0 |
| `controller_change_log` | 0 |
| `entities` | 7 |
| `entity_aliases` | 8 |
| `entity_roles` | 7 |
| `inspiration_atoms` | 0 |
| `inspiration_profiles` | 0 |
| `journal_entries` | 18,484 |
| `memory_event_provenance` | 0 |
| `memory_events` | 18,486 |
| `memory_links` | 55,516 |
| `memory_policy_assignments` | 0 |
| `memory_policy_profiles` | 0 |
| `retrieval_audit_log` | 0 |
| `retrieval_snippets` | 0 |
| `schema_migrations` | 6 |
| `session_diary_entries` | 116 |
| `session_diary_state` | 1 |
| `story_so_far_cache` | 4 |

The runtime has no `alignment_profiles` table.

The selected runtime and seed counts match the values recorded in
`handoff-receipt.md`:

| Measure | Refreshed count | Receipt count | Result |
| --- | ---: | ---: | --- |
| Runtime memory events | 18,486 | 18,486 | Match |
| Runtime journal entries | 18,484 | 18,484 | Match |
| Runtime links | 55,516 | 55,516 | Match |
| Seed inspiration atoms | 41,216 | 41,216 | Match |
| Seed inspiration profiles | 95 | 95 | Match |
| Seed atom statistics | 41,216 | 41,216 | Match |
| Seed alignment profiles | 3,944 | 3,944 | Match |
| Seed atom relations | 0 | 0 | Match |

The runtime `inspiration_atoms` table lacks the seed's `entity_kind` and
`seed_detail_json` columns. The runtime migration defines `inspiration_atoms`
without them and does not create `alignment_profiles`; it also does not include
the seed's domain, conflict, deity, or narrative catalogue tables. Conversely,
the runtime has event, identity, diary, policy, audit, and migration tables not
in the seed. A seed copy is therefore not a schema merge. P1 must decide among
an explicit adapter, additive versioned migration, or read-only seed catalogue;
it must preserve seed content and provenance without silently changing the
producer artifact.

## 4. Seed timeline and stale-reference reconciliation

The current authority is `plans/neq-world-handover.md` sections 1-10, as
specified by `plans/v2-memory-pilot.md` sections 2-3. The handover records the
delivered populated seed at SHA-256
`6dbefe49f72733d11cc1ae6c15c41f9ce97435235842192effd9295ab56bb66e` and
41,216 atoms. The memory pilot's current baseline agrees with that recorded
source hash and the immutable copy's logical counts.

`plans/v2-titan-game-engine.md` section 3 records a dated, pre-delivery
observation: seed hash `0ed5a2a74cafe26cd6bd82beddbdaa0bdb14964102282e326b4567f7b3b85de7`
and empty content tables. It is historical evidence of the earlier state, not
the current seed status. The current handover explicitly supersedes its empty
seed claim. The handover's Appendix A also preserves the old empty-seed request,
former hash and obsolete schema claims; its appendix preface says not to execute
those requests. The current handover says the delivered seed lacks `source`
columns formerly described for alignment/conflict/deity bridge tables. Do not
revive those old column assumptions or infer a producer defect from them.

`plans/v2-memory-draft.md` section 7 already says the pilot is delivered and
supersedes the empty-seed observation. `plans/v2-narrative-overview.md` index
health check 4 calls for reconciling the TITAN hash; this report records that
reconciliation. The owner later clarified that the early coordination is
pilot feedback/schema iteration, not a production export request. Archived
Titan/memory plans and the handover appendix remain historical references.
No other planning file was changed under this task's two-file limit.

## 5. Identity and campaign-scope audit

The memory schema has global `entities`, aliases, temporal role rows, events,
links and provenance. `memory_events`, `memory_links` and
`memory_event_provenance` have no campaign ID, worldline ID, effective
generation, or perspective scope columns. `campaign_world_model` and
`campaign_world_delta` have `campaign_id`, but this does not scope or authorize
the event/link history. The inspected provenance table is empty. The save
metadata code stores a module and worldline lineage, but no stable campaign ID
or immediate effective-generation token.

At code baseline `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, retrieval remains
entity-scoped, not campaign-authorized. `get_entity_timeline` accepts an entity
ID, limit, DB path, and optional audit flag
(`core/memory/memory_retrieval.py:170-175`);
`get_context_memories` accepts scene type, active entity IDs, limit, DB path,
and optional audit flag (`:317-323`); retirement/return retrieval accepts one
entity ID, limit, DB path, and optional audit flag (`:451-456`). None accepts
campaign, worldline/generation, caller perspective, knowledge permission, or
query text. `get_context_memories` is not token-budget aware. Existing bounds
do not provide isolation. Optional retrieval auditing opens a separate writable
connection; no retrieval API was invoked against the audited snapshots.

Identity tables are defined in `core/memory/memory_db.py:138-180`.
`core/memory/memory_ingest.py:483-521` upserts entities, adds aliases, and
updates role intervals; `core/memory/party_transition_memory.py:75-110,367,496`
contains party-transition identity/role writes. These are global DB records;
they do not add campaign or generation authorization to the retrieval APIs.
The baseline `memory_events` DDL (`core/memory/memory_db.py:198-215`) has no
campaign, worldline, generation, or perspective columns.

`ACTION_LOOKUP_MEMORY` normalizes supplied entity names and retrieves timelines;
it does not use a query-text parameter. The memory route reads the global
`DEFAULT_MEMORY_DB_PATH` and accepts an entity ID, with no campaign/generation
parameter in the route contract. Main prompt milestone injection is partial
and occurs only on the first validation attempt. These are existing integrations,
not the planned server-resolved scoped gateway. Before P1 retrieval can be
authorized, define canonical campaign and stable character identity, alias and
role-transition resolution, perspective permissions, generation fencing,
unknown-scope denial, and the exact owner of shared versus per-PC evidence.

## 6. Bootstrap, save/restore, and portability audit

At the code baseline, `core/memory/memory_db.py:49-105` implements
`bootstrap_memory_db_from_seed()`: it returns `runtime_exists` without merging
when the runtime path exists, and otherwise copies the seed file as a whole.
`web/web_interface.py:230-241,390-395` calls bootstrap before
`init_memory_db()`. This avoids startup overwrite of an existing runtime but
does not add new seed catalogue rows to it. The archived
`world-narrative-seed-bootstrap` change specifies this first-run-only behavior;
it is archived, not an active OpenSpec change.

The baseline source search found no `seed_detail_json` reference under
`core/memory/`. `core/memory/world_narrative_ingest.py:136-153` contains generic
inspiration-atom persistence, not a verified reader for the delivered v1 seed
detail envelope. The runtime `inspiration_atoms` DDL at
`core/memory/memory_db.py:350-363` also lacks the seed's
`entity_kind`/`seed_detail_json` columns.

At the code baseline, `core/memory/memory_portability.py:67-136` exports by
`shutil.copy2` of the main DB file, then creates a hash/count manifest;
`:137-189` validates it; `:195-244` imports by copying the package DB to the
target, with explicit overwrite supported. The manifest's
campaign metadata is derived from active character, party member names, and
party NPCs, not a stable campaign ID. It packages the whole database rather
than a campaign-filtered slice. A live SQLite-aware snapshot boundary,
WAL-aware backup, and multi-store save cut are not established by this helper.

At the code baseline, `updates/save_game_manager.py:907-1025` copies selected
save files before calling `_export_memory_package()` and later refreshes that
package after diary checkpoint confirmation. No shared snapshot barrier binds
the copied files and SQLite package to one logical time. `get_essential_files()`
(`:209-250`) does not list `data/memory.db`, so the pre-restore essential-file
backup does not back up that DB. Restore entrypoints preflight the package before
calling `_execute_restore_core()` (`:1097-1126,1752-1788`); the core restore
backs up essential files, restores files, and imports the memory package with
`overwrite=True` (`:1594-1745`). A later copy/import failure is not shown to
roll back already-restored JSON files. A legacy save removes the current memory
DB before clean initialization. No save, restore, or import was run.

Worldline lineage is generated in save metadata and restore context, with a
fork on the first save after restore. It is not an immediate generation fence
for retrieval or in-flight work. P1 must test and design campaign isolation,
effective-generation fencing, SQLite backup/restore, JSON/DB consistency,
pre-restore memory backup, import collision policy, interruption rollback,
legacy-save policy, clean-server portability, and seed immutability. A SQLite
transaction alone cannot coordinate JSON and other stores.

## 7. Existing work and OpenSpec ownership

The 2026-11-05 audit's statement that `openspec/changes/` had no active change
directories was true for that dated inspection but is stale as a current
inventory: this checkout now contains active changes, including
`memory-pilot-p0-contracts`. This refresh does not infer completion or change
status for those changes. The audit's list of active memory specs remains a
contract reference, not a claim that no OpenSpec work is active.
Active specs include `memory-foundation-schema`, `memory-ingestion-idempotency`,
`memory-retrieval-ranking`, `memory-observability-readiness`,
`memory-db-portability`, `memory-save-restore-parity`, and
`memory-worldline-branching`. The seed-bootstrap change is archived. Reconcile
these contracts rather than creating a duplicate event store or migration chain.

The narrative overview assigns campaign/effective-generation fencing and save
manifest ownership to Narrator P2; Pilot P1-P2 wait for Narrator P1's migration
chain, Pilot P3 waits for Narrator P2, and TITAN consumes those shared contracts.
The early production request was withdrawn after owner clarification.
The existing 240-fragment bundle is for TITAN/Builder-shaped evaluation and
schema iteration before sign-off and separately authorized full-corpus work.
No producer response, full seed export,
consumer import, gameplay integration, or runtime test is claimed.

## 8. P1 blockers and proposed acceptance matrix

### Schema and import

- Blocker: seed/runtime DDL differs; existing seed bootstrap does not merge.
- Acceptance: preserve every pre-existing runtime row; `quick_check=ok`; zero
  FK violations; identical retry is a no-op; changed content under an existing
  ID is an explicit conflict; injected failure/interruption rolls back; seed
  hash is unchanged. Test fresh bootstrap separately.

### Detail and retrieval

- Blocker: runtime retrieval does not parse the seed v1 envelope or preserve
  A/B provenance.
- Acceptance: test all six handover fixtures plus null, malformed,
  duplicate-key, invalid, unsupported, oversized and excessive-depth payloads.
  Every rejected detail retains the base atom; use exact IDs, stable ordering,
  and no inferred relations. Apply handover fixture caps: at most 8 atoms, 24
  components, 16 evidence entries, 16 references and 12 KiB per canonical
  fixture.

### Scope and identity

- Blocker: events and links lack campaign/worldline/generation scope; APIs rank
  before campaign authorization.
- Acceptance: test the same authored world in campaigns A/B, one-PC and four-PC
  shapes, role/name changes, unknown-scope denial, and restore with a late
  worker. Required threshold: zero cross-campaign, perspective or discarded-
  future leaks; unknown scope fails closed.

### Portability and recovery

- Blocker: package export copies the main file; save JSON and DB are not one
  consistent cut; restore rollback is not demonstrated.
- Acceptance: use SQLite-aware backup; include campaign identity and generation
  in a versioned manifest; test repeat, collision, interruption, restore
  failure, clean-host import and legacy saves. Every failed import/restore
  leaves pre-operation logical state intact; partial restore is never reported
  as success.

### Quality and privacy

- Blocker: producer reports are not full-export consumer validation; rights and
  publication are not certified.
- Acceptance: hash-bind final public artifact, DDL, manifest and validation
  report; all public references resolve or are explicitly unresolved; no
  private IDs/text/paths; exact coverage and limitations; rights-review status
  stated.

### Performance and quality budget

- Blocker: consumer p50/p95 or token/cost thresholds are not ratified in the
  current plans.
- Acceptance: before measuring, the owner ratifies workload, machine, p50/p95
  retrieval latency, import/restore time, prompt-token cap and qualitative
  rubric. Report distributions and failed alternatives; do not infer a PASS
  from row counts.

The structural and privacy thresholds above are hard gates, not statistical
targets: zero data loss, zero unauthorized disclosure, zero seed mutation, and
no partial success. The handover's fixture caps are producer fixture limits,
not a ratified production prompt budget. Numeric latency, token, cost and
quality thresholds remain owner decisions and must be fixed before candidate
measurements; no measured performance PASS is claimed here.

## 9. P0 disposition

The copy-only evidence, schema delta, seed timeline, retrieval/scope risks,
save/restore risks, active-spec ownership and producer questions are recorded.
The premature producer request is withdrawn; the consumer copy retains a
deferred production checklist. Pilot evaluation and optimized schema
sign-off must precede separately authorized full-corpus execution.
This closes the
read-only audit artifact task; it does not approve implementation, seed
publication, existing-campaign import, or a full-seed release. P1 remains gated
on the blockers in section 8, owner ratification of budgets, and coordination
with the Narrator/TITAN owners and NEQ-world producer.

## 10. 2026-11-30 refresh record

### Ongoing work and ownership

This table records the track boundaries relevant to this audit, not approval of
implementation or a new assignment.

| Track | Relevant owner boundary |
| --- | --- |
| Narrator | Owns continuity, scoped retrieval, identity/generation, event envelope, and save-manifest planning; Memory Pilot consumes shared contracts rather than duplicating them (`plans/v2-memory-pilot.md:44-46`; `plans/v2-fable-review.md` FR-20 and FR-33). |
| Spatial | Consumes the shared stable-identity/event contracts for spatial state and remains the owner of spatial requirements; this audit does not assign spatial schema or runtime work to Memory Pilot (`plans/v2-fable-review.md` FR-12.B and FR-21). |
| Firelight | Owns its rules-engine bridge and consumes the shared identity contract; it is not the owner of memory schema, seed ingestion, or campaign portability (`plans/v2-fable-review.md` FR-12.B and FR-22). |
| Builder | Owns module-generation behavior and the applicable pilot consumer/Builder-shaped cases; no producer export or production seed work is authorized here (`plans/v2-memory-pilot.md:270-285`; `plans/v2-fable-review.md` FR-34 and Wave 4). |
| Network | Owns player/web transport and network lifecycle surfaces; it does not own memory history or seed semantics (`plans/v2-fable-review.md:591-601). |

The project owner retains threshold ratification, any unassigned cross-track
reviewer decisions, and the section 10.3 scope-correction disposition. NEQ-world
is the separate seed producer; it was not contacted. No individual reviewer is
invented by this audit.

### Privacy treatment

Plan documents reproduce no raw player or campaign text, private entity names
or IDs, prompt text, raw seed detail, credentials, or inaccessible source text.
The only data-derived facts recorded are schema names, aggregate row counts,
integrity outcomes, file sizes, and SHA-256 hashes. Counts and hashes do not
prove semantic validity, rights clearance, or source/copy logical equivalence.

### Open decisions

- Select the consumer seed integration boundary: an explicit adapter, an
  additive versioned migration, or a read-only seed catalogue.
- Ratify each applicable workload, machine, sample population, method, and
  numeric quality/resource threshold before any candidate measurement.
- Name any additional fixture and rubric reviewers not already assigned by the
  owning plans.
- Clarify the section 10.3 "scope correction follows" wording and separately
  decide whether to update the overview.
- Independently resolve seed rights/publication status and final full-corpus
  acceptance after pilot review; neither is established by these snapshots.

### Stop points

- If either authorized copy is missing or its hash differs from the recorded
  hash, stop. Do not obtain or recreate it from an installed source.
- Stop before opening any database other than the two named `tmp/` copies,
  including any installed campaign or repository database.
- Stop before provider/network use, producer contact or export, full-corpus
  processing, data mutation, runtime testing, or a candidate measurement whose
  required threshold is not ratified.
- Do not turn this audit into implementation approval or a producer request.
  `producer-request.md` remains WITHDRAWN and non-actionable; never recreate or
  act on it.

### Exact baseline and source-reference checks

Commands and outputs:

```text
git branch --show-current
docs/fr14-pilot-p0-close
git rev-parse HEAD
c347d6babed3e87011439754433048df2e2c0f06
git merge-base HEAD origin/main
ce6fdccde2b5df38cfef94a85e4a1c4d04518189
```

Thus, the inspected checkout was branch `docs/fr14-pilot-p0-close`, HEAD
`c347d6babed3e87011439754433048df2e2c0f06`, and the code baseline was the
requested merge-base `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.

Command:

```text
git grep -n -E 'bootstrap_memory_db_from_seed|init_memory_db|get_entity_timeline|get_context_memories|get_retirement_return_memories|export_memory_db_package|validate_memory_package|import_memory_db_package|_export_memory_package|_preflight_validate_memory_package|_import_memory_package|create_save_game|restore_save_game|_execute_restore_core' ce6fdccde2b5df38cfef94a85e4a1c4d04518189 -- core/memory/memory_db.py core/memory/memory_retrieval.py core/memory/memory_portability.py updates/save_game_manager.py web/web_interface.py
git grep -n -F 'seed_detail_json' ce6fdccde2b5df38cfef94a85e4a1c4d04518189 -- core/memory
```

Observed relevant entrypoints: `memory_db.py:49,573`;
`memory_retrieval.py:170,317,451`; `memory_portability.py:67,137,195`;
`save_game_manager.py:543,569,590,907,1097,1594`; and
`web_interface.py:233-241,390-395`. The first grep returned those code paths;
the second returned no matches. The cited ranges were read from the baseline
with `git show <SHA>:<path>`. In particular, there is no baseline consumer
reader for `seed_detail_json`; the seed bootstrap is a first-run whole-file
copy, and generic `world_narrative_ingest.py:136-153` persists inspiration
atoms without demonstrating v1 detail-envelope consumption.

Selected baseline grep output (the command also returns auxiliary integration
call sites not repeated here):

```text
core/memory/memory_db.py:49:def bootstrap_memory_db_from_seed(
core/memory/memory_db.py:573:def init_memory_db(db_path: str = DEFAULT_MEMORY_DB_PATH) -> bool:
core/memory/memory_portability.py:67:def export_memory_db_package(
core/memory/memory_portability.py:137:def validate_memory_package(package_dir: str) -> Dict[str, Any]:
core/memory/memory_portability.py:195:def import_memory_db_package(
core/memory/memory_retrieval.py:125:            events = get_entity_timeline(
core/memory/memory_retrieval.py:170:def get_entity_timeline(
core/memory/memory_retrieval.py:317:def get_context_memories(
core/memory/memory_retrieval.py:451:def get_retirement_return_memories(
updates/save_game_manager.py:543:    def _export_memory_package(self, save_path: str) -> Optional[Dict[str, Any]]:
updates/save_game_manager.py:557:            result = export_memory_db_package(
updates/save_game_manager.py:569:    def _preflight_validate_memory_package(self, save_path: str) -> Dict[str, Any]:
updates/save_game_manager.py:582:            validation = validate_memory_package(package_dir)
updates/save_game_manager.py:590:    def _import_memory_package(self, save_path: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
updates/save_game_manager.py:606:                result = import_memory_db_package(
updates/save_game_manager.py:907:    def create_save_game(self, description: str = "", save_mode: str = "essential") -> Tuple[bool, str]:
updates/save_game_manager.py:992:            memory_package_result = self._export_memory_package(save_path)
updates/save_game_manager.py:1016:                diary_memory_refresh = self._export_memory_package(save_path)
updates/save_game_manager.py:1097:    def restore_save_game(self, save_folder: str) -> Tuple[bool, str]:
updates/save_game_manager.py:1121:            preflight = self._preflight_validate_memory_package(save_path)
updates/save_game_manager.py:1126:            success, message = self._execute_restore_core(save_path, metadata)
updates/save_game_manager.py:1594:    def _execute_restore_core(self, save_path: str, metadata: Dict[str, Any]) -> Tuple[bool, str]:
updates/save_game_manager.py:1721:            memory_result = self._import_memory_package(save_path, metadata)
web/web_interface.py:233:    bootstrap_memory_db_from_seed,
web/web_interface.py:234:    init_memory_db,
web/web_interface.py:239:    "data/world_narrative_seed.db", root=INSTALL_ROOT
web/web_interface.py:390:    bootstrap_result = bootstrap_memory_db_from_seed(
web/web_interface.py:394:    if init_memory_db(DEFAULT_MEMORY_DB_PATH):
```

`git grep -n -F 'seed_detail_json' ce6fdccde2b5df38cfef94a85e4a1c4d04518189 -- core/memory`
output: `(no matches in core/memory)`.

### Copy-query command and exact observed output

The following command uses only the two authorized copies. It hashes before and
after, opens each URI with `mode=ro&immutable=1`, sets `query_only`, counts every
user table, reads integrity/version metadata, compares the receipt counts, and
asserts unchanged size and digest. It does not select narrative or detail text.

```bash
.venv/bin/python - <<'PY'
import hashlib
import sqlite3
from pathlib import Path

expected = {
    "tmp/memory-pilot-p0/memory.db": "fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5",
    "tmp/memory-pilot-p0/world_narrative_seed.db": "d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6",
}
def digest(name):
    path = Path(name)
    return path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()

before = {name: digest(name) for name in expected}
for name, wanted in expected.items():
    size, actual = before[name]
    print(f"BEFORE {name} size={size} sha256={actual}")
    assert actual == wanted

results = {}
for name in expected:
    with sqlite3.connect(f"file:{name}?mode=ro&immutable=1", uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        counts = {}
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            counts[table] = db.execute(
                f"SELECT COUNT(*) FROM {quoted}"
            ).fetchone()[0]
        quick = db.execute("PRAGMA quick_check").fetchone()[0]
        fk = sum(1 for _ in db.execute("PRAGMA foreign_key_check"))
        user_version = db.execute("PRAGMA user_version").fetchone()[0]
        results[name] = counts
        print(f"DB {name}: quick_check={quick}; foreign_key_violations={fk}; "
              f"user_version={user_version}; tables={len(tables)}")
        print("ROW_COUNTS " + "; ".join(
            f"{table}={counts[table]}" for table in tables
        ))
        assert quick == "ok" and fk == 0

with sqlite3.connect(
    "file:tmp/memory-pilot-p0/memory.db?mode=ro&immutable=1", uri=True
) as db:
    db.execute("PRAGMA query_only=ON")
    migrations = [r[0] for r in db.execute(
        "SELECT migration_id FROM schema_migrations ORDER BY migration_id"
    )]
print("RUNTIME_MIGRATIONS " + ", ".join(migrations))

with sqlite3.connect(
    "file:tmp/memory-pilot-p0/world_narrative_seed.db?mode=ro&immutable=1",
    uri=True,
) as db:
    db.execute("PRAGMA query_only=ON")
    seed_version = db.execute(
        "SELECT version, atom_count, alignment_count, domain_count, "
        "conflict_count, deity_archetype_count FROM schema_version"
    ).fetchone()
print(f"SEED_SCHEMA version={seed_version[0]} atoms={seed_version[1]} "
      f"alignments={seed_version[2]} domains={seed_version[3]} "
      f"conflicts={seed_version[4]} deity_archetypes={seed_version[5]}")

runtime = results["tmp/memory-pilot-p0/memory.db"]
seed = results["tmp/memory-pilot-p0/world_narrative_seed.db"]
comparisons = (
    ("runtime events", runtime["memory_events"], 18486),
    ("runtime journal", runtime["journal_entries"], 18484),
    ("runtime links", runtime["memory_links"], 55516),
    ("seed atoms", seed["inspiration_atoms"], 41216),
    ("seed profiles", seed["inspiration_profiles"], 95),
    ("seed statistics", seed["atom_statistics"], 41216),
    ("seed alignments", seed["alignment_profiles"], 3944),
    ("seed relations", seed["atom_relations"], 0),
)
for label, observed, receipt in comparisons:
    result = "MATCH" if observed == receipt else "CHANGED"
    print(f"HANDOFF {label}: observed={observed} receipt={receipt} {result}")
    assert observed == receipt

after = {name: digest(name) for name in expected}
for name in expected:
    size, actual = after[name]
    print(f"AFTER {name} size={size} sha256={actual}")
    assert after[name] == before[name] and actual == expected[name]
print("ASSERT pre/post size and SHA-256 identical: PASS")
PY
```

Observed output:

```text
BEFORE tmp/memory-pilot-p0/memory.db size=137379840 sha256=fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5
BEFORE tmp/memory-pilot-p0/world_narrative_seed.db size=26296320 sha256=d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6
DB tmp/memory-pilot-p0/memory.db: quick_check=ok; foreign_key_violations=0; user_version=0; tables=23
ROW_COUNTS atom_relations=0; atom_statistics=0; campaign_world_delta=0; campaign_world_model=0; companion_memory_state=0; controller_change_log=0; entities=7; entity_aliases=8; entity_roles=7; inspiration_atoms=0; inspiration_profiles=0; journal_entries=18484; memory_event_provenance=0; memory_events=18486; memory_links=55516; memory_policy_assignments=0; memory_policy_profiles=0; retrieval_audit_log=0; retrieval_snippets=0; schema_migrations=6; session_diary_entries=116; session_diary_state=1; story_so_far_cache=4
DB tmp/memory-pilot-p0/world_narrative_seed.db: quick_check=ok; foreign_key_violations=0; user_version=0; tables=17
ROW_COUNTS alignment_profiles=3944; atom_relations=0; atom_statistics=41216; campaign_world_delta=0; campaign_world_model=0; conflict_alignments=558; cosmological_domains=188; deity_archetypes=246; deity_manifestations=602; inspiration_atoms=41216; inspiration_profiles=95; module_narrative_seeds=0; mythic_conflicts=190; narrative_actor_state=0; narrative_thread_events=0; narrative_threads=0; schema_version=1
RUNTIME_MIGRATIONS 001_initial_schema, 002_readiness_tables, 003_world_narrative_tables, 004_session_diary_tables, 005_session_diary_checkpoint_identity, 006_session_diary_worldline_stamps
SEED_SCHEMA version=1.0.0 atoms=41216 alignments=3944 domains=188 conflicts=190 deity_archetypes=246
HANDOFF runtime events: observed=18486 receipt=18486 MATCH
HANDOFF runtime journal: observed=18484 receipt=18484 MATCH
HANDOFF runtime links: observed=55516 receipt=55516 MATCH
HANDOFF seed atoms: observed=41216 receipt=41216 MATCH
HANDOFF seed profiles: observed=95 receipt=95 MATCH
HANDOFF seed statistics: observed=41216 receipt=41216 MATCH
HANDOFF seed alignments: observed=3944 receipt=3944 MATCH
HANDOFF seed relations: observed=0 receipt=0 MATCH
AFTER tmp/memory-pilot-p0/memory.db size=137379840 sha256=fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5
AFTER tmp/memory-pilot-p0/world_narrative_seed.db size=26296320 sha256=d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6
ASSERT pre/post size and SHA-256 identical: PASS
```

The counts and integrity results describe only the delivered copies. They do
not establish complete v1 detail validation, semantic entailment, source/copy
row equivalence, publication rights, or full-corpus readiness.
