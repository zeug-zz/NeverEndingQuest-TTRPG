# Living Weather Delta

## ADDED Requirements

### Requirement: Stored weather in party tracker
Python SHALL keep the weather only at `worldConditions.weather` in `party_tracker.json`, with two new keys beside it: `weatherHeld` while the first value is held and `weatherNews` while a change is not yet offered. Changing it SHALL NOT call a model or add a file or store. Save and Load SHALL carry the value unchanged.

#### Scenario: Save and load round trip
- **WHEN** a 1-PC or 4-PC campaign with weather "rain" is saved and loaded
- **THEN** `worldConditions.weather` SHALL read "rain" and no new file SHALL be written

### Requirement: The model cannot write the weather
`updatePartyTracker` SHALL ignore `weather`, `weatherHeld` and `weatherNews` from the model, nested in `worldConditions`, flat or dotted, and a `worldConditions` value that is not an object. The rest of the update SHALL apply.

#### Scenario: Model sends weather
- **WHEN** `updatePartyTracker` carries `worldConditions` with a weather value and another field
- **THEN** the weather keys SHALL be unchanged and the other field SHALL be applied

### Requirement: Pure function of identity and time
Weather SHALL be a pure function of the campaign instance ID and the game date and time. The same campaign at the same game hour SHALL always produce the same weather.

#### Scenario: Repeatable value
- **WHEN** the same campaign reaches the same game year, month, day and hour again
- **THEN** the weather SHALL equal the value produced the first time

### Requirement: Four daily change points, stepped
Weather SHALL change only at 00:00, 06:00, 12:00 and 18:00 game time, and each change SHALL move one step along clear, clouding over, rain or snow, clearing, or hold. Rain SHALL be used outside Winter and snow in Winter. Storm and thick fog SHALL be entered from an adjacent state. First snow SHALL occur on at most one day per Winter, entered from clouding over.

#### Scenario: Adjacent values
- **WHEN** game time crosses a change point
- **THEN** the new weather SHALL equal the previous weather or be one step from it

### Requirement: Time steps advance weather
Only game time steps (`updateTime`, which rest uses, and the NPC stat time estimate) SHALL advance the weather. Real-time turn clock sync SHALL NOT. A step inside the same six-hour block SHALL keep the weather. Once no value is held, any step into a new block SHALL follow the function, however short.

#### Scenario: Turn clock sync
- **WHEN** the real-time turn clock syncs
- **THEN** `worldConditions.weather` SHALL be unchanged

#### Scenario: Short step
- **WHEN** no value is held and `updateTime` advances 20 minutes inside a six-hour block
- **THEN** `worldConditions.weather` SHALL be unchanged

### Requirement: Calm initial value
An empty weather value SHALL be filled with "clear" at game start or the next time step and marked `weatherHeld`. While held, steps under one game hour SHALL keep it, even across a change point. The first step of one game hour or more SHALL clear the mark and follow the function.

#### Scenario: Empty at game start
- **WHEN** a 4-PC party starts with an empty weather value
- **THEN** `worldConditions.weather` SHALL read "clear" and hold through a 10-minute step

### Requirement: Calendar follows time steps
At every time step Python SHALL set `season`, `dayNightCycle` and `moonPhase` from month, hour and day of month. Spring SHALL be Thawmonth, Springmonth and Bloommonth; Summer SHALL be Sunmonth, Heatmonth and Harvestmonth; Autumn SHALL be Autumnmonth, Fademonth and Frostmonth; Winter SHALL be Yearend, Firstmonth and Coldmonth. Day SHALL be 06:00 to 17:59.

#### Scenario: Season and day boundary
- **WHEN** the month is Yearend and time moves from 05:59 to 06:00
- **THEN** `season` SHALL be "Winter" and `dayNightCycle` SHALL change from "Night" to "Day"

### Requirement: Moves keep weather
A move to another place or area SHALL keep `worldConditions.weather`. Area `weatherConditions` SHALL NOT overwrite it, and authored area files SHALL NOT be rewritten for this.

#### Scenario: Move keeps weather
- **WHEN** a 1-PC or 4-PC party moves areas while the weather is "snow"
- **THEN** `worldConditions.weather` SHALL remain "snow"

### Requirement: DM note weather line
Each turn the DM note SHALL carry the weather in a few words. A change SHALL be offered once, on the turn it occurs. Under a roof or below ground the note SHALL say the weather is only heard or not noticed.

#### Scenario: Change offered once
- **WHEN** the weather changes from "clear" to "rain"
- **THEN** the next DM note SHALL offer the change once and later notes SHALL carry only the current weather

#### Scenario: Indoors
- **WHEN** the party is under a roof or below ground
- **THEN** the DM note SHALL say the weather is only heard or not noticed

