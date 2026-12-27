# tt-implicit-sublocation-descent-sync Specification

## Purpose
TBD - created by archiving change tt-implicit-sublocation-descent-sync. Update Purpose after archive.

## Requirements

### Requirement: Direct DM adjudication for location drift SHALL remain supported
The system SHALL continue to support direct DM adjudication responses when players ask why canonical location truth drifted from narrated scene truth.

#### Scenario: Player asks why the party restarted upstairs
- **WHEN** a player directly asks the DM to explain or resolve a location mismatch
- **THEN** runtime SHALL allow a valid adjudication-first response without forcing an automatic location commit on that question alone
