## ADDED Requirements

### Requirement: The current visit SHALL stay verbatim
The system MUST NOT replace or remove exchanges of the current location visit
with a summary, for any party size.

#### Scenario: A long stay in one place
- **WHEN** more than 15 exchanges have happened since the last location transition
- **THEN** the saved history still holds each of them as written
- **AND** no summary call is made

#### Scenario: A roll or choice is waiting
- **WHEN** the Narrator requested a roll or offered a choice early in a long visit
  and it is still unanswered
- **THEN** the next Narrator request contains that exact exchange

### Requirement: Earlier visits SHALL reach the Narrator as past record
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
