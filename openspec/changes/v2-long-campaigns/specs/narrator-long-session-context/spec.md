## ADDED Requirements

### Requirement: In-room compression SHALL leave a long recent talk verbatim
In-room compression MUST NOT run before 60 exchanges of the current location
visit, and MUST keep the last 40 as written, for any party size.

#### Scenario: A roll is waiting
- **WHEN** the Narrator requested a roll 30 exchanges back
- **THEN** the next Narrator request contains that exact exchange

#### Scenario: The visit reaches 60 exchanges
- **WHEN** compression runs
- **THEN** the last 40 exchanges are sent as written
- **AND** the summary of the rest is in the past record, labelled as this place
  earlier in the current visit

### Requirement: Stored summaries SHALL reach the Narrator as past record
The Narrator request SHALL contain the stored location summaries and chronicles,
in history order, in one system message labelled as past record and not the
present scene. Stored history MUST NOT be changed by this.

#### Scenario: The party has moved on
- **GIVEN** the history holds summaries of two departed places
- **WHEN** the next Narrator request is assembled, including a retry
- **THEN** both appear once, oldest first, inside the labelled past record
- **AND** neither appears as an assistant turn

#### Scenario: Nothing to record
- **WHEN** the history holds no summary or chronicle
- **THEN** no past-record message is added

### Requirement: Older Dungeon Master notes SHALL not be sent in full
The Narrator request SHALL carry only the date and the players' words for every
Dungeon Master note before the latest. Stored history MUST NOT be changed by
this.

#### Scenario: A group has played several exchanges
- **WHEN** the next Narrator request is assembled
- **THEN** only the latest note carries the party state
- **AND** earlier turns keep what each player said
