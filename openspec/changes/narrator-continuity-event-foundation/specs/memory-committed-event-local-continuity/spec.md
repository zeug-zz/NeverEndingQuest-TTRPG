# Spec Delta

## Purpose

Preserves committed campaign events and immediate, perspective-aware continuity locally, before any later remote-memory ingestion.

## ADDED Requirements

### Requirement: Gameplay memory events MUST originate from recoverable accepted evidence
The system MUST create gameplay memory events only from a successfully committed canonical result with durable source/effect evidence or an explicitly accepted, durably recorded narrative source. The source key and immutable payload hash MUST be recoverable and verifiable after restart; a proposal, rejected result, unresolved source, or latest-state snapshot alone MUST NOT become an event.

#### Scenario: Rejected mechanical proposal
- **WHEN** a proposed mechanical change is rejected or its canonical commit fails
- **THEN** no gameplay memory event is recorded for that proposed change

#### Scenario: Accepted narrative speech
- **WHEN** the event pipeline records an explicitly accepted, typed NPC utterance that is durably recorded in the canonical transcript/source
- **THEN** the event identifies that the words were spoken and references that source
- **AND** it attributes knowledge only to explicitly recorded actual hearers, or preserves attribution as unresolved/group-level
- **AND** MUST NOT assert the speaker's sincerity, intent, or future fulfillment without separate committed evidence

#### Scenario: Generic assistant text is not an oath source
- **WHEN** a generic assistant-role message contains oath-like prose but the accepted response source does not identify an NPC speaker and actual hearers
- **THEN** the transcript may remain recorded but no structured oath event is created

#### Scenario: Canonical death and resurrection boundaries
- **WHEN** a durable canonical source proves an accepted transition from not-dead to `status=dead` or at least three failed death saves, and a later accepted resurrection passes mechanical-death eligibility and commits through the canonical character writer
- **THEN** the events preserve source-linked order and the exact transition facts
- **AND** a 0-HP unconscious state, generated proposal, failed write, or later current-state snapshot alone MUST NOT be treated as proof of death or resurrection

#### Scenario: Resurrection secondary effect write fails
- **WHEN** the canonical resurrection state update succeeds but a separate supernatural-mode/consequence write fails
- **THEN** continuity may record only the confirmed canonical resurrection effect
- **AND** MUST NOT claim the unpersisted mode or consequences as committed facts

#### Scenario: Denied or wrong-scope source
- **WHEN** a proposed source is denied, rejected, belongs to a different campaign/timeline scope, or has no verified commit outcome
- **THEN** no gameplay event is emitted for that source
- **AND** the source remains visible as rejected or unresolved rather than being reassigned to the current scope

### Requirement: Event identity and attribution MUST preserve source and perspective
Each committed event MUST retain a stable identity distinct from its source commit identity, ordered source timing, provenance, and explicit participant and knowledge attribution; an event subject MUST NOT automatically be treated as a witness or knower.

#### Scenario: Event source and commit identity remain distinct
- **WHEN** a committed result is represented as a memory event
- **THEN** its stable event identity and source commit/turn identity remain separately resolvable with their source provenance

#### Scenario: Witnesses are not inferred from party order
- **WHEN** a group event has no unambiguous individual witness attribution
- **THEN** the event remains group-attributed or unresolved
- **AND** the system MUST NOT assign it to the first active PC as a fallback

#### Scenario: An NPC misses a later event
- **WHEN** an NPC is recorded as witnessing a character's death but not that character's subsequent resurrection
- **THEN** Narrator continuity MUST retain both ordered events
- **AND** the NPC's perspective MUST NOT include knowledge of the unwitnessed resurrection unless a separate learning source is recorded

### Requirement: Committed-event delivery MUST be recoverable and idempotent
The system MUST preserve a durable relationship between canonical commit evidence and local event delivery so retries or recovery do not duplicate event effects or re-execute gameplay.

#### Scenario: Delivery retries after a duplicate notification
- **WHEN** the same committed source is delivered more than once
- **THEN** one event effect is visible and later deliveries resolve to that same source/event identity

#### Scenario: Same source key has a different payload hash
- **WHEN** a delivered or pending source key is presented again with a different immutable payload hash
- **THEN** the source is surfaced as a conflict/poison item for explicit repair
- **AND** the existing event is not overwritten, merged, or silently treated as a new event

#### Scenario: Process stops between canonical commit and event delivery
- **WHEN** the process stops after canonical state is committed but before its local memory event is delivered
- **THEN** recovery can reconstruct or resume delivery from durable commit evidence without replaying the gameplay action

#### Scenario: Prepared source has no successful commit receipt
- **WHEN** a durable source manifest exists but the matching canonical commit receipt does not
- **THEN** recovery treats the source as prepared/uncommitted and MUST NOT create a gameplay event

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

#### Scenario: Memory database is unavailable
- **WHEN** memory database initialization or event delivery is unavailable
- **THEN** the existing JSON-based gameplay path remains usable
- **AND** the source commit is not reported as fully delivered and remains eligible for recovery

### Requirement: Immediate continuity anchors MUST reflect committed events
The system MUST make bounded, source-linked local continuity available after an accepted event and before any later remote-memory ingestion, while keeping historical events distinct from current canonical state. Once prompt-consumer wiring is permitted, verification MUST prove the anchor reaches the actual assembled next request for both the 1-PC and four-PC party shapes.

#### Scenario: Death followed by resurrection
- **WHEN** a canonical death event is followed by a committed resurrection
- **THEN** local continuity MUST preserve their order and consequences
- **AND** current alive/dead status comes from canonical character state rather than the historical event alone

#### Scenario: Oath is spoken and heard
- **WHEN** an explicitly accepted NPC oath source is durably recorded with the parties who actually heard it
- **THEN** immediate continuity MUST identify that the oath was spoken and attribute knowledge only to recorded hearers
- **AND** it MUST NOT convert the utterance into proof of sincerity or grant knowledge to absent characters

#### Scenario: Anchor reaches the next assembled request
- **WHEN** FR-23 Step 1 has been verified and an accepted event has a bounded local anchor
- **THEN** the provider-free request-assembly check observes that source-linked anchor in the final outbound messages for both 1-PC and four-PC fixtures
- **AND** a retrieval-builder result that never reaches the actual request does not satisfy immediate-continuity acceptance

### Requirement: Derived relationship projections MUST be repaired from their existing owner
When a committed event makes an injected relationship projection stale, the system MUST refresh that projection through its existing canonical owner before reuse and MUST NOT create a competing relationship authority.

#### Scenario: Stale companion relationship projection
- **WHEN** a committed relationship-relevant event is newer than the companion packet selected for Narrator context
- **THEN** the packet is refreshed or marked unavailable from its existing companion-memory owner before injection
- **AND** the source event and established group-versus-individual attribution remain recoverable
