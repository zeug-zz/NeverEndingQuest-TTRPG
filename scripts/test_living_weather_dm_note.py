# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""The real main loop: the weather line, the once-only offer, a lost turn."""

import json
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.managers import world_weaver
from scripts.test_storyteller_unreachable import (
    FAILURES, PLAYER, REPLY, _Game, _campaign, setUpModule, tearDownModule,
)
from utils.llm_router import GameLLMTerminalError

LINE = "Weather: rain (under a roof or below ground it is only heard, or not noticed)."
NEWS = "The weather has just changed"


def _set_world(**values):
    path = Path("party_tracker.json")
    tracker = json.loads(path.read_text(encoding="utf-8"))
    tracker["worldConditions"].update(values)
    path.write_text(json.dumps(tracker), encoding="utf-8")


def _world():
    return json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))["worldConditions"]


class _NoteGame(_Game):
    """Keep the newest player message of every storyteller request."""

    def __init__(self, failing_calls, task="dm_main", change_on=None):
        super().__init__(failing_calls, task)
        self.notes = []
        self.change_on = change_on  # dm_main call whose actions change the weather

    def call(self, *args, **kwargs):
        messages = kwargs.get("messages") or args[-1]
        if (kwargs.get("task") or args[0]) == "dm_main":
            typed = [m["content"] for m in messages
                     if m.get("role") == "user" and PLAYER in str(m.get("content"))]
            self.notes.append(typed[-1] if typed else "")
            if self.calls["dm_main"] + 1 == self.change_on:
                _set_world(weather="rain", weatherNews=True)
        return super().call(*args, **kwargs)


class _HeldGame(_NoteGame):
    """Turn one loses the disk copy of the change, as a whole-tracker write would."""

    def call(self, *args, **kwargs):
        if (kwargs.get("task") or args[0]) == "dm_main" and self.calls["dm_main"] == 1:
            # The second request is turn one; the first is the opening.
            tracker = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
            tracker["worldConditions"].pop("weatherNews", None)
            Path("party_tracker.json").write_text(json.dumps(tracker), encoding="utf-8")
        return super().call(*args, **kwargs)


class WeatherNoteLoopTests(unittest.TestCase):
    def test_held_change_stays_on_disk_and_is_offered_next_turn(self):
        for party_size in (1, 4):
            with self.subTest(party=party_size), _campaign(party_size, resumed=False):
                _set_world(weather="rain", weatherNews=True)
                disk_seen = []  # the saved change, as each turn's weather check reads it

                def held_once(_tracker):
                    disk_seen.append(_world().get("weatherNews"))
                    return len(disk_seen) == 1  # signs or a word hold turn one only

                game = _HeldGame({})
                with mock.patch.object(world_weaver, "has_news", side_effect=held_once):
                    game.play([PLAYER, PLAYER])
                self.assertIn(LINE, game.notes[1])
                self.assertNotIn(NEWS, game.notes[1])
                self.assertEqual([True, True], disk_seen[:2])
                self.assertIn(NEWS, game.notes[2])
                self.assertNotIn("weatherNews", _world())

    def test_change_is_offered_once(self):
        for party_size in (1, 4):
            with self.subTest(party=party_size), _campaign(party_size, resumed=False):
                _set_world(weather="rain", weatherNews=True)
                game = _NoteGame({})
                game.play([PLAYER, PLAYER])
                first, second = game.notes[1], game.notes[2]
                self.assertIn(LINE, first)
                self.assertIn(NEWS, first)
                self.assertIn(LINE, second)
                self.assertNotIn(NEWS, second)
                self.assertNotIn("weatherNews", _world())

    def test_change_made_during_a_turn_reaches_the_next_note(self):
        for party_size in (1, 4):
            with self.subTest(party=party_size), _campaign(party_size, resumed=False):
                game = _NoteGame({}, change_on=2)
                game.play([PLAYER, PLAYER])
                self.assertIn("Weather: clear", game.notes[1])  # filled at start
                self.assertNotIn(NEWS, game.notes[1])
                self.assertIn(NEWS, game.notes[2])

    def test_a_turn_taken_back_offers_the_change_again(self):
        failures = [FAILURES["timeout"], partial(GameLLMTerminalError, "quota")]
        for party_size in (1, 4):
            for task in ("dm_main", "dm_validation"):
                for failure in failures:
                    with self.subTest(party=party_size, task=task), \
                            _campaign(party_size, resumed=False):
                        _set_world(weather="rain", weatherNews=True)
                        game = _NoteGame({2 if task == "dm_main" else 1: failure}, task)
                        game.play([PLAYER, PLAYER])
                        self.assertIn(NEWS, game.notes[-1])
                        self.assertNotIn("weatherNews", _world())


if __name__ == "__main__":
    unittest.main()
