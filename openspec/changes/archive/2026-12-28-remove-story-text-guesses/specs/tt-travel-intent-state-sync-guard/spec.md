## REMOVED Requirements

### Requirement: Travel-intent turns SHALL remain action-free only when the response keeps the party at the current location
**Reason**: A legal, resolved destination without a move is now accepted; the location simply does not change.
**Migration**: Illegal or unresolved destinations are still rejected.

## MODIFIED Requirements

### Requirement: Clear travel-intent turns SHALL not accept narration-only arrival without location state sync
On a travel-intent turn the runtime SHALL reject an asserted commit whose destination is unknown or not topology-safe. Blockers, clarifiers, same-room no-ops and unresolved prose that the guard treats as noncommittal SHALL pass without injecting a move. The guard SHALL NOT inject actions. A move without `transitionLocation` SHALL be added only by narrated-arrival reconciliation.

#### Scenario: Travel narration reaches a new location without transition action
- **GIVEN** the resolved transition ID selects the named legal location
- **WHEN** the player's line asks to go
- **AND** the reply narrates arriving at one named legal location without `transitionLocation`
- **THEN** the guard SHALL not reject solely for the missing action
- **AND** narrated-arrival reconciliation SHALL add a move proposal, committed only if the ordinary transition validates

#### Scenario: Valid travel response commits state
- **WHEN** the user utterance is classified as travel intent
- **AND** the action bundle includes `transitionLocation` to a legal destination
- **THEN** the travel state-sync guard SHALL pass

#### Scenario: Illegal destination is rejected
- **WHEN** a travel-intent response targets a destination that is not topology-safe
- **THEN** runtime validation SHALL reject the response before acceptance
