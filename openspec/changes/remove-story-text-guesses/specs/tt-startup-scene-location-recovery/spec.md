## REMOVED Requirements

### Requirement: Startup/history refresh SHALL recover canonical location from recent uniquely resolved scene evidence
**Reason**: Startup no longer reads the transcript; the tracker is written before the transition record, so it is never behind after a move.
**Migration**: The stored tracker location is used as it is.

### Requirement: Startup scene-location recovery SHALL use conservative active-module aliases
**Reason**: Startup no longer reads the transcript; the tracker is written before the transition record, so it is never behind after a move.
**Migration**: None.

## MODIFIED Requirements

### Requirement: Ambiguous or weak startup scene evidence SHALL fail open

Startup/history refresh SHALL NOT rewrite canonical location from transcript or recap evidence, however clear it looks.

#### Scenario: Multiple candidate rooms or vague destination prose
- **WHEN** recent transcript text names other rooms, clearly or vaguely
- **THEN** startup/history refresh SHALL keep the stored location
