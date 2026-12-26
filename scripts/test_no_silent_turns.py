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
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import test_shared_place_validation as shared
from utils.character_identity import normalize_character_name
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
    def test_new_game_opening_note_names_the_party_from_character_files(self):
        write_fixture = shared._write_live_note_fixture

        def write_named_fixture(party_size):
            # A file name differing from the slug proves the file was read.
            slugs = write_fixture(party_size)
            for slug in slugs:
                path = Path("characters") / f"{normalize_character_name(slug)}.json"
                sheet = json.loads(path.read_text(encoding="utf-8"))
                sheet["name"] = f"Sheet Name {slug}"
                path.write_text(json.dumps(sheet), encoding="utf-8")
            named.extend(f"Sheet Name {slug}" for slug in slugs)
            return slugs

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                named, sent = [], []
                build_note = shared.main._opening_scene_messages

                def capture(history, names):
                    sent.append(build_note(history, names))
                    return sent[-1]

                with (
                    mock.patch.object(shared, "_write_live_note_fixture", new=write_named_fixture),
                    mock.patch.object(shared.main, "_opening_scene_messages", new=capture),
                ):
                    self._turn(party_size, [_reply()] * 5, [f"{OTHER} ({i})" for i in range(5)])
                (messages,) = sent
                self.assertEqual(len(named), party_size)
                self.assertIn("opening scene of a new adventure", messages[-1]["content"])
                self.assertIn(f"Speak to {', '.join(named)} by name", messages[-1]["content"])

    def _turn(self, party_size, replies, reasons, line_kept=True):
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
        # A terminal provider outcome takes the typed line back so it can be retyped.
        self.assertEqual(any(
            message["role"] == "user" and shared.PLAYER in message["content"]
            for message in history
        ), line_kept)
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
        shown, _, _ = self._turn(1, [GameLLMTerminalError("quota")], [], line_kept=False)
        (line,) = shown
        self.assertIn(LOST_THREAD_LINE, line)


if __name__ == "__main__":
    unittest.main()
