# narrator-scene-relevant-recall Specification

## Purpose

Lets the Narrator recognise people, promises and player inventions from earlier sessions when the present scene calls for them.

## Requirements

### Requirement: Scene matches are kept ahead of unrelated events
The block MUST prefer up to 12 scene matches from the newest 2,000 committed events, after the newest life transitions and within the character budget. In order: full non-party name in the latest marked user message, a distinctive word of it, current-room NPC, same place, then typed party member or present companion. Selected lines display in source order.

#### Scenario: Old promise returns
- **WHEN** the latest marked user message names a non-party person from an old renderable oath within the scan, selection, and character limits
- **THEN** the oath is preferred for inclusion over unmatched events

#### Scenario: Player invention returns
- **WHEN** the latest marked user message names a player invention whose introduction is within the scan, selection, and character limits
- **THEN** that introduction is preferred for inclusion with its original attribution

#### Scenario: Party names do not crowd out the scene
- **WHEN** many newer events involve a typed player character or a present companion, and an older one concerns a typed place or happened at the current place
- **THEN** the older event is preferred over them

#### Scenario: One word of a name
- **WHEN** the latest marked user message says `ferry` and a renderable `Grey Ferry` event is within the scan, selection, and character limits
- **THEN** that event is preferred for inclusion as a distinctive-word match

#### Scenario: Back at the same place
- **WHEN** the party returns to the place of a renderable event within the scan, selection, and character limits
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
