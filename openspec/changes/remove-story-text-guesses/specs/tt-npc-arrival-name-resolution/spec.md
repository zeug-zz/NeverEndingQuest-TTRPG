## REMOVED Requirements

### Requirement: Unambiguous canonical identity SHALL gate safe reconciliation
**Reason**: There is no scene-presence reconciliation.
**Migration**: The model emits moveBackgroundNPC or updatePartyNPCs; existing rejections of undeclared arrivals stay.

## MODIFIED Requirements

### Requirement: Ambiguous NPC Alias Mentions SHALL Fail Open

A short NPC alias that maps to multiple possible identities SHALL remain ambiguity-safe and SHALL NOT be committed to one canonical NPC.

#### Scenario: Ambiguous alias blocks auto-commit under scene presence
- **WHEN** narration presents an NPC in-scene using an alias that resolves to multiple canonical candidates
- **THEN** runtime SHALL NOT silently choose one canonical identity
