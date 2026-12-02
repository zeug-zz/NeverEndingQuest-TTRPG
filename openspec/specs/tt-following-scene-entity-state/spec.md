## Purpose

Define persistent follower state for scene entities that travel with the party, with location exclusivity recognition, and explicit non-combat-valid default behavior.

## Requirements

### Requirement: Durable following scene entities shall require explicit follower state

The runtime SHALL represent scene entities that follow, haunt, stalk, or accompany the party with explicit persistent follower state.

#### Scenario: Scene anchor is promoted to follower
- GIVEN a location-bound scene anchor exists
- WHEN an explicit follower creation or promotion path is used
- THEN runtime state SHALL record anchor identity, display name, origin location, current location, follower behavior, source, and combat-validity status

#### Scenario: Dream or foreshadowing does not create follower
- WHEN narration frames an entity as dream, echo, omen, distant sign, or foreshadowing
- THEN no follower state SHALL be required

### Requirement: Location exclusivity shall recognize authorized followers

The narrator location exclusivity guard SHALL allow present-scene claims for authorized follower entities at their recorded current location.

#### Scenario: Authorized follower at current location
- GIVEN a scene follower record has `currentLocationId` equal to the party current location
- WHEN narration instantiates that follower as present
- THEN location exclusivity validation SHALL pass for that follower

#### Scenario: Non-following anchor remains blocked
- GIVEN a scene anchor remains bound to another location
- AND no follower state authorizes current-location presence
- WHEN narration instantiates that anchor as present at the current location
- THEN location exclusivity validation SHALL fail closed

### Requirement: Scene followers shall not be automatically combat-valid

Following scene entity state SHALL NOT make an entity a PC, party NPC, monster, or combatant by default.

#### Scenario: Follower appears in combat request without combat validity
- GIVEN a scene follower has `combatValid: false`
- WHEN a response attempts to use that follower as a combat monster or combatant
- THEN scene-entity combat validity checks SHALL reject or require explicit promotion/proxy support

### Requirement: Scene follower presence and strip visibility SHALL be deterministic with optional state metadata

The runtime SHALL classify follower presence and strip visibility from record fields without requiring optional lifecycle or disposition metadata, and cleanup states SHALL take precedence over strip visibility.

#### Scenario: Explicit strip visibility without lifecycle or disposition
- **GIVEN** a follower record has an identity and `visible_in_strip: true` but no lifecycle or disposition
- **WHEN** the runtime evaluates the follower for scene presence and strip visibility
- **THEN** the follower SHALL be treated as present and visible in the strip without raising a recursion error

#### Scenario: Identity-only follower has no presence or strip visibility
- **GIVEN** a follower record has identity fields but no lifecycle, disposition, or explicit strip visibility
- **WHEN** the runtime evaluates the follower for scene presence and strip visibility
- **THEN** the follower SHALL be treated as absent and not visible, without raising an error

#### Scenario: Cleanup state overrides explicit visibility
- **GIVEN** a follower record has a cleanup lifecycle state or cleanup disposition and `visible_in_strip: true`
- **WHEN** the runtime evaluates the follower for scene presence and strip visibility
- **THEN** the follower SHALL be absent and not visible

#### Scenario: Existing present and traveling follower outcomes remain stable
- **GIVEN** one record has `lifecycle_state: "present"` without explicit strip visibility and another has `lifecycle_state: "restrained"`, `disposition: "guarded_guide"`, and `visible_in_strip: true`
- **WHEN** the runtime evaluates scene presence and strip visibility for each record
- **THEN** the first record SHALL be present and not strip-visible, and the second SHALL be present and strip-visible
