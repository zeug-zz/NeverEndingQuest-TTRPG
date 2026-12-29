## REMOVED Requirements

### Requirement: Plot or encounter evidence SHALL reconcile one canonical current location when explicit location actions are absent
**Reason**: A plot or encounter update is not a request to move.
**Migration**: Use a transitionLocation action (or the existing cross-module updatePartyTracker action). Python adds a move only when the player's line asked to go and the reply narrates arriving at one named place.

### Requirement: Explicit location actions SHALL remain authoritative over plot reconciliation
**Reason**: There is no plot reconciliation.
**Migration**: None.

## MODIFIED Requirements

### Requirement: Ambiguous or multi-target plot evidence SHALL fail open
Runtime SHALL NOT rewrite the current location from plot or encounter evidence.

#### Scenario: Multiple updated plot points in different locations
- **WHEN** a response updates plot points that resolve to different canonical locations
- **THEN** runtime SHALL inject no location commit

#### Scenario: Unknown plot point location mapping
- **WHEN** a response updates a plot point or encounter, whether or not it maps to a known location
- **THEN** runtime SHALL inject no location commit
- **AND** SHALL preserve existing location state
