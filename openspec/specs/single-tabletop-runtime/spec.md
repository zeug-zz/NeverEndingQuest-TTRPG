# single-tabletop-runtime Specification

## Purpose
Defines one tabletop runtime for parties with one or more player characters, independent of the legacy mode flag, and makes 1-PC and 4-PC behavior explicit.

## Requirements

### Requirement: Tabletop runtime SHALL be independent of party size and the legacy mode flag
Gameplay SHALL use the tabletop runtime for every valid non-empty party, regardless of a legacy `MULTIPLAYER_MODE` value. The existing six-PC cap remains in force.

#### Scenario: Legacy flag is false for a one-PC party
- **GIVEN** an existing local configuration sets `MULTIPLAYER_MODE` to `False`
- **WHEN** a one-PC party starts gameplay or combat
- **THEN** the tabletop runtime remains active
- **AND** the legacy value does not select a separate runtime path

#### Scenario: Legacy false value is read and reported once
- **GIVEN** an existing local configuration sets `MULTIPLAYER_MODE` to `False`
- **WHEN** the application initializes
- **THEN** the compatibility value is read once at startup
- **AND** one warning is emitted for that process
- **AND** the warning does not indicate that the tabletop runtime is disabled
- **AND** the value has no effect on runtime behavior

#### Scenario: Legacy true or missing value has no runtime effect
- **GIVEN** the legacy key is `True` or absent from an existing configuration
- **WHEN** the application initializes and gameplay starts
- **THEN** the tabletop runtime is used without an alternate path
- **AND** no compatibility warning is emitted

#### Scenario: New configuration omits the legacy key
- **WHEN** a new configuration is generated from `config_template.py`
- **THEN** it does not contain `MULTIPLAYER_MODE`

#### Scenario: Four-PC party starts gameplay
- **WHEN** a four-PC party starts gameplay or combat
- **THEN** the same tabletop runtime is active
- **AND** all four PCs remain represented as PCs, distinct from NPCs

### Requirement: ADR-0032 Deferred Cleanup Inventory gates SHALL be retired
The five party-size gates in the ADR-0032 Deferred Cleanup Inventory SHALL be removed. Action ownership checks, canonical PC access, combat roster construction, conversation compression, and active-PC history tagging SHALL work for one-PC and multi-PC parties without choosing a separate runtime or behavior path by party size. The one-PC roster-backfill short-circuit in `core/combat/multi_pc/sync.py:35-47` SHALL also be removed.

#### Scenario: One-PC action ownership is checked
- **GIVEN** a one-PC party
- **WHEN** an action handler validates encounter ownership
- **THEN** it applies the ownership check without a party-size activation gate

#### Scenario: One-PC party uses canonical PC access and roster paths
- **GIVEN** a one-PC party with its PC character data available
- **WHEN** the canonical PC access abstraction and combat roster initialization run
- **THEN** the same paths used for multi-PC parties are used
- **AND** the PC is included exactly once as a PC
- **AND** no NPC is reclassified as a PC

#### Scenario: One-PC conversation uses the shared multi-PC compressor
- **GIVEN** a one-PC party with conversation history eligible for compression
- **WHEN** conversation compression runs
- **THEN** the multi-PC conversation compressor handles the history
- **AND** no second compressor path is selected by party size

#### Scenario: One-PC history receives active-PC tags
- **GIVEN** a one-PC party with an active PC
- **WHEN** applicable history entries are tagged
- **THEN** the entries receive the active-PC tag unconditionally
- **AND** tagging a one-PC history is permitted

### Requirement: Combat rosters SHALL preserve PC identity at both regression party sizes
Encounter initialization SHALL include each applicable party PC exactly once and SHALL preserve PC/NPC role distinctions for one-PC and multi-PC parties.

#### Scenario: Missing one-PC combatant is backfilled
- **GIVEN** a one-PC party whose PC is absent from the encounter
- **WHEN** the encounter roster is normalized and the PC character data is available
- **THEN** that PC is added exactly once as a PC
- **AND** no NPC is reclassified as a PC

#### Scenario: Four-PC encounter roster
- **GIVEN** a four-PC party
- **WHEN** the encounter roster is initialized or normalized
- **THEN** all four party members are present exactly once as PCs
- **AND** NPCs remain distinct from party PCs

#### Scenario: One-PC roster backfill runs
- **GIVEN** a one-PC party whose PC is missing from the encounter roster
- **WHEN** roster synchronization runs
- **THEN** it backfills the missing PC
- **AND** the one-PC party-size check does not skip backfill

### Requirement: Retained party-size limits and layouts SHALL NOT select another runtime
The runtime SHALL retain empty-party rejection and the hard six-PC cap. The roster-oriented DM-note layout and compact group prompt layout MAY vary by party size only when the difference is formatting; they SHALL NOT select another runtime or prompt path. No other party-size gate from the ADR-0032 Deferred Cleanup Inventory is retained.

#### Scenario: Empty party is rejected
- **GIVEN** a party with no PCs
- **WHEN** gameplay or combat startup is attempted
- **THEN** startup rejects the empty party

#### Scenario: Six-PC cap remains in force
- **GIVEN** a party with six PCs
- **WHEN** the party is used by the tabletop runtime
- **THEN** it remains within the supported state limit

#### Scenario: More than six PCs are rejected
- **GIVEN** a party with more than six PCs
- **WHEN** the party is used by the tabletop runtime
- **THEN** the existing hard six-PC cap rejects it

#### Scenario: Group layouts vary only in formatting
- **GIVEN** a one-PC party and a multi-PC party
- **WHEN** roster DM-note or compact group prompt layouts are assembled
- **THEN** layout formatting may differ
- **AND** both parties use the same tabletop runtime and fresh-combat prompt path

### Requirement: Host-web migration SHALL remain coordinated with N and block FR-16 completion until done
This core-only PR SHALL NOT modify `web/web_interface.py` or the five N-owned templates while N3 is in progress. A coordinated follow-up after N3 completes or N releases the files SHALL finish the web migration. FR-16 SHALL remain incomplete until no runtime `MULTIPLAYER_MODE` reference remains outside the one startup compatibility read.

#### Scenario: Core PR leaves N-owned web files untouched
- **GIVEN** N3 is in progress
- **WHEN** this core-only PR is implemented
- **THEN** `web/web_interface.py` and the five templates remain unchanged
- **AND** their migration is recorded as a required coordinated follow-up

#### Scenario: Coordinated web follow-up completes FR-16
- **GIVEN** N3 has completed or N has released the web files
- **WHEN** the coordinated follow-up is completed
- **THEN** no runtime `MULTIPLAYER_MODE` reference remains outside the startup compatibility read
- **AND** FR-16 may be considered complete only after that condition is verified

### Requirement: FR-16 live regression SHALL include two primary-owned combat captures
After focused provider-free checks, the primary orchestrator SHALL run two `combat-smoke` captures through `neq-capture-arena` at the exact PR head, after a clean exact-SHA provider-free preflight and during the calm window. Both captures SHALL use legacy `MULTIPLAYER_MODE=False`; one SHALL use a one-PC party and one a four-PC party.

#### Scenario: One-PC legacy-false combat smoke
- **GIVEN** a clean exact-SHA provider-free preflight and the calm window
- **WHEN** the primary orchestrator runs the authorized one-PC combat smoke through `neq-capture-arena`
- **THEN** the capture uses legacy `MULTIPLAYER_MODE=False`
- **AND** evidence is preserved for the exact PR head

#### Scenario: Four-PC legacy-false combat smoke
- **GIVEN** a clean exact-SHA provider-free preflight and the calm window
- **WHEN** the primary orchestrator runs the authorized four-PC combat smoke through `neq-capture-arena`
- **THEN** the capture uses legacy `MULTIPLAYER_MODE=False`
- **AND** evidence is preserved for the exact PR head
