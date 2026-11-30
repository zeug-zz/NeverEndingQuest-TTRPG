# Proposal

## Why

`follower_visible_in_strip()` and `follower_is_scene_present()` call one another for records without a lifecycle or travel disposition, producing `RecursionError` instead of scene-follower truth. The cycle was introduced in `d333f91d`; it now blocks the existing source-identity/strip test and can affect strip, DM Note, and authoritative-state consumers.

## What Changes

- MUST add a provider-free regression test that calls the real helpers with the minimal reproducing record before changing the helper implementation.
- MUST break the mutual recursion in `utils/scene_follower_state.py` while preserving existing visibility, hidden-state, and travel-state outcomes for supported records.
- MUST add 1-PC and 4-PC regression coverage for strip and scene-presence consumers. Python remains authoritative; no schema or party-size-gate changes are in scope.
- MUST remove the quarantine entry for `scripts/test_narrator_location_exclusivity_guards.py` only if the complete file passes provider-free in a clean Linux CI checkout. Otherwise keep it quarantined (or split only independently passing provider-free tests).
- No live gameplay captures are required. Do not edit FR-11 hash-bound files.

## Non-Goals

- MUST NOT change follower schemas, persisted record shapes, or party-size gates.
- MUST NOT edit consumers or FR-11 hash-bound files to work around the helper defect.
- MUST NOT run provider-backed tests or live gameplay captures.

The current worktree run of the quarantined file produced 44 tests with 7 errors: the target test recurses, and six other tests fail importing the untracked `config` module. Its manifest entry also declares `provider_network_markers: ["together"]` and `needs_config: true`. These are blockers to claiming the whole file is currently provider-free or ready to un-quarantine.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `tt-following-scene-entity-state`: require cycle-free scene-presence and strip-visibility behavior while preserving follower-state semantics.

## Impact

- Product-code fix is limited to `utils/scene_follower_state.py`.
- Tests may add a focused provider-free helper suite and extend existing follower-consumer coverage; `scripts/test_manifest.json` changes only for a new provider-free test entry or a fully qualified un-quarantine.
- Consumers to validate: `web/extensions/tabletop_socket_handlers.py:609-620`, `utils/authoritative_state_packet.py:264-280`, and `utils/multi_pc_dm_note.py:436-444`. `core/ai/action_handler.py` normalizes follower records but does not directly call either predicate.
- Preserve compatibility for 1-PC and multi-PC parties, make no schema or party-size-gate changes, and leave FR-11 hash-bound files untouched.

## Guidance

The focused regression suite SHOULD remain independent of configuration, campaign data, and provider clients so the helper contract can run in the core test tier.
