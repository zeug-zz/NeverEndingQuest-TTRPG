## MODIFIED Requirements

### Requirement: Live runtime reuse SHALL reject mismatched derived provenance
The runtime SHALL exclude derived location-memory blocks from reconciliation
input and from present-scene reuse when their provenance does not match the
active scene. The Narrator's labelled past record is not present-scene reuse and
MAY include them.

#### Scenario: Preserved summary belongs to another location
- **WHEN** preserved conversation history contains a derived location summary or chronicle block
- **AND** that block's provenance does not match the active module and current location
- **THEN** the block SHALL be excluded from reconciliation input assembly
- **AND** the live narrator payload SHALL carry it only inside the labelled past record

#### Scenario: Matching provenance remains reusable
- **WHEN** a derived location summary or chronicle block has provenance matching the active module and current location
- **THEN** the runtime MAY reuse it in the live scene context
- **AND** current-scene raw turns SHALL remain available alongside it
