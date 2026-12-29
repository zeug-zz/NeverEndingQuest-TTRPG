# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Time steps, the turn clock, moves and Save/Load, for one and four PCs."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.ai.action_handler import process_action
from core.managers.location_manager import update_world_conditions
from updates.save_game_manager import SaveGameManager
from updates.update_world_time import update_world_time
from utils import weather
from utils.turn_time_sync import apply_turn_time_sync

IDENTITY = "sample-campaign"
PARTIES = (["Ada"], ["Ada", "Bram", "Cole", "Dara"])


def _read():
    return json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))


def _world():
    return _read()["worldConditions"]


class TimeStepTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        Path("modules").mkdir()
        Path("modules/campaign.json").write_text(
            json.dumps({"campaign_instance_id": IDENTITY}), encoding="utf-8"
        )

    def start(self, members, **world):
        conditions = {
            "year": 1492, "month": "Springmonth", "day": 6, "time": "09:00:00",
            "weather": "", "season": "", "dayNightCycle": "", "moonPhase": "",
            "currentLocation": "Gate", "currentLocationId": "A01",
            "currentArea": "Town", "currentAreaId": "AREA01",
            "majorEventsUnderway": [],
        }
        conditions.update(world)
        Path("party_tracker.json").write_text(json.dumps(
            {"module": "M", "partyMembers": members, "worldConditions": conditions}
        ), encoding="utf-8")

    def expected(self):
        world = _world()
        return weather.weather_at(
            IDENTITY, world["year"], world["month"], world["day"], int(world["time"][:2])
        )

    def test_empty_value_is_calm_and_held_until_an_hour_passes(self):
        for members in PARTIES:
            self.start(members)
            weather.fill_calm_at_start()
            self.assertEqual(_world()["weather"], "clear")
            for _ in range(20):
                update_world_time("59")
                self.assertEqual(_world()["weather"], "clear")
                self.assertTrue(_world()["weatherHeld"])
            update_world_time("60")
            self.assertNotIn("weatherHeld", _world())
            self.assertEqual(_world()["weather"], self.expected())

    def test_first_step_fills_an_empty_value(self):
        self.start(PARTIES[0])
        update_world_time("10")
        self.assertEqual((_world()["weather"], _world()["weatherHeld"]), ("clear", True))
        self.assertNotIn("weatherNews", _world())

    def test_game_time_follows_the_function_and_marks_each_change(self):
        for members in PARTIES:
            self.start(members, weather="clear")
            changes = 0
            for _ in range(40):
                before = _world()["weather"]
                update_world_time("360")
                after = _world()["weather"]
                self.assertEqual(after, self.expected())
                changes += before != after
                self.assertEqual(bool(_world().pop("weatherNews", None)), before != after)
                weather.take_news(_read())
            self.assertGreater(changes, 3)

    def test_short_step_within_a_block_keeps_the_weather(self):
        self.start(PARTIES[0], time="06:05:00", weather="clear")
        update_world_time("60")
        first = _world()["weather"]
        for _ in range(12):
            update_world_time("20")
            self.assertEqual(_world()["weather"], first)

    def test_turn_clock_moves_time_but_not_weather(self):
        for members in PARTIES:
            self.start(members, time="11:55:00", weather="marker")
            now = datetime(2026, 1, 1)
            apply_turn_time_sync(now_ts=now)
            apply_turn_time_sync(now_ts=now + timedelta(minutes=15))
            self.assertEqual(_world()["time"], "12:10:00")
            self.assertEqual(_world()["weather"], "marker")
            self.assertNotIn("weatherNews", _world())
            self.assertEqual(_world()["season"], "Spring")

    def test_calendar_at_each_step(self):
        self.start(PARTIES[0], month="Yearend", day=15, time="05:59:00")
        update_world_time("0")
        self.assertEqual(
            [_world()[k] for k in ("season", "dayNightCycle", "moonPhase")],
            ["Winter", "Night", "Full Moon"],
        )
        update_world_time("1")
        self.assertEqual(_world()["dayNightCycle"], "Day")

    def test_move_keeps_the_weather(self):
        room = {"name": "Cellar", "locationId": "B01", "weatherConditions": ""}
        for members in PARTIES:
            self.start(members, weather="snow", weatherHeld=True, weatherNews=True)
            moved = update_world_conditions(
                dict(_world(), season="Winter", moonPhase="New Moon"), room, "Keep", "AREA02"
            )
            self.assertEqual(
                [moved[k] for k in ("weather", "weatherHeld", "weatherNews")],
                ["snow", True, True],
            )

    def test_the_model_cannot_write_the_weather(self):
        forged = {"weather": "storm", "weatherHeld": True, "weatherNews": True}
        shapes = [
            dict(forged),
            {"worldConditions": dict(forged)},
            {f"worldConditions.{key}": value for key, value in forged.items()},
            {"worldConditions": "storm"},
        ]
        for members in PARTIES:
            for shape in shapes:
                self.start(members, weather="rain")
                before = _world()
                parameters = dict(shape, activeQuest="Q1")
                process_action(
                    {"action": "updatePartyTracker", "parameters": parameters},
                    _read(), {}, [],
                )
                self.assertEqual(_world(), before, shape)
                self.assertEqual(_read()["activeQuest"], "Q1")
                self.assertFalse([key for key in _read() if "weather" in key])
            process_action(
                {"action": "updatePartyTracker", "parameters": {
                    "worldConditions": dict(forged, politicalClimate="tense")}},
                _read(), {}, [],
            )
            self.assertEqual(_world(), dict(before, politicalClimate="tense"))

    def test_save_and_load_carry_the_weather(self):
        for members in PARTIES:
            self.start(members, weather="rain", weatherNews=True)
            manager = SaveGameManager()
            saved, message = manager.create_save_game("weather", "essential")
            self.assertTrue(saved, message)
            folder = max(p.name for p in Path(manager.get_save_directory()).iterdir())
            self.start(members, weather="clear")
            restored, message = manager.restore_save_game(folder)
            self.assertTrue(restored, message)
            self.assertEqual((_world()["weather"], _world()["weatherNews"]), ("rain", True))


if __name__ == "__main__":
    unittest.main()
