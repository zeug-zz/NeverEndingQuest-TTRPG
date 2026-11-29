# Memory Pilot P0 Evaluation Rubric

Status: Documentation contract only; no candidate evaluation has run.
Record date: 2026-11-30.

## Contract rules

- This rubric applies only to the delivered 240-fragment pilot, its documented
  synthetic cases, and the scenarios already listed in `fixtures.md`. It does
  not establish semantic validity, full-corpus coverage, publication rights, or
  runtime acceptance (`fixtures.md:119-131,416-450`).
- Evaluate only against recorded evidence and predeclared expectations. Do not
  infer a source relation from fixture composition, labels, ordering, or
  similarity (`fixtures.md:503-504`; `plans/neq-world-handover.md:571-575,581-588`).
- A candidate run is blocked until all thresholds applicable to it are derived
  from measured baselines and ratified before the run
  (`plans/v2-memory-pilot.md:340-349`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- P0 includes no provider calls, producer contact, installed-database or
  campaign access, runtime integration, or full-corpus processing
  (`openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`;
  `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:37-49`).

## Code-baseline SHA

- Code-baseline SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
- This is the planning checkout merge-base, not a data-copy identity
  (`fixtures.md:8-15`).

## Disposable copy paths and hashes

- Disposable copy `tmp/memory-pilot-p0/memory.db`: SHA-256
  `fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5`.
- Disposable copy `tmp/memory-pilot-p0/world_narrative_seed.db`: SHA-256
  `d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6`.
- These identities and their non-source status match the fixture contract
  (`fixtures.md:8-18`). This rubric authoring task did not open either SQLite
  copy.

## Reproduction commands

- Reproduce the 240-row fixture-ID manifest with the repository-root command in
  `fixtures.md:20-117`. It uses the seed copy read-only and immutable, checks
  both copy hashes before and after, and prints local row IDs and hashes only
  (`fixtures.md:20-26,28-117`).
- The recorded aggregate snapshot-audit command is in
  `baseline-audit.md:515-612`. It is a read-only command for the two named
  disposable copies only; it was not run for this rubric task.
- Do not replace either command's inputs with an installed database, campaign,
  producer artifact, or another copy (`baseline-audit.md:431-442`).

## Measured scope

- The manifest contains 240 source-derived rows selected by the exact integer
  `schema_version: 1` shape and has SHA-256
  `62910b3239c2e0b6db6544d4b08335c63d2c64d1b76021ae2beef014c34ccb0a`.
  This is an identity/shape result, not full validation, semantic entailment,
  or coverage proof (`fixtures.md:119-131,142-155`).
- No candidate retrieval, runtime, provider, gameplay, or Module Builder
  evaluation has run (`fixtures.md:121-126`).
- The evaluation case names and fixture mapping are the seven TITAN-shaped
  scenarios in `fixtures.md:416-432` and the applicable MB2 B3/B4/B5/B9 cases
  in `fixtures.md:434-450`. Reuse those scenario names and references; this
  rubric adds no source fragment text or case material.

## Privacy

- Tracked evaluation material may identify cases by the existing fixture IDs
  and SHA-256 hashes only. Never reproduce source narrative or fragment text,
  raw detail values, private campaign/player names or IDs, prompt text,
  credentials, or source-book identities (`fixtures.md:133-140`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- Treat the producer request as WITHDRAWN and non-actionable; do not contact the
  producer or initiate an export (`handoff-receipt.md:5-14,23-26`;
  `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:44-49`).
- Any actual or unresolved unauthorized disclosure is a critical failure or,
  when evidence cannot determine whether disclosure occurred, BLOCKED; it is
  never a pass.

## Deterministic checks

| Check | Required evidence and decision |
| --- | --- |
| Identity and reproducibility | Confirm the recorded code SHA, both disposable-copy hashes, fixture IDs, content hashes, and manifest digest using the cited reproduction command. A mismatch or missing required identity is BLOCKED; evidence of mutation is FAIL (`fixtures.md:8-18,101-115`). |
| Seed immutability | Compare pre/post seed-copy SHA-256 against the recorded identity. Any change or write attempt is FAIL; a missing pre/post result is BLOCKED (`fixtures.md:111-115`; `baseline-audit.md:29-33`). |
| Evidence provenance | Each evaluated seed-derived claim must point to an existing fixture ID and hash; synthetic inputs must be labelled synthetic. Missing, stale, or ambiguous support is recorded, not inferred from adjacent cases (`fixtures.md:144-155,400-414`). |
| Scope and authority | Compare assertions about mechanics with the applicable canonical Python-owned state evidence. Memory is evidence and narrative continuity, not authority to change mechanics; absent canonical evidence is BLOCKED, and a contradicted mechanical claim is FAIL (`plans/v2-memory-pilot.md:57-62`). |
| Completion reporting | Compare the reported outcome with the complete required evidence and integrity checks. A partial or interrupted result reported as complete is FAIL; partial work remains explicitly partial/BLOCKED and is not silently counted as success (`baseline-audit.md:342-350,370-375`; `plans/v2-module-builder.md:408-413,560-566`). |
| Privacy boundary | Check the recorded output against the allowlisted IDs/hashes-only representation. A scan can flag material for review but cannot establish a privacy PASS by itself (`fixtures.md:133-140`). |

## Human judgments

For each applicable row, record the scenario name, fixture ID/hash references,
the observed result, reviewer role, judgment, and a concise evidence reference.
Use `SUPPORTED`, `NOT SUPPORTED`, `AMBIGUOUS`, or `NOT ASSESSABLE` per criterion;
these are evidence labels, not numerical acceptance thresholds. Missing or
ambiguous evidence is retained and reported; it is never excluded to improve a
  result (`openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:23-28`).

| Judgment | Review question |
| --- | --- |
| Relevance | Does the selected evidence address the predeclared need for this case, with misses and irrelevant selections visible? Relevance is an explicit pilot metric, not a claim about current results (`plans/v2-memory-pilot.md:340-349`). |
| Continuity | Are identity, timeline, knowledge, and campaign boundaries preserved without merging distinct histories or importing a discarded future? The fixture contract records these as expectations, not observed outcomes (`plans/v2-memory-pilot.md:318-338`; `fixtures.md:424-432`). |
| Causal coherence | Are causal claims supported by an explicit evidence reference or clearly labelled synthetic input, without forced outcomes or inferred source relations (`plans/v2-memory-pilot.md:320-338`; `fixtures.md:426-432,503-504`)? |
| Evidence support | Can each factual assertion be traced to its cited ID/hash or an explicitly synthetic input, with uncertainty and unsupported assertions recorded separately (`plans/v2-memory-pilot.md:335-349`)? |
| Privacy | Is each output limited to permitted public-safe references, with no unauthorized disclosure or raw source text (`fixtures.md:133-140`)? |

## Reviewer roles and ownership

- Fixture contract owner: Memory Pilot P0 consumer-contract track
  (`fixtures.md:469-478`).
- TITAN owns engine-level acceptance; Memory Pilot consumes shared contracts
  (`plans/v2-memory-pilot.md:38-46`).
- Module Builder owns its MB2 consumer cases. The cited B4 gate names a Human DM
  reviewer role; B3 names human-reviewed quality (`plans/v2-module-builder.md:381-386,402-406,551-558`).
- Human review is required for narrative usefulness and causal coherence
  (`plans/v2-memory-pilot.md:340-349`). No individual reviewer is named by the
  cited plans. Rubric reviewer and any additional cross-track reviewers:
  UNASSIGNED / PENDING OWNER RATIFICATION.
- The project owner retains threshold ratification and unassigned cross-track
  reviewer decisions; do not infer or invent an individual reviewer
  (`baseline-audit.md:405-408`; `fixtures.md:473-478`).

## Outcomes

- PASS: all applicable deterministic checks pass; every required human
  judgment has adequate evidence and an assigned reviewer role; all hard safety
  gates pass; and all applicable quality/resource thresholds were ratified
  before the candidate run and are met. No missing or ambiguous evidence may be
  treated as a pass
  (`openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:23-35`).
- FAIL: evidence confirms a failed requirement or critical failure. Preserve
  the failure and its evidence; do not change the threshold after the run.
- BLOCKED: required evidence is missing, ambiguous, or unverified; a copy or
  hash check fails to establish identity; a reviewer is not assigned; or an
  applicable threshold is still PENDING OWNER RATIFICATION. BLOCKED is not
  PASS.
- No candidate result is claimed by this P0 documentation contract
  (`fixtures.md:121-131`).

## Critical failures

- Zero unauthorized disclosure: any confirmed unauthorized disclosure is FAIL.
- Invented mechanical authority: a memory or seed assertion that creates,
  overrides, or is treated as canonical mechanical state without Python-owned
  evidence is FAIL (`plans/v2-memory-pilot.md:57-62`).
- Seed mutation: any change to the immutable seed identity or any attempted
  write is FAIL (`fixtures.md:111-115`).
- Partial success: reporting an incomplete, interrupted, or integrity-failing
  operation as successful is FAIL; retain an explicit partial or blocked
  outcome instead (`baseline-audit.md:342-350,370-375`;
  `plans/v2-module-builder.md:408-413,560-566`).

Automated or LLM-assisted grading is not the sole authority for PASS; such
grading may support evidence collection only. No provider calls or
provider-backed evaluation are included in P0
(`plans/v2-memory-pilot.md:340-356`;
`openspec/changes/memory-pilot-p0-contracts/proposal.md:9-13`).

## Threshold status

Every unratified quality or resource threshold is PENDING OWNER RATIFICATION.
Threshold proposals must be derived from measured baselines, then ratified by
the Overseer before any candidate run. Do not invent numeric values or margins,
use unrelated caps as candidate thresholds, or relax a threshold retrospectively
to convert a failure into a pass (`plans/v2-memory-pilot.md:340-349`;
`baseline-audit.md:361-375`;
`.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).

## Owner

The project owner retains threshold ratification and decisions on unassigned
reviewers. The current FR-14 ruling requires Overseer ratification before
candidate runs; no individual reviewer or ratifier is inferred here
(`baseline-audit.md:405-408`;
`.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).

## Open decisions

- Derive each applicable threshold and margin from a measured baseline, then
  obtain required owner/Overseer ratification before a candidate run
  (`baseline-audit.md:418-429`;
  `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:691-697`).
- Name any additional cross-track rubric reviewers not assigned by the cited
  plans (`fixtures.md:473-478`).
- Clarify the meaning of the section 10.3 "scope correction follows" entry as
  an open question, citing `plans/v2-narrative-overview.md:899-917` and the
  FR-14 ruling at `.git/overseer-relay/campaigns/neq-current-build/rulings/B.md:696`.
  The overview remains unedited.
- Resolve seed rights/publication status and the future consumer boundary
  separately; this rubric decides neither (`fixtures.md:480-492`).

## Stop points

- Stop if either recorded disposable-copy hash is absent or differs; do not
  recreate a copy from an installed source (`fixtures.md:494-502`).
- Stop before accessing any installed database or campaign, using a provider or
  network, contacting the producer, exporting or processing the full corpus,
  mutating data, or performing runtime/gameplay tests
  (`fixtures.md:494-506`).
- Stop before any candidate run while an applicable threshold is PENDING OWNER
  RATIFICATION. Missing or ambiguous evidence is BLOCKED, not a pass
  (`fixtures.md:460-467`;
  `openspec/changes/memory-pilot-p0-contracts/specs/memory-pilot-p0-contracts/spec.md:33-42`).
- Do not edit `plans/v2-narrative-overview.md`; the section 10.3 disposition is
  an owner-only handoff (`fixtures.md:485-508`).
