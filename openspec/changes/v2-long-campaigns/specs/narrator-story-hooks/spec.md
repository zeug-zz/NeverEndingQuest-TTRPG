## ADDED Requirements

### Requirement: Hooks of a place the party left SHALL be marked as offered
When the journal records that the party has departed a location of the current
module, the Narrator's location packet MUST keep that location's plot hooks and
unstarted side quests and mark them as already offered on an earlier visit, to
be used only if the players ask or act on them. Module files and plot status
MUST NOT change.

#### Scenario: The party returns having ignored a hook
- **GIVEN** the party left a location without taking up its hook
- **WHEN** they return
- **THEN** the location packet carries the hook with the already-offered mark

#### Scenario: No departure record
- **WHEN** the journal has no departure record for the location
- **THEN** its plot hooks are sent unmarked

### Requirement: A first visit SHALL offer that place's module side quests
On a location the party has not departed, the location packet SHALL list the
unstarted side quests that the module ties to it. A quest is tied to a location
by its location ID or area ID, and SHALL be marked as offered once the party has
departed any location it is tied to, including any location of a tied area.
Unmarked quests SHALL include title and description. Marked quests SHALL include
only title and the already-offered mark.

#### Scenario: A side quest belongs to where the players went
- **GIVEN** an unstarted side quest names the current location
- **WHEN** the party is there for the first time
- **THEN** the Narrator receives its title and description
- **AND** side quests of other places are not added

### Requirement: Later plot beats SHALL not be presented as a route
The compact plot block SHALL include active beats and list only eligible next
beats and unstarted beats at the current location or area as possible later
beats. An eligible next beat is an entry beat or a direct `nextPoints` successor
of an active or completed beat, with any prerequisites completed. The block
SHALL state that hooks are offers and not raised again once declined or passed by.

#### Scenario: The module has upcoming objectives
- **WHEN** the compact plot block is assembled
- **THEN** eligible next beats and local beats appear under the later-beats label
- **AND** distant later beats without an immediate eligible link are absent
- **AND** the block does not also say that no upcoming beats are listed

#### Scenario: The party jumps ahead
- **WHEN** the current location or area matches an unstarted beat
- **THEN** that beat appears even if its prerequisites are not met

#### Scenario: Missing or malformed plot input
- **WHEN** missing or malformed plot data reaches the Narrator context builder
- **THEN** the builder continues without exposing off-location future beats
