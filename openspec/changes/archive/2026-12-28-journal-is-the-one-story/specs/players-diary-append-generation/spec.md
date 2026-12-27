## REMOVED Requirements

### Requirement: Confirmed players diary SHALL append from unprocessed journal delta
**Reason**: No separate diary or bookmark is maintained.
**Migration**: Read journal pages directly.

### Requirement: Confirmed players diary SHALL use bounded context for append generation
**Reason**: There is no append generator or prompt context.
**Migration**: No append context is needed to read the journal.

### Requirement: Confirmed players diary append output SHALL match the intended player-facing chronicle style
**Reason**: The Diary no longer writes new chronicle prose.
**Migration**: Use the prose already in the journal.

### Requirement: Append mode SHALL fail safely
**Reason**: Append mode and its bookmark no longer exist.
**Migration**: The Diary and Story PDF leave stored journal text unchanged.
