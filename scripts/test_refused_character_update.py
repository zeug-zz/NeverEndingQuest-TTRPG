# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A refused sheet update must not swallow the rest of the turn."""

import json
import unittest
from pathlib import Path
from unittest import mock

from scripts import test_storyteller_unreachable as harness

setUpModule = harness.setUpModule
tearDownModule = harness.tearDownModule

NARRATION = "You pocket the silver key."
REFUSAL = "The updates model refused the change."


class _Game(harness._Game):
    def __init__(self, actions):
        super().__init__({})
        self.reply = json.dumps({"narration": NARRATION, "actions": actions})

    def call(self, *args, **kwargs):
        result = super().call(*args, **kwargs)
        if (kwargs.get("task") or args[0]) == "dm_main" and self.calls["dm_main"] == 2:
            return self.reply
        return result


class RefusedCharacterUpdateTests(unittest.TestCase):
    def play_turn(self, update_count, failure=None, other_status="continue"):
        names = json.loads(Path("party_tracker.json").read_text())["partyMembers"]
        updates = [
            {"action": "updateCharacterInfo",
             "parameters": {"characterName": name, "changes": "gains a silver key"}}
            for name in names[:update_count]
        ]
        other_action = {"action": "updateTime", "parameters": {"timeEstimate": 5}}
        game = _Game([*updates, other_action])

        def process_action(action, *_args):
            if action["action"] == "updateTime":
                return {"status": other_status, "error_message": "Time update failed."}
            name = action["parameters"]["characterName"]
            if name == names[0]:
                if failure == "exception":
                    raise RuntimeError(REFUSAL)
                if failure:
                    return {"status": "error", "response_data": {"error_message": REFUSAL}}
            if failure == "both":
                return {"status": "error", "error_message": f"Could not update {name}."}
            return {"status": "continue", "needs_update": True}

        with mock.patch.object(
            harness.main.action_handler, "process_action", side_effect=process_action, create=True,
        ) as process:
            game.play([harness.PLAYER])
        self.assertEqual(process.call_count, update_count + 1)
        self.assertCountEqual([call.args[0] for call in process.call_args_list],
                              [*updates, other_action])
        self.assertEqual(process.call_args.args[0], other_action)
        self.assertEqual(sum(harness.PLAYER in line for line in game.prompts[-1]["users"]), 1)
        return game, names[0]

    def assert_refusal(self, game, name, *, narrated=True):
        notices = [i for i, line in enumerate(game.printed) if "sheet was not changed" in line]
        self.assertEqual(len(notices), 1)
        self.assertIn(name, game.printed[notices[0]])
        self.assertIn("say that again or check the sheet", game.printed[notices[0]])
        history = harness._history()
        notes = [(i, entry["content"]) for i, entry in enumerate(history)
                 if entry["role"] == "system" and REFUSAL in entry["content"]]
        (index, note), = notes
        self.assertTrue(note.startswith("[SYSTEM] "))
        self.assertIn("sheet was NOT changed", note)
        if narrated:
            narration_indices = [i for i, line in enumerate(game.printed)
                                 if "Dungeon Master:" in line and NARRATION in line]
            self.assertEqual(len(narration_indices), 1)
            self.assertLess(narration_indices[0], notices[0])
            self.assertEqual(history[index - 1]["role"], "assistant")
            self.assertEqual(json.loads(history[index - 1]["content"])["narration"], NARRATION)

    def test_single_refusal_and_partial_batch_refusal(self):
        for party_size, updates in ((1, 1), (4, 2)):
            with self.subTest(party_size=party_size), harness._campaign(party_size, resumed=False):
                self.assert_refusal(*self.play_turn(updates, failure="error"))

    def test_concurrent_exception(self):
        with harness._campaign(4, resumed=False):
            self.assert_refusal(*self.play_turn(2, failure="exception"))

    def test_two_refusals_share_one_notice_and_one_note(self):
        with harness._campaign(4, resumed=False):
            other = json.loads(Path("party_tracker.json").read_text())["partyMembers"][1]
            game, name = self.play_turn(2, failure="both")
            self.assert_refusal(game, name)
            notice, = [line for line in game.printed if "sheet was not changed" in line]
            self.assertIn(other, notice)
            note, = [line for line in harness._contents("system") if REFUSAL in line]
            self.assertIn(f"Could not update {other}.", note)

    def test_later_action_error_preserves_refusal_without_saving_failed_reply(self):
        with harness._campaign(1, resumed=False):
            self.assert_refusal(*self.play_turn(1, failure="error", other_status="error"),
                                narrated=False)
            self.assertNotIn(NARRATION, str(harness._contents("assistant")))
            self.assertIn("[SYSTEM] Time update failed.", harness._contents("system"))

    def test_recursive_followup_receives_the_note_once(self):
        with harness._campaign(1, resumed=False):
            game, name = self.play_turn(1, failure="error", other_status="needs_response")
            self.assert_refusal(game, name)
            self.assertEqual(game.calls["dm_main"], 3)

    def test_combat_followup_reads_note_from_the_reloaded_history(self):
        with harness._campaign(1, resumed=False):
            tracker = json.loads(Path("party_tracker.json").read_text())
            name = tracker["partyMembers"][0]
            reply = json.dumps({"narration": NARRATION, "actions": [
                {"action": "updateCharacterInfo",
                 "parameters": {"characterName": name, "changes": "gains a silver key"}},
                {"action": "createEncounter", "parameters": {}},
            ]})
            summary = {"role": "user", "content": "Combat Summary: The fight ends."}

            def process_action(action, *_args):
                if action["action"] == "updateCharacterInfo":
                    return {"status": "error", "error_message": REFUSAL}
                harness.main.save_conversation_history([*harness._history(), summary])
                return {"status": "needs_post_combat_narration"}

            with mock.patch.object(harness.main.action_handler, "process_action",
                                   side_effect=process_action, create=True), \
                    mock.patch.object(harness.main, "_startup_narration", return_value=None) as followup, \
                    mock.patch.object(harness.main, "trace_combat_exit_complete"), \
                    mock.patch("builtins.print") as printed:
                harness.main.process_ai_response(reply, tracker, {}, harness._history())

            history = harness._history()
            self.assertEqual(followup.call_args.args[0], history)
            self.assertEqual(history[-2], summary)
            self.assertTrue(history[-1]["content"].startswith("[SYSTEM] "))
            self.assertIn(REFUSAL, history[-1]["content"])
            output = [" ".join(map(str, call.args)) for call in printed.call_args_list]
            intro, = [i for i, line in enumerate(output) if NARRATION in line]
            notice, = [i for i, line in enumerate(output) if "sheet was not changed" in line]
            self.assertLess(intro, notice)
            game = mock.Mock(printed=output)
            self.assert_refusal(game, name, narrated=False)

    def test_success_does_not_show_or_save_a_refusal(self):
        with harness._campaign(4, resumed=False):
            game, _ = self.play_turn(2)
            self.assertIn(NARRATION, game.prompts[-1]["assistants"][-1])
            self.assertTrue(any("Dungeon Master:" in line and NARRATION in line
                                for line in game.printed))
            self.assertFalse(any("sheet was not changed" in line for line in game.printed))
            self.assertFalse(any("sheet was NOT changed" in line
                                 for line in harness._contents("system")))


if __name__ == "__main__":
    unittest.main()
