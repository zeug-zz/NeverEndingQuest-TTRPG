# narrator-long-session-context Specification

## Purpose

Keeps the Narrator's context in a long campaign small enough to send while recent talk and past events stay usable.

## Requirements

### Requirement: In-room compression SHALL leave a long recent talk verbatim
In-room compression MUST NOT run before 60 valid exchanges since the last recognized arrival or location-transition boundary. It MUST keep the last 40 out of incremental compression, for any party size. Outgoing turn bodies in those exchanges still undergo the documented note and hygiene pass.

#### Scenario: A roll is waiting
- **WHEN** the Narrator requested a roll 30 exchanges back
- **THEN** the next Narrator request contains that exchange as written, apart from the documented note and hygiene pass

#### Scenario: The visit reaches 60 exchanges
- **WHEN** compression runs
- **THEN** the last 40 exchanges are kept out of incremental compression
- **AND** the summary of the rest is in the past record, labelled as this place
  earlier in the current visit

### Requirement: Stored summaries SHALL reach the Narrator as past record
The Narrator request SHALL move each recognized historical assistant location-summary or chronicle message in the supplied history into one system message labelled as past record, in history order, and not the present scene. Campaign chronicles stay separate. Stored history MUST NOT be changed by this.

#### Scenario: The party has moved on
- **GIVEN** the history holds summaries of two departed places
- **WHEN** the next Narrator request is assembled, including a retry
- **THEN** both appear inside the labelled past record, oldest first
- **AND** neither appears as an assistant turn

#### Scenario: Nothing to record
- **WHEN** the history holds no recognized location summary message
- **THEN** no past-record message is added

### Requirement: Older Dungeon Master notes SHALL not be sent in full
The Narrator request SHALL carry only the date and the players' words for each older group Dungeon Master note in the recognized format (a `--- WORLD STATE ---` note with a date and `Player:` lines), before the latest. Single-PC `Dungeon Master Note:` entries are not trimmed. Stored history MUST NOT be changed by this.

#### Scenario: A group has played several exchanges
- **WHEN** the next group Narrator request is assembled and older notes use the recognized group format
- **THEN** only the latest note carries the party state
- **AND** earlier turns keep what each player said
