# Spec Delta

## ADDED Requirements

### Requirement: Lookup SHALL include committed campaign events
Lookup MUST scan the newest 2,000 committed events in this campaign for full names or distinctive name words, including names without sheets. Promoted matches appear once, first within the eight-event limit, as whole attributed lines exempt from the 150-character timeline summary limit. An unrenderable match may still appear as an ordinary timeline summary.

#### Scenario: Asking about an invented thing
- **WHEN** lookup names a ferry with no entity and finds its renderable introduction within the scan and result limits
- **THEN** the result contains the introduction with the player's words and attribution

#### Scenario: Another campaign's event
- **WHEN** only another campaign's committed event matches the name
- **THEN** it is not returned

#### Scenario: Both sources hold one event
- **WHEN** the timeline query returns an event that lookup also promotes as a committed match
- **THEN** it appears once
