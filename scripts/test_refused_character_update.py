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

    def assert_refusal(self, game, name, *, narrated=True, changed=None):
        notices = [i for i, line in enumerate(game.printed) if "sheet was not changed" in line]
        self.assertEqual(len(notices), 1)
        self.assertIn(name, game.printed[notices[0]])
        self.assertIn("tell me only what is missing, or check the sheet", game.printed[notices[0]])
        history = harness._history()
        notes = [(i, entry["content"]) for i, entry in enumerate(history)
                 if entry["role"] == "system" and REFUSAL in entry["content"]]
        (index, note), = notes
        self.assertTrue(note.startswith("[SYSTEM] "))
        self.assertIn("sheet was NOT changed", note)
        self.assertIn("Do not repeat applied changes; re-send only the missing change.", note)
        if changed:
            self.assertIn(f"Changes were applied to the sheets for {changed}.", game.printed[notices[0]])
            self.assertIn(f"Confirmed sheet changes: {changed}.", note)
        else:
            self.assertNotIn("Confirmed sheet changes:", note)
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
                names = json.loads(Path("party_tracker.json").read_text())["partyMembers"]
                self.assert_refusal(*self.play_turn(updates, failure="error"),
                                    changed=names[1] if updates == 2 else None)

    def test_concurrent_exception(self):
        with harness._campaign(4, resumed=False):
            other = json.loads(Path("party_tracker.json").read_text())["partyMembers"][1]
            self.assert_refusal(*self.play_turn(2, failure="exception"), changed=other)

    def test_two_refusals_share_one_notice_and_one_note(self):
        with harness._campaign(4, resumed=False):
            other = json.loads(Path("party_tracker.json").read_text())["partyMembers"][1]
            game, name = self.play_turn(2, failure="both")
            self.assert_refusal(game, name)
            notice, = [line for line in game.printed if "sheet was not changed" in line]
            self.assertIn(other, notice)
            note, = [line for line in harness._contents("system") if REFUSAL in line]
            self.assertIn(f"Could not update {other}.", note)

    def test_later_action_error_shares_the_note_after_the_saved_reply(self):
        with harness._campaign(1, resumed=False):
            game, name = self.play_turn(1, failure="error", other_status="error")
            self.assert_refusal(game, name)
            note, = [line for line in harness._contents("system") if "Time update failed." in line]
            self.assertIn(REFUSAL, note)

    def test_single_success_is_named_when_another_action_fails(self):
        with harness._campaign(1, resumed=False):
            _, name = self.play_turn(1, other_status="error")
            note, = [line for line in harness._contents("system") if "Time update failed." in line]
            self.assertIn(f"Confirmed sheet changes: {name}.", note)

    def check_failed_actions(self, actions, process, expected_calls, notice, *, seamless=False):
        tracker = json.loads(Path("party_tracker.json").read_text())
        history = [*harness._history(), {"role": "user", "content": harness.PLAYER}]
        game = _Game(actions)
        with mock.patch.object(harness.main.action_handler, "process_action",
                               side_effect=process, create=True) as handler, \
                mock.patch.object(harness.main, "ENABLE_SEAMLESS_TRANSITION_POSTPROCESSOR", seamless), \
                mock.patch.object(harness.main, "generate_arrival_narration") as arrival, \
                mock.patch("builtins.print", side_effect=game.show):
            harness.main.process_ai_response(game.reply, tracker, {}, history)
        arrival.assert_not_called()
        self.assertEqual([call.args[0]["action"] for call in handler.call_args_list], expected_calls)
        narration, = [i for i, line in enumerate(game.printed) if NARRATION in line]
        correction, = [i for i, line in enumerate(game.printed) if notice in line]
        self.assertLess(narration, correction)
        self.assertNotRegex(game.printed[correction].lower(), r"say .*again|type your line")
        self.assertFalse(any(REFUSAL in line for line in game.printed))
        self.assertEqual(json.loads(Path("party_tracker.json").read_text()), tracker)
        self.assertEqual(harness._contents("user").count(harness.PLAYER), 1)
        self.assertFalse(any(line.startswith("Location transition:") for line in harness._contents("user")))
        saved = harness._history()
        self.assertEqual(saved[-2], {"role": "assistant", "content": game.reply})
        self.assertEqual(sum(entry == saved[-2] for entry in saved), 1)
        self.assertEqual(saved[-1]["role"], "system")
        self.assertTrue(saved[-1]["content"].startswith("[SYSTEM] "))
        self.assertIn(REFUSAL, saved[-1]["content"])
        self.assertNotIn("Outer error", saved[-1]["content"])
        self.assertIn("Do not repeat applied changes; re-send only the missing change.", saved[-1]["content"])
        return saved[-1]["content"]

    def test_non_move_failures_continue_and_deduplicate(self):
        for size in (1, 4):
            for kind, notice in (
                ("createEncounter", "The fight did not go ahead as planned."),
                ("updatePlot", "Part of that did not happen. The changes that went through stand; tell me only what is missing."),
            ):
                with self.subTest(size=size, kind=kind), harness._campaign(size, resumed=False):
                    actions = [{"action": kind}, {"action": kind}, {"action": "updateTime"}]
                    self.check_failed_actions(
                        actions, lambda a, *_: {"status": "error", "error_message": REFUSAL}
                        if a["action"] == kind else {"status": "continue"},
                        [kind, kind, "updateTime"], notice,
                    )

    def test_move_error_skips_time_and_later_actions(self):
        move = {"action": "transitionLocation", "parameters": {"newLocation": "V05"}}
        time = {"action": "updateTime", "parameters": {"timeEstimate": 20}}
        for size in (1, 4):
            for seamless, before in ((False, []), (False, [time]), (True, [time])):
                with self.subTest(size=size, seamless=seamless, explicit=bool(before)), \
                        harness._campaign(size, resumed=False):
                    note = self.check_failed_actions(
                        [*before, move, {"action": "createEncounter"}],
                        lambda *_: {"status": "error", "response_data": {"error_message": REFUSAL},
                                    "error_message": "Outer error"},
                        ["transitionLocation"], "The attempted move did not happen.", seamless=seamless,
                    )
                    self.assertIn("The attempted move did not happen; actions after it were not run.", note)
                    self.assertNotIn("everything else was applied", note.lower())

    def test_failed_transfer_names_both_characters_and_item(self):
        with harness._campaign(4, resumed=False):
            giver, receiver, *_ = json.loads(Path("party_tracker.json").read_text())["partyMembers"]
            item = "Reliquary of Saint Rydal"
            actions = [
                {"action": "updateCharacterInfo", "parameters": {
                    "characterName": name, "ops": [{"op": op, "item": item, "quantity": 1}],
                }}
                for name, op in ((giver, "inventory_remove"), (receiver, "inventory_add"))
            ]
            with mock.patch.object(harness.main, "execute_atomic_transfer_pair",
                                   return_value={"ok": False, "error": REFUSAL}) as execute:
                self.check_failed_actions(
                    [*actions, {"action": "updateTime"}], lambda *_: {"status": "continue"},
                    ["updateTime"], f"The item did not change hands: {item} from {giver} to {receiver}",
                )
            execute.assert_called_once()

    def test_refused_move_hands_off_without_advancing_time(self):
        move = {"action": "transitionLocation", "parameters": {"newLocation": "V05"}}
        time = {"action": "updateTime", "parameters": {"timeEstimate": 20}}
        for seamless in (False, True):
            with self.subTest(seamless=seamless), harness._campaign(1, resumed=False):
                tracker = json.loads(Path("party_tracker.json").read_text())
                game = _Game([time, move])
                with mock.patch.object(harness.main, "ENABLE_SEAMLESS_TRANSITION_POSTPROCESSOR", seamless), \
                        mock.patch.object(harness.main.action_handler, "process_action", create=True,
                                          return_value={"status": "needs_response"}) as handler, \
                        mock.patch.object(harness.main, "_startup_narration", return_value=None) as handoff:
                    harness.main.process_ai_response(game.reply, tracker, {}, harness._history())
                self.assertEqual([call.args[0] for call in handler.call_args_list], [move])
                handoff.assert_called_once()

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
