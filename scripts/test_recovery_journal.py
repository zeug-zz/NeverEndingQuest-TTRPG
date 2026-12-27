# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks that start-up recovery journals each departed visit."""

import contextlib
import copy
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import core.ai.cumulative_summary as cumulative_summary  # noqa: E402

TRACKER = {
    "module": "Recovery_Fixture",
    "partyMembers": [],
    "partyNPCs": [],
    "worldConditions": {
        "year": 1492, "month": "Ches", "day": 12, "time": "09:30:00",
        "currentAreaId": "CTR001",
    },
}


def _transition(src: tuple, dst: tuple) -> dict:
    return {"role": "user", "content": "Location transition: %s (%s) to %s (%s)" % (src + dst)}


def _summary(room: str, text: str) -> dict:
    return {"role": "assistant", "content": "=== LOCATION SUMMARY ===\n\n%s:\n%s" % (room, text)}


def _typed(text: str) -> dict:
    return {"role": "user", "content": "Player: " + text}


def _narration(text: str) -> dict:
    return {"role": "assistant", "content": text}


class _Model:
    """Stands in for llm.call and keeps every chronicler prompt it was given."""

    def __init__(self, meet: threading.Barrier = None) -> None:
        self.meet = meet  # diary pages wait here for each other
        self.met: list = []
        self.chronicles: list = []  # (room, dialogue) for each chronicler prompt

    def __call__(self, *, task, messages, json_output=False, observer=None, **_):
        system, user = str(messages[0]["content"]), str(messages[-1]["content"])
        if system.startswith("You are a chronicler"):
            room = user.split("Events in ", 1)[1].split(":", 1)[0]
            self.chronicles.append((room, user))
            return "Chronicle of " + room
        if system.startswith("You write one page of the players' diary"):
            if self.meet is not None:
                self.meet.wait()
                self.met.append(True)
            return "Diary page of " + user.split("Place of this visit: ", 1)[1].split("\n", 1)[0]
        raise AssertionError("unexpected model prompt: " + system[:40])


@contextlib.contextmanager
def _sandbox():
    (ROOT / "tmp").mkdir(exist_ok=True)
    original = os.getcwd()
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
        os.chdir(scratch)
        try:
            os.makedirs("modules/logs")
            Path("party_tracker.json").write_text(json.dumps(TRACKER), encoding="utf-8")
            yield
        finally:
            os.chdir(original)


def _run(history: list, model: _Model = None):
    """Run start-up recovery once; return (new history, journal entries, model)."""
    model = model or _Model()
    with _sandbox(), mock.patch.object(cumulative_summary.llm, "call", new=model):
        result = cumulative_summary.check_and_compact_missing_summaries(
            copy.deepcopy(history), copy.deepcopy(TRACKER)
        )
        journal = []
        if Path("journal.json").exists():
            journal = json.loads(Path("journal.json").read_text(encoding="utf-8"))["entries"]
    return result, journal, model


def _hall_history() -> list:
    """Gate was already summarized; Hall was left without a summary; Cellar is current."""
    return [
        {"role": "system", "content": "system"},
        _transition(("Start", "S01"), ("Gate", "G01")),
        _summary("Gate", "GATE-ONLY summary of the earlier visit."),
        _transition(("Gate", "G01"), ("Hall", "H01")),
        _typed("we open the hall door"),
        _narration("Hall narration."),
        _transition(("Hall", "H01"), ("Cellar", "C01")),
        _narration("Cellar narration."),
    ]


def _two_walks_history() -> list:
    """Hall and Cellar were both left without summaries; Vault is the current room."""
    return [
        {"role": "system", "content": "system"},
        _transition(("Gate", "G01"), ("Hall", "H01")),
        _typed("hall line"),
        _narration("Hall narration."),
        _transition(("Hall", "H01"), ("Cellar", "C01")),
        _typed("cellar line"),
        _narration("Cellar narration."),
        _transition(("Cellar", "C01"), ("Vault", "V01")),
        _typed("vault line"),
        _narration("Vault narration."),
    ]


def _walk_then_play_history() -> list:
    """Hall was left without a summary; the player kept typing after arriving in Cellar."""
    return [
        {"role": "system", "content": "system"},
        _transition(("Gate", "G01"), ("Hall", "H01")),
        _typed("we open the hall door"),
        _narration("Hall narration."),
        _transition(("Hall", "H01"), ("Cellar", "C01")),
        _typed("late line in the cellar"),
        _narration("Cellar narration after arrival."),
    ]


class RecoveryJournalTests(unittest.TestCase):
    def test_departed_visit_gets_one_journal_entry_from_its_own_lines(self):
        history = _hall_history()
        result, journal, model = _run(history)

        self.assertEqual([entry["location"] for entry in journal], ["Hall"])
        self.assertIn("we open the hall door", journal[0]["summary"])
        hall_prompts = [dialogue for room, dialogue in model.chronicles if room == "Hall"]
        self.assertTrue(hall_prompts)
        for dialogue in hall_prompts:
            self.assertIn("we open the hall door", dialogue)
            self.assertIn("Hall narration.", dialogue)
            self.assertNotIn("GATE-ONLY", dialogue)
            self.assertNotIn("Cellar narration", dialogue)
        self.assertEqual(result[:4], history[:4])
        self.assertIn("Chronicle of Hall", result[4]["content"])
        self.assertEqual(result[5:], history[6:])

    def test_two_departed_visits_are_journaled_in_order_with_their_own_lines(self):
        history = _two_walks_history()
        result, journal, model = _run(history)

        self.assertEqual([entry["location"] for entry in journal], ["Hall", "Cellar"])
        own = {"Hall": "hall line", "Cellar": "cellar line"}
        others = {"Hall": ("cellar line", "vault line"), "Cellar": ("hall line", "vault line")}
        for room, line in own.items():
            prompts = [dialogue for name, dialogue in model.chronicles if name == room]
            self.assertTrue(prompts, room)
            for dialogue in prompts:
                self.assertIn(line, dialogue)
                for other in others[room]:
                    self.assertNotIn(other, dialogue)
        self.assertEqual(result[:2], history[:2])
        self.assertIn("Chronicle of Hall", result[2]["content"])
        self.assertEqual(result[3], history[4])
        self.assertIn("Chronicle of Cellar", result[4]["content"])
        self.assertEqual(result[5:], history[7:])

    def test_journal_calls_of_two_visits_overlap(self):
        # Only a diary-page call waits, so a serial run breaks the barrier.
        model = _Model(meet=threading.Barrier(2, timeout=5))
        _run(_two_walks_history(), model)

        self.assertEqual(len(model.met), 2)

    def test_lines_typed_after_the_walk_stay_out_of_the_journal_and_in_history(self):
        history = _walk_then_play_history()
        result, journal, model = _run(history)

        self.assertEqual([entry["location"] for entry in journal], ["Hall"])
        for _room, dialogue in model.chronicles:
            self.assertNotIn("late line in the cellar", dialogue)
            self.assertNotIn("Cellar narration after arrival.", dialogue)
        self.assertNotIn("late line in the cellar", json.dumps(journal))
        self.assertEqual(result[:2], history[:2])
        self.assertIn("Chronicle of Hall", result[2]["content"])
        self.assertEqual(result[3:], history[4:])


if __name__ == "__main__":
    unittest.main()
