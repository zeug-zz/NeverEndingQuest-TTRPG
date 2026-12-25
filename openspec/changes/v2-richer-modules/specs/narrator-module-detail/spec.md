## Purpose
Authored module places and people reach the Narrator as material to use rather than a script to follow.

## ADDED Requirements

### Requirement: Current room carries its area
The current location message MUST include the current area's non-empty authored `areaDescription`, `areaFeatures` and `notes`, for that area only. It MUST NOT include known template or random filler for `areaFeatures` or `notes`. When any such text remains, the `area` object MUST begin with a fixed `about` line saying the prose was written before play and that what has happened since takes precedence. The message MUST be byte-identical to today's when no eligible text remains.

#### Scenario: Area with authored text
- **WHEN** the party is in an area with a description
- **THEN** the location message contains it and still begins with the location record

#### Scenario: Area without text
- **WHEN** the area has none of the three fields
- **THEN** the message bytes are unchanged

#### Scenario: Area with legacy filler
- **WHEN** area features or notes contain known template or random filler
- **THEN** the message omits that filler and retains any authored area detail

### Requirement: New modules give people something to do
Generation MUST ask for each person's `wants`, and MAY record `secret` only together with `revealedWhen`. The prompt MUST frame wants and secrets as openings for the players, not a script. Generation MUST NOT write template area features or area notes. Modules without these fields MUST load and play unchanged.

#### Scenario: Person with a secret
- **WHEN** a generated person has a `secret`
- **THEN** `revealedWhen` accompanies it in the saved room and reaches the Narrator with it

#### Scenario: Room rewritten after play
- **WHEN** a room rewrite retains a person by exact name ignoring case but omits any of `wants`, `secret`, or `revealedWhen`
- **THEN** the omitted fields are preserved, supplied values are not overwritten, and removed people are not restored

#### Scenario: Player-facing data
- **WHEN** a player receives a payload derived from a room containing these person fields
- **THEN** the raw `wants`, `secret`, and `revealedWhen` are not exposed

#### Scenario: Existing module
- **WHEN** a published module has none of these fields
- **THEN** its files are not rewritten and it validates as before
