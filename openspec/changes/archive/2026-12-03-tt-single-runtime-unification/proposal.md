# Proposal

## Why

ADR-0032 makes the tabletop runtime the only supported runtime, with a 1-PC party as its minimum, but the code still lets `MULTIPLAYER_MODE` select different combat, monster-resolution, character-access, compression, and web behavior. FR-16 retires all five gates in ADR-0032's Deferred Cleanup Inventory plus the one-PC roster backfill gate in `core/combat/multi_pc/sync.py:35-47`. FR-16 must land before the FR-12 baseline capture and before worktree R opens; it includes a coordinated web follow-up after N3.

For an install whose `config.py` sets `MULTIPLAYER_MODE=False`, fresh combats at both 1-PC and 4-PC currently select `prompts/combat/combat_sim_prompt.txt`; after unification both select `prompts/combat/combat_sim_prompt_multipc_compressed.txt` AS IS. The shipped-template default (`MULTIPLAYER_MODE=True`) already selects the compressed asset for both sizes, so its prompt output must remain byte-identical before and after unification. No prompt asset is edited, no `[PC_LIST]` placeholder is added, and the existing bootstrap replacement remains an unchanged no-op. The byte baselines record `placeholder_absent`; PC identity reaches the model through combat context and roster messages.

## What Changes

- **MUST** make the tabletop runtime unconditional for valid parties with one or more PCs; the existing six-PC state cap remains in force.
- **MUST** remove `MULTIPLAYER_MODE` from `config_template.py`; existing local `config.py` files remain usable, and both `True` and `False` cease to control behavior.
- **MUST** perform one startup compatibility read; when an existing config explicitly sets `MULTIPLAYER_MODE=False`, log one warning per process with no runtime effect. Remove the key from `config_template.py`; do not read the key elsewhere at runtime.
- **MUST** retire all five ADR-0032 Deferred Cleanup Inventory gates: make the action ownership check correct for any party size; use canonical roster hydration and PC access for a one-PC party; make the same multi-PC conversation compressor handle one-PC and multi-PC parties with no second compressor path selected by size; and tag applicable active-PC history unconditionally. Also retire the one-PC backfill gate in `core/combat/multi_pc/sync.py:35-47`.
- **MUST** retain only the six-PC cap, empty-party rejection, and roster DM-note/compact group prompt layouts where they change formatting without selecting a different runtime or prompt path. If retiring an inventory gate provably breaks behavior (a failing 1-PC test or unjustifiable byte diff), stop at that site and pause for the owner; retaining the gate would amend ADR-0032.
- **MUST** capture post-change 1-PC and 4-PC prompt bytes for both legacy flag values. Pin compressed-asset selection at both sizes, prove that default (`True`) outputs remain byte-identical before and after, and record `placeholder_absent`. Do not edit prompt assets, add `[PC_LIST]`, change bootstrap replacement code, or describe PC names as substituted.
- **MUST** keep this PR core-only. `web/web_interface.py` and the five templates remain N-owned while N3 is in progress and move only through a coordinated follow-up after N3 completes or N releases them. FR-16 is complete only when no runtime `MULTIPLAYER_MODE` reference remains outside the startup compatibility read.
- **MUST** run this as a standalone FR-16 regression before FR-12 baseline capture and before worktree R opens. The authorized live minimum is two `combat-smoke` captures via `neq-capture-arena`: 1-PC and 4-PC, both with the legacy flag false. The primary orchestrator owns preflight, capture, evidence review, and verdict; run at the exact PR head after a clean exact-SHA provider-free preflight and during the calm window.
- **MUST** preserve NPC/PC role authority, Python ownership of mechanics and persisted state, and the existing state schemas. Do not change an ADR, add party-size gates, or broaden the terminology cleanup beyond this change's owned surfaces.

## Resolved by ruling

Rulings `neq-w1-fr16-decisions-20261129` and `neq-w1-fr16-pclist-clarify-20261129` resolve the compatibility policy, gate disposition, prompt contract, live minimum, and web boundary:

- Read `MULTIPLAYER_MODE` once at startup. `False` emits one warning per process and has no runtime effect; remove the key from `config_template.py`.
- Retire every ADR-0032 Deferred Cleanup Inventory gate and the `sync.py:35-47` backfill gate. Retain only the six-PC cap, empty-party rejection, and group layouts that change formatting without selecting another runtime or prompt path. Stop and pause at any inventory site where retirement provably breaks behavior.
- Move flag-false 1-PC and 4-PC combats to the compressed prompt AS IS; flag-true output remains byte-identical at both sizes. Do not edit assets, add `[PC_LIST]`, or change the bootstrap replacement. Baselines record `placeholder_absent`.
- Run the two authorized `combat-smoke` captures through `neq-capture-arena` at the exact PR head, after a clean exact-SHA provider-free preflight and during the calm window.
- Keep web server and five templates N-owned while N3 is in progress; implement them in a coordinated follow-up. FR-16 is complete only after that follow-up leaves no runtime flag reference outside the compatibility read.

The exact compatibility choice, prompt assets, source inventory, per-site gate decisions, stop points, verification commands, rollback, and live-capture handoff are in `design.md` and `tasks.md`.

## Capabilities

### New Capabilities

- `single-tabletop-runtime`: Defines one tabletop runtime for 1..x PCs, the ignored legacy flag, and the required 1-PC/4-PC regression contract.

### Modified Capabilities

- `tt-combat-runtime-prompt-authority`: Replace legacy party-size prompt-compatibility assumptions with the unified tabletop prompt contract for 1-PC and multi-PC parties; retain phase-control authority and default-install byte identity.

## Impact

The core PR implementation surface includes `main.py`, `core/ai/action_handler.py`, `core/combat/bootstrap.py`, `core/combat/multi_pc/manager.py`, `core/combat/multi_pc/sync.py`, `core/generators/combat_builder.py`, `utils/pc_manager.py`, the conversation compressor and DM-note helpers, and `config_template.py`. `web/web_interface.py` and the five templates are reserved for the coordinated N-owned follow-up after N3 completes or N releases them. Focused coverage includes combat bootstrap/context, combat manager, roster, validation-loop, and install/update contract tests; the follow-up includes web recovery/template tests. No provider-routing behavior is in scope; tests requiring a provider are not part of the provider-free verification.
