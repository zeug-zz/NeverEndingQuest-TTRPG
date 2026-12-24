# Spec Delta

## ADDED Requirements

### Requirement: Saves SHALL carry companion memories
A save and its archive MUST include the campaign's companion memory files, and restore SHALL replace the live ones with the saved ones. A save that carries none MUST leave the live ones in place and log that it did.

#### Scenario: Restore an earlier point
- **WHEN** a companion gained a memory after the save and the save is restored
- **THEN** that memory is absent from later Narrator requests

#### Scenario: Older save without companion memories
- **WHEN** a save that carries no companion memory is restored
- **THEN** the live companion memories are kept and the restore logs it

### Requirement: Restore SHALL remove later module chronicles
Restore MUST leave only the campaign chronicles and archives contained in the save.

#### Scenario: Module finished after the save
- **WHEN** a chronicle was written after the save and the save is restored
- **THEN** that chronicle is no longer present or sent to the Narrator

### Requirement: Failed memory restore SHALL change nothing
If the memory package cannot be imported, restore MUST fail before any gameplay file is removed or overwritten.

#### Scenario: Memory database busy
- **WHEN** the import cannot write the live memory database
- **THEN** restore reports failure and gameplay files and memory are unchanged
