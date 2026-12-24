# Confirmed Diary contribution delta

## ADDED Requirements

### Requirement: Confirmed Diary preserves player contribution attribution

Confirmed Diary entries SHALL retain each verified contribution belonging to their source window, including its kind, character name, and words. Rebuilds SHALL retain those contributions with their corresponding journal chapter. Confirmation records what the character said and SHALL NOT canonize the statement.

#### Scenario: Save and exit retain character credit
- **WHEN** a save or explicit exit confirms an entry whose source window contains a verified contribution
- **THEN** the confirmed entry SHALL carry the contribution once and retain it unchanged on checkpoint reuse

#### Scenario: Journal rebuild retains chapter credit
- **WHEN** confirmed Diary entries are rebuilt from journal chronology containing turns with verified contributions
- **THEN** each contribution SHALL remain with the chapter built from its source turn, with the same kind, character name, and words
