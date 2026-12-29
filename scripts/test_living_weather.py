# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""The weather function and the calendar helpers."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.weather import (
    _MONTHS, moon_phase_for, season_for, weather_at, weather_note,
)

IDENTITY = "sample-campaign"
YEARS = (1492, 1493, 1494)
POSITION = {
    "clear": 0, "thick fog": 0, "clouding over": 1, "rain": 2, "storm": 2,
    "snow": 2, "first snow": 2, "clearing": 3,
}


def _blocks(identity, year):
    """Every block of one weather year, Thawmonth 1 to Coldmonth 28."""
    for month in _MONTHS:
        calendar_year = year + 1 if month in ("Firstmonth", "Coldmonth") else year
        for day in range(1, 29):
            for hour in (0, 6, 12, 18):
                yield month, day, weather_at(identity, calendar_year, month, day, hour)


class WeatherFunctionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.years = {year: list(_blocks(IDENTITY, year)) for year in YEARS}

    def test_same_block_same_weather(self):
        for hour in range(24):
            first = weather_at(IDENTITY, 1492, "Springmonth", 6, hour)
            self.assertEqual(weather_at(IDENTITY, 1492, "Springmonth", 6, hour), first)
            self.assertEqual(weather_at(IDENTITY, 1492, "Springmonth", 6, hour // 6 * 6), first)

    def test_campaigns_differ(self):
        other = list(_blocks("another-campaign", 1492))
        self.assertNotEqual(other, self.years[1492])

    def test_each_change_is_one_step(self):
        blocks = [value for year in YEARS for _, _, value in self.years[year]]
        for before, after in zip(blocks, blocks[1:]):
            step = (POSITION[after] - POSITION[before]) % 4
            self.assertIn(step, (0, 1), (before, after))

    def test_a_believable_year(self):
        for blocks in self.years.values():
            days = [[v for _, _, v in blocks[i:i + 4]] for i in range(0, len(blocks), 4)]
            changes = sum(a != b for d in days for a, b in zip(d, d[1:]))
            changes += sum(a[-1] != b[0] for a, b in zip(days, days[1:]))
            self.assertTrue(1.0 <= changes / len(days) <= 2.2, changes / len(days))
            fine = sum(set(d) == {"clear"} for d in days)
            self.assertTrue(len(days) * 0.1 <= fine <= len(days) * 0.5, fine)

    def test_seasons_and_remembered_days(self):
        seen = set()
        for blocks in self.years.values():
            first_snow_days = set()
            snowed = False
            for month, day, value in blocks:
                seen.add(value)
                if season_for(month) == "Winter":
                    self.assertNotIn(value, ("rain", "storm"))
                    if value in ("snow", "first snow"):
                        if not snowed:
                            self.assertEqual(value, "first snow")
                        snowed = True
                else:
                    self.assertNotIn(value, ("snow", "first snow"))
                if value == "first snow":
                    first_snow_days.add((month, day))
            self.assertEqual(len(first_snow_days), 1)
        self.assertEqual(seen, set(POSITION))


class CalendarTests(unittest.TestCase):
    def test_seasons(self):
        expected = {
            "Spring": ("Thawmonth", "Springmonth", "Bloommonth"),
            "Summer": ("Sunmonth", "Heatmonth", "Harvestmonth"),
            "Autumn": ("Autumnmonth", "Fademonth", "Frostmonth"),
            "Winter": ("Yearend", "Firstmonth", "Coldmonth"),
        }
        for season, months in expected.items():
            self.assertEqual([season_for(m) for m in months], [season] * 3)

    def test_moon(self):
        self.assertEqual(moon_phase_for(1), "New Moon")
        self.assertEqual(moon_phase_for(15), "Full Moon")
        self.assertEqual(len({moon_phase_for(d) for d in range(1, 29)}), 8)

    def test_note_words(self):
        self.assertEqual(weather_note({"weather": ""}), "")
        calm = weather_note({"weather": "rain"})
        self.assertIn("Weather: rain (under a roof or below ground", calm)
        self.assertIn("Current season and weather override older weather details", calm)
        self.assertNotIn("just changed", calm)
        self.assertIn("just changed", weather_note({"weather": "rain", "weatherNews": True}))


if __name__ == "__main__":
    unittest.main()
