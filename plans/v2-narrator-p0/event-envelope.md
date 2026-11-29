# Narrator P0 Event, Perspective, Packet, and Agenda Contracts

Status: P0 contract inventory, not a runtime schema or implementation approval.
Code citations refer to source SHA
`ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. The cited runtime and planning
sources were compared with that SHA and are unchanged at HEAD
`d8e8a97d44b020bd1e83de711f2fea97fad66a3a`.

The field map uses the event contract in `plans/v2-narrator.md:229-263` and
the receipt-to-envelope proposal in `plans/v2-firelight-g0/design.md:155-183`.
Track consumers follow `plans/v2-narrative-overview.md:168-173,410,431`.
`none` means the existing storage shape can carry the field without a schema
migration. `additive` means a new envelope field or event association is needed;
its exact storage location remains open. No breaking migration is proposed.

## Event envelope field map

| Envelope field | Existing source (file:line at ce6fdccd) | Migration needed (none/additive/breaking, with why) | Consuming tracks |
| --- | --- | --- | --- |
| `event_id` | `core/memory/memory_db.py:198-200` already defines a text primary key; `plans/v2-firelight-g0/design.md:160-163` proposes `<commit id>:<engine event id>` because engine IDs are world-local. | none for the key column; the committed-event producer/join is new, and must use stable IDs without assuming the memory table is already fed by combat commits. | Narrator P1 owns the envelope; Spatial S1 uses event identity; Firelight G2 supplies engine events; Memory Pilot extends the envelope; Network uses commit identity for transcript ordering. |
| Campaign and world asset references | `core/memory/memory_db.py:392-415` has `campaign_id` on world-model/delta records, but `core/memory/memory_db.py:198-215` has no campaign/world association on `memory_events`; Firelight source is `plans/v2-firelight-g0/design.md:163`. | additive: associate committed events with campaign/world scope; do not treat the separate world-model scope as event scope. | Narrator P1; Spatial S1/S2; Firelight G2. Memory Pilot consumes the scoped envelope; Network has no separately specified event-scope field beyond transcript ordering. |
| Worldline/lineage and effective generation | No existing event source (new): `core/memory/memory_db.py:198-224` has no such event fields; the session-diary-only migrations are listed at `core/memory/memory_db.py:486-519,526-533`. Firelight's host-owned proposal is `plans/v2-firelight-g0/design.md:164`. | additive: event delivery and restore fencing need scope identity; the exact event-store association is open. | Narrator P1; Spatial S1/S2 overlays and save fencing; Firelight G2 uses `expected_revision`; Memory Pilot P3/P5. Network has no distinct event-generation field specified. |
| `turn_id` and host commit identity | `core/combat/turn_commit.py:74-111,291-343,374-402` persists `turn_id` and derives `applied_id`; Firelight proposes host commit identity in `plans/v2-firelight-g0/design.md:165,177-178`. `memory_events` has no commit reference (`core/memory/memory_db.py:198-215`). | additive: link committed memory events to their source turn/commit without replacing either ID. The exact relation between combat `applied_id` and the Firelight host commit ID is open. | Narrator P1; Spatial S1; Firelight G2 produces the engine-decided commit identity; Memory Pilot; Network transcript ordering. |
| Firelight event `request_id` | No existing host event source (new); `plans/v2-firelight-g0/design.md:177-178` says to carry the engine event's `request_id` through unchanged and not conflate it with receipt `request`/commit ID. `web/extensions/player/contracts.py:75-83,342-387` defines a separate player admission receipt. | additive: preserve the engine request ID distinctly from the host commit ID. Do not copy the player admission `request_id` into this field. | Narrator P1 and Firelight G2; Memory Pilot may use it as source provenance. Network's command/admission request ID remains transport-only. |
| Envelope `schema_version` | `core/combat/turn_commit.py:53-71,163-193` versions the combat manifest/receipt; the player protocol independently versions its exact field set at `web/extensions/player/contracts.py:64-83`. Firelight proposal: `plans/v2-firelight-g0/design.md:166`. | additive: define a Narrator event-envelope version separately; do not reuse or reinterpret either existing protocol version. | Narrator P1; Spatial S1; Firelight G2 supplies its pin/tag; Memory Pilot extends the event schema. Network keeps its own protocol version. |
| Stable entity references | `core/memory/memory_db.py:138-163` defines entity IDs and aliases, and `core/memory/memory_db.py:226-235` links event IDs to entity IDs. `core/combat/turn_commit.py:232-242` still keys character effects by name. `adrs/0018-identity-first-role-lifecycle-continuity.md:11-20` preserves character identity in place. | additive: the link table can carry existing IDs, but canonical-owner ID mapping/backfill is still needed; do not migrate by deriving IDs from display names. | Narrator P1; Spatial S1/S2; Firelight G2 typed IDs; Memory Pilot; Network only for its separately owned player projection IDs. |
| Occurrence time/order, session identity, and recording time | `core/memory/memory_db.py:198-215` has `event_ts` and `created_at`; `core/combat/turn_commit.py:374-402` has combat round and `commit_timestamp`; Firelight separates engine clock and host wall clock at `plans/v2-firelight-g0/design.md:167-168`. Player `session_epoch` is transport-scoped at `web/extensions/player/contracts.py:297-339`. | additive: retain distinct game occurrence/order, session, and recording values; do not silently repurpose `event_ts` or player `session_epoch`. | Narrator P1; Spatial S1; Firelight G2 supplies engine time and host recording time; Memory Pilot; Network uses its own event cursor for transport ordering only. |
| Provenance, source reference/hash, verification, and evidence links | `core/memory/memory_db.py:327-335` has `source_kind`, `source_ref`, confidence, and verification state. Firelight proposes `engine:<tag>` and family mode at `plans/v2-firelight-g0/design.md:172`. | additive for source hashes and typed receipt/transcript evidence links not represented by the existing provenance row; preserve current provenance meanings. | Narrator P1; Spatial S1 where its event source is spatial; Firelight G2; Memory Pilot P3; Network has no separate provenance payload specified. |
| Event type and Firelight operation kind/index | `core/memory/memory_db.py:198-215` has an untyped-string `event_type` and `detail_json`; Firelight proposes operation kind and index at `plans/v2-firelight-g0/design.md:169`. | additive contract mapping: the existing columns can hold data, but no shared event-type or operation vocabulary is established here. | Narrator P1; Spatial S1; Firelight G2; Memory Pilot. Network consumes only the transport event type/projection, not the Narrator semantic taxonomy. |
| Actor and participant roles | Firelight proposes engine actor attribution at `plans/v2-firelight-g0/design.md:171`; `core/memory/memory_db.py:226-235` stores entity links with `link_role`. | additive contract mapping for stable actor/role attribution; retain the existing role relation and do not treat actor attribution as authorization. | Narrator P1; Spatial S1; Firelight G2; Memory Pilot. Network has no actor-authorization role in this envelope. |
| Before/after values and previous/new condition | Firelight proposes typed event-body values at `plans/v2-firelight-g0/design.md:170`; `core/combat/turn_commit.py:232-343` carries committed character effects and encounter projection; `memory_events.detail_json` exists at `core/memory/memory_db.py:198-215`. | additive: preserve typed committed deltas alongside history; `detail_json` is not yet a defined receipt payload contract. | Narrator P1; Spatial S1 for committed movement/discovery; Firelight G2; Memory Pilot. Network receives only the approved player projection. |
| Fact versus attributed belief/rumour | No existing source (new) for this distinction in `memory_events`; contract requirement is `plans/v2-narrator.md:237-247`. | additive: add explicit semantics without changing the meaning of an existing event type or treating narration as proof. | Narrator P1; Spatial S1 only for sourced spatial facts; Firelight G2 for committed mechanics; Memory Pilot. Network has no truth-classification consumer specified. |
| Correction/supersession and causal-sequence links | No existing event-to-event source (new): `core/memory/memory_db.py:226-235` links events to entities, not events to events; required by `plans/v2-narrator.md:237-238,251-260`. | additive: represent correction and causal links without rewriting raw history; exact relation storage is open. | Narrator P1; Spatial S1; Firelight G2 committed event history; Memory Pilot P3; Network transcript ordering may use event identity but does not own causal semantics. |
| Perspective witnesses, recipients, and learned-from event | No existing source (new) in the event schema: `core/memory/memory_db.py:198-235` has no perspective fields; required by `plans/v2-narrator.md:239-247`. | additive: add scoped knowledge attribution; an event concerning a character must not imply that the character knows it. | Narrator P1; Spatial S1/S2 for audience-scoped discoveries; Firelight G2 supplies committed actor/event facts but not disclosure authority; Memory Pilot; Network receives only authorized projections. |
| Continuity importance/persistence, obligations/relationships, protected-anchor eligibility | Existing importance, persistence, decay, active-PC priority, and pinned fields are in `core/memory/memory_db.py:205-212`; required continuity semantics are `plans/v2-narrator.md:241-247`. | additive for explicit obligation/relationship and protected-anchor eligibility if not represented by current fields; existing ranking fields remain unchanged. | Narrator P1; Spatial S1/S2 for relevant continuity; Firelight G2 provides committed events; Memory Pilot; Network receives only the resulting authorized view. |
| Content version/checksum and recoverable delivery identity | No existing event content-version/checksum field in `core/memory/memory_db.py:198-215`; `plans/v2-narrator.md:251-260` requires stable IDs, versions, checksums, and crash recovery. The Firelight pending receipt write order is `plans/v2-firelight-g0/design.md:182-198`. | additive: bind delivery/replay to source identity and content version; do not claim one transaction spans JSON, SQLite, and PostgreSQL. | Narrator P1; Firelight G2 commit/receipt seam; Spatial S1 event delivery; Memory Pilot ingestion. Network is not the durable memory-delivery owner. |
| Network-only transport identifiers, explicitly not Narrator fields: `instance_id`, `session_epoch`, integer `event_id`, `revision`, and admission `request_id` | `web/extensions/player/contracts.py:64-83,297-387`; the event validator uses the exact v1 set and validates its integer event cursor. | none while kept in the player protocol. Reusing these as Narrator commit/event identity or widening the exact v1 envelope would be a breaking protocol change; keep the envelopes separate. | Network only. The other tracks use the committed-event identity fields above, not the player's instance/session/cursor identifiers. |

The combat and Firelight identities are related seams, not interchangeable
literals. Combat receipts expose `turn_id` and `applied_id`; the Firelight
proposal says receipt `request` equals the host commit ID while event
`request_id` is carried unchanged. The exact adapter between those commit
identities remains open. Likewise, `updates/update_character_info.py:2681-2690`
uses `make_legacy_receipt_observer` on an `llm.call(task="updates")`; this is
LLM-call receipt/usage instrumentation, not a gameplay commit receipt or an
event identity source.

Firelight refusals and exit 2/3 produce no envelope events, and shadow events
stay out of both the envelope and Hindsight
(`plans/v2-firelight-g0/design.md:177-181`). Mechanical event production is
from committed results, not rejected proposals
(`plans/v2-narrator.md:244-247`).

## Perspective contract

### Required fields and boundaries

- Scope resolution includes campaign, effective timeline generation,
  perspective, and canonical subject ID. Identity survives role/name changes;
  names are not authorization (`plans/v2-narrator.md:276-280`).
- Event perspective identifies witnesses, recipients, and the event learned
  from. A subject of an event is not necessarily a witness or knower
  (`plans/v2-narrator.md:239-240`).
- Narrator access covers authorized campaign/timeline events, concealed facts,
  attributed beliefs, and sourced interpretation. Character access is limited
  to its own witnessed/learned experience plus explicitly permitted shared
  information. Titan access is reserved and privileged only within the
  authorized campaign/timeline (`plans/v2-narrator.md:282-290`).
- Character memory must not invent thoughts, preferences, intentions, or
  permission to control a PC; private out-of-game player notes are excluded
  (`plans/v2-narrator.md:288-290`).
- A server-owned gateway resolves caller identity, permitted banks, operation,
  and visibility; unknown identities or missing scopes fail closed. Bank names,
  tags, prompt instructions, and caller-supplied filters are not authorization
  (`plans/v2-narrator.md:292-307`).

### Producer, consumer, existing source, and new work

- **Producer:** the host-side committed-event/perspective boundary records
  sourced witness/recipient/learned-from attribution; the server gateway
  resolves the requesting perspective and visibility. These are proposed
  responsibilities, not existing implementations
  (`plans/v2-narrator.md:239-247,294-307`).
- **Consumers:** Narrator retrieval and prompt assembly consume the authorized
  view; character and Titan consumers remain reserved/deferred
  (`plans/v2-narrator.md:282-310`).
- **Existing source:** `core/memory/memory_db.py:226-235` stores event/entity
  roles, but does not define the perspective visibility policy or
  witness/recipient/learned-from contract. `web/extensions/player/contracts.py:297-339`
  defines player transport session identity, not character knowledge.
- **NEW:** event-level knowledge attribution plus server-owned, fail-closed
  perspective resolution; no event subject is presumed to know an event.

### Open perspective decisions

- OPEN: the exact representation and canonical source for witness,
  recipient, and learned-from links.
- OPEN: how ambiguous/group events are represented while preserving the rule
  that they are not forced onto one PC (`plans/v2-narrator.md:247`).
- OPEN: the exact shared-information policy and storage/API boundary for
  character and Titan perspectives; their runtime policies are explicitly
  reserved (`plans/v2-narrator.md:282-310`).
- OPEN: how the shared identity contract's canonical subject IDs are supplied
  across owners; task 1.3 and its required co-review own that decision.

## Packet contract

### Required inputs and packet contents

- The Archivist reads a versioned snapshot of transcripts, previous packets,
  canonical state, committed events, `memory.db`, authorized Hindsight recall,
  and relevant agendas through the scoped gateway
  (`plans/v2-narrator.md:409-412`).
- The proposal contains campaign outline, previous-session recap,
  current-session progression, relationships/promises/unresolved threads and
  consequential sequences, facts versus attributed beliefs/rumours versus
  conditional plans, source event/transcript references and correction links,
  protected anchors and omitted low-priority coverage, and a token estimate
  (`plans/v2-narrator.md:414-420`).
- Coverage identity includes transcript/event high-water marks,
  campaign/generation/snapshot identity, hashes, and packet schema/revision
  (`plans/v2-narrator.md:421-422`).
- Prompt consumption is a stable beginning, a bounded middle containing
  source-linked/deduplicated/refreshable context, and a fresh end preserving
  current state and recent action/result ordering
  (`plans/v2-narrator.md:375-385`).

### Producer, consumer, existing source, and new work

- **Producer:** the Archivist produces a structured proposal; Python validates
  and publishes it. The worker cannot execute actions, write canon, control
  PCs, or turn its own summary into evidence
  (`plans/v2-narrator.md:403-426`).
- **Consumers:** prompt assembly consumes the current validated packet plus
  current tail; local degradation uses validated packets and recent raw turns
  (`plans/v2-narrator.md:348-353,398-401,441-445`). Spatial S2 is a
  current-state region consumed by the P4 assembler, not declared to be the
  same artifact as the Archivist packet
  (`plans/v2-narrative-overview.md:410,186`).
- **Existing source:** `core/memory/memory_db.py:198-235,327-335` provides
  events, entity links, and provenance inputs, but no versioned continuity
  packet schema. No existing source (new) for the complete packet contract.
- **NEW:** bounded, versioned, evidence-preserving packet proposal and
  Python-owned validation/publication; preserve raw history and the last good
  packet on failure (`plans/v2-narrator.md:428-439`).

### Open packet decisions

- OPEN: exact serialized schema/key names and storage owner for the required
  semantic fields; this plan defines content and identity, not a JSON schema.
- OPEN: exact packet version/revision compatibility and publication API.
- OPEN: numeric token caps, protected recent range, worker limits, retrieval
  deadlines, and latency/cost budgets remain owner-ratification inputs for P0
  (`plans/v2-narrator.md:387-401`; `openspec/changes/narrator-p0-contracts/tasks.md:15-16`).
- OPEN: trigger/coalescing values and exact artifact lifetime; the plan names
  token pressure, scene/session boundaries, consequential events, and restart,
  while leaving bounded scheduling choices to implementation
  (`plans/v2-narrator.md:441-445`).

## Agenda contract

### Required fields and lifecycle

- Each agenda record carries ID, campaign/generation, subject/scope,
  revision/status, intent, constraints, supported assumptions, conditional
  opportunities/reactions, evidence, knowledge scope, review triggers, and
  concise revision reasons (`plans/v2-narrator.md:447-456`).
- The root charter is non-terminal. Agenda states may be active, fulfilled,
  abandoned, superseded, or blocked with supporting evidence. Optimistic
  revisions prevent stale workers overwriting newer player-driven changes
  (`plans/v2-narrator.md:458-462`).
- Review is triggered by major choices, promises fulfilled/broken,
  transitions, learning, and contradictions; agendas are not historical
  evidence and cannot autonomously continue the turn
  (`plans/v2-narrator.md:463-470`).

### Producer, consumer, existing source, and new work

- **Producer:** the Python-controlled proposal/validation/persistence path
  publishes revisions; future Titans may propose them but do not write canon
  (`plans/v2-narrator.md:469-470`).
- **Consumers:** retrieval/prompt assembly selects relevant agendas
  (`plans/v2-narrator.md:359-371`); the overview assigns agenda records to
  Narrator P5, TITAN P3, and Builder conditional records only when published
  as agendas (`plans/v2-narrative-overview.md:171`).
- **Existing source:** no agenda table appears in the memory migration chain
  (`core/memory/memory_db.py:526-533`); no existing source (new) for this
  durable agenda record contract.
- **NEW:** campaign/generation-scoped durable revisions, evidence-backed
  review, and a bounded prompt projection; no global active-agenda singleton
  or automatic continuation (`plans/v2-narrator.md:202-203,447-470`).

### Open agenda decisions

- OPEN: exact persistence owner/API and schema; the plan defines record
  content and lifecycle but no table or serialized shape.
- OPEN: review-trigger evaluation and scheduling/coalescing details beyond the
  named trigger classes.
- OPEN: agenda projection limits and numeric budgets, pending the owner
  ratification recorded in task 1.10.
- OPEN: the future Titan proposal interface; Python validation and publication
  remain the stated authority.

## P1 and campaign-bundle boundary

P1 extends canonical event/identity APIs and migrations only where required,
adds live commit hooks and recoverable delivery intent, preserves occurrence
order/corrections/attribution and current state versus history, labels
uncertain historical backfill, and adds immediate bounded anchors. Its gate
requires rejection, duplicate-commit, crash-gap, restart, repair, and
resurrection/oath continuity evidence before Hindsight ingestion completes
(`plans/v2-narrator.md:547-560`).

Campaign save/export/restore/switch must retain a consistent cut of local and
canonical evidence, lineage, agendas, packet revisions, bank
registry/generation, and ingestion progress. The plan requires a snapshot
barrier or versioned cut, portable scoped memory or reconstructible
perspective/source inputs, and generation fencing; the P2 choice between
verified scoped snapshot and deterministic replay remains open
(`plans/v2-narrator.md:472-513`). Firelight's live-state document and pending
receipt are also proposed P2 manifest inputs
(`plans/v2-firelight-g0/design.md:182-183`). This section records the seam
only; task 1.5 owns the campaign-bundle contract. The active P0 spec requires
the P2a manifest to carry bank-registry and ingestion fields empty until P2b
provides values (`openspec/changes/narrator-p0-contracts/specs/narrator-p0-contracts/spec.md:92-98`).

## Open decisions for P1/owner

- OPEN: which event fields use existing `memory_events`, `memory_links`,
  `memory_event_provenance`, or `detail_json`, and which require additive
  columns/relations. `core/memory/memory_db.py:526-533` lists migrations 001-006;
  the four relevant tables are created in migration 001, and the later
  `ALTER TABLE` statements at
  `core/memory/memory_db.py:487-488,503-507` alter session-diary fields, not
  the event envelope.
- OPEN: the exact crosswalk among combat `applied_id`, Firelight host commit
  ID, engine event ID, and engine `request_id`; preserve distinctions already
  required by the source contracts.
- OPEN: the exact event vocabulary, operation payload, time/session mapping,
  correction-link representation, and provenance hash/evidence encoding.
- OPEN: the perspective attribution format and authorized shared-knowledge
  policy; do not infer witness knowledge from event subject.
- OPEN: the durable delivery-intent/outbox location and repair mechanism
  across JSON and SQLite boundaries. The plan requires recoverable delivery
  but explicitly does not claim a cross-store transaction
  (`plans/v2-narrator.md:251-260`).
- OPEN: exact packet and agenda serialized schemas, storage APIs, and
  retention/projection limits.
- OPEN: the campaign snapshot/replay selection, exact snapshot cut, and
  P2a-to-P2b manifest integration; no P2b availability is implied.

## Reproduction

Source SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.

The task 1.2 discovery command:

```bash
rg -n -i 'turn_id|applied_id|event_id|request_id|memory_events|memory_event_provenance|entity_aliases|receipt|commit identity' core/combat/turn_commit.py web/extensions/player/contracts.py core/memory/memory_db.py plans/v2-firelight-g0/design.md
```

It emitted 232 matching source lines: `core/combat/turn_commit.py` 140,
`web/extensions/player/contracts.py` 48, `core/memory/memory_db.py` 38,
and `plans/v2-firelight-g0/design.md` 6. These are search-hit lines, not
distinct envelope fields.

The count was reproduced with:

```bash
rg -n -i 'turn_id|applied_id|event_id|request_id|memory_events|memory_event_provenance|entity_aliases|receipt|commit identity' core/combat/turn_commit.py web/extensions/player/contracts.py core/memory/memory_db.py plans/v2-firelight-g0/design.md | awk -F: '{ per_file[$1]++; total++ } END { for (file in per_file) printf "%s: %d matching lines\n", file, per_file[file]; printf "TOTAL: %d matching lines\n", total }'
```

Memory schema discovery command:

```bash
rg -n 'CREATE TABLE IF NOT EXISTS (entities|entity_aliases|memory_events|memory_event_provenance)|ALTER TABLE' core/memory/memory_db.py
```

Output: 4 table-creation hits (`entities:138`, `entity_aliases:151`,
`memory_events:198`, `memory_event_provenance:327`) and 7 `ALTER TABLE`
hits, all for `session_diary_entries` at lines 487-488 and 503-507. The
migration registry at `core/memory/memory_db.py:526-533` lists migrations
001-006. Source comparison:
`git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core/combat/turn_commit.py web/extensions/player/contracts.py core/memory/memory_db.py updates/update_character_info.py plans/v2-firelight-g0/design.md plans/v2-narrator.md plans/v2-narrative-overview.md plans/v2-fable-review.md adrs/0018-identity-first-role-lifecycle-continuity.md adrs/0033-firelight-rules-engine-under-python-host-authority.md adrs/0034-spatial-authority-and-projections.md`
returned exit 0 (`BASELINE_SOURCE_MATCH=PASS`).

Agenda-schema discovery command:

```bash
rg -n 'agenda_id|agenda_revision|CREATE TABLE.*agenda|agendas' core/memory
```

Output: no matches. The event field map contains 18 rows in one table.
