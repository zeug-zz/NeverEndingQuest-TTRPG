# Proposal

## Why

At the same table, changing character on one player page currently changes everyone else's sheet and can invalidate what they are writing. Give friends joining from Safari or Chrome on their Macs a page where they can follow the story, compose during narration, and send as their own chosen party member.

## What Changes

- Each browser remembers its own character choice and keeps its unsent text independent of host, combat, and other browsers' selections. Sending explicitly names that character; Python admits and resolves the turn using the existing runtime.
- For the Mac proof, players send only ordinary gameplay text (narrative speech and actions). Local commands and answers to host-owned prompts, including interactive level-up, remain with the host. A send returns busy immediately while trusted host work owns or is waiting for the input slot. Host controls, CLI input, and lifecycle narration retain their existing behavior.
- **BREAKING:** Replace the remote shared active-PC revision precondition with exact character binding on send. Bump the player wire protocol in lockstep with the bundle; retain the host's canonical selection and revision for existing consumers.
- Mirror `web/templates/game_interface.html` using existing player data: place/time bar, party strip that becomes initiative in combat, story and composer on the left, Character on the right (below on narrow screens). Use the host page's visual values and wording; omit unsupported features and host tools.
- Two ordered commits: browser-local choice, drafts, and secure admission; then the mirror and a static invented-data sample under `tmp/`.
- No new endpoints, dependencies, accounts, PC locks, projection fields, portrait work, or video. Defer inventory, spells, companions, journal, dice results, and story pictures. Verification is offline; no browser, server, model, release, or N4 work.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `gameplay-sync` (`openspec/specs/gameplay-sync/spec.md`): replace shared browser selection and stale-revision input admission with a strict, explicitly character-bound protocol and existing single-flight admission.
- `react-player` (`openspec/specs/react-player/spec.md`): define browser-local choice and drafts and the player-safe host mirror.

## Impact

Reuse the player application, typed projections, host input and combat, and React client. Preserve `player-access`, `player-capabilities`, and the facilitator's canonical selection in both the 1-PC and 4-PC cases, with two authenticated clients tested in process.

Target about 250 changed product lines across both commits; report first if secure completion needs more. N4 keeps its existing contract and artifacts pending separately authorized reconciliation.

References: [V2 network plan, phases 1–2](../../../plans/v2-server-client-network.md#phase-1---secure-player-boundary-and-typed-shared-contract) and [V2 narrative overview, build ledger](../../../plans/v2-narrative-overview.md#10-build-ledger). On `ece5896c`, `neq-b-players-page-20270101` governs commit 1 and `neq-b-players-page-mirror-20270101` replaces commit 2 only.
