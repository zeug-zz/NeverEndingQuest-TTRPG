# atomic-json-file-persistence Specification

## Purpose
Defines the byte-compatibility and atomic-failure guarantees for shared JSON file persistence used by runtime state and party data.

## Requirements

### Requirement: Successful JSON writes SHALL preserve the established serialized bytes

For the same payload and effective JSON options, a successful write SHALL persist the same UTF-8 JSON bytes and trailing newline as the established writer format.

#### Scenario: Existing payload and options retain byte identity
- **GIVEN** a JSON-serializable payload and the same effective JSON options used by an existing caller
- **WHEN** the payload is successfully persisted
- **THEN** the persisted bytes SHALL be identical to the established output for that payload and options

### Requirement: JSON encoding failure SHALL leave the destination and temporary path unchanged

When a payload cannot be encoded, the write SHALL fail using the existing failure result and SHALL NOT leave a temporary file or modify the destination.

#### Scenario: Non-serializable payload is rejected before file replacement
- **GIVEN** an existing destination and a payload that cannot be encoded as JSON
- **WHEN** the write is attempted
- **THEN** the write SHALL return `False`, the destination bytes SHALL remain unchanged, no temporary file SHALL remain, and no commit callback SHALL run

### Requirement: Successful JSON writes SHALL preserve atomic publication behavior

Successful writes SHALL retain the existing locking, backup, transformation, atomic replacement, and post-replacement commit-callback behavior without changing the public convenience-writer signature.

#### Scenario: Transformed payload is committed atomically
- **GIVEN** a write uses a transformer and a post-replacement commit callback
- **WHEN** the write succeeds
- **THEN** the transformed payload SHALL be atomically published, the configured backup and lock behavior SHALL be preserved, and the callback SHALL run only after replacement succeeds
