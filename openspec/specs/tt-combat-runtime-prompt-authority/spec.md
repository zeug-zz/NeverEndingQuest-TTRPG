# tt-combat-runtime-prompt-authority Specification

## Purpose
TBD - created by archiving change combat-runtime-authority-and-efficiency. Update Purpose after archive.

## Requirements

### Requirement: Compressed combat prompts SHALL be the canonical live runtime source
The multi-PC combat simulation and combat validation runtime paths SHALL load the compressed combat prompt variants as the canonical live contract.

#### Scenario: Multi-PC combat simulation loads compressed authority
- **WHEN** multi-PC combat simulation loads its system prompt for live runtime use
- **THEN** it SHALL load `prompts/combat/combat_sim_prompt_multipc_compressed.txt`
- **AND** it SHALL NOT rely on the uncompressed multi-PC prompt as an alternate live runtime authority

#### Scenario: Multi-PC combat validation loads compressed authority
- **WHEN** multi-PC combat validation loads its validator prompt for live runtime use
- **THEN** it SHALL load `prompts/combat/combat_validation_prompt_multipc_compressed.txt`
- **AND** it SHALL NOT rely on the uncompressed multi-PC validation prompt as an alternate live runtime authority

### Requirement: Combat prompt authority change SHALL preserve current compatibility boundaries
Fresh combat SHALL use `prompts/combat/combat_sim_prompt_multipc_compressed.txt` AS IS for all supported party sizes and legacy flag values, and SHALL preserve TT phase-control behavior. The 1-PC legacy-false selection moves from the standard asset to the compressed asset; the 4-PC legacy-false selection does the same. With the shipped-template default flag value, selected prompt and ordered message-list bytes SHALL remain identical before and after unification for both 1-PC and 4-PC parties. PC identity SHALL reach the model through combat context and roster messages. No prompt asset SHALL be edited, no `[PC_LIST]` placeholder SHALL be added, and the existing bootstrap replacement code SHALL remain unchanged. Byte baselines SHALL record `placeholder_absent`.

#### Scenario: Single-player combat path remains compatible
- **GIVEN** a one-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the compressed tabletop prompt authority is used
- **AND** the selected first system-message and ordered combat-history message-list bytes are identical
- **AND** TT phase-control behavior remains available

#### Scenario: One-PC legacy-false combat moves to the compressed prompt
- **GIVEN** a one-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat executes after the combat prompt authority change
- **THEN** it uses `prompts/combat/combat_sim_prompt_multipc_compressed.txt` AS IS, replacing the standard prompt selected before unification
- **AND** PC identity remains available through combat context and roster messages
- **AND** TT phase-control behavior remains available

#### Scenario: Four-PC legacy-false combat moves to the compressed prompt
- **GIVEN** a four-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat executes after the combat prompt authority change
- **THEN** it uses `prompts/combat/combat_sim_prompt_multipc_compressed.txt` AS IS, replacing the standard prompt selected before unification
- **AND** all four PC identities remain available through combat context and roster messages
- **AND** existing TT phase-control behavior remains available

#### Scenario: Four-PC default-flag combat remains byte-identical
- **GIVEN** a four-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the selected first system-message and ordered combat-history message-list bytes are identical
- **AND** existing TT phase-control behavior remains available

#### Scenario: Prompt assets have no PC list placeholder
- **GIVEN** the compressed combat prompt asset
- **WHEN** prompt-byte baselines are captured
- **THEN** the baseline records `placeholder_absent`
- **AND** no prompt asset is edited or given a `[PC_LIST]` placeholder
- **AND** the existing bootstrap replacement code remains unchanged
