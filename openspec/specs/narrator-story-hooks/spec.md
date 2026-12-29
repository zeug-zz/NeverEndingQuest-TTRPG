# narrator-story-hooks Specification

## Purpose

Offers the party openings from the module and its own past without presenting them as a set route.

## Requirements

### Requirement: Hooks of a place the party left SHALL be marked as offered
When this module's journal records a departure from a location with the same normalized display name as the current location, the Narrator's location packet MUST keep that location's plot hooks and unstarted side quests and mark them as already offered on an earlier visit, to be used only if the players ask or act on them. The departure lookup matches display names only, not location identity. Module files and plot status MUST NOT change.

#### Scenario: The party returns having ignored a hook
- **GIVEN** the party left a location without taking up its hook
- **WHEN** they return
- **THEN** the location packet carries the hook with the already-offered mark

#### Scenario: No departure record with that name
- **WHEN** the journal has no departure record matching the location's display name
- **THEN** its plot hooks are sent unmarked

### Requirement: A first visit SHALL offer that place's module side quests
On a location the party has not departed, the location packet SHALL list the unstarted side quests that the module ties to it by location ID or area ID. A quest SHALL be marked as offered once the party has departed any location it is tied to, including any location of a tied area. Every quest SHALL include its quest ID and title. An unmarked quest SHALL also include its description, which MAY be empty. A marked quest SHALL carry the already-offered mark instead of a description.

#### Scenario: A side quest belongs to where the players went
- **GIVEN** an unstarted side quest names the current location
- **WHEN** the party is there for the first time
- **THEN** the Narrator receives its quest ID, title and description
- **AND** side quests of other places are not added

### Requirement: Later plot beats SHALL not be presented as a route
The compact plot block SHALL include active beats and list only eligible next beats and unstarted beats in the exact current room, all with prerequisites completed. An eligible next beat is an entry beat or a direct `nextPoints` successor of an active or completed beat. An area match alone does not count as local. The block SHALL state that hooks are offers and not raised again once declined or passed by.

#### Scenario: The module has upcoming objectives
- **WHEN** the compact plot block is assembled
- **THEN** eligible next beats and exact current-room beats appear under the later-beats label
- **AND** distant later beats without an immediate eligible link are absent
- **AND** the block does not also say that no upcoming beats are listed

#### Scenario: Area match with unmet prerequisites
- **WHEN** the current area matches an unstarted beat whose prerequisites are not met
- **THEN** that beat is absent from the later-beats label

#### Scenario: Missing or malformed plot input
- **WHEN** missing or malformed plot data reaches the Narrator context builder
- **THEN** the builder continues without exposing off-location future beats
