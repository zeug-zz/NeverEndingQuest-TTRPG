# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Tests for the repeated-wording line in the turn note."""

import json
import unittest
from dataclasses import replace

from core.combat.prompts import assemble_combat_context
from scripts.test_combat_decomposition_contract import (
    REVIEWED_CASES,
    make_reviewed_fixture,
)
from utils.said_lately import said_lately_line

PREFIX = "Said lately, leave out unless it changes or someone asks: "


def _replies(*texts, as_json=True):
    return [
        {"role": "assistant",
         "content": json.dumps({"narration": text, "actions": []}) if as_json else text}
        for text in texts
    ]


HISTORY = _replies(
    "The locked chest waits. Your chain-mail clinks as the room holds its breath.",
    "Dust settles on the locked chest, and the chain-mail clinks.",
    "The air holds its breath beside the locked chest.",
)


def _picked(history, player_line=""):
    line = said_lately_line(history, player_line)
    if not line:
        return []
    assert line.startswith(PREFIX) and line.endswith(".")
    return line[len(PREFIX):-1].split("; ")


class SaidLatelyTests(unittest.TestCase):
    def test_repeated_groups_are_picked_from_json_and_plain_replies(self):
        expected = {"locked chest", "chain mail clinks", "holds its breath"}
        self.assertEqual(set(_picked(HISTORY)), expected)
        self.assertEqual(_picked(HISTORY)[0], "locked chest")
        plain = _replies(*(json.loads(m["content"])["narration"] for m in HISTORY),
                         as_json=False)
        self.assertEqual(set(_picked(plain)), expected)

    def test_people_and_place_names_are_left_out(self):
        history = _replies(*["You see Old Mira waiting near the Salty Dog tonight."] * 3)
        picked = " ".join(_picked(history))
        for name in ("mira", "salty", "dog"):
            self.assertNotIn(name, picked)

    def test_players_topic_is_left_out(self):
        picked = _picked(HISTORY, "[Acheron]: I open the chests")
        self.assertNotIn("locked chest", picked)
        self.assertIn("holds its breath", picked)

    def test_inventory_context_is_not_the_players_topic(self):
        typed = "I wait\n[Inventory Context: locked chest key, chain mail]"
        self.assertEqual(_picked(HISTORY, typed), _picked(HISTORY, "I wait"))
        self.assertIn("locked chest", _picked(HISTORY, typed))

    def test_nothing_repeated_summaries_and_bad_history_give_empty(self):
        self.assertEqual(said_lately_line(_replies("A grey wolf.", "A tall door."), ""), "")
        summaries = _replies(*["=== the locked chest ==="] * 2, as_json=False)
        self.assertEqual(said_lately_line(summaries, ""), "")
        self.assertEqual(said_lately_line([None], ""), "")

    def test_only_the_last_five_replies_count(self):
        old = _replies(*["The locked chest waits."] * 2)
        fresh = _replies("One.", "Two.", "Three.", "Four.", "Five.")
        self.assertEqual(said_lately_line(old + fresh, ""), "")

    def test_at_most_five(self):
        text = ". ".join(f"word{n} thing{n}" for n in range(8))
        self.assertEqual(len(_picked(_replies(text, text))), 5)

    def test_fight_prompt_includes_the_line_for_one_and_four_pcs(self):
        for case in REVIEWED_CASES:
            with self.subTest(case=case["name"]):
                inputs, deps, _, _ = make_reviewed_fixture(case)
                inputs = replace(inputs, conversation_history=HISTORY)
                result = assemble_combat_context(inputs, deps)
                self.assertEqual(result.user_prompt.count(PREFIX), 1)
                self.assertIn("locked chest", result.user_prompt.split(PREFIX)[1])


if __name__ == "__main__":
    unittest.main()
