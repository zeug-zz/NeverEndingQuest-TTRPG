# Spec Delta

## ADDED Requirements

### Requirement: Lookup SHALL include committed campaign events
Lookup MUST also match requested names against this campaign's committed events, including names with no character sheet. A matched event SHALL be shown once, as the same attributed line the continuity block uses, never cut mid-line. These lines count within the 8-event limit, come first, and are exempt from the 150-character summary limit. A name matches in full or by one distinctive word, as in recall; a line too long for the continuity block is omitted.

#### Scenario: Asking about an invented thing
- **WHEN** lookup names a ferry a player introduced and no entity exists for it
- **THEN** the result contains the introduction with the player's words and attribution

#### Scenario: Another campaign's event
- **WHEN** only another campaign's committed event matches the name
- **THEN** it is not returned

#### Scenario: Both sources hold one event
- **WHEN** the timeline query and the committed match return the same event
- **THEN** it appears once
