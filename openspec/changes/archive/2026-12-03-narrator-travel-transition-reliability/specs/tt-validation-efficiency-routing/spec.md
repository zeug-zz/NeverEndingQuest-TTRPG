# Spec Delta

## ADDED Requirements

### Requirement: Validation skip SHALL require resolved committed movement
The validation pipeline SHALL NOT accept a narration-only skip when the candidate response clearly commits the party to a different authored location and no matching canonical location transition has been inferred or applied.

#### Scenario: Empty action bundle cannot skip unresolved location movement
- **GIVEN** the party is canonically at `CA02`
- **AND** a candidate response has no action names and synthetic narration clearly places the party at `CA01`
- **AND** deterministic recovery has not inferred a matching location transition
- **WHEN** validation routing evaluates the response
- **THEN** routing SHALL NOT return a successful narration-only skip
- **AND** the response SHALL be reconciled or rejected before acceptance
