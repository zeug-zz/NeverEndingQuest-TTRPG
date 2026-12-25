## Why

Modules already hold detail the Narrator never receives, and the generator writes people with little to use.

- At adventure start every plot point is `not started`. `core/ai/prompt_assembly.py:237-307` keeps upcoming entries only under a `[UPCOMING]:` line, but `utils/plot_formatting.py:79-84` writes `UPCOMING OBJECTIVES:`. With no active beat, every objective description is dropped and the Narrator is told none are listed. With an active beat, all later ones leak in (up to 40 lines).
- Side quest descriptions are never sent: titles only (`utils/plot_formatting.py:64-76`, `main.py:7240-7252`).
- Area text (`areaDescription`, `areaFeatures`, `notes`) reaches no Narrator prompt: only the current room is sent (`core/ai/conversation_utils.py:884-891`); the atlas does not print area descriptions (`core/ai/atlas_builder.py:149-175`) and is removed anyway (`core/ai/prompt_assembly.py:329-330`).
- Generated people are `name`, `description`, `attitude` (`core/generators/location_generator.py:575`); area features and notes are random or fixed filler (`core/generators/area_generator.py:869-894,981-992`).

## What Changes

- The Narrator receives the description of the next story beat and of open side quests; it no longer receives every later beat.
- The current room message also carries its area's authored description, features and notes.
- Newly generated modules give people a want and, where it fits, a secret with what brings it out; template area filler is no longer written.

## Non-goals

No `main.py` or prompt-file edit, no new store, model, ledger, service, gate or numeric budget, no schema version or party-size fork, no rewrite of published modules. Accurate-ingest's seed writer and MB0-MB2's source ledger, review ledger, seed enrichment, dual presentation and baseline-closure work are out of scope.

## Capabilities

### New Capabilities
- `narrator-module-detail`: which authored module detail reaches the Narrator and what new modules contain.

### Modified Capabilities
None.

## Impact

`utils/plot_formatting.py`, `core/ai/prompt_assembly.py`, `core/ai/conversation_utils.py`, `core/generators/location_generator.py`, `core/generators/area_generator.py`, focused tests and prompt goldens. Same path for 1-PC and multi-PC parties. No change to provider routing, outage behavior or mechanics.
