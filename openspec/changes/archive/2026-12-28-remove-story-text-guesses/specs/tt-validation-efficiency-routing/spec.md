## REMOVED Requirements

### Requirement: Narration-only skip SHALL occur only after deterministic recovery opportunities are exhausted
**Reason**: Inventory transfer and scene location recovery are deleted.
**Migration**: The bookkeeping-claim guard is restated as its own requirement.

### Requirement: Validation skip SHALL require resolved committed movement
**Reason**: Routing has no movement block; an unrequested narrated location changes nothing.
**Migration**: Travel-intent destination rejections stay in the travel guard.

## ADDED Requirements

### Requirement: Narration-only skip SHALL NOT accept a claimed bookkeeping correction
Validation routing SHALL NOT skip as narration-only when the triggering turn or candidate narration claims a currency or inventory correction has already been applied.

#### Scenario: Claimed correction without actions
- **GIVEN** the candidate response has `actions: []`
- **AND** the narration claims a currency or inventory correction was applied
- **WHEN** validation routing evaluates the turn
- **THEN** runtime SHALL reject `narration_only` skip eligibility
