## Why

Python read the story text and guessed what had changed: it moved the party, moved people and moved items that nobody had asked to move. The only two live firings of the location guesses both moved the party wrongly, the transfer recovery read gestures and quoted questions as gifts, and replaying an old transition record at startup could move the party backwards.

## What Changes

- The rule: Place, items, HP, gold and party SHALL change only through an action, a command or a die.
- One permitted exception: when the player's typed line asks to go and the reply narrates arriving at one named place, Python adds that move (it is the player's command).
- **BREAKING** Deleted: implicit sublocation descent; scene location sync on talking to an NPC; scene/plot location reconciliation; startup scene location recovery; travel reconcile-first injection (arrival_autocommit, progress_in_transit); inventory transfer recovery; NPC scene-presence and travel-companion autocommit; scene item grant from narration.
- Kept: travel destination validation and rejections; NPC arrival rejections; explicit actions.
- Consequence: a reply to a travel request that names one legal destination but does not narrate arriving there is now accepted and moves nobody.

Code is already committed: 9cbcd673, 41f4e976, f3baa17b, bf05b682.

## Capabilities

### New Capabilities

- `tt-state-change-authority`: the single rule for what may change game state.

### Modified Capabilities

- `tt-implicit-sublocation-descent-sync`: descent inference removed.
- `tt-narrated-location-arrival-sync`: the player must have asked to go.
- `tt-startup-scene-location-recovery`: recovery removed; transcript never rewrites location.
- `tt-scene-plot-location-reconciliation`: plot/encounter inference removed.
- `tt-travel-reconcile-first-autocommit`: autocommit and in-transit injection removed; blocking rules stay.
- `tt-travel-intent-state-sync-guard`: validation only.
- `tt-npc-scene-presence-reconcile-first`: presence autocommit removed.
- `tt-npc-arrival-name-resolution`: no reconciliation consumer of identity.
- `tt-narrator-validation-contract`: no scene-presence or travel reconciliation exception.
- `tt-party-item-transfer-reconcile`: transfer recovery removed.
- `tt-scene-item-grant-reconcile`: narrated grant removed.
- `tt-authoritative-same-module-transition`: inferred sublocation scenario removed.
- `tt-validation-efficiency-routing`: no recovery hooks or committed-movement block before the skip.

## Impact

`main.py`, `utils/travel_state_sync_guard.py`, `utils/npc_arrival_validator.py`, `utils/validation_routing.py`, `utils/scene_item_reconcile.py` (deleted) and their tests.
