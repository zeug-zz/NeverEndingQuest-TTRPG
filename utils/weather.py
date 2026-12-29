# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# TABLETOP MODE: Python-owned weather and calendar, kept in worldConditions.

import random

from utils.campaign_identity import get_or_create_campaign_instance_id
from utils.enhanced_logger import warning
from utils.file_operations import safe_read_json, safe_write_json

CALM = "clear"
KEPT_KEYS = ("weather", "weatherHeld", "weatherNews")

# The weather year starts at Thawmonth 1, so that winter is one unbroken run.
_MONTHS = (
    "Thawmonth", "Springmonth", "Bloommonth", "Sunmonth", "Heatmonth",
    "Harvestmonth", "Autumnmonth", "Fademonth", "Frostmonth", "Yearend",
    "Firstmonth", "Coldmonth",
)
_SEASONS = ("Spring", "Summer", "Autumn", "Winter")
_MOONS = (
    "New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous",
    "Full Moon", "Waning Gibbous", "Last Quarter", "Waning Crescent",
)
_WINTER_START = 9 * 28 * 4
_YEAR_SLOTS = 12 * 28 * 4
# Positions in the cycle, and the chance that each one moves on at a change point.
_CLEAR, _CLOUD, _WET, _CLEARING = range(4)
_MOVE_ON = (0.25, 0.6, 0.45, 0.7)


def season_for(month: str) -> str:
    return _SEASONS[_MONTHS.index(month) // 3]


def moon_phase_for(day: int) -> str:
    return _MOONS[(day - 1) * 8 // 28 % 8]


def weather_at(identity: str, year: int, month: str, day: int, hour: int) -> str:
    """Return the weather of one six-hour block of one campaign."""
    month_index = _MONTHS.index(month)
    weather_year = year - 1 if month in ("Firstmonth", "Coldmonth") else year
    target = (month_index * 28 + day - 1) * 4 + hour // 6
    rng = random.Random(f"{identity}:{weather_year}")
    position, value, first_snow_day = _CLEAR, CALM, None
    for slot in range(1, target + 1):
        move, rare = rng.random(), rng.random()
        winter = slot >= _WINTER_START
        previous = position
        closing = slot >= _YEAR_SLOTS - 3  # run out, to meet the clear new year
        if slot == _WINTER_START and position == _WET:
            position = _CLEARING  # first snow always arrives out of cloud
        elif (position != _CLEAR) if closing else (move < _MOVE_ON[position]):
            position = (position + 1) % 4
        if position == _CLEAR:
            # A foggy night or morning, from a clear sky and back to it.
            foggy = not closing and previous == _CLEAR and value == CALM and slot % 4 < 2 and rare < 0.04
            value = "thick fog" if foggy or (value == "thick fog" and move > 0.7) else CALM
        elif position == _CLOUD:
            value = "clouding over"
        elif position == _CLEARING:
            value = "clearing"
        elif winter:
            if first_snow_day is None:
                first_snow_day = slot // 4
            value = "first snow" if first_snow_day == slot // 4 else "snow"
        elif previous != _WET:
            value = "storm" if rare < 0.12 else "rain"
    return value


def apply_time_step(world: dict, minutes: int, move_weather: bool) -> None:
    """Bring the calendar, and for game time the weather, up to the new time."""
    month, day = world.get("month"), world.get("day")
    if month not in _MONTHS:
        warning(f"WEATHER: Unknown month '{month}'", category="time_sync")
        return
    hour = int(world["time"][:2])
    world["season"] = season_for(month)
    world["dayNightCycle"] = "Day" if 6 <= hour < 18 else "Night"
    world["moonPhase"] = moon_phase_for(day)
    if not move_weather:
        return
    _fill_calm(world)
    if world.get("weatherHeld") and minutes < 60:
        return
    try:
        identity = get_or_create_campaign_instance_id()
    except (OSError, ValueError) as exc:
        identity = None
        warning(f"WEATHER: Campaign identity unreadable: {exc}", category="time_sync")
    if not identity:
        warning("WEATHER: No campaign identity; weather kept", category="time_sync")
        return
    world.pop("weatherHeld", None)
    value = weather_at(identity, world["year"], month, day, hour)
    if value == world["weather"]:
        return
    # Midnight turning "first snow" into "snow" is no news to anyone.
    if not (world["weather"] == "first snow" and value == "snow"):
        world["weatherNews"] = True
    world["weather"] = value


def _fill_calm(world: dict) -> bool:
    if str(world.get("weather") or "").strip():
        return False
    world["weather"] = CALM
    world["weatherHeld"] = True
    return True


def _edit_tracker(edit) -> None:
    tracker = safe_read_json("party_tracker.json")
    world = tracker.get("worldConditions") if isinstance(tracker, dict) else None
    if isinstance(world, dict) and edit(world):
        if not safe_write_json("party_tracker.json", tracker):
            warning("WEATHER: Could not save party_tracker.json", category="time_sync")


def fill_calm_at_start() -> None:
    _edit_tracker(_fill_calm)


def take_news(party_tracker_data: dict) -> bool:
    """A note has carried the change: drop the marker. True when there was one."""
    world = party_tracker_data.get("worldConditions")
    if not isinstance(world, dict) or not world.pop("weatherNews", None):
        return False
    _edit_tracker(lambda saved: saved.pop("weatherNews", None))
    return True


def offer_news_again() -> None:
    """The turn that carried the change was taken back."""
    _edit_tracker(lambda saved: saved.update(weatherNews=True) or True)


def weather_note(world: dict) -> str:
    """The DM note's weather words, or nothing when no weather is recorded."""
    weather = str(world.get("weather") or "").strip()
    if not weather:
        return ""
    note = (
        f"Weather: {weather} (under a roof or below ground it is only heard, or not noticed)."
        " Current season and weather override older weather details in place descriptions."
    )
    if world.get("weatherNews"):
        note += (
            " The weather has just changed: mention it in passing if the "
            "characters could see or hear it."
        )
    return note
