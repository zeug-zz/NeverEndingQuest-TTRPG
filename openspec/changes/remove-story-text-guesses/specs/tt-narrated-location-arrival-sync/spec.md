## MODIFIED Requirements

### Requirement: Runtime SHALL reconcile explicit narrated arrival into one known location

When the player's typed line asks to go, and the reply narrates arriving (unquoted and not negated) at one uniquely resolved named location in the active module, runtime SHALL commit that party location even if `transitionLocation` was omitted. Without the player's request, runtime SHALL NOT commit it.

#### Scenario: Hermit's Refuge narrated arrival commits party location
- **GIVEN** the party is currently recorded at `RO01`
- **AND** runtime knows `TW04` as `Hermit's Refuge`
- **AND** the player's line asks to go to Hermit's Refuge
- **AND** the reply narrates the party arriving at Hermit's Refuge
- **AND** no explicit `transitionLocation` or `updatePartyTracker.currentLocationId` is present
- **WHEN** narrated-location-arrival reconciliation runs
- **THEN** runtime SHALL commit `TW04`
- **AND** later UI/location refresh SHALL read the corrected party location

#### Scenario: Arrival nobody asked for stays uncommitted
- **WHEN** the reply narrates arriving at a known location
- **AND** the player's line does not ask to go
- **THEN** runtime SHALL NOT commit party location

### Requirement: Narrated arrival reconciliation SHALL support conservative room-title aliases

Narrated-location-arrival reconciliation SHALL support conservative aliases derived from canonical room metadata so natural room-title prose can still commit the correct location.

#### Scenario: Room prefix is omitted in arrival narration
- **GIVEN** runtime knows `NIG04` as `Room 4: Priest's Lodging`
- **AND** the player's line asks to go there
- **AND** the narration says the party steps into `the priest's lodging`
- **AND** no explicit `transitionLocation` or explicit `updatePartyTracker.currentLocationId` is present
- **WHEN** narrated-location-arrival reconciliation runs
- **THEN** runtime SHALL treat that room-title alias as valid evidence for `NIG04`

#### Scenario: Alias collision remains uncommitted
- **WHEN** the same stripped room-title alias could resolve to more than one known location
- **THEN** narrated-location-arrival reconciliation SHALL fail open and SHALL NOT commit location
