# tt-travel-intent-state-sync-guard Specification

## Purpose
TBD - created by archiving change tt-travel-intent-state-sync-guard. Update Purpose after archive.

## Requirements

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

### Requirement: Travel-intent responses SHALL reject explicit contradictory mixed-location narration
The runtime SHALL reject a travel-intent response that explicitly narrates conflicting location outcomes within the same response when no valid action-state transition explains both locations.

#### Scenario: Response narrates destination arrival and snap-back to current location
- **WHEN** the user utterance is classified as travel intent
- **AND** the assistant response explicitly narrates arrival in a destination scene
- **AND** the same response explicitly re-grounds the party in a different current-location scene without state actions explaining both
- **THEN** runtime validation SHALL reject the response as contradictory travel-state narration

### Requirement: Travel-state sync guard SHALL fail open on ambiguous prose
The travel-state sync guard SHALL defer to existing validation when the narration is too ambiguous to determine whether the party actually arrived elsewhere.

#### Scenario: Ambiguous atmospheric language does not trigger deterministic rejection
- **WHEN** the user utterance is classified as travel intent
- **AND** the response contains travel-adjacent atmosphere but no explicit arrival or destination commitment
- **THEN** the travel-state sync guard SHALL NOT reject on that basis alone
