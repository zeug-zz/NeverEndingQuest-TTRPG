# memory-pilot-p0-contracts Specification

## Purpose
Defines reproducible and privacy-bounded documentation contracts for evaluating the delivered Memory Pilot bundle before any separately authorized implementation or production export.

## Requirements

### Requirement: P0 contracts SHALL be reproducible at a recorded baseline
The fixture, rubric, and budget contracts SHALL record the exact code-baseline SHA, dated commands, observed outputs, disposable-copy paths and hashes, and the scope each command measures.

#### Scenario: Reviewer reproduces a recorded observation
- **WHEN** a reviewer repeats a documented P0 observation at its recorded code SHA using the named disposable `tmp/` copies
- **THEN** the reviewer can identify the exact input copies, command, measured scope, and recorded result without relying on an installed database or campaign

### Requirement: Fixture contract SHALL define bounded representative evaluation inputs
The fixture contract SHALL identify the delivered 240-fragment pilot inputs, representative TITAN- and Module-Builder-shaped cases, expected observable outcomes, provenance, and which cases are synthetic rather than source-derived.

#### Scenario: Reviewer selects a documented fixture
- **WHEN** a reviewer chooses a fixture from the P0 contract
- **THEN** its input identity, source or synthetic status, expected observations, privacy classification, applicable inherited fixture caps, and reproduction command are stated

### Requirement: Evaluation rubric SHALL separate evidence classes and outcomes
The rubric contract SHALL define deterministic checks, human-review criteria, critical failure conditions, evaluator ownership, and how missing or ambiguous evidence is reported without turning an unmeasured result into a pass.

#### Scenario: Candidate evaluation is prepared
- **WHEN** a candidate is evaluated against a documented fixture
- **THEN** the rubric states the observable evidence, evaluator, pass/fail/block outcome, and distinction between measured results and owner-pending thresholds

### Requirement: Budget contract SHALL keep unratified thresholds pending
The budget contract SHALL distinguish fixed safety gates and inherited fixture limits from proposed quality, latency, token, cost, storage, and recovery thresholds, and SHALL label each unapproved threshold `PENDING OWNER RATIFICATION`.

#### Scenario: Measurement is proposed before ratification
- **WHEN** a candidate measurement is proposed while a required threshold is unratified
- **THEN** the measurement is blocked until the owner records the threshold before the candidate run, and no later threshold change can retroactively convert a failure into a pass

### Requirement: P0 evidence SHALL remain read-only and confined to disposable copies
P0 evidence work SHALL read only disposable copies under `tmp/`, SHALL make no provider calls or producer contact, and SHALL not query, copy from, or modify an installed database or campaign.

#### Scenario: An evidence step needs a prohibited source or action
- **WHEN** a step requires an installed database or campaign, a provider call, producer interaction, producer export, or full-corpus job
- **THEN** work stops and records the blocker without attempting a substitute access path or continuing that step

### Requirement: Withdrawn producer request SHALL remain withdrawn
P0 contracts SHALL treat `producer-request.md` and its handoff receipt as historical records of a withdrawn request, not as instructions to contact the producer or execute a production export.

#### Scenario: Reviewer encounters the retained request
- **WHEN** a reviewer consults the retained producer-request or handoff-receipt document
- **THEN** it is identified as withdrawn and non-actionable, with no producer contact or export initiated

### Requirement: Overview scope correction SHALL remain an owner action
P0 work SHALL leave `plans/v2-narrative-overview.md` unchanged and SHALL present the section 10.3 scope-correction request as an owner-only handoff.

#### Scenario: P0 documentation is reviewed for completion
- **WHEN** the fixture, rubric, and budget contracts are ready for review
- **THEN** the overview remains unedited and the owner is asked to clarify and decide the section 10.3 correction separately
