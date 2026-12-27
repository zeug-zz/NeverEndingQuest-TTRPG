## REMOVED Requirements

### Requirement: Deterministic validator is authoritative for arrival sync
**Reason**: It excepts scene-presence reconciliation, which is deleted.
**Migration**: Replaced by 'Arrival sync SHALL reject and never inject'.

## ADDED Requirements

### Requirement: Arrival sync SHALL reject and never inject
Off-location NPC mention SHALL require a state-sync action only when narration includes explicit physical-arrival semantics. Deterministic validation SHALL be authoritative and SHALL NOT inject that action.

#### Scenario: Arrival without an action is rejected
- **WHEN** narration says a uniquely resolved known NPC who is absent from the effective scene and not otherwise exempt arrives
- **AND** no `moveBackgroundNPC` or `updatePartyNPCs` add action names that NPC
- **THEN** runtime SHALL reject the response

#### Scenario: Mention only stays valid
- **WHEN** narration mentions an off-location NPC without saying they arrive
- **THEN** arrival sync SHALL pass without any action

## MODIFIED Requirements

### Requirement: Travel-intent validation SHALL prefer reconciliation over rejection when movement is legal
For turns classified as travel intent, narrator validation SHALL NOT reject a legal, topology-safe, resolvable destination solely because `transitionLocation` is missing. It SHALL NOT infer a move from that alone.

#### Scenario: Legal narrated movement without explicit travel action
- **WHEN** a turn is classified as travel intent
- **AND** narrated movement is legal and safely resolvable
- **AND** explicit `transitionLocation` is missing
- **THEN** the turn SHALL NOT fail solely for missing explicit travel action
- **AND** the location SHALL change only if the narrated-arrival rule applies, the resolved transition ID selects the named room, and the ordinary transition validates

#### Scenario: Illegal travel remains blocking
- **WHEN** a turn is classified as travel intent
- **AND** narrated movement is topology-illegal or unsafe to resolve
- **THEN** validation SHALL continue to block the travel commit

#### Scenario: Ambiguous travel requests clarification instead of wrong commit
- **WHEN** a turn is classified as travel intent
- **AND** narrated movement cannot be resolved safely to one destination
- **THEN** validation SHALL preserve safe current truth or request clarification
- **AND** SHALL NOT require an arbitrary exact destination commit
