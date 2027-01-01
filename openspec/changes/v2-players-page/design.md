# Design

## Context

Baseline `ece5896c`, `feat/players-page`: `neq-b-players-page-20270101` governs commit 1; `neq-b-players-page-mirror-20270101` governs commit 2. See [V2 network phases 1–2](../../../plans/v2-server-client-network.md#phase-1---secure-player-boundary-and-typed-shared-contract), the [narrative build ledger](../../../plans/v2-narrative-overview.md#10-build-ledger), and the [engineering baseline](../../../plans/v2-engineering-baseline.md#n3n4-and-independent-gate-routing).

## Goals / Non-Goals

One Python runtime and one input path. The browser owns its preference and unsent writing; Python owns shared state, mechanics, and publication. No second runtime, ownership registry, projection expansion, or combat rules change.

## Engineering constraints

- Policy: senior-coding-standards r0.1.0.
- Profile: production for shared runtime/client; lightweight for the disposable static sample only.
- Constraints: SCS-LEAN-01/05 reuse canonical state and input; SCS-ARCH-02 host owns admission handoff; SCS-SAFE-01/SEC-01 fail closed; SCS-TEST-01/04 characterize and verify offline before handoff. No exceptions.

## Decisions

1. **Commit 1 — browser and wire.** In `App.tsx`/`player-store.ts`, remember only the exact roster name locally (in-page fallback; sole member may default). Keep draft text page-local through events and reconnect, clear it on logout, and bind it to the original character. Match acceptance to the submitted draft and preserve later edits. A server-side choice store adds no authority. In `contracts.py`, `gateway.py`, `sync.py`, `app.py`, `player-protocol.ts`, version and manifest consumers, use exact protocol v2: remove only `active_character_revision` from input and `expected_revision` from selection. Keep `player.active_pc.select` allowlisted, authenticated, bounded and requester-only; the UI can select without emitting. Preserve handshake, WebSocket-only transport, projections, replay/session limits, receipt identity, and deliberate recovery after uncertainty; no v1 fallback.
2. **Commit 1 — admission and consumption.** Reuse the gateway, host queue and canonical guards. Validate current session, startup, exact membership, permission and single flight before effects. Carry the trusted speaker to consuming gameplay/history; use `set_active_pc_checked` for any needed canonical write, with host state and in a proven host-owned seam. A write under the player admission lock alone does not pin the actor. Keep the selected speaker distinct from the combat actor; combat owns its existing phase and initiative rules. No failed admission may change selection, echo, or enqueue; do not publish a rollback to mask a partial failure. Keep locks short and nonblocking for player admission; preserve bounded work, timeouts and cancellation without new queues or retries.
3. **Commit 2 — mirror.** Reuse `App.tsx`, `player.css` and the typed projections. Take spacing, palette, type stacks and wording (e.g. “Character”, “Send”) from `web/templates/game_interface.html`, without importing the template, host handlers, or external assets. Use `party.world` place/time, party or combat order in the same strip, story on the left with composer below and Character on the right (below on narrow screens). Follow the latest attributed story entry without stealing focus. Keep writing available during narration. Render only available data, using existing safe text and portraits. Provide the double-clickable, self-contained invented-data `tmp/v2-players-page-sample.html` for owner review.

## Risks / Trade-offs

- **Actor handoff:** the host `set_active_character` route can write independently. `main.py` reads before prompting and reloads after local dispatch; `conversation_utils.py` also derives history metadata from the active PC. `core/combat/turn.py` separately resolves tagged speakers and applies phase/actor gates. Verify attribution and effects through consumption despite host selection, with no new combat authority.
- **Single flight:** `runtime_gateway.py` combines a busy probe and queue size, while `WebInput.readline` dequeues independently and the facilitator producer does not share the gateway lock. A gateway-only lock does not suffice. Prove one host-owned reservation across both producer paths with offline barriers: host work first and player admission first, including dequeue and handoff to waiting host work. Player sends return busy without waiting on a lock while trusted host work owns or waits for the slot; an already admitted player turn keeps its reservation through consumption.
- **Facilitator dispatch:** For the Mac proof, preserve source authority at the shared input boundary. Only narrative speech and actions are eligible for player admission; deny local commands generically before enqueue, and keep host-owned prompts (including interactive level-up) exclusive to trusted input. Preserve existing host controls, CLI dispatch, and lifecycle narration. Stop for a ruling if this cannot be enforced within scope; report the measured aggregate product-line count before exceeding about 250.
- **Gate coupling:** N2 consumers of the old wire contract need a fixture/selector review. N4 S2/S4/S5 still assume shared selection/revision; all N4 artifacts, code, digests and verdicts are out of scope. No Safari/Chrome layout or Mac tunnel behavior is verified offline.

## Migration Plan

Update server, client, build metadata and in-scope protocol fixtures together in commit 1; mismatches fail closed. Roll back with a matching old server and bundle; no saved-state migration or release here. Commit 2 consumes the same contract.
