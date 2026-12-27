# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# TABLETOP MODE: one source for the season and weather line that place text must follow.

from collections.abc import Mapping
from typing import Any, Optional


def game_date_context(party_tracker_data: Any) -> Optional[str]:
    """Return the game-date line for location payloads, or None when no season is recorded.

    Season and weather come from party_tracker worldConditions, so a module's
    authored place text cannot overrule the game's own calendar.
    """
    if not isinstance(party_tracker_data, Mapping):
        return None
    world = party_tracker_data.get("worldConditions")
    if not isinstance(world, Mapping):
        return None
    season = world.get("season")
    if not isinstance(season, str) or not season.strip():
        return None
    weather = world.get("weather")
    weather_part = ""
    if isinstance(weather, str) and weather.strip():
        weather_part = f", weather: {weather.strip()}"
    return (
        f"{season.strip()} (game date){weather_part}. "
        "This overrides season or weather words in the place text."
    )
