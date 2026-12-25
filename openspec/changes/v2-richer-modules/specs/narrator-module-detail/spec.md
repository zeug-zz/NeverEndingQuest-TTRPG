## Purpose
Authored module places, people and story beats reach the Narrator in bounded form, as material to use rather than a script to follow.

## ADDED Requirements

### Requirement: Next story beat reaches the Narrator
The Narrator plot block MUST include the description of each next beat: a `not started` point, with completed prerequisites, named in `nextPoints` of a started or completed point, or the first such point in file order when none is named. Other later beats' descriptions MUST NOT be included. Descriptions of side quests that are not completed, under an active or next beat, MUST be included.

#### Scenario: Adventure start
- **WHEN** every plot point is `not started`
- **THEN** the block carries the first beat's description and no later beat's description

#### Scenario: Beat in progress
- **WHEN** a beat is `in progress` and names a following beat
- **THEN** both descriptions are present and beats further ahead are absent

### Requirement: Current room carries its area
The current location message MUST include the current area's non-empty `areaDescription`, `areaFeatures` and `notes`, for that area only. The message MUST be byte-identical to today's when all three are absent or empty.

#### Scenario: Area with authored text
- **WHEN** the party is in an area with a description
- **THEN** the location message contains it and still begins with the location record

#### Scenario: Area without text
- **WHEN** the area has none of the three fields
- **THEN** the message bytes are unchanged

### Requirement: New modules give people something to do
Generation MUST ask for each person's `wants`, and MAY record `secret` only together with `revealedWhen`. Generation MUST NOT write template area features or area notes. Modules without these fields MUST load and play unchanged.

#### Scenario: Person with a secret
- **WHEN** a generated person has a `secret`
- **THEN** `revealedWhen` accompanies it in the saved room and reaches the Narrator with it

#### Scenario: Existing module
- **WHEN** a published module has none of these fields
- **THEN** its files are not rewritten and it validates as before
