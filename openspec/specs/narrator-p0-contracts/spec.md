# narrator-p0-contracts Specification

## Purpose
Defines the reproducible P0 contracts, inventories, review evidence, budgets, fixtures, and gated baseline work needed before Narrator implementation proceeds.

## Requirements

### Requirement: P0 audit evidence SHALL be reproducible at a recorded baseline
P0 inventories and baseline observations SHALL identify their source SHA, dirty-tree ownership, exact commands, scope, and observed results.

#### Scenario: Reproduce an inventory
- **WHEN** a reviewer reruns a recorded inventory command at its recorded SHA
- **THEN** the command reproduces the recorded count and its scope identifies included roots and exclusions

#### Scenario: Record a known baseline failure
- **WHEN** a baseline fixture fails before a candidate change
- **THEN** the fixture record states the observed outcome and expected outcome without assigning an untested cause

### Requirement: Event envelope rows SHALL identify their source and consumers
The event envelope field map SHALL record each field, existing source, migration need, and consuming track, with a source file and line range on every row.

#### Scenario: Map host and memory fields
- **WHEN** the field map is reviewed
- **THEN** it cites the relevant rows from `core/combat/turn_commit.py`, `web/extensions/player/contracts.py`, `core/memory/memory_db.py`, and `plans/v2-firelight-g0/design.md`
- **AND** it distinguishes the player protocol envelope from the Narrator committed-event envelope
- **AND** it preserves existing `turn_id` and commit identity where present

### Requirement: Shared identity SHALL have one co-reviewed contract
The identity contract SHALL define stable canonical identity, scope, aliases, typed-ID kinds, rename behavior, NPC-to-PC promotion, and module-transition behavior for Narrator P1, Spatial S1, and Firelight G2. It SHALL record the Overseer's acceptance as the starting position, explicitly not a final cross-track signature, and require each track's own change to re-confirm or amend the contract at its start.

#### Scenario: Record the shared identity starting position
- **WHEN** the P0 identity contract is reviewed
- **THEN** it records the dated Overseer acceptance as the starting position for Narrator P1, Spatial S1, and Firelight G2, without claiming a final cross-track signature
- **AND** each track's own change requires re-confirmation or amendment at its start
- **AND** it records reviewer identity and disposition
- **AND** it preserves the in-place role lifecycle in ADR-0018 and does not derive identity from display names

### Requirement: Hotspot ownership and merge order SHALL be explicit
The hotspot seam table SHALL extend section 8 of `plans/v2-fable-review.md` with concrete functions or files, first owner, subsequent consumers, merge order, and review disposition.

#### Scenario: Review a shared seam
- **WHEN** a hotspot row is marked reviewed
- **THEN** the row identifies its accountable owner, required predecessor, downstream rebase/merge order, reviewer role, and recorded disposition

### Requirement: Compression inventory SHALL preserve reader dependencies
The compression inventory SHALL have one row per mechanism with caller, trigger, input, output destination, model-call status, and diary/Story reader dependencies.

#### Scenario: Identify a compression mechanism
- **WHEN** a compression mechanism is inventoried
- **THEN** its row records each required field and source file/line evidence
- **AND** `agnostic_conglomerator.py` and `conversation_compression.py` are marked removal candidates without removing either mechanism in this change

### Requirement: Persistence inventory SHALL classify all reviewed runtime JSON dumps
The persistence inventory SHALL classify every direct `json.dump(` call site in `core/`, `updates/`, `utils/`, `web/`, and `main.py` as persisted state, debug/log output, or temporary output.

#### Scenario: Reproduce the persistence inventory count
- **WHEN** `rg -c 'json\.dump\(' --glob '*.py' core updates utils web main.py | awk -F: '{ n += $NF } END { print n }'` runs at the recorded baseline SHA
- **THEN** it reports 84 call sites
- **AND** the inventory identifies each site by source file and line and links persisted-state findings to FR-24

### Requirement: Budgets SHALL be ratified before candidate measurement
The P0 ledger SHALL record the four ratified hard rules and the 16 numeric budgets as unproposed until derived from baseline reference captures in tasks 2.1-2.3, each as a stated margin over its measured baseline with the method recorded, and ratified by the Overseer under the owner's standing instruction. Candidate measurement SHALL remain blocked until task 1.10b is complete; a failed result SHALL NOT be converted to PASS by retrospective relaxation.

#### Scenario: Derive and ratify budgets before a candidate measurement
- **WHEN** a candidate measurement is scheduled after the baseline reference captures
- **THEN** the P0 record contains a stated-margin proposal and recorded derivation method for each of the 16 numeric budgets
- **AND** the Overseer has ratified every numeric budget before the measurement begins
- **AND** candidate measurement remains blocked until task 1.10b is complete

### Requirement: P0 fixtures SHALL state expected outcomes and evidence limits
The P0 fixture manifest SHALL map the scenarios in section 16 of `plans/v2-narrator.md` to expected outcomes, party shape where applicable, and known baseline results.

#### Scenario: Review a P0 fixture
- **WHEN** a fixture is included in the manifest
- **THEN** it identifies its expected outcome and records observed baseline failures without attributing untested causes

### Requirement: Debug baseline logging SHALL preserve model-bound bytes
Per-block byte counts and cached-token logging SHALL be gated by a dedicated `debug_config.py` category. Narrator assembly SHALL report named block counts in UTF-8 content bytes without changing the outgoing messages.

#### Scenario: Compare logging disabled and enabled
- **WHEN** the same fixture request is assembled with the debug category disabled and enabled
- **THEN** the bytes sent to the model are identical
- **AND** the proof test passes with the category in both states

#### Scenario: Compare against current router-bound goldens
- **WHEN** seeded 1-PC and four-PC fixtures each assemble an ordinary, retry, location transition, and normal combat request
- **THEN** the outgoing message lists match the approved current goldens, including ordering, roles and UTF-8 bytes

### Requirement: Reference captures SHALL cover both party shapes under primary review
The baseline capture phase SHALL include 1-PC and 4-PC reference captures judged by the primary orchestrator under the `neq-capture-arena` rules.

#### Scenario: Run the gated reference captures
- **WHEN** FR-16 has merged, FR-11 preflight is clean at the exact run SHA, and a live window is booked
- **THEN** the primary orchestrator runs and judges both party shapes in an isolated Capture Arena copy and preserves required per-run evidence before teardown
- **AND** the reference captures supply baseline data for task 1.10b and are not candidate measurements
- **AND** missing scenarios, timeouts, or failed assertions remain FAIL/BLOCKED rather than being waived

### Requirement: P2a manifest SHALL reserve empty P2b memory fields
The P0 manifest contract SHALL confirm that the P2a campaign bundle can carry bank-registry and ingestion fields empty until P2b provides their values.

#### Scenario: Construct the P2a manifest before P2b
- **WHEN** a P2a manifest is produced before P2b is available
- **THEN** its bank-registry and ingestion fields are present and empty
- **AND** the manifest does not claim that P2b service or ingestion work has completed

### Requirement: P0 documentation SHALL preserve overview and ADR ownership
This change SHALL NOT edit `plans/v2-narrative-overview.md` or accepted ADRs.

#### Scenario: P0 artifacts are reviewed
- **WHEN** the change's documentation diff is inspected
- **THEN** all new P0 deliverables are confined to `plans/v2-narrator-p0/`
- **AND** `plans/v2-narrative-overview.md` and ADR files are unchanged
