# Design

## Status, policy, and authority

Implementation authorized 2026-12-24 by owner direction (overview s7, s10.1).
This does not authorize live runs. The reviewed engineering snapshot is
`353b7e19cd638135c0be29d1e2a1f1086516cb3e`, but it is not a current clean-tree claim
or fresh verification.

The target outcome is the Narrator P1 gate in `plans/v2-narrator.md:554-567`.
Order and cross-track constraints are FR-20/23/24 in
`plans/v2-fable-review.md:435-447,482-521` and the current gate-keyed order in
`plans/v2-narrative-overview.md:302-345`. The project snapshot and owner holds are
in `plans/v2-engineering-baseline.md:3-10,198-201`.

Policy pin: `openspec/frontier_builder_profile.md` and Senior Coding Standards
r0.1.0, as loaded for this planning work, alongside repository `AGENTS.md`.
Implementation tasks remain production work: characterize
first, add expected-failing regressions, implement the smallest change, and retain
refactor evidence within each behavior slice. Core host edits must use
`# TABLETOP MODE:` where appropriate; no new dependency is proposed.
Policy exceptions: none. Network-first booking priority remains binding.

## Ownership and current seams

| Boundary | Existing owner/seam | P1 treatment |
| --- | --- | --- |
| Canonical identities | Owner records are the source of identity; `party_tracker.json`, encounter projections, memory rows, and aliases are references. See `plans/v2-narrator-p0/identity-contract.md:46-105`. | Reconfirm or amend the accepted shared `(kind, owner_scope, opaque_id)` contract before PR1. Mint/write once through the canonical owner; never derive identity from a name, filename, role, or local event ID. |
| Memory schema and ingest | `core/memory/memory_db.py`, `core/memory/memory_ingest.py`, and `core/memory/memory_retrieval.py` use the existing SQLite migration chain. | Extend this chain; do not add a second schema history. Preserve current role-transition and backfill-source-selection specifications. |
| Party lifecycle | `core/memory/party_transition_memory.py` persists retirement/return continuity; `scripts/test_party_retirement_memory.py` covers the current path. | Migrate resolvable links to canonical IDs without losing legacy links or temporal role history. Ambiguous owners remain unresolved for repair. |
| Combat commit evidence | Turn manifests and receipts in `core/combat/` carry turn identity, not life edges. | Not used as event evidence. Combat deaths are captured when the canonical sheet writer commits them. A death that exists only in an encounter file produces no event. |
| Canonical death/resurrection | `utils/pc_manager.py:prepare_canonical_character_write`, run by `safe_write_json` under the file lock. | Append a `_life_transitions` record to the character sheet in the same atomic write as the death (`status=dead` or three failed saves; 0 HP alone is not death) or accepted resurrection. Callers and model output cannot write or drop it. |
| Accepted narrative source | The ordinary accepted-response path in `main.process_ai_response`; `save_conversation_history` now returns True/False. | `core/memory/story_moments.py` reads the typed `story_moments` field and delivers once, only after the confirmed transcript write. |
| Companion relationship projection | `core/memories/companion_memory.py` owns companion memory persistence; `core/ai/conversation_utils.py` projects a freshly loaded packet. | Refresh or mark stale through this existing owner before reuse. Do not create a parallel relationship authority or change prompt assembly before FR-23 Step 1. |
| Actual next-request consumers | `core/ai/prompt_assembly.py:compose_narrator_prompt` (FR-23 Step 1 seam) and `conversation_utils.update_conversation_history`. | The seam adds two system blocks, the story-moment instruction and the committed-continuity block (`core/memory/narrator_continuity.py`). Combat requests get neither. |
| Persisted writer prerequisites | FR-24 is separately owned in the main checkout. Its owner changes classified persisted-state writers to canonical atomic writers and adds the allowlist guard. | PR2 depends only on targeted FR-24 canonical-writer/success-result prerequisites for existing P1 source records and the applicable allowlist guard. FR-24 does not define the Narrator event envelope or add a separate event outbox/source database. Any new source/effect record must be explicitly approved by its canonical source owner. Do not absorb FR-24's wider inventory. `core/combat/` remains SC-owned. |
| Prompt-assembly seam | FR-23 Step 1 extracts named ordered blocks and proves byte-identical seeded 1-PC/four-PC output. | It is independent of P1. P1 does not alter prompt consumers or `conversation_utils.py` injection behavior before that seam lands. |

### Caller compatibility and backfill consumers

`utils/pc_manager.py:ensure_stable_character_id` and the existing party-lifecycle
callers retain their compatibility contract. `web/routes/tabletop_party_routes.py`
calls `record_pc_return` and `record_pc_retirement`, and
`scripts/test_party_retirement_memory.py:79,105` expects the literal
`testcharacter` as a legacy return key. Preserve that legacy key for callers, but
never treat it as a canonical typed entity ID. Add an independent assertion that
the legacy key maps to the canonical identity; if the mapping is missing or
ambiguous, leave canonical attribution unresolved for explicit repair.

Both `scripts/backfill_memory_db.py` and `core/memory/session_diary.py` consume
`backfill_memory_db_from_histories`; preserve source-selection behavior through
that existing interface. The first-active-entity fallback at
`core/memory/memory_ingest.py:728` is not proof of who witnessed an event and MUST
NOT be promoted to witness evidence by backfill or event projection.

### Shared typed identity contract

P1 MUST reconfirm or amend the accepted starting position in
`plans/v2-narrator-p0/identity-contract.md:46-90,271-282` before identity changes.
The contract remains typed and scoped by `(kind, owner_scope, opaque_id)`, with
opaque IDs minted once and stored by the canonical owner. Aliases are rebuildable
lookup aids, not authority or authorization. Resolution requires explicit kind and
scope and exactly one canonical owner; zero matches remain unresolved and multiple
matches fail closed. Names, roles, and filenames may change without changing
identity. A genuine collision requires explicit repair, never automatic merge or
overwrite.

Reconfirmation covers the five host-ID kinds already named by the shared contract:
characters, item instances, places, quests, and condition instances. It also covers
Spatial's module-qualified feature identity and module scope for authored NPC and
monster definitions. It does not infer a separate Firelight monster kind.
Authored definitions use module scope; campaign-created characters and instances
use campaign scope. Identity scope must not be confused with the event's campaign
or timeline access scope.

Keep authored module-scoped identities distinct from campaign-instance identities.
Preserve the same character identity through PC/NPC role transitions, rename,
retirement, and return. Do not alter `memory-role-transition-continuity` or
`memory-backfill-source-selection`; their tests and behavior remain regression
constraints. Existing name-derived memory rows may be remapped only when their
canonical owner is uniquely established. The existing first-active-PC ingest
fallback is not evidence of a witness and MUST NOT be used by new event
projections.

## PR sequence and data flow

The accepted sequence is **PR1 identity -> separately owned targeted FR-24 writer
prerequisites -> PR2 envelope/commit hooks -> PR3 backfill/local anchors/repair**.
Each boundary has its own tests and evidence; PR2 cannot begin until the separate
FR-24 prerequisite is evidenced. FR-23 Step 1 must precede any prompt-consumer
change. This change does not implement FR-24 broadly or FR-23.

### PR1: canonical identity and migration

1. Reconfirm the shared identity contract with its listed owners; record accepted
   amendments before code.
2. Extend the existing migration/API only where the identity requirements need it.
   The canonical owner record remains authoritative; memory entity/alias rows and
   party/encounter projections only reference it.
3. Backfill existing links/role records from uniquely resolved owners. Preserve all
   prior events, role records, aliases, and companion-state associations. Report
   ambiguous or missing owners without silently choosing or merging them.
4. Keep the existing JSON/compression gameplay fallback available if SQLite is
   disabled or unavailable.

PR1 characterization and regression coverage includes migration reruns, no-loss
legacy links, ambiguous alias handling, renamed/role-transitioning characters,
and both 1-PC and four-PC shared paths. Reuse `scripts/test_memory_foundation.py`,
`scripts/test_party_retirement_memory.py`, and the role-transition contract tests.

### Separate FR-24 prerequisite before PR2

The FR-24 owner lands only the existing persisted-writer work needed by P1's
canonical identity/commit source path, through `safe_write_json` or the applicable
canonical writer, with its owner-reviewed allowlist guard. It does not define the
event envelope or create a separate outbox/source database. Evidence names the
exact files and SHA. It is not this change's implementation task and is not
permission to modify SC-owned `core/combat/` writers. If a P1 source owner must
extend its existing durable record to expose verifiable event facts or a truthful
save-success signal, that narrow source-boundary change must be explicitly owned
and approved before the event hook relies on it.

### PR2: committed-event envelope and hooks

The event source is either a successfully committed canonical result with
durable, immutable source/effect evidence or an explicitly accepted narrative
source durably recorded in conversation history. Rejected proposals, denied or
wrong-scope actions, failed canonical commits, failed transcript writes, and
shadow/refused work create no gameplay event. A canonical death is a transition
to mechanically dead state (explicit canonical status or three failed death
saves), not merely 0 HP; resurrection requires the accepted `resurrectCharacter`
path to pass its mechanical-death check and persist through `update_character_info`.
The event record must carry the transition evidence and remain recoverable after
restart; current state alone cannot reconstruct the prior edge.

A spoken oath is evidence only that the words were spoken and who is recorded
as hearing them; it is not evidence of sincerity, private intent, fulfillment,
or mechanical outcome. The only source is the response field
`"story_moments": [{"kind":"oath","speaker","words","about":[],"hearers":[]}]`:

- Only `oath`; at most 3 per response.
- NPC words must appear in the narration. PC words must appear in that player's
  own typed input. Matching normalises whitespace, case and quotes.
- `speaker` and `about` names resolve to exactly one character sheet or stay
  unresolved. No event is recorded without a resolved speaker.
- A hearer is recorded only if present on the turn's party roster; the list of
  who heard is the response's claim, not inferred by Python.
- A bad or dropped entry is logged and counted. It never fails or retries a turn.

Delivery runs once, after the atomic transcript write of an ordinary accepted
response (including one accepted on retry). Rejected attempts, failed writes,
startup, character creation, level-up, new-module creation and combat
follow-ups record nothing.

The versioned envelope keeps separately resolvable:

- event identity and the source commit/turn identity (neither replaces the other);
- applicable campaign/timeline/source scope and canonical typed subject references;
- occurrence order/time, session identity, and wall-clock recording time;
- source kind/reference/hash, event kind, content version/checksum, and verification
  class;
- event actor/participants separately from actual witnesses, recipients, or
  learned-from links; group attribution may remain group-level or unresolved;
- causal and correction/supersession links, without rewriting the original event;
- historical facts separately from attributed beliefs, rumours, and interpretations.

Do not conflate a combat `turn_id`, a receipt/applied identity, an engine
`request_id`, or player-admission transport IDs with the source key or the event
ID. UTC is used for wall-clock timestamps; game-world occurrence time remains in
its own domain.

### Source/effect proof and recovery

There is no transaction spanning canonical JSON state and SQLite.

**Death and resurrection.** The durable evidence is the `_life_transitions`
record on the character sheet, written atomically with the state change: random
transition ID, sequence, time and before/after facts. It is not a combat
manifest. Delivery runs after the write releases its lock and again at web
startup, without replaying gameplay, and never fails a gameplay write. The
record follows the restored save cut: a full restore copies sheets as saved.
Pruning is bounded: only delivered records older than the newest eight are
removed.

**Oaths.** There is no replayable source: the transcript alone cannot prove
acceptance later. Delivery waits up to 1s for a busy memory database, then the
oath is lost.

The same source key with the same hash is idempotent. A different hash is kept
as a visible conflict and never overwrites or merges. Missing identity or wrong
campaign scope stays unresolved; names, party order, current state and transport
IDs are not fallbacks. Corrections append a linked event and keep the original.
When SQLite is unavailable, JSON gameplay remains usable and the event is not
claimed as delivered.

### PR3: historical backfill, local anchors, and projection repair

- Preview explicitly selected sources without modifying events, links, or delivery
  state. Backfill has a caller-supplied finite work bound and a stable resume
  cursor; it continues after malformed rows while reporting row-level failures.
- Preserve source occurrence time separately from import time. Keep uncertain
  identity/time attribution unresolved and repairable. Do not alter the existing
  source-selection rule or promote the first-active-PC fallback to witness evidence.
- Produce bounded local continuity from committed events before any later Hindsight
  delivery completes. Historical death/resurrection remains distinct from current
  alive/dead state, which is read from canonical character state.
- Rebuild a companion packet older than its owner files through the existing
  companion-memory owner before reuse, or omit it. Companion memory does not
  ingest committed events: a newer death or oath reaches the Narrator only
  through the continuity block. Preserve source event, confidence/attribution, and
  individual-versus-group relationship edges; do not add a second relationship
  store or general NPC-memory rewrite.

Required critical anchors and exchanges MUST NOT be silently dropped. When the
continuity block overflows, the oldest entries are dropped with a notice that the
list is incomplete, and the turn continues; a turn never stops for overflow
(accepted by ruling neq-b-pr283-review-20261225). No drop may be silent.

The local anchor/projection path must work with SQLite unavailable by preserving
the established JSON-based gameplay behavior. It may not claim that an event was
delivered when it was only staged or unresolved. A P1 anchor is not accepted as
"immediate continuity" until a provider-free test observes it in the actual
assembled next-request messages for both 1-PC and four-PC fixtures. This consumer
wiring is gated on verified FR-23 Step 1 byte-identical prompt extraction; without
that evidence, leave the consumer task unchecked and the P1 gate incomplete.

## Stated limits (owner-approved)

- An oath is lost if the memory database is unavailable after a 1s busy wait.
- A turn whose fight actually runs saves no opening response, so an oath in it
  is not recorded.
- An NPC without a character sheet cannot swear a recorded oath.
- A death that exists only in an encounter file produces no event.
- The current character sheet wins on who is alive.
- Companion memory does not ingest committed events (see PR3).
- Combat requests get neither the story-moment instruction nor the continuity
  block.

## Open gaps (not approved as limits)

- No production path records witnesses for a death or resurrection, so C04
  perspective is exercised only through the event API.
- Only the `character` identity kind is implemented; no timeline scope exists.
- No production path emits a correction or supersession link.
- Conflicts are stored and logged; queue age and a facilitator replay/repair
  tool do not exist.
- Overflow of the continuity block (12 events, 4096 characters) is accepted by
  ruling neq-b-pr283-review-20261225: the oldest entries are dropped, the list is
  marked incomplete, and the turn continues. Still open: its lines carry no
  source reference.

## P1 scope against C01-C19

The fixture manifest maps **every C01-C19 scenario to both a 1-PC party and the
four-PC primary party shape**. P1 executes its owning cells in both shapes; later
phase rows remain applicable and are not waived by this bounded change. Current
baseline evidence does not include C01-C19 runs; do not label historical captures
as those fixtures.

| Fixture | 1-PC and 4-PC applicability | P1 obligation / owning later phase |
| --- | --- | --- |
| C01 Death, resurrection, next-session return | Both | P1 records ordered death/resurrection and immediate local continuity while canonical current alive state remains authoritative; next-session retrieval/narration is P3/P6. |
| C02 Meet NPC, pledge, leave, reunite | Both | P1 records an accepted oath/pledge as spoken with source and actual hearers, without sincerity claims; reunion recall is P3 and agenda behavior P5/P6. |
| C03 Different PC relationships with one NPC | Both | P1 preserves individual/group attribution and never substitutes active/first PC; later retrieval/output is P3/P6. |
| C04 NPC saw death, missed resurrection | Both | P1 stores distinct witness/knowledge evidence for each event; later perspective output is P3/P6. |
| C05 Rumour, secret, false belief, correction | Both | P1 retains provenance, attribution, and correction/supersession links; later recall/output is P3/P6. |
| C06 Former ally outside current roster | Both | P1 preserves the stable identity/source history needed by the fixture; query/entity recall belongs to P3/P6. |
| C07 Multiple sessions/restart/module transition | Both | P1 preserves event/session source identity and ordering; broader restart/module retrieval and scene isolation belong to P2/P3/P6. |
| C08 Repeated severe compaction with pending mechanics | Both | Applicable later coverage; P4 owns compaction and raw-source retention. No compactor is added here. |
| C09 Route rejected / peaceful resolution | Both | Applicable later coverage; P5 owns agenda adaptation and player agency. |
| C10 Retain lag/outage/quota/worker failure | Both | P1 verifies local anchors and JSON gameplay when local memory DB delivery fails; remote provider/router degradation belongs to P2-P4/P6. |
| C11 Save, future event, restore, late job | Both | Applicable later coverage; P2 owns save cuts, generation fencing, and late-job isolation. |
| C12 Identity/role/name transition and branch | Both | P1 owns canonical typed identity, rename/role continuity, and legacy link preservation; branch/generation isolation is P2/P6. |
| C13 Duplicate delivery/crash/recovery | Both | Full P1 acceptance: no duplicate event effect or gameplay replay, with recoverable delivery from durable commit evidence. |
| C14 Invalid scope / malicious retained instruction | Both | P1 preserves source attribution and does not turn prose into mechanics; fail-closed gateway authorization belongs to P2/P3/P6. |
| C15 Context-limit change / mandatory packet cannot fit | Both | Applicable later coverage; P3/P4 own retrieval/context sizing and visible capacity failure. |
| C16 Campaigns A/B share authored assets | Both | Applicable later coverage; P2/P6 own campaign isolation. |
| C17 Switch A -> B with active workers, return to A | Both | Applicable later coverage; P2/P6 own worker fencing and switch isolation. |
| C18 Clean-server export/import, clone, collision | Both | Applicable later coverage; P2/P6 own portability and conflict handling. |
| C19 Save cut during worker activity / export failure | Both | Applicable later coverage; P2/P6 own consistent snapshots and incomplete-export disposition. |

## Resource budgets and hard rules

The following four numeric budgets are already ratified and must be quoted as
recorded, not re-derived from candidate results:

| Dimension | Ratified limit |
| --- | --- |
| Provider calls per gameplay turn | 9; startup excluded. |
| Resolved request size | 19,014 prompt tokens and 77,514 message-content UTF-8 bytes per request. |
| Added turn latency p50 | +12.01s for 1-PC; +14.35s for four-PC. |
| Added turn latency p95 | +24.14s for 1-PC; +55.40s for four-PC. |

They are based on one complete reference run per party shape. Once the first
candidate measurement is made, these budgets are frozen; no retrospective
relaxation can turn a FAIL into PASS. Do not misrepresent the request-size cap as
per-layer allocation or the p95 sample as a robust distribution.

The other 12 dimensions are unproposed and deferred: prompt-layer token caps;
protected recent range; retrieval query count; retrieval deadline; worker
concurrency; worker calls/refresh; worker time; per-session memory/worker cost;
queue convergence; evaluated history scale; relevant evidence recall; and
critical-anchor retention. Before measuring any candidate on one of these
dimensions, first gather its dimension-specific baseline observations, derive a
proposed numeric budget with the comparison method recorded, and obtain
Overseer ratification under the owner's standing instruction. No candidate
measurement is permitted for an unratified dimension. The existing reference
captures are not candidate measurements, and this planning change runs no
measurements.

The four ratified hard rules remain binding:

1. Zero observed forbidden-knowledge, campaign, or timeline leaks.
2. Zero invented mechanical outcomes.
3. Every mandatory live continuity/agency scenario must pass human review; no
   averaging. This does not authorize a live scenario now.
4. LLM grading may assist but is never the sole PASS authority.

Deterministic checks judge identity, order, authority, access, state, coverage,
budgets, and revisions. Semantic recognition is judged from actual output by the
authorized human reviewer. Lower cost cannot compensate for continuity failure.

## Verification and live-gate ownership

Every behavior task owns its focused tests and evidence. Existing characterization
targets include:

- `scripts/test_memory_foundation.py`
- `scripts/test_memory_regression_coverage.py`
- `scripts/test_party_retirement_memory.py`
- `scripts/test_memory_backfill_portability.py`
- `scripts/test_combat_turn_commit.py` (characterization/source contract only;
  combat-core edits remain SC-owned)
- `scripts/test_narrator_p1_regression.py` (planned shared provider-free P1
  regression file; register it as `core` in the existing
  `scripts/test_manifest.json`)
- companion-memory projection tests identified by the PR3 implementer from the
  current caller map.

New tests must include rejection/denial/no-event, same-key/same-hash duplicate
delivery, same-key/different-hash conflict, interruption/failure at each
source/state/receipt/delivery persistence boundary, JSON-only restart and
SQLite-unavailable recovery, missing identity, wrong campaign/timeline scope,
poisoned retry visibility, correction/supersession, ambiguous identity/time,
wrong-witness and group attribution, canonical death versus 0-HP unconsciousness,
resurrection order versus current state, failed resurrection metadata write without
claiming unpersisted effects, failed transcript persistence/no speech event,
generic-assistant-text/no typed oath source, and stale companion projection repair.
Verify the actual assembled next request after FR-23 Step 1. Run every
P1-owned shared path with 1-PC and four-PC fixtures. Use disposable isolated
data; do not touch an installed campaign or user-local runtime state.

P1's gate requires tests plus isolated commit-path evidence showing no phantom
or missing required event, recoverable delivery, and immediate resurrection/oath
continuity before any remote Hindsight ingestion. The primary orchestrator owns
that evidence and the gate verdict; builders may supply artifacts but cannot
self-award a live PASS. No live capture is authorized or required by this change.
If a separate owner-approved live gate is later required, follow `AGENTS.md` and
`.opencode/skills/neq-capture-arena/SKILL.md`: exact-SHA provider-free preflight
with zero infrastructure failures before booking; real isolated copy under
`tmp/combat_capture/`, port 8360, `NEQ_OPEN_BROWSER=0`, and repository venv;
preserve per-run evidence under `tmp/router-rollout/narrator-p1/<run-id>/` with
scenario/party/seed, worktree/SHA, model/provider identity, expected/observed
checks, and artifact paths. A driver exit code, unit tests, or fluent prose alone
cannot pass a live gate. Missing cells, timeouts, and failed assertions remain
FAIL/BLOCKED.

## Evidence discipline, checks, and rollback

Each builder task is one behavior slice. Record evidence in the PR description
under its reusable task key: current characterization; an expected-failing
regression; the green result; refactor result; and negative/fault evidence.
Include command, result, test names, and SHA; no separate evidence files are
needed. Only the first unchecked task may advance; a blocked prerequisite blocks
its dependants, and no later task is started or checked off to work around it.

At the P1 integration check, run the applicable configured provider-free core
tier, focused scripts, ASCII check, strict OpenSpec validation, OpenSpec status,
`git diff --check`, and scoped `git status --short`. Record each command and
result. If a configured check is unavailable, record the exact reason, affected
acceptance criterion, and responsible owner; do not report it as passed or waive
it. A missing required check/evidence blocks the P1 verdict.

Rollback is data-preserving: retain canonical JSON source records and existing
memory rows; do not run a destructive down-migration or delete an ambiguous or
poisoned source. Before any legacy data rewrite, take and validate the required
backup. If event interpretation or delivery is unsafe, stop the new event
consumer/delivery path at the owner-approved boundary, leave sources pending or
unresolved, restore the prior reader/prompt behavior, and repair/replay memory
from the durable source without replaying gameplay. The primary orchestrator
owns the P1 verdict; builders supply evidence only. No wording here authorizes a
live run.

## Simplest alternative considered

Keeping name-derived IDs and the current best-effort observer would be smaller,
but cannot meet canonical identity or post-commit crash recovery. Creating a
second event database/outbox would duplicate authority and migration ownership.
The selected approach extends the existing canonical identity owner and one
`memory.db` migration chain, linking local delivery to existing durable commit
evidence and keeping JSON gameplay as the fallback.
