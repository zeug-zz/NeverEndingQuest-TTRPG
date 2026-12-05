# firelight-g1-offline-spike Specification

## Purpose
Defines the approval and evidence contract for the approved offline Firelight G1 spike, including the bounded party-shape phase 3 run and the remaining measurement-method and owner-review gates.

## Requirements

### Requirement: Owner rulings gate source verification and G1 execution
The G1 spike SHALL follow recorded rulings. Engine execution SHALL use only the checksum-verified pinned build from project-local `tmp/`, offline and without an installed binary. Measurement SHALL wait for an immutable sampling method in the run manifest. Replay SHALL use the approved FR-12 baselines `fr12-narr-p1-06` and `fr12-narr-p4-06`.

#### Scenario: A required authorization is missing
- **WHEN** an action lacks its applicable toolchain, source/checksum, latency-budget, or OD-3 authorization
- **THEN** that action does not occur; no activity exceeds the scope of the rulings that are recorded

#### Scenario: Approved party baselines are used
- **WHEN** phase 3 uses FR-12 baselines `fr12-narr-p1-06` and `fr12-narr-p4-06` and the verified pinned build under the approved OD-3 ruling
- **THEN** the engine may execute offline from project-local `tmp/`, with no network and no installed binary, while measurement waits for a frozen sampling method

### Requirement: Release archive is isolated and verified before execution
Any approved release archive SHALL be treated as untrusted, stored in its own empty directory under `tmp/`, and checked against the published `SHA256SUMS` before extraction or execution.

#### Scenario: Approved archive has a matching published checksum
- **WHEN** the approved archive and published `SHA256SUMS` are staged in the isolated empty directory
- **THEN** the checksum is verified before the archive is extracted or any archive content is executed

#### Scenario: Checksum is missing or does not match
- **WHEN** the approved archive has no matching published checksum entry or verification fails
- **THEN** extraction and execution stop and the spike records a blocked result

### Requirement: Latency budget is ratified before measurement
The owner-ratified G0 latency budget SHALL NOT be relaxed retrospectively to change a failing result into a passing result. Before measurement, the run manifest SHALL freeze the sample count and warm-up method, and that record SHALL remain immutable.

#### Scenario: Measurement is requested before budget ratification
- **WHEN** no owner-ratified budget is recorded
- **THEN** no latency measurement begins

#### Scenario: Measurements are evaluated against the frozen budget
- **WHEN** measurements have been collected under a recorded budget
- **THEN** the report evaluates them against that budget and preserves any miss as a miss

### Requirement: Latency and world-source evidence covers the G0 corpus
The G1 report SHALL record per-call wall time for world projection, process invocation, canonical writeback and document write, and end-to-end time, plus projected world-source size, for seeded 1-PC and four-PC worlds and the 10,000-item stress world.

#### Scenario: All required world shapes are measured
- **WHEN** the approved offline measurement runs on the 1-PC, four-PC, and 10,000-item worlds
- **THEN** the evidence reports p50 and p95 for each measured stage and total per-call latency, along with world-source size for each world

#### Scenario: A required world shape cannot be measured
- **WHEN** any required world shape or measurement stage is unavailable
- **THEN** the report identifies the missing evidence and the latency gate remains incomplete

### Requirement: Spike corpus uses disposable campaign copies only
G1 world projection and replay SHALL use disposable seeded Capture Arena copies for one-PC and four-PC parties, plus a synthetic 10,000-item stress world; the installed campaign SHALL NOT be read or modified as a test fixture.

#### Scenario: Disposable fixture copies are used
- **WHEN** the G1 corpus is prepared
- **THEN** all campaign data used for projection and replay is copied into the run's disposable `tmp/` area and the installed campaign remains untouched

#### Scenario: Installed campaign is proposed as a fixture
- **WHEN** a spike step would use the installed campaign as its source or destination
- **THEN** that step is rejected and the spike remains blocked until it uses a disposable copy

### Requirement: Recorded-session replay uses a named source
G1 SHALL identify the replay source by a repository path or recorded-session identifier. The approved sources are FR-12 baseline captures `fr12-narr-p1-06` and `fr12-narr-p4-06`. No source may be invented or substituted.

#### Scenario: Approved recorded-session sources are used
- **WHEN** the owner-authorized FR-12 1-PC and 4-PC baselines are used
- **THEN** its inventory and resource changes are replayed and each observed result is retained as evidence

### Requirement: G0 gaps receive evidence and owner review
The G1 report SHALL answer each G0 gap with evidence, and the G1 gate SHALL pass only when latency fits the ratified budget and the owner has reviewed the gap list.

#### Scenario: Evidence is reported for every named gap
- **WHEN** the G1 evidence report is assembled
- **THEN** it addresses the 28-day calendar versus 30-day effect counter, coin double-count, missing rest scheduler, route durations, derived versus stored totals, duplicate effects, and receipt-less retries

#### Scenario: Latency passes but gap review is outstanding
- **WHEN** measured latency fits the ratified budget but the owner has not reviewed the gap list
- **THEN** the G1 gate remains pending

#### Scenario: Both gate conditions are met
- **WHEN** measured latency fits the ratified budget and the owner reviews the evidence-backed gap list
- **THEN** the G1 gate may be recorded as passed by its owner

### Requirement: No runtime hook or unapproved external activity
The spike SHALL remain limited to `scripts/` and disposable `tmp/` artifacts, SHALL add no runtime hook, and SHALL stop if it needs a provider call or a package/dependency not covered by the owner ruling.

#### Scenario: Planned spike stays within the offline boundary
- **WHEN** a spike step uses only approved tools and disposable offline inputs
- **THEN** it creates no runtime hook, contacts no provider, and adds no unapproved package or dependency

#### Scenario: A prohibited dependency or provider call is needed
- **WHEN** the planned spike requires a provider call or a package/dependency outside the owner ruling
- **THEN** the spike stops for a new owner ruling before that activity occurs

### Requirement: Overview gate record remains owner-owned
The change SHALL request owner/overview-owner handling of the G1 row in overview s10.3 and SHALL NOT edit or duplicate the overview row.

#### Scenario: The overview already contains a pending G1 row
- **WHEN** the G1 planning artifacts are prepared and s10.3 already has a pending G1 row
- **THEN** the change requests the owner to maintain or update that row after gate review and leaves the overview unchanged

#### Scenario: The owner records a gate verdict
- **WHEN** the owner has reviewed the G1 gate evidence
- **THEN** the owner records the verdict and evidence in s10.3 without this change editing that document
