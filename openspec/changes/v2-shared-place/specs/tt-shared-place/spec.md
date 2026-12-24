# Shared Place Delta

## Purpose

Give players and narrator a shared, actionable sense of place grounded in authored facts while leaving room for improvisation.

## ADDED Requirements

### Requirement: Read-only authored exits
The DM note and validator SHALL use the same read-only exit facts. Loading map and area topology SHALL leave source and backup files unchanged.

#### Scenario: Local, cross-area, and unresolved exits
- **WHEN** a place has authored connections to rooms in its own area, to another area, and through a way with no resolved destination
- **THEN** resolved exits SHALL carry destination name, module-qualified ID, and same-area or other-area relation
- **AND** authored door or way text SHALL be preserved where present; unresolved destinations SHALL be explicit rather than guessed

#### Scenario: Legacy topology loads without rewriting files
- **WHEN** the runtime loads an area whose legacy connection entries previously triggered repair writes
- **THEN** those entries SHALL be interpreted in memory and neither the area nor its backup SHALL change

### Requirement: Narrator place packet
The DM note SHALL orient the narrator with the current place, authored landmarks and doors where present, and known or unexplored exits instead of names-only adjacency.

#### Scenario: Shared orientation at either party size
- **WHEN** a 1-PC or 4-PC party enters the same authored scene
- **THEN** both DM-note layouts SHALL convey the same local place facts without requiring grid coordinates

### Requirement: Conservative place validation
The place check SHALL flag only clear contradictions of authored exits or landmarks, using the existing validation call and retry limit. Uncertain claims SHALL pass the place check. Narration alone SHALL NOT establish a route, and a travel commit SHALL still require a legal route.

#### Scenario: Clear contradiction
- **WHEN** narration moves an authored landmark or states a destination contrary to authored exit facts
- **THEN** the existing validation flow SHALL flag the contradiction with correction guidance

#### Scenario: Invented place is mentioned
- **WHEN** a player or narrator mentions an unmapped place such as "my uncle's old mill"
- **THEN** the mention SHALL NOT trigger a place contradiction or create a route to the mill
- **AND** travelling there SHALL still require a legal route

#### Scenario: Validation context repeats a place fact
- **WHEN** a place fact appears in both the authoritative packet and a legacy validator context block
- **THEN** assembled validator evidence SHALL send that fact once and retain distinct evidence needed by other checks

### Requirement: Ambiguous exit travel does not commit
Travel SHALL NOT change the party's location when the current room has both a same-area exit and a cross-area exit to different rooms sharing the requested room ID.

#### Scenario: Two authored exits share a requested room ID
- **WHEN** a 1-PC or 4-PC party requests that bare room ID from the room with both exits
- **THEN** travel SHALL be rejected through the existing correction flow, naming both destination rooms and their areas

#### Scenario: Only one exit uses the requested room ID
- **WHEN** another room shares the requested ID but is not an authored exit from the current room
- **THEN** this ambiguity guard SHALL NOT reject the request on that basis
