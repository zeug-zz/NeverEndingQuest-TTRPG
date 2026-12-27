## Purpose

Ensure explicit narrated scene gifts (item transfers from scene actors to party members) are deterministically reconciled into canonical inventory state when assignment is unambiguous, without requiring manual DM intervention or relying on fragile prose-only tracking.

## Requirements

### Requirement: Explicit inventory actions SHALL remain authoritative

Scene-item reconciliation SHALL be additive and SHALL preserve explicit canonical inventory actions when they are already present.

#### Scenario: Explicit grant actions already present
- **WHEN** the candidate response already includes matching `updateCharacterInfo` inventory updates for the gifted item
- **THEN** runtime SHALL preserve the explicit action path
- **AND** SHALL NOT duplicate the same inventory grant through reconcile-first inference

### Requirement: Ambiguous gift assignment SHALL remain fail-safe

Runtime SHALL NOT invent recipients, quantities, or item identity when narrated reward language is not safely resolvable.

#### Scenario: Reward mentioned without clear recipient mapping
- **WHEN** narration states that an NPC offers supplies or rewards to the party
- **AND** item-to-recipient assignment is not explicit
- **THEN** runtime SHALL NOT auto-commit inventory updates
- **AND** the turn SHALL remain narration-only or require explicit action follow-through
