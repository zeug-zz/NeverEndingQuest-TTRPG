# Proposal

## Why

ADR-0032 makes the tabletop runtime the only supported runtime, with a 1-PC party as its minimum, but the code still lets `MULTIPLAYER_MODE` select different combat, monster-resolution, character-access, compression, and web behavior. The current inventory has 42 flag references across nine runtime files; the eight party-size gates listed by ADR-0032 and one additional combat-roster backfill gate need a site-by-site decision. FR-16 is the dedicated owner of that deferred cleanup; it must land before the FR-12 baseline capture and before worktree R opens.

For an install whose `config.py` sets `MULTIPLAYER_MODE=False`, fresh combats at both 1-PC and 4-PC currently select `prompts/combat/combat_sim_prompt.txt`; after unification both will select `prompts/combat/combat_sim_prompt_multipc_compressed.txt`. That prompt-byte change at both party sizes is intentional and must be captured and reviewed, not hidden as a compatibility-preserving refactor. The shipped-template default (`MULTIPLAYER_MODE=True`) already selects the compressed asset for both sizes, so its prompt output must remain byte-identical before and after unification. The compressed asset contains no literal `[PC_LIST]` token: PC identity reaches the model through combat context and roster messages, not prompt-token substitution.

## What Changes

- **MUST** make the tabletop runtime unconditional for valid parties of 1..x PCs. Proposed compatibility choice for owner approval: ignore an existing `MULTIPLAYER_MODE=False`, emit one startup warning per process, and never use the value to select behavior. This is the only permitted runtime read of the legacy key.
- **MUST** remove `MULTIPLAYER_MODE` from `config_template.py`; existing local `config.py` files remain usable, and both `True` and `False` cease to control behavior.
- **MUST** resolve each party-size branch individually: remove runtime-activation and one-PC-excluding initialization gates; retain only checks with an independently documented semantic purpose, such as active-PC disambiguation, group-specific prompt formatting/compression, empty-party rejection, and the existing six-PC state limit.
- **MUST** capture 1-PC and 4-PC prompt bytes before any implementation edit and after implementation for both legacy flag values. Preserve source paths, hashes, and byte lengths; pin post-change compressed-asset selection for both party sizes; and prove that default (`True`) outputs remain byte-identical before and after. The flag-off selection changes from the standard to the compressed asset at both party sizes.
- **MUST** coordinate `web/web_interface.py` and its templates with worktree N; N owns host web until N2 merges. Do not edit those sites before N2 merge and coordination.
- **MUST** run this as a standalone FR-16 regression, before FR-12 baseline capture and before worktree R opens. Proposed live minimum for owner approval: separate `combat-smoke` captures for 1-PC and 4-PC parties with the legacy flag false. The primary orchestrator owns preflight, capture, evidence review, and verdict.
- **MUST** preserve NPC/PC role authority, Python ownership of mechanics and persisted state, and the existing state schemas. Do not change an ADR, add party-size gates, or broaden the terminology cleanup beyond this change's owned surfaces.

## Owner Approval Needed

- Confirm the proposed `MULTIPLAYER_MODE=False` compatibility behavior: ignore it and warn once at startup.
- Confirm the disposition of each ADR-0032 party-size gate, including the proposed retention of `> 1` checks that encode group-specific compression, prompt layout, or active-PC disambiguation rather than runtime activation.
- Review and accept the intentional legacy-false prompt change from the standard prompt asset to the compressed tabletop asset for both 1-PC and 4-PC parties after the pre-edit byte baseline is captured. Confirm that default (`True`) outputs remain byte-identical at both sizes.
- Confirm that `combat-smoke` at 1-PC and 4-PC with the legacy flag false is the FR-16 live minimum, rather than requiring the full Capture Arena scenario matrix.
- Confirm host-web coordination and release timing with worktree N before implementation reaches `web/`.

The exact compatibility choice, prompt assets, source inventory, per-site gate decisions, stop points, verification commands, rollback, and live-capture handoff are in `design.md` and `tasks.md`.

## Capabilities

### New Capabilities

- `single-tabletop-runtime`: Defines one tabletop runtime for 1..x PCs, the ignored legacy flag, and the required 1-PC/4-PC regression contract.

### Modified Capabilities

- `tt-combat-runtime-prompt-authority`: Replace legacy party-size prompt-compatibility assumptions with the unified tabletop prompt contract for 1-PC and multi-PC parties; retain phase-control authority and default-install byte identity.

## Impact

The planned implementation surface includes `main.py`, `core/ai/action_handler.py`, `core/combat/bootstrap.py`, `core/combat/multi_pc/manager.py`, `core/combat/multi_pc/sync.py`, `core/generators/combat_builder.py`, `utils/pc_manager.py`, the conversation compressor and DM-note helpers, `config_template.py`, and the host web route/templates after N2 coordination. Focused coverage includes the existing combat bootstrap/context, combat manager, web recovery, validation-loop, and install/update contract tests. No provider-routing behavior is in scope; any test that requires a provider is a stop point rather than a builder-run test.
