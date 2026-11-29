# Spec Delta

## MODIFIED Requirements

### Requirement: Combat prompt authority change SHALL preserve current compatibility boundaries
Switching combat runtime authority to compressed prompts SHALL use one tabletop prompt contract for all supported party sizes and SHALL preserve TT phase-control behavior. A one-PC party SHALL use the same compressed tabletop prompt authority as a multi-PC party; a separate legacy single-player prompt path is not required.

#### Scenario: Single-player combat path remains compatible
- **WHEN** one-PC combat executes after the combat prompt authority change
- **THEN** it uses the compressed tabletop combat prompt authority
- **AND** TT phase-control behavior remains available

#### Scenario: Multi-PC combat preserves phase-control behavior
- **WHEN** multi-PC combat executes after the combat prompt authority change
- **THEN** existing TT phase-control behavior remains available
- **AND** all party PCs remain identifiable in combat context
