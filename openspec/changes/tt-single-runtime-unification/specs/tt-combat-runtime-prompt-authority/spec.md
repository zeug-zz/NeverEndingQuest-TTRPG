# Spec Delta

## MODIFIED Requirements

### Requirement: Combat prompt authority change SHALL preserve current compatibility boundaries
Switching combat runtime authority to compressed prompts SHALL use one tabletop prompt contract for all supported party sizes and legacy flag values, and SHALL preserve TT phase-control behavior. PC identity SHALL reach the model through combat context and roster messages, not through token substitution in the compressed prompt. With the shipped-template default flag value, the selected prompt and ordered message-list bytes SHALL remain identical before and after unification for both 1-PC and 4-PC parties.

#### Scenario: Single-player combat path remains compatible
- **GIVEN** a one-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the compressed tabletop prompt authority is used
- **AND** the selected first system-message and ordered combat-history message-list bytes are identical
- **AND** TT phase-control behavior remains available

#### Scenario: One-PC legacy-false combat uses the unified prompt
- **GIVEN** a one-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat executes after the combat prompt authority change
- **THEN** it uses the compressed tabletop combat prompt authority, replacing the standard prompt selected before unification
- **AND** PC identity remains available through combat context and roster messages without prompt-token substitution
- **AND** TT phase-control behavior remains available

#### Scenario: Four-PC legacy-false combat uses the unified prompt
- **GIVEN** a four-PC party and a legacy configuration with `MULTIPLAYER_MODE` set to `False`
- **WHEN** fresh combat executes after the combat prompt authority change
- **THEN** it uses the compressed tabletop combat prompt authority, replacing the standard prompt selected before unification
- **AND** all four PC identities remain available through combat context and roster messages without prompt-token substitution
- **AND** existing TT phase-control behavior remains available

#### Scenario: Default flag preserves four-PC outputs
- **GIVEN** a four-PC party and the shipped-template default `MULTIPLAYER_MODE=True`
- **WHEN** pre- and post-unification fresh combat outputs are compared
- **THEN** the selected first system-message and ordered combat-history message-list bytes are identical
- **AND** existing TT phase-control behavior remains available
