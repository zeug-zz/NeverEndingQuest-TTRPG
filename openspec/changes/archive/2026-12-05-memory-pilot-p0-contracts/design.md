# Design

## Context

See `proposal.md` for motivation and `specs/memory-pilot-p0-contracts/spec.md` for normative requirements.

The FR-14 baseline audit records immutable disposable copies at `tmp/memory-pilot-p0/memory.db` (SHA-256 `fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5`) and `tmp/memory-pilot-p0/world_narrative_seed.db` (SHA-256 `d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6`). Its source-file hashes are historical acquisition records, not permission to re-query their source files. The code-baseline SHA for this planning checkout is `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`; it is distinct from either data-copy hash.

Existing memory specs already own runtime schema, ingestion, retrieval, portability, save/restore, and worldline behavior. This capability owns only the P0 documentation contract and must not duplicate or amend those runtime requirements.

## Goals / Non-Goals

**Goals:**

- Produce three later P0 documents with a shared reproducibility and privacy header, then cross-check their identities, scope, ownership, pending decisions, and stop conditions.
- Define any later evaluation only for the delivered 240-fragment pilot, using recorded disposable-copy evidence and clearly labelled synthetic cases.
- Preserve hard safety outcomes while making every unratified quality or resource threshold visibly pending.

**Non-Goals:**

- Querying or refreshing data from an installed database or campaign, or copying an installed source into `tmp/`.
- Provider use, producer contact, a producer export, or a full-corpus job.
- Choosing owner-reserved numeric acceptance thresholds, changing the producer request, editing the narrative overview, or implementing runtime behavior.

## Decisions

1. **Use `fixtures.md`, `rubric.md`, and `budgets.md` as separate deliverables.** This maps one file to each outstanding 10.3 contract and keeps fixture identity, evaluation judgments, and resource decisions independently reviewable. Keeping all three in a single document was considered but would blur ownership and threshold status. The existing `baseline-audit.md`, `producer-request.md`, and `handoff-receipt.md` remain unchanged.

2. **Separate code identity from data identity.** Record the full code-baseline SHA `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, each `tmp/` copy path/hash, and the commands that use them. Do not describe the source-file hash recorded by the audit as a fresh measurement. If a required disposable copy is absent or fails a read-only integrity check, stop; do not recreate it from an installed source.

3. **Use explicit evaluation rows rather than inferred coverage.** The fixture document should map each source-derived or synthetic case to its input IDs, expected observable, measured field, privacy treatment, owning reviewer, and reproduction command. Use TITAN- and Module-Builder-shaped examples from the plans; do not claim the 240-fragment count alone proves coverage or semantic validity. The handover's caps of 8 atoms, 24 components, 16 evidence entries, 16 references, and 12 KiB per canonical fixture are inherited fixture limits only, not ratified prompt or production budgets.

4. **Keep safety gates distinct from proposed metric thresholds.** Carry forward the audit's hard gates: zero data loss, zero unauthorized disclosure, zero seed mutation, and no partial success. List quality and resource metrics named by the pilot plan (including relevance, continuity, unsupported assertions, provenance, latency, tokens, storage, import/recovery time, and operational complexity) with their measurement unit and method, but mark numeric target values `PENDING OWNER RATIFICATION` unless an owning plan already provides an applicable value. Do not invent a value or inherit an unrelated threshold. Any owner-approved threshold must be recorded before its candidate measurement; later changes cannot turn a failed result into a pass.

5. **Keep the rubric evidence-led and reviewer-owned.** Separate deterministic checks from human judgments of narrative usefulness and causal coherence. Identify the reviewer role for each judgment and record missing, ambiguous, rejected, and failed cases rather than silently excluding them. Automated or LLM-assisted grading may not be the sole pass authority. Provider calls are outside this P0 scope, so no rubric result may imply live model evaluation.

6. **Treat owner decisions as gates, not authoring assumptions.** Leave threshold ratification, naming any cross-track reviewers not already assigned, and the exact wording/action for the 10.3 scope correction to the owner. The change may prepare the request but must not edit the overview or represent those decisions as complete. A single combined overview edit was rejected because the user explicitly reserves it as an owner action.

7. **No migration or rollback applies.** This is a documentation-only change. The future document-writing tasks do not authorize the present planning session to write under `plans/`; any measurement stops at the first prohibited data source, provider or producer action, or owner-only decision.

## Risks / Trade-offs

- [Risk] Historical snapshot hashes could be mistaken for current source state -> Label them as recorded disposable-copy identities and keep source-file hashes explicitly historical.
- [Risk] A proposed metric could be mistaken for an approved threshold -> Use the exact `PENDING OWNER RATIFICATION` label and block candidate measurement until an owner records the value.
- [Risk] Pilot content could expose private or unpublished material -> Keep raw private campaign narrative, private identifiers, local paths, and unapproved source text out of fixtures and reports; use public-safe IDs or synthetic cases.
- [Trade-off] Without producer contact or provider evaluation, P0 cannot establish full-corpus coverage or live narrative quality -> State those limits rather than expanding scope or claiming acceptance.

## Pending Owner Decisions and Stop Points

- Ratify exact numeric thresholds and the workload, machine, sample population, and evaluation method before candidate measurements.
- Name any additional Narrator, TITAN, or Module Builder reviewers whose ownership is not established by the cited plans.
- Clarify the exact section 10.3 correction referred to by "scope correction follows" and decide separately whether to update the overview.
- Stop if work requires reading or copying from an installed database or campaign, a provider call, producer interaction/export, full-corpus processing, or any other owner ratification. Record the blocker; do not work around it.

## Closeout disposition (ruling neq-w1-fr12-14-closeout-20261205, 2026-12-05)

- FR-14: Numeric thresholds remain PENDING OWNER RATIFICATION. The read-only baseline measurement is DEFERRED to Pilot P1, which must propose and get its thresholds ratified before any candidate measurement. P0 closes as the delivered documentation contracts.
