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

### Requirement: Restore SHALL clean chronicle and archive directories before copying
Restore MUST try to remove ordinary top-level files before copying saved chronicles and archives. It leaves `_BU.json` backups and subdirectories alone, and logs cleanup errors without stopping.

#### Scenario: Module finished after the save
- **WHEN** a later chronicle is an ordinary top-level file and cleanup successfully removes it
- **THEN** it is absent after the saved chronicles are copied

### Requirement: Failed memory restore SHALL change nothing
If the memory package cannot be imported, restore MUST fail before any gameplay file is removed or overwritten.

#### Scenario: Memory database busy
- **WHEN** the import cannot write the live memory database
- **THEN** restore reports failure and gameplay files and memory are unchanged
