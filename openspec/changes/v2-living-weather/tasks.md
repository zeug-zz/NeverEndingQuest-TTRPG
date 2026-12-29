# Tasks

## 1. Living weather

- [x] 1.1 Weather and calendar in Python: add a pure weather function keyed by campaign instance ID and game date and time, with the four-point stepped cycle, remembered days, and season, day/night and moon phase helpers, in a new module under `utils/`. No model call and no new store.
- [x] 1.2 Time-step wiring: call the function from `updateTime` and rest time steps only, not turn clock sync; carry the value through Save and Load; stop `update_world_conditions` in `core/managers/location_manager.py` from overwriting weather with area `weatherConditions`; fill an empty value with "clear" at game start or the next qualifying step.
- [x] 1.3 DM note and tests: add the weather line, the once-only change offer and the indoor or below-ground wording to the DM note builder. Tests: `scripts/test_living_weather.py` (pure function, repeatability, cycle steps, remembered days, calm fill, season/day/moon), `scripts/test_living_weather_time_steps.py` (updateTime and rest versus turn clock, short steps, Save/Load round trip, move keeps weather), and `scripts/test_living_weather_dm_note.py` (1-PC and 4-PC note, once-only offer, indoor wording). Run each with `.venv/bin/python`.

Sample listing (illustrative, one campaign, same for 1-PC and 4-PC):

```
Thawmonth 3 00:00  Spring  Night  clear           (filled at start)
Thawmonth 3 06:00  Spring  Day    clouding over
Thawmonth 3 12:00  Spring  Day    rain
Thawmonth 3 18:00  Spring  Night  clearing
```
