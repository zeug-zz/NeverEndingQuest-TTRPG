# Proposal

## Why

The current memory store and party-transition helpers do not yet provide the P1 contract for canonical typed identity, events sourced from accepted commits, and recoverable local continuity. As a result, a party can lose the ordered meaning of a resurrection or promise, attach history by a name-derived identity, or leave a refreshed relationship packet stale; P1 defines the smallest shared foundation before later Narrator retrieval and Hindsight work.

## What Changes

- Extend the migration-managed memory schema to preserve canonical typed, scoped identities and a versioned committed-event envelope without making aliases authoritative or removing the existing JSON fallback.
- Extend ingestion contracts for previewable, resumable, idempotent historical backfill, retaining source-time distinctions and reporting unresolved identity or time attribution rather than fabricating links.
- Add committed-event/local-continuity behavior: rejected proposals produce no events; durable accepted sources carry recoverable source/effect evidence and have idempotent delivery; bounded local anchors reach the actual next request before any later Hindsight ingestion; and relationship projections are refreshed through their existing owner.
- Sequence the work as PR1 identity/migration, separately owned targeted FR-24 canonical-writer prerequisites, PR2 committed envelope/hooks, and PR3 backfill/local anchors/repair. Do not absorb the broader FR-24 inventory or redesign prompt policy. Any P1 local-anchor consumer wiring must wait for verified FR-23 Step 1 byte-identical 1-PC/four-PC evidence and use its named-block seam.
- Preserve the existing role-transition and source-selection contracts, including JSON-based gameplay when memory DB services are unavailable. Shared runtime behavior remains valid for a 1-PC party and multi-PC parties.

**Observable outcome:** after a confirmed canonical death/resurrection transition or an explicitly accepted, durably recorded NPC oath, local continuity can retain the ordered, source-linked event and its actual witnesses and make the bounded anchor available in the assembled next request before remote-memory ingestion. Current mechanical state still comes from canonical Python-owned state. The system neither reconstructs a transition from the latest state alone nor treats generic assistant prose or spoken words as proof of sincerity.

**Non-goals:** Hindsight service or provider integration, campaign/timeline portability, hybrid retrieval, Archivist/context compaction, general NPC-memory redesign, prompt-policy changes, broad atomic-write remediation, combat-engine changes, and live gate execution. This proposal does not authorize a live run.

## Capabilities

### New Capabilities

- `memory-committed-event-local-continuity`: Owns accepted-commit event capture, recoverable local delivery, bounded immediate anchors, perspective attribution, and repair of derived relationship projections; no existing capability covers this combined P1 behavior.

### Modified Capabilities

- `memory-foundation-schema`: Extend the schema contract for canonical typed/scoped identity and the committed-event envelope while retaining additive migration, temporal role, and JSON-fallback behavior.
- `memory-ingestion-idempotency`: Add preview/resume guarantees for historical backfill while preserving source/checksum deduplication, partial-entry failure reporting, and deferred linking.

## Impact

Likely implementation seams include `core/memory/memory_db.py`, `memory_ingest.py`, `party_transition_memory.py`, and retrieval; canonical character and accepted transcript writers; and the existing companion-memory projection path in `core/memories/companion_memory.py` and `core/ai/conversation_utils.py`. Current event/entity rows use name-derived IDs in ingestion and party transitions. `core/combat/turn_commit.py` receipts identify a committed turn but do not carry event effects; its normal-turn manifest carries staged resulting payloads and is persisted before character writes, while the trace-gated post-commit observer is best-effort. The current death-save ledger is in-memory, and the generic assistant transcript does not identify a typed accepted NPC utterance or its hearers. Combat-core edits remain SC-owned; any P1 integration must consume owner-approved durable source/effect evidence plus proof of commit and cannot infer a historical event from latest state, a receipt ID, or an observer. Targeted FR-24 writer prerequisites are separately owned and must precede PR2.

No new dependency or Hindsight service is introduced. Existing role-transition and backfill-source-selection capabilities remain unchanged. Preserve Python authority, 1-PC regression coverage, multi-PC attribution, scoped identity resolution, and the current JSON fallback; do not add party-size gates. Verify local-anchor delivery through the actual assembled outbound request only after FR-23 Step 1 has passed its byte-identical 1-PC/four-PC check; otherwise keep consumer wiring blocked and do not claim immediate continuity.

## References

- `plans/v2-narrator.md`, sections 7, 14, and 16: P1 contract, gate, C01-C19 matrix, budgets, and evidence.
- `plans/v2-fable-review.md`, FR-20, FR-23, and FR-24: PR order, byte-identical prompt seam, and separately owned writer prerequisites.
- `plans/v2-narrator-p0/identity-contract.md`, especially sections 2-4 and 7: accepted shared identity starting position that P1 must reconfirm or amend.
- `plans/v2-narrator-p0/event-envelope.md` and `budgets-and-fixtures.md`: envelope boundary, ratified budgets, deferred budget dimensions, and fixture ownership.
- `plans/v2-narrative-overview.md`, sections 7 and 10: release-line order and owner direction; this proposal does not authorize a live run.
- `plans/v2-engineering-baseline.md`: reviewed target checkout and routing snapshot, not a fresh verification or clean-tree claim.
