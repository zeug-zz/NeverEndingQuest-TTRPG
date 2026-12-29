# narrator-player-contributions Specification

## Purpose

Remember what player characters contribute so the Narrator can build on their ideas across turns and saves.

## Requirements

### Requirement: Accept only verified player contributions

The system SHALL support `introduction` (a PC adds a person, place, thing, or fact) and `decision` (a PC sets the course) alongside `oath` in `story_moments`. Each contribution MUST have an unambiguous PC speaker and words found in that PC's own typed input after normalizing whitespace, case, and quote marks.

#### Scenario: Typed words match
- **WHEN** an eligible persisted ordinary turn proposes a contribution that matches the attributed PC's own typed input after normalization
- **THEN** the system SHALL record the attributed proposed quote without that recording itself applying canon

#### Scenario: Unsupported or ambiguous attribution
- **WHEN** a proposed contribution has an ambiguous speaker, a non-PC speaker, or words absent from that PC's input
- **THEN** the system SHALL drop it without guessing or inventing words, log ambiguous attribution, and continue the turn without failure or retry

#### Scenario: Response limit
- **WHEN** a response proposes more than three story moments
- **THEN** the system SHALL inspect only the first three entries across all kinds and SHALL neither fail nor retry the turn

#### Scenario: Recording unavailable
- **WHEN** contribution recording cannot complete
- **THEN** the contribution failure SHALL neither fail nor retry the turn

### Requirement: Recall player offers in bounded continuity

The Narrator prompt SHALL invite building on player offers and SHALL include eligible stored contributions in the same bounded P1 continuity block, worded as what a character said rather than settled fact.

#### Scenario: Contribution returns after reload
- **WHEN** a contribution is recorded in one turn, the campaign is saved and reloaded, and the contribution is eligible for the next Narrator prompt
- **THEN** the prompt SHALL contain the contribution in that bounded block with its character attribution
