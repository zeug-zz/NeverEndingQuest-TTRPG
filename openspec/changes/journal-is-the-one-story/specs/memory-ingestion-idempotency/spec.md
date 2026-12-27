## ADDED Requirements

### Requirement: Gameplay lifecycle SHALL attempt history sync into memory
The system SHALL attempt a best-effort sync of journal, conversation, and combat history into memory after successful Start Game, during Save before the memory package export, and on explicit Exit after pending journal writes finish.

#### Scenario: Lifecycle actions attempt history ingestion even without a diary writer
- **WHEN** Start Game succeeds, Save reaches memory export, or the player explicitly exits
- **THEN** the system SHALL attempt to ingest runtime histories without a diary checkpoint
- **AND** a sync failure SHALL be logged without itself failing the lifecycle action
