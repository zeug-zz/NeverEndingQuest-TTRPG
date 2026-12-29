# tt-party-item-transfer-reconcile Specification

## Purpose
TBD - created by archiving change tt-runtime-inventory-location-recovery. Update Purpose after archive.

## Requirements

### Requirement: Explicit inventory actions SHALL remain authoritative

Party-item transfer reconciliation SHALL be additive and SHALL NOT duplicate or override explicit canonical inventory actions when they already exist.

#### Scenario: Explicit transfer actions already present
- **WHEN** the candidate response already includes the full canonical transfer updates for both giver and receiver
- **THEN** runtime SHALL preserve the explicit action path
- **AND** SHALL NOT synthesize duplicate recovery updates

### Requirement: Ambiguous transfer evidence SHALL remain fail-safe

Runtime SHALL NOT invent ownership changes when giver identity, receiver identity, or item identity is not uniquely resolvable.

#### Scenario: Vague offer language without unique item ownership
- **WHEN** narration says that someone offers supplies or passes over a bundle
- **AND** the transcript does not uniquely resolve the item and ownership chain
- **THEN** runtime SHALL NOT auto-commit a transfer
- **AND** the turn SHALL remain narration-only or require explicit action follow-through
