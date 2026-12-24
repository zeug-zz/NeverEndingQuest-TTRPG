# Spec Delta

## ADDED Requirements

### Requirement: Reset SHALL leave no memory of the old campaign
After a successful backup, reset MUST remove the runtime memory database and its side files, and MUST remove pending life-transition records from surviving character sheets. The backup SHALL hold every committed row, companion memory and character sheet that reset removes or edits. If the backup fails, reset MUST NOT remove memory.

#### Scenario: New campaign after reset
- **WHEN** a campaign is reset and play starts again with same-named characters
- **THEN** lookup, Story so far and the Narrator return nothing from the old campaign

#### Scenario: Recent write not yet checkpointed
- **WHEN** the newest rows exist only in the database write-ahead log
- **THEN** the reset backup contains them

#### Scenario: Surviving sheet with an earlier death
- **WHEN** a sheet that recorded a death survives reset
- **THEN** the old death is not recorded into the new campaign
