## ADDED Requirements

### Requirement: Hooks of a place the party left SHALL not be sent again
When the journal records that the party has departed a location of the current
module, the Narrator's location packet MUST omit that location's plot hooks.
Module files and plot status MUST NOT change.

#### Scenario: The party returns having ignored a hook
- **GIVEN** the party left a location without taking up its hook
- **WHEN** they return
- **THEN** the location packet carries no plot hooks

#### Scenario: No departure record
- **WHEN** the journal has no departure record for the location
- **THEN** its plot hooks are sent as before

### Requirement: A first visit SHALL offer that place's module side quests
On a location the party has not departed, the location packet SHALL list the
unstarted side quests that the module ties to it.

#### Scenario: A side quest belongs to where the players went
- **GIVEN** an unstarted side quest names the current location
- **WHEN** the party is there for the first time
- **THEN** the Narrator receives its title and description
- **AND** side quests of other places are not added

### Requirement: Later plot beats SHALL not be presented as a route
The compact plot block SHALL list upcoming objectives once, labelled as
possible later beats, and SHALL state that hooks are offers which are not
raised again once declined or passed by.

#### Scenario: The module has upcoming objectives
- **WHEN** the compact plot block is assembled
- **THEN** the objectives appear under the later-beats label
- **AND** the block does not also say that no upcoming beats are listed
