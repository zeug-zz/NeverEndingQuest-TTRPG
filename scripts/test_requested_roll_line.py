# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A requested roll is always shown, once, on screen and in history."""

import json
import unittest
from unittest.mock import Mock, patch

from scripts.test_prompt_assembly_goldens import main
from utils.roll_request_lines import missing_roll_lines

PARTIES = (["Vitreol"], ["Vitreol", "Acheron", "Merisiel", "Sable"])


def _roll(name="Vitreol", roll_type="skill_check", **extra):
    params = {"characterName": name, "rollType": roll_type, "dc": 10, "reason": "why"}
    if roll_type == "skill_check":
        params["skill"] = "Persuasion"
    else:
        params["ability"] = "dexterity"
    params.update(extra)
    return {"action": "requestRoll", "parameters": params}


def _run(party, narration, actions):
    """Process one stubbed reply; return (screen text, stored reply)."""
    history = []
    printed = Mock()
    response = json.dumps({"narration": narration, "actions": actions})
    with patch.object(main, "is_creation_mode_active", return_value=False), \
            patch.object(main, "load_json_file", return_value={"partyMembers": party}), \
            patch.object(main, "save_conversation_history"), \
            patch.object(main.story_moments, "capture_story_moment_turn"), \
            patch.object(main.story_moments, "save_accepted_story_moment_turn"), \
            patch.object(main, "print", printed, create=True), \
            patch.object(main.action_handler, "process_action",
                         Mock(return_value={"status": "continue"}), create=True):
        result = main.process_ai_response(
            response, {"partyMembers": party}, {}, history
        )
    screen = "\n".join(
        str(call.args[1]) for call in printed.call_args_list if len(call.args) > 1
    )
    assert result["content"] == history[-1]["content"]
    return screen, json.loads(history[-1]["content"])


class RequestedRollLineTest(unittest.TestCase):
    def test_line_is_shown_and_stored_for_one_and_four_pcs(self):
        for party in PARTIES:
            with self.subTest(size=len(party)):
                screen, stored = _run(party, "The guard folds their arms.", [_roll()])
                line = "Vitreol, roll a Persuasion check (DC 10)."
                self.assertEqual(screen.count(line), 1)
                self.assertEqual(
                    stored["narration"], "The guard folds their arms.\n\n" + line
                )
                self.assertEqual(stored["actions"], [_roll()])

    def test_no_second_line_when_the_narration_asks(self):
        for party in PARTIES:
            with self.subTest(size=len(party)):
                asked = "The guard waits. Vitreol, make a Persuasion check."
                screen, stored = _run(party, asked, [_roll()])
                self.assertEqual(stored["narration"], asked)
                self.assertNotIn("DC 10", screen)

    def test_several_rolls_get_one_line_each(self):
        actions = [_roll(), _roll("Acheron", "saving_throw", dc=12)]
        _, stored = _run(PARTIES[1], "The floor gives way.", actions)
        self.assertEqual(
            stored["narration"].split("\n\n")[1].split("\n"),
            [
                "Vitreol, roll a Persuasion check (DC 10).",
                "Acheron, roll a Dexterity saving throw (DC 12).",
            ],
        )

    def test_invalid_request_adds_nothing(self):
        invalid = _roll()
        del invalid["parameters"]["dc"]
        _, stored = _run(PARTIES[0], "Quiet.", [invalid])
        self.assertEqual(stored["narration"], "Quiet.")

    def test_what_counts_as_asking(self):
        for narration, lines in (
            ("Roll Persuasion, Vitreol.", 0),
            ("Can you roll a Persuasion check?", 0),
            ("Acheron, roll Persuasion.", 1),
            ("Vitreol, your Persuasion may help here.", 1),
            ("Vitreol, roll initiative. Persuasion may help.", 1),
            ("Stones roll past as Vitreol tries persuasion.", 1),
        ):
            with self.subTest(narration=narration):
                self.assertEqual(
                    len(missing_roll_lines([_roll()], narration)), lines
                )
        save = _roll(roll_type="saving_throw", ability="dex", advantage="disadvantage")
        self.assertEqual(
            missing_roll_lines([save], "Vitreol, roll a Dexterity check."),
            ["Vitreol, roll a Dexterity saving throw with disadvantage (DC 10)."],
        )
        self.assertEqual(
            missing_roll_lines([save], "Vitreol, make a Dexterity saving throw."), []
        )


if __name__ == "__main__":
    unittest.main()
