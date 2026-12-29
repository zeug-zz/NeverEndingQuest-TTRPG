# Proposal

## Why

Players need a shared sense of where they are, what they can see, and which ways they can try. Release-line slice 3, "A shared place", grounds those decisions in authored facts while leaving the narrator and players free to invent colour in theatre-of-the-mind play.

## What Changes

- PR1 MUST replace the names-only DM-note adjacency line with a compact place packet backed by one read-only exits query, shared with validation. Loading topology MUST leave authored files untouched.
- PR2 MUST flag only clear contradictions of authored exits or landmarks through existing validation and retries, and trim repeated validator context (FR-23 step 2). An invented place can be mentioned; committing travel still requires an existing legal route.
- Scope is the approved S1a/S2a/FR-23 step 2 slice (`neq-a-slice3-plan-approved-20261225`), stacked on FR-23 step 1 at `065ccea7`.
- Non-goals: grid or map precision, new persistent state or discovery tracking, full S1b/S2, and remembering invented details (stream B, slice 4). No edits to `core/memory` or canonical writers.

## Capabilities

### New Capabilities

- `tt-shared-place`: one local place view for narration and spatial consistency checks, backed by read-only authored topology.

### Modified Capabilities

None. Existing scene hygiene, validator handoff, and travel authority requirements still apply.

## Impact

- Touches `utils/location_path_finder.py`, `utils/authoritative_state_packet.py`, and narrator/validator prompt assembly; `main.py` changes MUST be limited to call-site wiring.
- One runtime for 1-PC and 4-PC parties. Both DM-note layouts MUST use the same place facts and preserve unrelated content.
- Existing provider outage/quota handling and recovery MUST be preserved. No added provider calls, retry attempts, stores, harnesses, or dependencies.
