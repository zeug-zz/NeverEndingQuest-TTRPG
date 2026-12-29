# Spec Delta

## ADDED Requirements

### Requirement: Historical memory backfill MUST support a non-mutating preview
The backfill pipeline MUST provide a preview that reports selected-source work and unresolved identity or time attribution without creating or updating ingested memory records.

#### Scenario: Preview selected sources
- **WHEN** an operator previews a backfill with an explicit source selection
- **THEN** the result identifies the selected sources and proposed work
- **AND** no memory records or committed delivery state are changed

#### Scenario: Preview finds ambiguous legacy attribution
- **WHEN** preview encounters a legacy source whose entity or occurrence time cannot be resolved uniquely
- **THEN** the result reports the unresolved item and reason without inventing an identity or timestamp

### Requirement: Historical memory backfill MUST be bounded and resumable
Each backfill run MUST process a finite, explicitly bounded portion of its selected sources and expose a stable resume position so an interrupted or continued run can complete without duplicating prior work.

#### Scenario: Backfill reaches its work bound
- **WHEN** a selected-source backfill reaches its configured work bound before exhausting the source
- **THEN** the run reports incomplete progress and a stable resume position
- **AND** the operator can continue from that position

#### Scenario: Resume after interruption
- **WHEN** a backfill resumes after interruption from its reported position
- **THEN** already completed source records are not duplicated
- **AND** remaining eligible records are processed under the same source-selection contract

### Requirement: Historical backfill MUST preserve source time and attribution uncertainty
Backfill MUST keep source occurrence time distinct from import/recording time and MUST preserve unresolved identity or timing as uncertainty rather than promote it to verified attribution.

#### Scenario: Imported record has an occurrence time
- **WHEN** a source record has a recoverable occurrence time
- **THEN** backfill preserves that source time separately from the time it is imported

#### Scenario: Legacy record has ambiguous time or identity
- **WHEN** a legacy source record cannot be assigned a unique occurrence time or canonical entity
- **THEN** backfill retains the source evidence and reports the unresolved attribution
- **AND** it does not substitute import time or a name-derived identity as verified truth

#### Scenario: Resume historical backfill from its durable source
- **WHEN** a bounded historical backfill is interrupted and later resumed from its durable source selection and reported cursor
- **THEN** the source-selection contract and stable resume position are preserved without duplicating already completed work
- **AND** records that were not successfully written remain eligible for processing
