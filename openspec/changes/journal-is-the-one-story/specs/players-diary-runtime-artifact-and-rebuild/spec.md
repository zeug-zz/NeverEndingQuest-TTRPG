## REMOVED Requirements

### Requirement: Confirmed players diary SHALL use gameplay runtime storage, not Local_Docs
**Reason**: The separate markdown artifact and append bookmark are no longer used.
**Migration**: The running `journal.json` supplies the story; no markdown or bookmark import is needed.

### Requirement: The Journal GUI SHALL render the confirmed players diary artifact directly
**Reason**: The Journal GUI reads journal pages instead of confirmed markdown or a separate draft.
**Migration**: Read the pages from `/api/journal/diary`.

### Requirement: The system SHALL support full rebuild repair mode
**Reason**: There is no derived markdown artifact to rebuild.
**Migration**: Open the Diary to read the running journal directly.

### Requirement: Dependency-sensitive players diary commands SHALL use the project venv interpreter
**Reason**: The players-diary append and rebuild commands are gone.
**Migration**: No replacement diary command is needed.
