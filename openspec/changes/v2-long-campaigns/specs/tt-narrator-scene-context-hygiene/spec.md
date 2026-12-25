## MODIFIED Requirements

### Requirement: Live narrator payload SHALL exclude historical location summaries and chronicles
Outbound payload assembly for the live narrator SHALL NOT send historical
location-summary or location-chronicle blocks as assistant turns or as part of
the present scene. Their content SHALL be carried only in the labelled
past-record message defined by `narrator-long-session-context`.

#### Scenario: Historical location summaries exist in retained conversation history
- **GIVEN** canonical conversation history still contains prior `=== LOCATION SUMMARY ===` or `=== LOCATION CHRONICLE ===` assistant messages
- **WHEN** the runtime assembles the outbound payload for the main narrator turn
- **THEN** none of those assistant messages SHALL be in the payload
- **AND** their content SHALL appear once in the past-record system message
- **AND** recent raw scene turns SHALL remain present
