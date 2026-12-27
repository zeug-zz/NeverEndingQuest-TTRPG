# narrator-module-detail Specification

## Purpose

Authored module places and people reach the Narrator as material to use rather than a script to follow.

## Requirements

### Requirement: Current room carries its area
The current location message MUST include the current area's non-empty authored `areaDescription`, `areaFeatures` and `notes`, for that area only. When any such text remains, the `area` object MUST begin with a fixed `about` line saying the prose was written before play and that what has happened since takes precedence. The message MUST be byte-identical to today's when no eligible text remains.

#### Scenario: Area with authored text
- **WHEN** the party is in an area with a description
- **THEN** the location message contains it and still begins with the location record

#### Scenario: Area without text
- **WHEN** the area has none of the three fields
- **THEN** the message bytes are unchanged

### Requirement: Area filler is not forwarded
The message MUST NOT include exact known legacy template strings in `areaFeatures` or `notes`. Only typed fields are forwarded: `areaFeatures` as a list of strings and `notes` as a string.

#### Scenario: Area with legacy filler
- **WHEN** area features or notes contain an exact known legacy template string (paraphrases and whitespace variants are not detected)
- **THEN** the message omits that string and retains any authored area detail

### Requirement: New modules give people something to do
Generation MUST ask for each person's `wants`. The NPC-generation prompt MUST ask for `secret` only together with `revealedWhen`; the saved data does not enforce that pairing. Present `wants`, `secret` and `revealedWhen` fields in a saved room reach the Narrator. The prompt MUST frame wants and secrets as openings for the players, not a script. Generation MUST NOT write template area features or area notes. Modules without these fields MUST load and play unchanged.

#### Scenario: Person with a secret
- **WHEN** a generated NPC has a `secret`
- **THEN** any `revealedWhen` present in the saved room reaches the Narrator with it

#### Scenario: Room rewritten after play
- **WHEN** a narrative rewrite of a room retains an NPC by exact name ignoring case but omits any of `wants`, `secret`, or `revealedWhen`
- **THEN** the omitted fields are preserved, supplied values are not overwritten, and removed people are not restored
- **AND** staged monster membership and fields come from the reconciled room, not the narrative rewrite

#### Scenario: Player-facing data
- **WHEN** a player receives a payload derived from a room containing these person fields
- **THEN** the raw `wants`, `secret`, and `revealedWhen` are not exposed

#### Scenario: Existing module
- **WHEN** a published module has none of these fields
- **THEN** its files are not rewritten and it validates as before
