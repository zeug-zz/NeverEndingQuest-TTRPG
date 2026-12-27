## REMOVED Requirements

### Requirement: Diary entries expose immersive checkpoint metadata
**Reason**: There are no new checkpoints with separately persisted metadata.
**Migration**: Use the location, date, and time already in journal pages.

### Requirement: Diary summaries read as concise in-world recaps
**Reason**: No diary recap is generated or tuned for a prescribed length.
**Migration**: Read the original journal summaries in the Diary.

### Requirement: Diary presentation remains compatible with existing Journal UI
**Reason**: The route no longer surfaces checkpoint metadata or checkpoint fallback labels.
**Migration**: Use the journal-backed Diary route; the separate Quests tab contract remains in `journal-diary-tabbed-ui`.
