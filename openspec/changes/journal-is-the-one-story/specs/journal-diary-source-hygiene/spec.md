## REMOVED Requirements

### Requirement: Diary checkpoints prefer journal-authored source beats
**Reason**: No checkpoint windows or alternate diary sources are selected.
**Migration**: The Diary reads `journal.json` directly.

### Requirement: Diary source sanitization removes out-of-world artifacts
**Reason**: The checkpoint summarizer and its artifact filtering are gone.
**Migration**: Use the shared journal pages; their presentation tidying is limited to display.

### Requirement: Diary checkpoints collapse duplicate narrative beats
**Reason**: Checkpoint deduplication and downstream chapter compilation are gone.
**Migration**: Use the display view, which can omit a short adjacent variant without deleting stored entries.

### Requirement: Diary generation remains fail-open with deterministic fallback
**Reason**: Start, Save, and explicit Exit no longer run diary generation.
**Migration**: No diary fallback is needed for those actions.
