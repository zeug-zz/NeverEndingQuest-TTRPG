## REMOVED Requirements

### Requirement: Runtime SHALL reconcile clear scene-compatible NPC presence
**Reason**: Narration no longer moves people.
**Migration**: The model emits moveBackgroundNPC or updatePartyNPCs; existing rejections of undeclared arrivals stay.
