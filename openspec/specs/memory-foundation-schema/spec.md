## Purpose

Define the foundational memory schema contract for migration safety, compatibility, and stable entity identity.

## Requirements

### Requirement: Canonical memory schema SHALL be migration-managed and additive
The system SHALL initialize and migrate a canonical SQLite memory schema that is idempotent, additive, and safe to run repeatedly without data loss, including a versioned committed-event envelope and its source/provenance associations. Event/source identity MUST remain separate, and the association MUST preserve a verifiable reference to the durable canonical source/effect evidence and its payload hash.

#### Scenario: Idempotent migration rerun
- **WHEN** migration routines are executed multiple times against the same database
- **THEN** schema creation completes without duplicate-table errors and without deleting existing rows

#### Scenario: Committed-event schema migration
- **WHEN** the committed-event envelope is added to an existing memory database
- **THEN** existing event, entity, link, and provenance records remain readable
- **AND** the new schema can represent event identity separately from source commit identity, source timing, and attribution
- **AND** it records each event's verification class, and only verified sources (a committed write or an accepted response) are stored

#### Scenario: Conflicting source evidence
- **WHEN** a previously indexed source identity is encountered with a different immutable payload hash
- **THEN** the conflict remains visible for repair without overwriting or merging the prior source/event record

### Requirement: Memory foundation MUST preserve compatibility with existing JSON flows
The system MUST allow existing JSON/compression-based gameplay flows to continue if memory DB services are unavailable or disabled.

#### Scenario: DB path unavailable fallback
- **WHEN** memory DB initialization fails at startup or runtime
- **THEN** the application continues using current JSON-based memory behavior without blocking gameplay

### Requirement: Memory schema SHALL support stable entity identity with temporal role tracking
The schema SHALL represent canonical entities with stable typed, scoped identity and represent temporal role transitions as separate concerns so the same character identity persists across role changes; aliases SHALL remain lookup aids rather than identity authorities.

#### Scenario: Role transition with identity continuity
- **WHEN** an entity changes role from player to companion NPC or back
- **THEN** the same entity identifier remains canonical and role history is appended as time-bounded records

#### Scenario: Canonical identity is not derived from a name
- **WHEN** an entity is migrated or a display name, role, or filename changes
- **THEN** its canonical typed, scoped identifier remains unchanged
- **AND** an alias lookup does not create, replace, or authorize that identity

#### Scenario: Ambiguous legacy identity
- **WHEN** a legacy name or bare identifier matches more than one canonical owner in the applicable kind and scope
- **THEN** the identity remains unresolved for explicit repair
- **AND** linked histories are not silently merged or assigned to an arbitrary entity
