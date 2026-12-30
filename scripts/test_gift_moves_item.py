# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks of the rule that a gift moves the item."""

import importlib
import json
import sys
import types
import unittest
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.test_prompt_assembly_goldens import (
    REPO_ROOT,
    _character_fixture,
    _make_config_stub,
    _write_json,
    main,
)
from scripts.test_shared_place_validation import _scene, _TurnFinished
import model_config
from utils import location_path_finder
from utils.character_identity import normalize_character_name
from utils.gift_handover_check import GiftTurn, find_declared_gift

ROPE = "Hempen Rope (50 feet)"
LINE = "I give Vitreol my rope."
TOLD = "You hand Vitreol the rope, and Vitreol slings it over one shoulder."
STILL = f"The {ROPE} is still with Acheron."


def _sheet_path(name):
    return Path("characters") / (normalize_character_name(name) + ".json")


def _equip(name, *items):
    path = _sheet_path(name)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = dict(_character_fixture(name), hitPoints=10, maxHitPoints=12)
    data["equipment"] = [
        {"item_name": item, "item_type": "miscellaneous", "quantity": 1} for item in items
    ]
    _write_json(path, data)


def _update(name, op, item=ROPE):
    return {
        "action": "updateCharacterInfo",
        "parameters": {"characterName": name, "ops": [{"op": op, "item": item, "quantity": 1}]},
    }


REMOVE = _update("Acheron", "inventory_remove")
ADD = _update("Vitreol", "inventory_add")


def _reply(narration=TOLD, *actions):
    return json.dumps({"narration": narration, "actions": list(actions)})


def _party(party_size, npc=False):
    """Give Acheron the rope. A lone PC travels with Vitreol as a party NPC."""
    tracker = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
    tracker["active_character"] = "Acheron"
    if party_size == 1 or npc:
        tracker["partyMembers"] = [n for n in tracker["partyMembers"] if n != "Vitreol"]
        tracker["partyNPCs"] = [{"name": "Vitreol", "role": "guide"}]
    _write_json(Path("party_tracker.json"), tracker)
    _equip("Acheron", ROPE, "Hand Crossbow")
    _equip("Vitreol")
    return tracker


class GiftValidationTests(unittest.TestCase):
    """Through main.validate_ai_response, the live validation entry point."""

    def _validate(self, tracker, turn, reply, line=LINE):
        with mock.patch.object(main.llm, "call", return_value='{"valid": true, "reason": "ok"}'), \
                mock.patch.object(model_config, "COMPRESSION_ENABLED", False), \
                mock.patch("builtins.print"):
            return main.validate_ai_response(
                reply, f"[Acheron]: {line}", "FIXTURE",
                [{"role": "user", "content": line}], tracker, gift_turn=turn,
            )

    def _with_party(self, size, npc=False):
        scene = _scene(size)
        scene.__enter__()
        self.addCleanup(scene.__exit__, None, None, None)
        config = mock.patch.dict(sys.modules, {"config": _make_config_stub()})
        config.start()
        self.addCleanup(config.stop)
        return _party(size, npc)

    def test_no_action_is_rejected_once_then_stands(self):
        for size in (1, 4):
            with self.subTest(size=size):
                tracker, turn = self._with_party(size), GiftTurn()
                ok, reason = self._validate(tracker, turn, _reply())
                self.assertFalse(ok)
                for part in ("Acheron", "Vitreol", ROPE, "inventory_remove", "inventory_add"):
                    self.assertIn(part, reason)
                ok, content = self._validate(tracker, turn, _reply())
                self.assertTrue(ok, content)
                self.assertEqual(turn.notice, STILL)

    def test_both_actions_pass(self):
        for size in (1, 4):
            with self.subTest(size=size):
                tracker, turn = self._with_party(size), GiftTurn()
                ok, content = self._validate(tracker, turn, _reply(TOLD, REMOVE, ADD))
                self.assertTrue(ok, content)
                self.assertEqual(len(json.loads(content)["actions"]), 2)
                self.assertEqual(turn.notice, "")

    def test_text_only_changes_that_move_the_item_pass(self):
        tracker = self._with_party(4)
        actions = [
            {"action": "updateCharacterInfo", "parameters": {"characterName": name, "changes": text}}
            for name, text in (
                ("Acheron", f"Removed {ROPE} from inventory."),
                ("Vitreol", f"Received {ROPE} from Acheron."),
            )
        ]
        ok, content = self._validate(tracker, GiftTurn(), _reply(TOLD, *actions))
        self.assertTrue(ok, content)

    def test_one_side_is_rejected_then_dropped(self):
        other = {"op": "hp_delta", "delta": -1}
        for label, actions in (
            ("receiver only", [ADD]),
            ("giver only", [REMOVE]),
        ):
            with self.subTest(label):
                tracker, turn = self._with_party(4), GiftTurn()
                ok, reason = self._validate(tracker, turn, _reply(TOLD, *actions))
                self.assertFalse(ok)
                self.assertIn(f"exact item name '{ROPE}'", reason)
                extra = {"action": "updateCharacterInfo",
                         "parameters": {"characterName": "Kira", "ops": [other]}}
                ok, content = self._validate(tracker, turn, _reply(TOLD, *actions, extra))
                self.assertTrue(ok, content)
                self.assertEqual(json.loads(content)["actions"], [extra])
                self.assertEqual(turn.notice, STILL)

    def test_both_sides_under_another_name_pass_with_the_full_name(self):
        for label, removed, added in (
            ("short add", ROPE, "Rope"),
            ("both short", "Rope", "rope"),
        ):
            with self.subTest(label):
                tracker, turn = self._with_party(4), GiftTurn()
                ok, content = self._validate(tracker, turn, _reply(
                    TOLD,
                    _update("Acheron", "inventory_remove", removed),
                    _update("Vitreol", "inventory_add", added),
                ))
                self.assertTrue(ok, content)
                self.assertEqual(json.loads(content)["actions"], [REMOVE, ADD])
                self.assertEqual(turn.notice, "")

    def test_text_changes_under_another_name_gain_the_exact_name(self):
        tracker = self._with_party(4)
        for received in ("Received rope from Acheron.", "Added the rope to inventory."):
            with self.subTest(received):
                actions = [
                    {"action": "updateCharacterInfo",
                     "parameters": {"characterName": name, "changes": text}}
                    for name, text in (
                        ("Acheron", "Removed rope from inventory."), ("Vitreol", received)
                    )
                ]
                turn = GiftTurn()
                ok, content = self._validate(tracker, turn, _reply(TOLD, *actions))
                self.assertTrue(ok, content)
                self.assertEqual(
                    json.loads(content)["actions"][1]["parameters"]["changes"],
                    f"{received} The item is named exactly '{ROPE}'.",
                )
                self.assertEqual(turn.notice, "")

    def test_an_unrelated_name_is_accepted_and_never_renamed(self):
        for label, actions in (
            ("torch add", [REMOVE, _update("Vitreol", "inventory_add", "Torch")]),
            ("torch remove", [_update("Acheron", "inventory_remove", "Torch"), ADD]),
            ("text", [REMOVE, {"action": "updateCharacterInfo", "parameters": {
                "characterName": "Vitreol", "changes": "Added a torch to inventory."}}]),
        ):
            with self.subTest(label):
                tracker, turn = self._with_party(4), GiftTurn()
                ok, content = self._validate(tracker, turn, _reply(TOLD, *actions))
                self.assertTrue(ok, content)
                self.assertEqual(json.loads(content)["actions"], actions)
                self.assertEqual(turn.notice, "")

    def test_one_pc_to_a_companion_without_a_sheet_needs_only_the_removal(self):
        tracker = self._with_party(1)
        _sheet_path("Vitreol").unlink()
        ok, reason = self._validate(tracker, GiftTurn(), _reply())
        self.assertFalse(ok)
        self.assertNotIn("inventory_add", reason)
        ok, content = self._validate(tracker, GiftTurn(), _reply(TOLD, REMOVE))
        self.assertTrue(ok, content)

    def test_not_a_gift(self):
        for size in (1, 4):
            tracker = self._with_party(size)
            for line in (
                "Should I give Vitreol my rope?",
                "I offer Vitreol my rope.",
                "Want my rope, Vitreol?",
                'I grin. "I give Vitreol my rope," as if.',
                "I give Vitreol my rope, just kidding.",
                "I would give Vitreol my rope if they asked.",
                "I don't give Vitreol my rope.",
                "I offer Vitreol my hand and pull her up.",
                "I hand Vitreol my hand and pull her up.",
                "I give Vitreol a hand.",
                "I give Vitreol a look.",
                "I give Vitreol my lantern oil.",
                "I ask Kira to give Vitreol the rope.",
            ):
                with self.subTest(size=size, line=line):
                    ok, content = self._validate(tracker, GiftTurn(), _reply(), line)
                    self.assertTrue(ok, content)

    def test_refusal_or_no_handover_in_the_reply_is_no_gift(self):
        tracker = self._with_party(4)
        for narration in (
            "Vitreol shakes their head. \"Keep it,\" they say, and will not take the rope.",
            "Vitreol refuses the rope you hold out.",
            "Vitreol studies the rope in your hand.",
            "The wind rises over the harbor.",
        ):
            with self.subTest(narration):
                ok, content = self._validate(tracker, GiftTurn(), _reply(narration))
                self.assertTrue(ok, content)

    def test_declared_forms(self):
        tracker = self._with_party(4)
        for line in (
            "I hand the rope to Vitreol.",
            "I toss Vitreol my rope!",
            "I nod and pass my hempen rope over to Vitreol.",
            "Acheron gives Vitreol the Hempen Rope (50 feet).",
        ):
            with self.subTest(line):
                gift = find_declared_gift(f"[Acheron]: {line}", tracker)
                self.assertEqual(gift, ("Acheron", "Vitreol", ROPE))


class GiftTurnLoopTests(unittest.TestCase):
    """The live game loop, executing the accepted actions on real sheets."""

    def test_second_failure_stands_and_the_chat_says_so(self):
        lone = _update("Vitreol", "inventory_add", "Rope")
        lone["parameters"]["changes"] = "Gains a rope."
        for size in (1, 4):
            with self.subTest(size=size), _scene(size), \
                    mock.patch.dict(sys.modules, {"config": _make_config_stub()}):
                _party(size)
                narrator, shown = self._run_loop([_reply(TOLD, lone), _reply(TOLD, lone)])
                self.assertEqual(narrator.call_count, 3)
                self.assertIn(ROPE, narrator.call_args_list[2].kwargs["transient_correction"])
                shown.assert_called_once_with(STILL)
                self.assertEqual(self._held("Acheron"), {ROPE: 1, "Hand Crossbow": 1})
                self.assertEqual(self._held("Vitreol"), {})

    def test_the_executed_actions_carry_the_full_name(self):
        actions = [
            _update("Acheron", "inventory_remove", "Rope"),
            _update("Vitreol", "inventory_add", "Rope"),
        ]
        for action in actions:
            action["parameters"]["changes"] = "Rope changes hands."
        for size in (1, 4):
            with self.subTest(size=size), _scene(size), \
                    mock.patch.dict(sys.modules, {"config": _make_config_stub()}):
                _party(size)
                narrator, shown = self._run_loop([_reply(TOLD, *actions)])
                self.assertEqual(narrator.call_count, 2)
                shown.assert_not_called()
                self.assertEqual(self._held("Acheron"), {"Hand Crossbow": 1})
                self.assertEqual(self._held("Vitreol"), {ROPE: 1})

    def test_absent_inventory_removal_does_not_interrupt_the_turn(self):
        for size in (1, 4):
            for outcome in ("absent", "mixed", "underflow", "duplicate_debit"):
                with self.subTest(size=size, outcome=outcome), _scene(size), \
                        mock.patch.dict(sys.modules, {"config": _make_config_stub()}), \
                        mock.patch.object(main, "show_failed_action", wraps=main.show_failed_action) as notice:
                    _party(size)
                    before = _sheet_path("Acheron").read_bytes()
                    action = _update("Acheron", "inventory_remove", "Copper whistle")
                    ops = action["parameters"]["ops"]
                    if outcome == "mixed":
                        ops.append({"op": "inventory_add", "item": "Silver comb"})
                    if outcome == "underflow":
                        ops.append({"op": "inventory_remove", "item": ROPE, "quantity": 2})
                    if outcome == "duplicate_debit":
                        ops[:] = [{"op": "inventory_remove", "item": ROPE}] * 2
                    reply = _reply("You turn out the pouch.", action)
                    self._run_loop([reply], line="I look in the pouch.")
                    self.assertIn(reply, [m["content"] for m in json.loads(Path(main.json_file).read_text())])
                    if outcome in ("underflow", "duplicate_debit"):
                        notice.assert_called_once_with("updateCharacterInfo", "Acheron", "")
                    else:
                        notice.assert_not_called()
                    if outcome == "mixed":
                        self.assertEqual(self._held("Acheron"), {ROPE: 1, "Hand Crossbow": 1, "Silver comb": 1})
                    else:
                        self.assertEqual(_sheet_path("Acheron").read_bytes(), before)

    def _held(self, name):
        data = json.loads(_sheet_path(name).read_text(encoding="utf-8"))
        return {item["item_name"]: item["quantity"] for item in data["equipment"]}

    def _run_loop(self, replies, *, line=LINE):
        from core.managers.campaign_manager import CampaignManager
        from core.memories import initialize_memories

        # The golden harness imports main with a stub; execute with the real one.
        combat = types.ModuleType("core.managers.combat_manager")
        combat.run_combat_simulation = lambda *_args, **_kwargs: None
        web = types.ModuleType("web.web_interface")
        web.__getattr__ = lambda _name: None
        with mock.patch.dict(sys.modules, {combat.__name__: combat, web.__name__: web}):
            action_handler = importlib.import_module("core.ai.action_handler")
        Path("schemas").mkdir(exist_ok=True)
        # The real field names with no value rules: the fixture sheets are small.
        real = json.loads((REPO_ROOT / "schemas/char_schema.json").read_text(encoding="utf-8"))
        _write_json(Path("schemas") / "char_schema.json",
                    {"type": "object", "properties": {key: {} for key in real["properties"]}})

        # The effect tracker asks a model about every update; not under test.
        effects = importlib.import_module("updates.update_character_effects")

        with mock.patch.object(model_config, "COMPRESSION_ENABLED", False), \
                mock.patch.object(effects, "update_character_effects", return_value=True), \
                mock.patch.object(CampaignManager, "_module_scan_attempted", True), \
                mock.patch.object(initialize_memories, "check_and_initialize_on_startup"), \
                mock.patch.object(location_path_finder, "write_debug"), \
                mock.patch.object(main, "recover_poisoned_creation_session_on_startup", return_value={}), \
                mock.patch.object(main, "apply_turn_time_sync",
                                  new=partial(main.apply_turn_time_sync, now_ts=datetime(2025, 1, 1))), \
                mock.patch.object(main, "action_handler", action_handler), \
                mock.patch.object(main, "location_graph", None), \
                mock.patch.object(main, "needs_conversation_history_update", False), \
                mock.patch.object(main, "should_inject_creation_prompt", False), \
                mock.patch.object(main, "get_ai_response",
                                  side_effect=[_reply("The party waits."), *replies]) as narrator, \
                mock.patch.object(main, "log_rejected_narrator_turn"), \
                mock.patch.object(main.llm, "call", return_value='{"valid": true, "reason": "ok"}'), \
                mock.patch.object(main, "show_gift_not_moved") as shown, \
                mock.patch.object(sys, "stdin", types.SimpleNamespace(isatty=lambda: True)), \
                mock.patch("builtins.input", side_effect=[f"[Acheron]: {line}", _TurnFinished]), \
                mock.patch("builtins.print"):
            with self.assertRaises(_TurnFinished):
                main.main_game_loop()
        return narrator, shown


if __name__ == "__main__":
    unittest.main()
