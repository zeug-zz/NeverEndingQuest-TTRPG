## REMOVED Requirements

### Requirement: Confirmed Diary SHALL summarize chapter packets after Python sanitization
**Reason**: The Diary no longer builds chapter packets or summaries.
**Migration**: Display the journal's existing summaries with display tidying only.

### Requirement: Confirmed Diary SHALL support deterministic fallback summary generation
**Reason**: There is no chapter generator to fall back from.
**Migration**: Use the existing journal text without generating a fallback recap.

### Requirement: Confirmed Diary summaries SHALL be player-facing and artifact-free
**Reason**: No separate cleaned summary is stored.
**Migration**: The shared page reader tidies presentation without editing stored summaries.

### Requirement: Confirmed Diary SHALL preserve chapter source traceability for later story work
**Reason**: There are no rebuilt chapter rows or derived source spans.
**Migration**: Use `journal.json` as the direct source.
