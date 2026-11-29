# Spec Delta

## Purpose

Defines one tabletop runtime for parties with one or more player characters, independent of the legacy mode flag, and makes 1-PC and 4-PC behavior explicit.

## ADDED Requirements

### Requirement: Tabletop runtime SHALL be independent of party size and the legacy mode flag
Gameplay SHALL use the tabletop runtime for parties with one or more PCs, regardless of a legacy `MULTIPLAYER_MODE` value.

#### Scenario: Legacy flag is false for a one-PC party
- **GIVEN** an existing local configuration sets `MULTIPLAYER_MODE` to `False`
- **WHEN** a one-PC party starts gameplay or combat
- **THEN** the tabletop runtime remains active
- **AND** the legacy value does not select a separate runtime path

#### Scenario: Legacy false value is reported once
- **GIVEN** an existing local configuration sets `MULTIPLAYER_MODE` to `False`
- **WHEN** the application initializes
- **THEN** it emits one compatibility warning for that process
- **AND** the warning does not indicate that the tabletop runtime is disabled

#### Scenario: Four-PC party starts gameplay
- **WHEN** a four-PC party starts gameplay or combat
- **THEN** the same tabletop runtime is active
- **AND** all four PCs remain represented as PCs, distinct from NPCs

### Requirement: Fresh combat prompt authority SHALL cover one-PC and multi-PC parties
Fresh combat for every supported party shape SHALL use the compressed tabletop prompt authority regardless of the legacy flag. PC identity SHALL reach the model through combat context and roster messages, not through token substitution in the compressed prompt.

#### Scenario: One-PC party starts fresh combat with the legacy flag false
- **GIVEN** a one-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat history is initialized
- **THEN** the compressed tabletop combat prompt is selected after unification, replacing the standard prompt selected before unification
- **AND** the PC identity is available through combat context and roster messages without prompt-token substitution

#### Scenario: Four-PC party starts fresh combat with the legacy flag false
- **GIVEN** a four-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat history is initialized
- **THEN** the compressed tabletop combat prompt is selected after unification, replacing the standard prompt selected before unification
- **AND** all four PC identities remain available through combat context and roster messages without prompt-token substitution
- **AND** existing phase-control instructions remain present

#### Scenario: Default flag preserves one-PC prompt bytes
- **GIVEN** a one-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the selected first system-message and ordered combat-history message-list bytes are identical

#### Scenario: Default flag preserves four-PC prompt bytes
- **GIVEN** a four-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the selected first system-message and ordered combat-history message-list bytes are identical

### Requirement: Combat rosters SHALL preserve PC identity at both regression party sizes
Encounter initialization SHALL include each applicable party PC exactly once and SHALL preserve PC/NPC role distinctions for one-PC and multi-PC parties.

#### Scenario: Missing one-PC combatant is backfilled
- **GIVEN** a one-PC party whose PC is absent from the encounter
- **WHEN** the encounter roster is normalized and the PC character data is available
- **THEN** that PC is added exactly once as a PC
- **AND** no NPC is reclassified as a PC

#### Scenario: Existing one-PC combatant is not duplicated
- **GIVEN** a one-PC party whose triggering PC is already in the encounter
- **WHEN** the encounter roster is initialized or normalized
- **THEN** that PC remains present exactly once as a PC
- **AND** no NPC is reclassified as a PC

#### Scenario: Four-PC encounter roster
- **GIVEN** a four-PC party
- **WHEN** the encounter roster is initialized or normalized
- **THEN** all four party members are present exactly once as PCs
- **AND** NPCs remain distinct from party PCs
