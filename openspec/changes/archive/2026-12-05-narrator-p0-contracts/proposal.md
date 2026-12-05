# Proposal

## Why

Narrator P0 needs one reviewed, reproducible contract baseline before P1/P2 work can safely share event identity, persistence, context, and campaign-portability seams. FR-12 extends P0 to fix these cross-track contracts once, while separating documentation work from the runtime measurements and live captures that still depend on owner decisions and prerequisite gates.

## What Changes

- Create a P0 documentation package under `plans/v2-narrator-p0/` covering the baseline audit, narrator-call/retry/compression/memory/context/save-export-switch inventory, event envelope, identity contract, hotspot seams, compression and persistence inventories, budgets/rubric, fixtures, known baseline failures, and the P2a manifest's empty bank-registry and ingestion fields.
- Require reproducible inventory commands and a recorded source SHA. The FR-12 persistence inventory covers the 84 direct `json.dump(` call sites in runtime roots `core/`, `updates/`, `utils/`, `web/`, and `main.py`; each is classified as persisted state, debug/log output, or temporary output and feeds FR-24.
- Record identity co-review/sign-off by the Narrator P1, Spatial S1, and Firelight G2 plan owners as a review task; this proposal does not sign on their behalf.
- Record OD-3 owner approval to run Narrator P0 in the main checkout as an implementation precondition; creating this proposal does not supply that approval.
- Reserve a final, separately gated baseline phase for `# TABLETOP MODE:` debug-only per-block byte counts and cached-token logging, an on/off byte-identity proof, and primary-judged 1-PC and 4-PC reference captures. Logging code lands in this change only after FR-16 merges; captures remain blocked until FR-11 preflight, owner-ratified budgets, and a booked live window.
- Treat renaming Narrator gates N0-N6 to P0-P6 as an FR-02/OD-8 dependency and ordering note only; it is not part of this change.
- Do not edit `plans/v2-narrative-overview.md`, ADRs, or product code as part of this planning request. Overview ownership remains unchanged.

## Capabilities

### New Capabilities
- `narrator-p0-contracts`: Reproducible P0 contract, inventory, review, budget, fixture, and gated-baseline deliverables for the V2 Narrator.

### Modified Capabilities
- None. This change adds a P0 planning/verification contract and does not revise existing runtime capability requirements.

## Impact

The planned deliverables are documentation under `plans/v2-narrator-p0/` plus, only in a later gated phase of this same change, a debug-category logging seam and byte-identity test. No LLM provider plumbing or gameplay mechanics change is authorized by this proposal. The logging-on/off proof must establish byte-identical model-bound messages; the later capture phase must cover both the 1-PC regression floor and the four-PC primary shape under the repository's Capture Arena rules.

Owner decisions still required before implementation or dependent measurement are OD-3 approval to run Narrator P0 in the main checkout, numeric request/worker/context/latency/cost budgets and the quality/performance rubric, and review/signatures on the shared identity contract. Any work requiring an edit to the overview or an ADR, or any live capture before FR-16 and FR-11 conditions are met, is a stop point rather than implied scope.
