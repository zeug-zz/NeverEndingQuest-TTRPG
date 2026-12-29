## REMOVED Requirements

### Requirement: Confirmed Diary SHALL rebuild from ordered journal chronology
**Reason**: The Diary no longer rebuilds confirmed rows.
**Migration**: The shared reader presents journal pages in file order.

### Requirement: Confirmed Diary SHALL group journal entries into chapter blocks
**Reason**: No chapter blocks are built or stored; display may omit a short variant followed by a fuller page.
**Migration**: Use the displayed pages without rebuilding or regrouping stored entries.

### Requirement: Draft Diary SHALL remain separate from confirmed chapter rebuilds
**Reason**: Both the draft writer and the confirmed chapter rebuild are gone.
**Migration**: Use the journal-backed Diary view.

### Requirement: Confirmed Diary SHALL preserve explicit world-line metadata
**Reason**: Confirmed chapter rows and their presentation are retired.
**Migration**: Page headings use the journal's own location, date, and time when available.
