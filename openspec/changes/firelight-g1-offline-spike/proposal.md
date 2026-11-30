# Proposal

## Why

Firelight G1 must establish whether pinned Firelight can meet the agreed turn-latency budget and how its world projection maps to the fork before any bridge or cutover work begins. FR-13 and OD-3 make the toolchain, exact release download, and budget owner decisions prerequisites; this proposal records those choices for ruling and authorizes no download or measurement.

## What Changes

- Define one procedure capability for a proposal-gated, offline G1 spike, with evidence requirements for the 1-PC, four-PC, and 10,000-item cases and for each G0 gap.
- Propose Go 1.27.1 as the compiler/build toolchain, based on ADR-0033. Record the module's Go 1.23 directive, standard-library-only dependency basis, and reproducible build flags; require owner approval before use.
- Request owner confirmation of the exact v0.1.0 release download. The repository identifies tag `v0.1.0` and commit `e807382cac6d8686a664b5a53f4621ea4b9865ff`, and names published `SHA256SUMS`, but does not identify an exact download URL or asset name; those are `UNKNOWN`.
- Propose the G0 latency budget and its measurement basis; require ratification before any measurement and prohibit retrospective relaxation.
- Keep OD-3 authorization to run the later spike in the main checkout explicit and pending; this proposal does not grant execution authorization.
- Keep any later spike artifacts in `scripts/` and disposable `tmp/` copies only, with no runtime hook and no use of an installed campaign. The recorded-session source is `UNKNOWN`; no source is named in the repository planning documents.
- Request the owner/overview owner to maintain the G1 row in overview s10.3. A pending G1 row already exists there; this change will not edit or duplicate it.

## Capabilities

### New Capabilities

- `firelight-g1-offline-spike`: Defines the approval gates, isolation, measurements, evidence, and ownership boundary for the offline G1 spike.

### Modified Capabilities

- None.

## Impact

This proposal adds planning artifacts only under this change. It does not change product code, scripts, plans, ADRs, `AGENTS.md`, the overview, runtime behavior, dependencies, or campaign state. The planned evidence uses disposable seeded Capture Arena copies for both 1-PC and four-PC parties; Python remains the authority for canonical state and PC/NPC identity. No provider calls are in scope.

Primary authority: `plans/v2-fable-review.md` (OD-3 and FR-13), `plans/v2-firelight.md` (G1), `plans/v2-firelight-g0/design.md` (receipt seam, latency proposal, and corpus), `plans/v2-firelight-g0/gap-inventory.md`, ADR-0033, `plans/v2-narrative-overview.md` s10.3, `plans/v2-narrator.md` (no retrospective relaxation), and `AGENTS.md`.
