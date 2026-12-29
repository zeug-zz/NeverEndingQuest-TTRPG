# tt-travel-reconcile-first-autocommit Specification

## Purpose
TBD - created by archiving change travel-reconcile-first-autocommit. Update Purpose after archive.

## Requirements

### Requirement: Runtime SHALL fail closed on impossible travel and clarify unsafe ambiguity
Reconcile-first travel SHALL remain bounded by topology truth and safe destination resolution.

#### Scenario: Impossible travel remains blocking
- **WHEN** travel intent is clear
- **AND** the narrated destination or route is not legally reachable under current topology truth
- **THEN** runtime SHALL fail or block the travel commit
- **AND** runtime SHALL NOT auto-commit false location state

#### Scenario: Ambiguous destination does not auto-commit wrong canon
- **WHEN** travel intent is clear
- **AND** the narration could validly map to multiple destinations or progress interpretations
- **THEN** runtime SHALL preserve safe current truth or request clarification
- **AND** runtime SHALL NOT auto-commit one destination arbitrarily

### Requirement: Explicit travel actions SHALL remain fully supported
Reconcile-first travel SHALL be additive and SHALL preserve explicit `transitionLocation` as a preferred supported path.

#### Scenario: Explicit transition remains authoritative
- **WHEN** a response includes a valid explicit `transitionLocation`
- **THEN** runtime SHALL continue to process that explicit travel action normally
- **AND** reconcile-first inference SHALL NOT override it unnecessarily
