## REMOVED Requirements

### Requirement: Start Game SHALL maintain one active draft diary checkpoint
**Reason**: Start Game no longer creates or refreshes a diary draft.
**Migration**: Open the Diary to see the running journal.

### Requirement: Save SHALL create idempotent confirmed diary checkpoints
**Reason**: Saves no longer create save-bound diary rows.
**Migration**: Use the saved gameplay state for persistence and the running journal for the Diary.

### Requirement: Explicit Exit SHALL auto-confirm unsaved diary progress
**Reason**: Explicit Exit no longer creates diary checkpoints.
**Migration**: No diary confirmation is needed to show journal pages.

### Requirement: Draft and confirmed diary state SHALL remain segregated
**Reason**: Neither class of session diary rows feeds the Diary or Story PDF.
**Migration**: Consume the journal-backed pages without a draft/confirmed distinction.
