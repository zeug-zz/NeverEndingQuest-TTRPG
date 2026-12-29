# memory-committed-event-local-continuity Specification

## Purpose

Preserves committed campaign events and immediate, perspective-aware continuity locally, before any later remote-memory ingestion.

## Requirements

### Requirement: Gameplay memory events MUST originate from recoverable accepted evidence
The system MUST create gameplay memory events only from a successfully committed canonical result with durable source/effect evidence or an explicitly accepted, durably recorded narrative source. A proposal, rejected result, unresolved source, or latest-state snapshot alone MUST NOT become an event.

#### Scenario: Rejected mechanical proposal
- **WHEN** a proposed mechanical change is rejected or its canonical commit fails
- **THEN** no gameplay memory event is recorded for that proposed change

#### Scenario: Accepted narrative speech
- **WHEN** an ordinary accepted response carries `story_moments: [{"kind":"oath","speaker","words","about":[],"hearers":[]}]` and the transcript write is confirmed
- **THEN** only the first three story moments across all kinds are considered; each recorded oath says the words were spoken and references that source
- **AND** NPC words MUST appear in the narration and PC words in that player's own typed input, matched after normalising whitespace, case and quotes
- **AND** only listed hearers on the turn's party roster receive typed witness links
- **AND** MUST NOT assert the speaker's sincerity, intent, or future fulfillment without separate committed evidence

#### Scenario: Speaker or entry cannot be accepted
- **WHEN** an entry is malformed, has an unsupported kind or speaker role, has words not found in its required source, or has a speaker that does not resolve to exactly one character sheet
- **THEN** no event is recorded for it and the drop is logged and counted
- **AND** the turn is neither failed nor retried

#### Scenario: PC introduction or decision
- **WHEN** an eligible PC introduction or decision is proposed within the story-moment cap
- **THEN** it is recorded only if the attributed words match that player's typed input after normalization

#### Scenario: Generic assistant text is not an oath source
- **WHEN** a generic assistant-role message contains oath-like prose but no accepted response carries a typed `story_moments` entry for it
- **THEN** the transcript may remain recorded but no structured oath event is created

#### Scenario: Canonical death and resurrection boundaries
- **WHEN** a durable canonical source proves an accepted transition from not-dead to `status=dead` or at least three failed death saves, and a later accepted resurrection passes mechanical-death eligibility and commits through the canonical character writer
- **THEN** the events preserve source-linked order and the exact transition facts from the sheet's `_life_transitions` records
- **AND** with valid canonical transition history, the writer appends the record in the same atomic write as the state change; malformed history can leave the state change committed without a new record
- **AND** a 0-HP unconscious state, generated proposal, failed write, or later current-state snapshot alone MUST NOT be treated as proof of death or resurrection

#### Scenario: Death exists only in an encounter file
- **WHEN** an encounter file shows a death but no character sheet write commits it
- **THEN** no death event is recorded

#### Scenario: Resurrection secondary effect write fails
- **WHEN** the canonical resurrection state update succeeds but a separate supernatural-mode/consequence write fails
- **THEN** continuity may record only the confirmed canonical resurrection effect
- **AND** MUST NOT claim the unpersisted mode or consequences as committed facts

#### Scenario: Denied or wrong-scope source
- **WHEN** a proposed source is denied, rejected, explicitly supplied or previously indexed under a different campaign or timeline, or has no verified commit outcome
- **THEN** no gameplay event is emitted for that source
- **AND** startup recovery reads the current canonical save's sheets and does not independently verify the original scope of a previously unindexed sheet record

### Requirement: Event identity and attribution MUST preserve source and perspective
Each committed event MUST retain a stable identity separate from its source key, timing, provenance, and participant and knowledge attribution. An event subject is not automatically a witness.

#### Scenario: Event source and commit identity remain distinct
- **WHEN** accepted speech is represented as a memory event
- **THEN** the source key uses a digest of the campaign scope and sanitized transcript content plus batch position; identical persisted content can reuse the key, separately from source timing and order

#### Scenario: Witnesses are not inferred from party order
- **WHEN** a group event has no unambiguous individual witness attribution
- **THEN** the event remains group-attributed or unresolved
- **AND** the system MUST NOT assign it to the first active PC as a fallback

#### Scenario: An NPC misses a later event
- **WHEN** an NPC is recorded as witnessing a character's death but not that character's subsequent resurrection
- **THEN** Narrator continuity MUST retain both ordered events
- **AND** the NPC's perspective MUST NOT include knowledge of the unwitnessed resurrection unless a separate learning source is recorded

### Requirement: Committed-event delivery MUST be recoverable and idempotent
For death and resurrection, the system MUST preserve a durable relationship between canonical commit evidence and local event delivery, attempted after the write and again at web startup, so retries or recovery do not duplicate event effects or re-execute gameplay. Accepted speech is delivered once after the confirmed transcript write and is not recoverable later.

#### Scenario: Delivery retries after a duplicate notification
- **WHEN** the same committed source is delivered more than once
- **THEN** one event effect is visible and later deliveries resolve to that same source/event identity

#### Scenario: Same source key has a different payload hash
- **WHEN** a previously indexed source key is presented again with a different immutable payload hash
- **THEN** the source is surfaced as a conflict/poison item for explicit repair
- **AND** the existing event is not overwritten, merged, or silently treated as a new event

#### Scenario: Process stops between canonical commit and event delivery
- **WHEN** the process stops after a death or resurrection is committed but before its local memory event is delivered
- **THEN** recovery can reconstruct or resume delivery from durable commit evidence without replaying the gameplay action

#### Scenario: Canonical write fails
- **WHEN** the atomic character write for a death or resurrection fails
- **THEN** no transition record exists and no gameplay event is created

#### Scenario: Saved game is restored
- **WHEN** a full save is restored
- **THEN** transition evidence follows the restored save cut and later discarded records are not delivered from it

#### Scenario: Delivered evidence is pruned
- **WHEN** transition records have been delivered
- **THEN** only delivered records older than the newest eight may be pruned
- **AND** undelivered, conflicting or unresolved records are retained

#### Scenario: JSON-only restart while memory storage is unavailable
- **WHEN** event delivery is interrupted, SQLite is unavailable, and the application restarts using canonical JSON state
- **THEN** gameplay remains usable and the durable source/effect record remains eligible for bounded recovery
- **AND** the event is not reported as memory-delivered until local delivery succeeds

#### Scenario: Missing identity or poisoned retry
- **WHEN** recovery cannot uniquely resolve a canonical typed subject or a source has reached an observable terminal/poison disposition
- **THEN** it remains unresolved/visible for facilitator repair
- **AND** no name, first-active-PC, transport-ID, or unbounded retry fallback assigns it

#### Scenario: Correction preserves the original event
- **WHEN** committed evidence corrects a previously recorded event
- **THEN** the system appends a correction with an explicit supersession link
- **AND** preserves the original event and its source evidence

#### Scenario: Oath while the memory database is unavailable
- **WHEN** an accepted oath cannot be stored after a 1s busy wait
- **THEN** the transcript and turn stand, the drop is logged, and the oath is not recorded

#### Scenario: Memory database is unavailable
- **WHEN** memory database initialization or event delivery is unavailable
- **THEN** the existing JSON-based gameplay path remains usable
- **AND** a death or resurrection is not reported as delivered and remains eligible for recovery

### Requirement: Immediate continuity anchors MUST reflect committed events
The system MUST make bounded, source-linked local continuity available to non-combat Narrator requests before any later remote-memory ingestion. Current canonical state comes from the character sheet, not historical events.

#### Scenario: Death followed by resurrection
- **WHEN** a canonical death event is followed by a committed resurrection
- **THEN** local continuity MUST preserve their order and consequences
- **AND** current alive/dead status comes from canonical character state rather than the historical event alone

#### Scenario: Oath is spoken and heard
- **WHEN** an accepted oath records explicit hearers
- **THEN** the hearing view uses typed witness links for companions and can match a recorded hearer name to an unambiguous local NPC now present in the same module
- **AND** current presence alone does not establish hearing, and the oath is not proof of sincerity

#### Scenario: Anchor reaches the next assembled request
- **WHEN** a bounded local anchor is selected for a non-combat request
- **THEN** the provider-free request-assembly check observes that source-linked anchor in the final outbound non-combat messages for both 1-PC and four-PC fixtures
- **AND** a retrieval-builder result that never reaches the actual request does not satisfy immediate-continuity acceptance

#### Scenario: Combat request
- **WHEN** a combat request is assembled
- **THEN** it carries neither the story-moment instruction nor the committed-continuity block

### Requirement: Derived relationship projections MUST be repaired from their existing owner
When a companion relationship packet is older than its owner files, the system MUST rebuild it through the existing companion-memory owner before reuse or omit it. Companion memory does not ingest committed events.

#### Scenario: Stale companion relationship projection
- **WHEN** the companion owner files are newer than the packet selected for Narrator context
- **THEN** the packet is rebuilt or marked unavailable before injection

#### Scenario: Committed event is newer than the companion packet
- **WHEN** a committed death or oath is newer than the companion packet
- **THEN** an eligible event can surface through bounded committed continuity or the hearing view independently of packet age
- **AND** the source event and established group-versus-individual attribution remain recoverable
