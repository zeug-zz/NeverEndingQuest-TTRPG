# Proposal

## Why

Firelight G1 must establish whether pinned Firelight can meet the agreed turn-latency budget and how its world projection maps to the fork before any bridge or cutover work begins. The toolchain, source/checksum procedure, and G0 budget are ratified, and OD-3 is approved for bounded offline phase 3 on the FR-12 1-PC and 4-PC baselines `fr12-narr-p1-06` and `fr12-narr-p4-06`. Both baselines are now available; measurement still requires a frozen sample-count/warm-up method.

## What Changes

- Define one procedure capability for a proposal-gated, offline G1 spike, with evidence requirements for the 1-PC, four-PC, and 10,000-item cases and for each G0 gap.
- Propose Go 1.27.1 as the compiler/build toolchain, based on ADR-0033. Record the module's Go 1.23 directive, standard-library-only dependency basis, and reproducible build flags; require owner approval before use.
- Request owner confirmation of the exact v0.1.0 release download. The repository identifies tag `v0.1.0` and commit `e807382cac6d8686a664b5a53f4621ea4b9865ff`, and names published `SHA256SUMS`, but does not identify an exact download URL or asset name; those are `UNKNOWN`.
- Record the ratified G0 latency budget and require an immutable sample-count/warm-up method in the run manifest before measurement; prohibit retrospective relaxation.
- Record OD-3 authorization and its limits: use a project-local `tmp/` build verified against the published `SHA256SUMS` and pinned commit, run offline with no network and no installed binary, and use the approved FR-12 1-PC and 4-PC baselines for their respective party shapes.
- Keep spike tooling in `scripts/` and generated artifacts in disposable `tmp/` copies only, with no runtime hook and no use of an installed campaign. The approved replay sources are the FR-12 1-PC and 4-PC baselines `fr12-narr-p1-06` and `fr12-narr-p4-06`.
- Request the owner/overview owner to maintain the G1 row in overview s10.3. A pending G1 row already exists there; this change will not edit or duplicate it.

## Capabilities

### New Capabilities

- `firelight-g1-offline-spike`: Defines the approval gates, isolation, measurements, evidence, and ownership boundary for the offline G1 spike.

### Modified Capabilities

- None.

## Impact

Implementation adds only the offline spike helper under `scripts/` and disposable evidence under the run's `tmp/` directory. It adds no runtime hook, dependency, provider call, installed-campaign access, or change to Python's authority over canonical state and PC/NPC identity. The corpus includes seeded Capture Arena party shapes and a synthetic 10,000-item world; replay provenance uses the supplied FR-12 baselines for both party shapes.

Primary authority: `plans/v2-fable-review.md` (OD-3 and FR-13), `plans/v2-firelight.md` (G1), `plans/v2-firelight-g0/design.md` (receipt seam, latency proposal, and corpus), `plans/v2-firelight-g0/gap-inventory.md`, ADR-0033, `plans/v2-narrative-overview.md` s10.3, `plans/v2-narrator.md` (no retrospective relaxation), and `AGENTS.md`.
