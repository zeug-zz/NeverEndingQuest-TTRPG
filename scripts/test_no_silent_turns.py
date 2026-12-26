# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A turn whose attempts all fail still shows the player a line."""

import copy
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import test_shared_place_validation as shared
from utils.llm_router import GameLLMTerminalError
from utils.turn_fallback import (
    LOST_THREAD_LINE,
    ROLL_NOTE,
    showable_narration,
    with_roll_note,
)

BOOKKEEPING = (
    "Deterministic mechanics precheck failed: Explicit bookkeeping correction claim "
    "requires matching updateCharacterInfo action coverage."
)
ARRIVAL = "NPC arrival state sync failed: 'old card player' is mentioned in narration."
OTHER = "Restore the east wall landmark."
NARRATION = "The old card player taps the table and waits."


def _reply(actions=(), narration=NARRATION):
    return json.dumps({"narration": narration, "actions": list(actions)})


ROLL = {"action": "requestRoll", "parameters": {}}


class DecisionTests(unittest.TestCase):
    def test_action_free_word_check_rejections_show_their_narration(self):
        for reason in (BOOKKEEPING, BOOKKEEPING.lower(), ARRIVAL):
            for response in (_reply(), json.dumps({"narration": NARRATION})):
                with self.subTest(reason=reason, response=response):
                    self.assertEqual(showable_narration(response, reason), NARRATION)

    def test_everything_else_gets_the_plain_line(self):
        for response, reason in (
            (_reply([ROLL]), ARRIVAL),
            (_reply(), OTHER),
            (_reply(), ""),
            (_reply(narration="  "), ARRIVAL),
            ("not JSON", ARRIVAL),
            ("[]", ARRIVAL),
            (None, ARRIVAL),
        ):
            with self.subTest(response=response, reason=reason):
                self.assertIsNone(showable_narration(response, reason))

    def test_roll_note_is_added_only_for_a_rejected_roll(self):
        self.assertEqual(with_roll_note("Note.", _reply([ROLL])), f"Note. {ROLL_NOTE}")
        for response in (_reply(), "not JSON", None):
            self.assertEqual(with_roll_note("Note.", response), "Note.")


class MainLoopTests(unittest.TestCase):
    def _turn(self, party_size, replies, reasons):
        saved = []
        real_save = shared.main.save_conversation_history

        def save(history):
            saved.append(copy.deepcopy(history))
            real_save(history)

        verdicts = [json.dumps({"valid": False, "reason": reason}) for reason in reasons]
        printed = mock.Mock()
        with (
            mock.patch.object(shared.main, "save_conversation_history", new=save),
            # The harness imports main with its own copy of the helper module.
            mock.patch.dict(shared.main.show_lost_thread.__globals__, {"print": printed}),
        ):
            narrator, commit, _, _ = shared.SharedPlaceValidationTests()._run_turn(
                party_size, replies, verdicts, force_full=True, exhausted=True,
            )
        self.assertEqual(commit, [])
        history = saved[-1]
        self.assertTrue(any(
            message["role"] == "user" and shared.PLAYER in message["content"]
            for message in history
        ))
        shown = [" ".join(call.args) for call in printed.call_args_list]
        return shown, history, narrator

    def test_five_rejected_attempts_show_the_plain_line(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                reasons = [f"{OTHER} ({attempt})" for attempt in range(5)]
                shown, history, _ = self._turn(party_size, [_reply()] * 5, reasons)
                (line,) = shown
                self.assertIn(LOST_THREAD_LINE, line)
                self.assertEqual(history[-1]["role"], "system")

    def test_last_reply_reason_decides_after_a_short_circuit(self):
        # The real bookkeeping check rejects this one without a validator call.
        money = _reply(narration="You pay 5 gp.")
        for party_size in (1, 4):
            # A repeated reason stops the loop before it records the newest one.
            with self.subTest(party_size=party_size, last="word check"):
                shown, history, _ = self._turn(party_size, [_reply(), money, money], [OTHER])
                (line,) = shown
                self.assertIn("You pay 5 gp.", line)
                self.assertEqual(history[-1], {"role": "assistant", "content": money})
            with self.subTest(party_size=party_size, last="other reason"):
                shown, history, _ = self._turn(party_size, [money, _reply(), _reply()], [OTHER] * 2)
                (line,) = shown
                self.assertIn(LOST_THREAD_LINE, line)
                self.assertEqual(history[-1]["role"], "system")

    def test_retry_is_told_to_keep_the_roll(self):
        rejected = _reply([ROLL])
        _, _, narrator = self._turn(1, [rejected] * 2, [OTHER, OTHER])
        self.assertIn(ROLL_NOTE, narrator[1].kwargs["transient_correction"])

    def test_terminal_provider_outcome_shows_the_plain_line(self):
        shown, _, _ = self._turn(1, [GameLLMTerminalError("quota")], [])
        (line,) = shown
        self.assertIn(LOST_THREAD_LINE, line)


if __name__ == "__main__":
    unittest.main()
