# narrator-people-aims Specification

## Purpose

Lets people in the world pursue their own aims, using only what they could have heard or seen.

## Requirements

### Requirement: Aims are openings
The Narrator SHALL use a present person's aim as an optional opening, never
as a required outcome or a substitute for a PC's choice. Authored `wants`,
`secret` and `revealedWhen` SHALL remain on the person in room context.

#### Scenario: A companion speaks up and the party changes course
- **WHEN** a companion has a fitting aim and the players choose another way
- **THEN** the request instructs the Narrator that the companion may speak or act in character without overriding the players' choice

#### Scenario: An existing module does not specify wants
- **WHEN** a published module has no person fields
- **THEN** the Narrator can portray people from existing characterization without any rewrite or durable invented aim

### Requirement: People remember plans they heard
The Narrator request SHALL include a bounded, read-only block attributing recent committed, non-superseded decision quotes and oaths to speakers and to people recorded as hearing them. Recent oaths take priority over decisions. Hearing comes only from reported hearers and verified companion witness links. The same rules apply for one and four PCs.

#### Scenario: A villain heard the plan in the inn
- **WHEN** the plan was spoken aloud, the villain was recorded hearing it, and the villain is now listed as a monster in a different room in the same module
- **THEN** the block can carry the plan to that villain without a character sheet or a match on the earlier room or area

#### Scenario: A companion hears a plan while traveling
- **WHEN** a current companion has an individual witness link to the decision in the same campaign and module
- **THEN** the companion can remember it after travel, but a late joiner without a link gains no claim from current membership alone

#### Scenario: Evidence input is unavailable
- **WHEN** memory or the current area is missing or unreadable
- **THEN** the request omits the block, logs the failure and continues the turn

#### Scenario: Malformed decision rows
- **WHEN** some decision rows are malformed
- **THEN** those rows are logged and omitted, and the remaining valid evidence is still sent

### Requirement: Room presence does not imply hearing
For current room `npcs` and `monsters`, the block SHALL match campaign, module and exact reported name, ignoring case and outer spaces. Room listings show presence only. Repeated names within one room list SHALL be skipped; a name listed in both lists is one person.

#### Scenario: Being in the room is not hearing the plan
- **WHEN** the report does not name the person as a hearer, their name is repeated within a room list, or the report is from another campaign or module
- **THEN** the block does not supply that plan to the person

### Requirement: Separate Narrator history from actor knowledge
The prompt SHALL instruct the Narrator to record everyone able to hear the
words, including people in the room, and only the listener for a whisper.
It SHALL instruct the Narrator that a person acts only on what they saw,
heard or were told, that all other history is the Narrator's knowledge,
and that a secret comes out only by its authored condition.

#### Scenario: A secret and a private plan in context
- **WHEN** the Narrator has a private plan in its past record and a person has an authored secret
- **THEN** the request instructs that the plan is not shared knowledge and that the secret is not revealed before its condition

### Requirement: Away signs use local actor evidence
The existing weaver request SHALL add the departed room's hearing block, and one instruction that a person acts only on what they saw, heard or were told, only when that hearing evidence is nonempty. The weaver SHALL retain its present input, triggers and records. It SHALL NOT require source references or a marker. After a sign has been shown, later turns omit it, and its who, wants and discover reasons remain discoverable rather than repeated as complete thread text.

#### Scenario: Departure and return
- **WHEN** the party leaves a room with nonempty recorded hearing evidence and later returns
- **THEN** the weaver has that evidence in addition to its usual departure input, and the sign's reasons remain discoverable possibilities
