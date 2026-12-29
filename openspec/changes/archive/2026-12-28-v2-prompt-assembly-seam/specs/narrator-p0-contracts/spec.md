## MODIFIED Requirements

### Requirement: Debug baseline logging SHALL preserve model-bound bytes
Per-block byte counts and cached-token logging SHALL be gated by a dedicated `debug_config.py` category. Narrator assembly SHALL report named block counts in UTF-8 content bytes without changing the outgoing messages.

#### Scenario: Compare logging disabled and enabled
- **WHEN** the same fixture request is assembled with the debug category disabled and enabled
- **THEN** the bytes sent to the model are identical
- **AND** the proof test passes with the category in both states

#### Scenario: Compare against current router-bound goldens
- **WHEN** seeded 1-PC and four-PC fixtures each assemble an ordinary, retry, location transition, and normal combat request
- **THEN** the outgoing message lists match the approved current goldens, including ordering, roles and UTF-8 bytes
