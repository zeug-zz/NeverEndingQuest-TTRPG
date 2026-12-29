# Proposal

## Why

The shared scene needs weather that stays the same for the same campaign and game hour, so players and the narrator see one consistent sky across sessions. Python owns the value; the narrator only uses it.

## What Changes

- Python keeps the current weather at `party_tracker.json` `worldConditions.weather`. Producing or changing it makes no model call and adds no file or store. Save and Load carry it unchanged.
- Weather is a pure function of campaign instance ID and game date and time. It changes only at 00:00, 06:00, 12:00 and 18:00, one step at a time along clear, clouding over, rain or snow, clearing. Storm, thick fog and first snow appear only on days picked by the same function.
- Only game time steps (`updateTime`, which rest uses, and the NPC stat time estimate) advance the weather clock. Real-time turn clock sync does not. A short step inside the same six-hour block keeps the weather.
- An empty value is filled with a calm value (clear) at game start or the next qualifying step, and held: steps under one game hour keep it, and the first step of one hour or more releases it.
- Season, day/night and moon phase are recomputed from month, hour and day of month at every time step.
- A move to another place or area keeps the weather instead of taking the area's blank `weatherConditions`.
- The model cannot write the weather: `updatePartyTracker` drops `weather`, `weatherHeld` and `weatherNews`.
- The DM note carries the weather in a few words each turn, offers a change once, and under a roof or below ground says the weather is only heard or not noticed.

## Capabilities

### New Capabilities

- `living-weather`: deterministic, Python-owned weather and calendar state carried in party tracker and read by the DM note.

### Modified Capabilities

None.

## Impact

- Touches `utils/` (new weather and calendar module), `core/managers/location_manager.py` (`update_world_conditions` stops overwriting weather), the time-step path for `updateTime` and rest, the `updatePartyTracker` handler, and the DM note builder.
- No new persisted file. `worldConditions` gains two keys, `weatherHeld` (the first value is held) and `weatherNews` (a change not yet offered to the narrator), beside the existing `weather`, `season`, `dayNightCycle` and `moonPhase`.
- One code path for 1-PC and 4-PC parties; tests cover both.

## Out of Scope

- Rules effects of weather (sight, pace, exposure).
- New screen parts or UI for weather.
