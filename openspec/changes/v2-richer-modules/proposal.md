## Why

Modules already hold detail the Narrator never receives, and the generator writes people with little to use.

This is [slice 9 of the V2 narrative programme](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24).

- Area text (`areaDescription`, `areaFeatures`, `notes`) reaches no Narrator prompt: only the current room is sent (`core/ai/conversation_utils.py:884-891`); the atlas does not print area descriptions (`core/ai/atlas_builder.py:149-175`) and is removed anyway (`core/ai/prompt_assembly.py:329-330`).
- Generated people are `name`, `description`, `attitude` (`core/generators/location_generator.py:575`); area features and notes are random or fixed filler (`core/generators/area_generator.py:869-894,981-992`).

## What Changes

- First PR (task group 3): Newly generated modules give people a want and, where it fits, a secret with what brings it out; template area filler is no longer written. These details are openings for players, not a script.
- Later PR (task group 2), after #292: The current room message also carries its area's authored description, features and notes. Known template or random filler in existing area features and notes is never sent.

## Non-goals

No `main.py` or prompt-file edit, no new store, model, ledger, service, gate or numeric budget, no schema version or party-size fork, no rewrite of published modules. Accurate-ingest's seed writer and MB0-MB2's source ledger, review ledger, seed enrichment, dual presentation and baseline-closure work are out of scope.

## Capabilities

### New Capabilities
- `narrator-module-detail`: which authored module detail reaches the Narrator and what new modules contain.

### Modified Capabilities
None.

## Impact

First PR: `core/ai/adv_summary.py` preserves omitted room person fields before the generator adds them in `core/generators/location_generator.py`; `core/generators/area_generator.py` stops writing filler. Check player payloads before enabling generation. Later PR: `core/ai/conversation_utils.py`, focused tests and prompt goldens. Same path for 1-PC and multi-PC parties. No change to provider routing, outage behavior or mechanics.
