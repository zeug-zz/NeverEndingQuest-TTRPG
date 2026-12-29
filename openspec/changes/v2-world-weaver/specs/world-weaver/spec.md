## Purpose

Let places the party has left change in discoverable ways, using bounded
Narrator-only possibilities that never alter canon or mechanics.

## ADDED Requirements

### Requirement: Places the party leaves can change
The system SHALL, when the party's location changes, derive in the background at
most three conditional threads from the departed visit and any earlier threads,
and SHALL offer them to the Narrator only while the party is at that location.

#### Scenario: Return to a left place
- **WHEN** a party of one or four leaves a location and later returns
- **THEN** on arrival the Narrator request carries that location's threads, each with who, what they want, a sign, and a way to discover the reason
- **AND** after the first turn ends with the party still there, requests keep who, what they want, and how to discover the reason, but omit the sign
- **AND** leaving and returning makes the signs available again
- **AND** no other location's threads are included

#### Scenario: Staying put
- **WHEN** the location has not changed, or is observed for the first time
- **THEN** no weaver call is made

### Requirement: Derived and Narrator-only
Threads MUST NOT change canonical state, mechanics, history or spatial facts
(layout, exits, routes, open facts), MUST be marked
as possibilities that yield to player statements and game state, and MUST NOT
be written to player-visible records or cross campaigns or restored timelines.

#### Scenario: Restore or another campaign
- **WHEN** a save is restored, the campaign is reset, or the campaign id differs
- **THEN** threads from the abandoned timeline or other campaign are never offered, including from a job still running

### Requirement: Never in the way
The weaver MUST NOT delay a reply, MUST stop at the per-campaign job cap, MUST
have an off switch, and MUST fail without player-visible effect.

#### Scenario: Provider fails
- **WHEN** the call times out, hits quota or returns invalid output
- **THEN** play continues, earlier threads stay, and no fallback call or provider notice occurs

#### Scenario: Switched off
- **WHEN** the switch is off
- **THEN** no weaver call is made and the Narrator request is byte-identical to one without the weaver
