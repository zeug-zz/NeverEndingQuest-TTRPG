# Spec Delta

## ADDED Requirements

### Requirement: Committed same-module movement SHALL be reconciled or rejected
When input or narration clearly commits the party to a different authored same-module location and no matching `transitionLocation` is present, runtime SHALL infer a transition only for one uniquely resolved topology-safe destination; otherwise it SHALL reject the response before successful acceptance.

#### Scenario: Clear movement missed by the current intent vocabulary
- **GIVEN** the party is at `CA02` and authored topology allows a move to `CA01`
- **AND** the G4 step-five input has a continuative movement cue and a directional destination cue
- **AND** the candidate response has no action names and synthetic narration uniquely places the party at `CA01`
- **WHEN** travel reconciliation evaluates the response
- **THEN** runtime SHALL add a matching `transitionLocation` for `CA01` before any successful acceptance or validation skip

#### Scenario: Committed movement cannot be safely resolved
- **GIVEN** narration clearly commits the party to a different location
- **AND** the destination is unknown, ambiguous, or not topology-safe
- **AND** no matching `transitionLocation` is present
- **WHEN** runtime evaluates the candidate response
- **THEN** runtime SHALL reject the response before successful acceptance
- **AND** canonical current location SHALL remain unchanged
