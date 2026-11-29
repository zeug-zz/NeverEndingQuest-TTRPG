# Memory Pilot P0 Budget Contract

Status: Proposed quality/resource measurement contract; no baseline metric or
candidate measurement is claimed here.
Record date: 2026-11-30.

Owner ratification record: ruling neq-w1-fr14-owner-tasks-20261130 (Overseer as owner proxy, 2026-11-29T23:13:56Z)
Approved before measurement: none yet (all pending)
Section 10.3 disposition: OWNER UPDATE APPROVED
The follow-up one-row docs PR will update the status-table row after FR-14 PR #187 merges, citing the FR-14 PR (#187) and contracts. Reference: plans/v2-narrative-overview.md:917, with the short status phrase 'scope correction follows'.

## Contract rules

- Keep hard safety gates, inherited fixture caps, and proposed quality/resource
  thresholds separate. The inherited caps are fixture limits, not production
  prompt, storage, or runtime budgets (`plans/neq-world-handover.md:571-575`;
  `fixtures.md:452-467`).
- Every unratified quality or resource threshold is PENDING OWNER RATIFICATION.
  Derive proposed thresholds from measured baselines and obtain Overseer
  ratification before any candidate run. No retrospective relaxation may turn
  a failure into a pass (`plans/v2-memory-pilot.md:340-349`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- This P0 performs no provider calls, candidate runs, runtime tests, installed
  database/campaign access, producer contact, or full-corpus processing
  (`openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`;
  `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:37-49`).

## Code-baseline SHA

- Code-baseline SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
- The code SHA identifies the planning checkout merge-base; it is distinct from
  both data-copy hashes (`fixtures.md:8-15`).

## Disposable copy paths and hashes

- Disposable copy `tmp/memory-pilot-p0/memory.db`: SHA-256
  `fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5`.
- Disposable copy `tmp/memory-pilot-p0/world_narrative_seed.db`: SHA-256
  `d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6`.
- These are the identities recorded by `fixtures.md:8-18`; this budget
  authoring task did not open either SQLite copy.

## Reproduction commands

- Reproduce the fixture manifest with the repository-root command in
  `fixtures.md:20-117`. The command reads only the seed copy using SQLite
  `mode=ro&immutable=1`, checks both copy hashes before and after, and emits
  IDs and hashes only (`fixtures.md:20-26,28-117`).
- The historical aggregate-copy audit command is recorded in
  `baseline-audit.md:515-612`; it is limited to the two named disposable copies
  and was not run for this budget document.
- A missing or mismatched copy is a stop condition. Do not obtain a replacement
  from an installed source (`baseline-audit.md:431-442`).

## Measured scope

- The delivered manifest records 240 source-derived rows and SHA-256
  `62910b3239c2e0b6db6544d4b08335c63d2c64d1b76021ae2beef014c34ccb0a`.
  This shape/identity observation is not a semantic, coverage, or performance
  baseline (`fixtures.md:119-131,142-155`).
- No baseline values for the quality/resource metrics below, candidate
  measurement, or provider-backed evaluation are recorded here
  (`fixtures.md:121-126`; `plans/v2-memory-pilot.md:340-349`).
- The measured case scope is the seven TITAN-shaped scenarios at
  `fixtures.md:416-432` and applicable MB2 B3/B4/B5/B9 cases at
  `fixtures.md:434-450`. Use those fixture IDs and scenario names by reference;
  do not duplicate source fragment text.

## Privacy

- Record only public-safe case names, existing fixture IDs, hashes, aggregate
  measurements, and required reproduction paths. Never reproduce source
  narrative or fragment text, raw detail values, private campaign/player names
  or IDs, prompts, credentials, or source-book identities
  (`fixtures.md:133-140`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- The producer request is WITHDRAWN and non-actionable. Do not contact the
  producer or initiate an export (`handoff-receipt.md:5-14,23-26`).
- No metric, budget, or receipt authorizes a provider call in P0
  (`openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`;
  `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:37-49`).

## Hard safety gates

These are categorical hard gates from the baseline audit, not proposed
statistical thresholds:

| Gate | Required outcome |
| --- | --- |
| Data preservation | Zero data loss (`baseline-audit.md:370-375`). |
| Privacy | Zero unauthorized disclosure (`baseline-audit.md:370-375`; `fixtures.md:133-140`). |
| Forbidden knowledge | Zero forbidden-knowledge leaks. |
| Human review | Human review of every mandatory scenario. |
| Grading authority | LLM grading is never sole authority for PASS. |
| Seed integrity | Zero seed mutation; pre/post identity is unchanged (`baseline-audit.md:370-375`; `fixtures.md:111-115`). |
| Completion truthfulness | No partial success: an incomplete or interrupted operation must not be reported as complete (`baseline-audit.md:342-350,370-375`; `plans/v2-module-builder.md:408-413,560-566`). |
| Mechanical authority | No invented mechanical authority; memory is not allowed to change Python-owned mechanical state (`plans/v2-memory-pilot.md:57-62`). |

Any observed hard-gate violation is FAIL. If evidence is missing or ambiguous,
the result is BLOCKED; missing evidence never proves a gate passed.

## Inherited fixture caps

These are inherited per-canonical-fixture limits only. They are not a
production prompt budget, runtime retrieval budget, token threshold, or storage
target (`plans/neq-world-handover.md:571-575`;
`fixtures.md:454-458`).

| Limit | Inherited cap |
| --- | --- |
| Selected atoms | At most 8 per fixture. |
| Components | At most 24 per fixture. |
| Evidence entries | At most 16 per fixture. |
| References | At most 16 per fixture. |
| Canonical fixture size | At most 12 KiB per fixture. |

Do not raise, combine, or reinterpret these caps as a candidate threshold
without a separately ratified contract.

## Proposed quality and resource measurements

The measurement method and workload must be fixed before baselining. Report
observations, denominators, distributions where applicable, environment, code
SHA, fixture identities, failures, and missing evidence. The threshold column
is intentionally pending for every unratified metric; no target number or
margin is supplied here.

| Metric | Unit and method | Threshold status |
| --- | --- | --- |
| Relevance | Per-fixture human judgment against a predeclared information need. Record relevant selections, irrelevant selections, misses, and the fixture IDs/hashes supporting each judgment. Do not treat a count or score as a pass without ratification (`plans/v2-memory-pilot.md:340-349`). | PENDING OWNER RATIFICATION |
| Continuity | Per predeclared continuity anchor, record preserved, missing, contradicted, or not assessable; report counts by scenario and the evidence reference for each anchor (`plans/v2-memory-pilot.md:318-338,340-349`). | PENDING OWNER RATIFICATION |
| Unsupported assertions | Assertion count and rate per evaluated output; identify the assertion class and whether support is absent, ambiguous, or contradicted. The denominator and annotation rule must be frozen before measurement (`plans/v2-memory-pilot.md:340-349`). | PENDING OWNER RATIFICATION |
| Provenance completeness | Claim-level records and complete-record fraction. Verify that seed-derived claims preserve the exact seed/fixture identity and transformation/evidence references; list missing or invalid links (`plans/v2-memory-pilot.md:158-160,184-189,340-349`). | PENDING OWNER RATIFICATION |
| Latency | Milliseconds per named operation; use a monotonic clock with a fixed workload and environment, and report the sample distribution including p50 and p95. Freeze operation boundaries, machine, and warm/cold protocol before baseline measurement (`baseline-audit.md:361-375`). | PENDING OWNER RATIFICATION |
| Tokens | Token count per named input/output or persisted payload, using a pinned offline tokenizer and version selected before measurement. Report input and output separately. No provider call is permitted in P0 (`plans/v2-memory-pilot.md:120-122`; `openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`). | PENDING OWNER RATIFICATION |
| Cost | Currency per run, if a later separately authorized phase uses provider receipts or an approved cost model. P0 makes no provider calls and records no cost baseline; no provider-backed evaluation is authorized here (`openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`; `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:37-49`). | PENDING OWNER RATIFICATION |
| Storage | Bytes per canonical fixture and named package/database artifact. Record serialized and on-disk sizes separately under a fixed representation; do not infer a production storage cap from the inherited fixture cap (`plans/v2-memory-pilot.md:120-122`; `plans/neq-world-handover.md:571-575`). | PENDING OWNER RATIFICATION |
| Import/recovery time | Seconds per named import, recovery, or restore attempt, measured from the predeclared start condition through integrity-checked completion or explicit failure/rollback. Record complete, failed, interrupted, and recovered outcomes separately; no such operation is run in P0 (`plans/v2-memory-pilot.md:305-317,340-349`; `baseline-audit.md:361-375`). | PENDING OWNER RATIFICATION |
| Operational complexity | Operator actions/decisions per predeclared runbook and scenario; also record unplanned interventions and hands-on time. Freeze the runbook and counting rule before baseline measurement (`plans/v2-memory-pilot.md:120-122,340-349`). | PENDING OWNER RATIFICATION |

## Baseline-to-candidate gate

1. Record a baseline for each proposed metric against the applicable named
   workload, fixture IDs/hashes, code SHA, machine, and frozen measurement
   method. The existing row-count and manifest observations are not quality,
   latency, token, storage, or recovery measurements
   (`fixtures.md:119-131`; `baseline-audit.md:361-375`).
2. Derive proposed thresholds and any stated margin from those recorded
   measurements. Do not invent values or transplant unrelated limits.
3. Submit the proposed values, evidence, units, workload, machine, sample
   population, and method for owner decision and Overseer ratification.
4. Keep each unratified threshold PENDING OWNER RATIFICATION and block any
   affected candidate run until ratification is recorded. Freeze the approved
   threshold before the run.
5. Preserve failed outcomes. No retrospective relaxation, denominator change,
   workload substitution, or scoring change may convert a failure into a pass
   (`openspec/changes/memory-pilot-p0-contracts/design.md:31-37`;
   `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).

The baseline procedure is a future measurement contract, not authorization to
run it during this documentation task.

## Owner

Budget ratifier: Overseer

The ruling records Overseer as owner proxy and requires threshold ratification
before candidate runs. The owner remains the human rater for live scenarios.

## Open decisions

- Derive every quality/resource threshold from a measured baseline and obtain
  owner/Overseer ratification before a candidate run
  (`plans/v2-memory-pilot.md:340-349`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- Fix the workload, machine, sample population, measurement method, and any
  applicable tokenizer or representation before baseline collection
  (`baseline-audit.md:361-375`).
- Any additional cross-track reviewers, if required beyond assigned roles.
- Seed rights/publication status and the future consumer boundary remain
  separate decisions (`fixtures.md:480-492`).

## Resolved by ruling neq-w1-fr14-owner-tasks-20261130

- Overseer is the budget ratifier; no threshold is approved before measurement.
- Section 10.3 is OWNER UPDATE APPROVED. A separate one-row docs PR will update
  the status-table row after FR-14 PR #187 merges, citing #187 and these
  contracts. Reference: plans/v2-narrative-overview.md:917 ('scope correction
  follows'). The overview is not edited in this change.

## Stop points

- Stop if either disposable-copy hash is missing or mismatched; do not recreate
  copies from an installed source (`fixtures.md:494-502`).
- Stop before installed database/campaign access, provider/network use,
  producer contact/export, full-corpus processing, mutation, runtime/gameplay
  tests, or an unratified candidate run (`fixtures.md:494-506`).
- Stop if a required workload, measurement method, evidence item, or owner
  ratification is absent or ambiguous. Record BLOCKED; do not substitute an
   unapproved path (`baseline-audit.md:431-442`;
   `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:33-42`).
- Do not edit `plans/v2-narrative-overview.md` in this change.
