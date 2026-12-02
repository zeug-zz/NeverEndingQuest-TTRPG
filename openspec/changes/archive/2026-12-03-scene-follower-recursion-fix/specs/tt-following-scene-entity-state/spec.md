# Spec Delta

## ADDED Requirements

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
