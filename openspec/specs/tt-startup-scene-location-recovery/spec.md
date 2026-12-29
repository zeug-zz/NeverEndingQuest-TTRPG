# tt-startup-scene-location-recovery Specification

## Purpose
TBD - created by archiving change tt-runtime-inventory-location-recovery. Update Purpose after archive.

## Requirements

### Requirement: Ambiguous or weak startup scene evidence SHALL fail open

Startup/history refresh SHALL NOT rewrite canonical location from transcript or recap evidence, however clear it looks.

#### Scenario: Multiple candidate rooms or vague destination prose
- **WHEN** recent transcript text names other rooms, clearly or vaguely
- **THEN** startup/history refresh SHALL keep the stored location
