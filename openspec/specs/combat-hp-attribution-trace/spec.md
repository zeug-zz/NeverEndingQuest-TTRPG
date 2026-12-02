# combat-hp-attribution-trace Specification

## Purpose
Attributes HP changes persisted by normal combat turn commits to bounded, opt-in evidence. The evidence lets capture checks distinguish actual committed state from proposed actions without weakening unexplained-HP failures.

## Requirements

### Requirement: Successful normal turn commits expose actual HP mutations

When combat tracing is enabled, a successful normal turn commit that persists HP changes SHALL emit a bounded applied-result observation containing canonical before/after HP values and provenance for those changes. The observation SHALL identify the accepted logical turn and receipt-bearing commit, and SHALL NOT treat candidate actions or narration as proof of application.

#### Scenario: PC and enemy-phase commits are attributable for both party shapes

- **WHEN** a normal PC turn or enemy-phase batch commits queued character updates that change HP in a 1-PC or 4-PC party
- **THEN** the trace SHALL contain a source-positionable observation correlated to that accepted logical turn and its applied commit identity
- **AND** its HP projections SHALL describe the canonical persisted before/after values for the committed mutations
- **AND** the observation SHALL be emitted only after the receipt-bearing commit succeeds

### Requirement: Trace evidence preserves gameplay behavior and opt-in bounds

Commit-path HP evidence SHALL use the existing `trace_enabled()` gate and SHALL NOT change gameplay results, ordering, persistence, prompts, or callback behavior. With tracing disabled, the runtime SHALL NOT construct commit evidence, invoke projection helpers, or perform trace I/O.

#### Scenario: Trace enabled and disabled runs preserve gameplay output

- **WHEN** equivalent provider-free combat turns run with tracing enabled and disabled
- **THEN** their gameplay outputs and canonical persisted state SHALL be byte-identical
- **AND** only the trace-enabled run SHALL append the bounded commit observation
- **AND** neither run SHALL add provider calls or alter commit ordering

#### Scenario: Projection bounds cannot become proof when incomplete

- **WHEN** a commit projection has an unknown, duplicate, invalid, missing, or truncated actor identity or exceeds the trace record bounds
- **THEN** the evidence SHALL be marked incomplete or rejected by the checker
- **AND** incomplete evidence SHALL NOT establish an HP effect or clear an unexplained-HP failure

### Requirement: Capture reconciliation requires attributable commit evidence

The required HP reconciliation check SHALL attribute a normal-commit HP delta only when a unique source-positioned applied-result observation matches the canonical per-step snapshots, accepted logical turn, successful commit identity, and character/encounter mirrors. Action-batch observations, prose, final totals, or candidate operations alone SHALL NOT establish attribution.

#### Scenario: Exact commit projection reconciles a persisted HP change once

- **WHEN** a complete commit observation is linked to the step containing its accepted batch and successful applied-ID publication, and its before/after HP projection agrees with the canonical snapshots
- **THEN** the checker SHALL attribute the corresponding HP change once
- **AND** it SHALL account for a matching character/encounter mirror as one logical mutation
- **AND** the required `hp_delta_snapshot_reconciliation` check SHALL pass when no other unexplained changes exist

#### Scenario: Missing or contradictory commit evidence does not waive unexplained HP

- **WHEN** a step changes HP without a commit observation, or its commit identity, source position, actor identity, projection, or mirror values are missing, ambiguous, malformed, truncated, or contradictory
- **THEN** the checker SHALL leave the HP change unexplained and report FAIL or BLOCKED according to whether a mismatch is proven
- **AND** a failed or incomplete commit SHALL NOT be treated as a successful applied result
- **AND** the required `hp_delta_snapshot_reconciliation` check SHALL remain mandatory
