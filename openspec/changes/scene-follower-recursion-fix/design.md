# Design

## Context

See proposal.md for motivation and the spec delta for observable outcomes. The current cycle is `follower_visible_in_strip()` at `utils/scene_follower_state.py:244-250` calling `follower_is_scene_present()`, which can call back at lines 297-307. Its fallback evaluates `follower_visible_in_strip(record)` before checking whether the disposition is in the fallback set, so records with no lifecycle/disposition recurse.

Direct callers and internal edges found by repository-wide search:

- `follower_visible_in_strip`: the helper's call to presence at `utils/scene_follower_state.py:249`; travel selection at `utils/scene_follower_state.py:424`; the party strip consumer at `web/extensions/tabletop_socket_handlers.py:619`; and the failing source-identity test at `scripts/test_narrator_location_exclusivity_guards.py:630`.
- `follower_is_scene_present`: the helper's fallback call to strip visibility at `utils/scene_follower_state.py:301`; travel selection at `utils/scene_follower_state.py:413`; the authoritative state packet at `utils/authoritative_state_packet.py:274`; and DM Note projection at `utils/multi_pc_dm_note.py:437`.
- There are no direct calls from `core/`; `core/ai/action_handler.py:827,989` normalizes follower records. Existing consumer coverage is in `scripts/test_scene_follower_transition_sync.py` and `scripts/test_mechanical_followthrough_hardening.py::TestSceneFollowerStripEmission`.

## Goals / Non-Goals

**Goals:**

- Make presence and strip classification return stable booleans for records with omitted optional fields.
- Preserve existing outputs for non-recursing records, hidden-state precedence, and supported traveling-follower classifications.
- Verify consumers with both 1-PC and 4-PC party fixtures without adding party-size gates.

**Non-Goals:**

- Change follower schemas, persisted record shape, caller APIs, or Python ownership of state.
- Edit strip, DM Note, authoritative-state, action-handler, or any FR-11 hash-bound production file.
- Run provider-backed tests or live gameplay captures.

## Decisions

1. **Break the cycle inside `utils/scene_follower_state.py`.** Presence and strip visibility MUST be derived from normalized record fields through a non-recursive decision path. A small private field-level evaluator or equivalent direct checks may be used; callers and persisted records remain unchanged. Cleanup states remain higher priority than explicit visibility.
   - **SHOULD:** Prefer one small non-recursive field evaluator over duplicated classification branches.
   - **Alternative considered:** remove the presence gate from strip visibility. This is smaller syntactically but risks surfacing hidden or absent followers, so it is rejected.
   - **Alternative considered:** make scene presence depend only on lifecycle/travel states. This would drop existing friendly/neutral/hostile and explicit-visibility behavior, so it is rejected.

2. **Add the provider-free helper test before the fix.** Use the existing failing record shape (identity, current location, source identity, `visible_in_strip: true`, no lifecycle/disposition) and a minimal identity-only record. Characterize non-recursing outputs before changing behavior, including `lifecycle_state: "present"` (present, not strip-visible), `disposition: "guarded_guide"` (present and strip-visible), and a hidden cleanup state (absent and not strip-visible).

3. **Verify actual consumers with party-size fixtures.** Exercise the strip emission path and the present-follower projections in the authoritative packet and DM Note with otherwise equivalent 1-PC and 4-PC parties. Existing travel-sync and DM Note tests remain part of the focused regression. The same follower record must project consistently in both party shapes.

4. **Treat quarantine removal as a gated outcome, not an assumption.** The current direct run reports 44 tests and 7 errors: one recursion failure and six `ModuleNotFoundError: config` failures. The manifest also marks the file with `provider_network_markers: ["together"]` and `needs_config: true`. Keep it quarantined unless the whole file is demonstrated provider-free and passes in a clean Linux CI checkout; otherwise retain the quarantine or split only independently provider-free coverage.

## Risks / Trade-offs

- [Risk] A refactor could change precedence among explicit visibility, lifecycle state, and disposition -> lock the known non-recursing outcomes in characterization tests and assert cleanup states still suppress visibility.
- [Risk] A local pass may not establish the quarantined file's CI suitability -> require the complete clean Linux run and provider-free classification before changing its manifest tier.

## Migration Plan

No persisted data or schema migration is required. Rollback is reverting the single utility behavior change and its tests; no capture or campaign-state reset is needed.
