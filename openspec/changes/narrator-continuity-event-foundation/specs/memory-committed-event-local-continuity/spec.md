# Spec Delta

## Purpose

Preserves committed campaign events and immediate, perspective-aware continuity locally, before any later remote-memory ingestion.

## ADDED Requirements

### Requirement: Gameplay memory events MUST originate from recoverable accepted evidence
The system MUST create gameplay memory events only from a successfully committed canonical result with durable source/effect evidence or an explicitly accepted, durably recorded narrative source. A proposal, rejected result, unresolved source, or latest-state snapshot alone MUST NOT become an event.

#### Scenario: Rejected mechanical proposal
- **WHEN** a proposed mechanical change is rejected or its canonical commit fails
- **THEN** no gameplay memory event is recorded for that proposed change

#### Scenario: Accepted narrative speech
- **WHEN** an ordinary accepted response carries `story_moments: [{"kind":"oath","speaker","words","about":[],"hearers":[]}]` and the transcript write is confirmed
- **THEN** at most 3 oath entries are considered and each recorded event states that the words were spoken and references that source
- **AND** NPC words MUST appear in the narration and PC words in that player's own typed input, matched after normalising whitespace, case and quotes
- **AND** knowledge is attributed only to listed hearers present on the turn's party roster, otherwise it stays unresolved
- **AND** MUST NOT assert the speaker's sincerity, intent, or future fulfillment without separate committed evidence

#### Scenario: Speaker or entry cannot be accepted
- **WHEN** an entry is malformed, is not an oath, has words not found in its required source, or has a speaker that does not resolve to exactly one character sheet
- **THEN** no event is recorded for it and the drop is logged and counted
- **AND** the turn is neither failed nor retried

#### Scenario: Generic assistant text is not an oath source
- **WHEN** a generic assistant-role message contains oath-like prose but no accepted response carries a typed `story_moments` entry for it
- **THEN** the transcript may remain recorded but no structured oath event is created

#### Scenario: Canonical death and resurrection boundaries
- **WHEN** a durable canonical source proves an accepted transition from not-dead to `status=dead` or at least three failed death saves, and a later accepted resurrection passes mechanical-death eligibility and commits through the canonical character writer
- **THEN** the events preserve source-linked order and the exact transition facts from the sheet's `_life_transitions` records
- **AND** each `_life_transitions` record MUST be written to the character sheet in the same atomic write as the state change and remain recoverable after restart
- **AND** a 0-HP unconscious state, generated proposal, failed write, or later current-state snapshot alone MUST NOT be treated as proof of death or resurrection

#### Scenario: Death exists only in an encounter file
- **WHEN** an encounter file shows a death but no character sheet write commits it
- **THEN** no death event is recorded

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
For death and resurrection, the system MUST preserve a durable relationship between canonical commit evidence and local event delivery, attempted after the write and again at web startup, so retries or recovery do not duplicate event effects or re-execute gameplay. Accepted speech is delivered once after the confirmed transcript write and is not recoverable later.

#### Scenario: Delivery retries after a duplicate notification
- **WHEN** the same committed source is delivered more than once
- **THEN** one event effect is visible and later deliveries resolve to that same source/event identity

#### Scenario: Same source key has a different payload hash
- **WHEN** a delivered or pending source key is presented again with a different immutable payload hash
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
The system MUST make bounded, source-linked local continuity available to non-combat Narrator requests after an accepted event and before any later remote-memory ingestion, while keeping historical events distinct from current canonical state, which the current character sheet decides. Once prompt-consumer wiring is permitted, verification MUST prove the anchor reaches the actual assembled next request for both the 1-PC and four-PC party shapes.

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
- **THEN** the provider-free request-assembly check observes that source-linked anchor in the final outbound non-combat messages for both 1-PC and four-PC fixtures
- **AND** a retrieval-builder result that never reaches the actual request does not satisfy immediate-continuity acceptance

#### Scenario: Combat request
- **WHEN** a combat request is assembled
- **THEN** it carries neither the story-moment instruction nor the committed-continuity block

### Requirement: Derived relationship projections MUST be repaired from their existing owner
When an injected companion relationship packet is older than its owner files, the system MUST rebuild it through the existing companion-memory owner before reuse or omit it, and MUST NOT create a competing relationship authority. Companion memory does not ingest committed events; a committed event newer than the packet reaches the Narrator only through the committed-continuity block.

#### Scenario: Stale companion relationship projection
- **WHEN** the companion owner files are newer than the packet selected for Narrator context
- **THEN** the packet is rebuilt or marked unavailable before injection

#### Scenario: Committed event is newer than the companion packet
- **WHEN** a committed death or oath is newer than the companion packet
- **THEN** the non-combat Narrator request carries it in the committed-continuity block, not in the companion packet
- **AND** the source event and established group-versus-individual attribution remain recoverable
