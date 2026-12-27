## MODIFIED Requirements

### Requirement: Diary UI SHALL expose story download action
The Diary view SHALL provide a user action to download the "story so far" PDF.

#### Scenario: Download action is available from Diary tab
- **WHEN** the Diary tab is rendered
- **THEN** the UI SHALL expose a story download control linked to the story/PDF route

#### Scenario: Download action is resilient to request failure
- **WHEN** the story download request fails
- **THEN** the UI SHALL re-enable the control and SHALL surface a safe error outcome without breaking the Journal modal

## REMOVED Requirements

### Requirement: Diary UI SHALL distinguish draft from confirmed entries
**Reason**: The diary route no longer returns drafts or confirmed checkpoints.
**Migration**: Render the returned journal pages as a single view.
