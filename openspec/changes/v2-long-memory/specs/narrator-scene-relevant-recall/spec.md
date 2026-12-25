# Spec Delta

## Purpose

Lets the Narrator recognise people, promises and player inventions from earlier sessions when the present scene calls for them.

## ADDED Requirements

### Requirement: Scene matches are kept ahead of unrelated events
Within the existing limits, the block MUST keep scene matches ahead of newer unmatched events, after each character's newest death or return, using at most 12 places. Strongest first: (0) full non-party name typed; (1) one distinctive word of it typed; (2) names an NPC of this location; (3) happened here; (4) party member typed or companion present. The party is player characters and companions. Distinctive means 4+ letters, not a common word or part of a party name.

#### Scenario: Old promise returns
- **WHEN** more events than fit exist and the player names a person from an old oath
- **THEN** the oath is in the next Narrator request

#### Scenario: Player invention returns
- **WHEN** a player earlier introduced a thing with no character sheet and now names it
- **THEN** that introduction is in the next request with its original attribution

#### Scenario: Party names do not crowd out the scene
- **WHEN** many newer events involve a typed player character or a present companion, and an older one concerns a typed place or happened at the current place
- **THEN** the older event is preferred over them

#### Scenario: One word of a name
- **WHEN** the player types only `ferry` and an old event concerns `Grey Ferry`
- **THEN** that event is matched

#### Scenario: Back at the same place
- **WHEN** the party returns to the place where an event was recorded
- **THEN** that event is preferred over newer events from elsewhere

### Requirement: One long record cannot stop the block
A single rendered line over 1024 characters SHALL be left out as unrenderable.

#### Scenario: Very long record
- **WHEN** a matched event would render as more than 1024 characters
- **THEN** it is left out and the other events are still listed

### Requirement: Selection changes neither knowledge nor scope
Selection MUST use only this campaign's committed events and MUST NOT change attribution, hearers or correction marks. It MUST NOT call a model or network service, write any state, or depend on party size.

#### Scenario: Present NPC did not hear it
- **WHEN** an oath is selected because a present NPC is named in it but was not a hearer
- **THEN** the line does not list that NPC as having heard it

#### Scenario: Another campaign
- **WHEN** the memory database holds matching events from another campaign
- **THEN** none of them are included

#### Scenario: One PC or four
- **WHEN** the same events and scene are used with a one-PC or four-PC party
- **THEN** selection follows the same rules

### Requirement: Nothing to add changes nothing
The block MUST be byte-identical to the unmatched ordering when nothing matches or when every event already fits. If scene facts cannot be read, the system SHALL use the unmatched ordering and the turn SHALL continue.

#### Scenario: No match
- **WHEN** no recorded event matches the scene
- **THEN** the outbound request is unchanged

#### Scenario: Unreadable area file
- **WHEN** the current area file cannot be read
- **THEN** the turn proceeds using the other scene facts
