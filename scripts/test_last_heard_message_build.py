# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""What players last heard in a room, in the list actually sent to the narrator."""

import builtins
import copy
import importlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from scripts.test_prompt_assembly_goldens import _make_config_stub
from scripts.test_departure_after_move import (
    AREA, HISTORY, MODULE, TRACKER, WAIT, _Model, _model, _read, _sandbox, _write,
    after_move, main, utils,
)

_web = types.ModuleType("web.web_interface")
_web.__getattr__ = lambda _name: None
_combat = types.ModuleType("core.managers.combat_manager")
_combat.run_combat_simulation = None
with mock.patch.dict(sys.modules, {
    "config": _make_config_stub(), "main": main,
    "web.web_interface": _web, "core.managers.combat_manager": _combat,
}):
    action_handler = importlib.import_module("core.ai.action_handler")

HALL = "A chair lies on its side and the north door hangs open."
GALLERY = "Three blue lamps burn over an empty plinth."


class _Narrator(_Model):
    """Stubbed model that also keeps every narrator message list."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list = []

    def __call__(self, **kwargs):
        if kwargs["task"] == "dm_main":
            self.sent.append(copy.deepcopy(kwargs["messages"]))
            return json.dumps({"narration": "Noted.", "actions": []})
        reply = super().__call__(**kwargs)
        if kwargs.get("json_contract"):
            # A real rewrite need not echo a key it was not asked about.
            room = json.loads(reply)
            room.pop("playersLastHeardHere", None)
            return json.dumps(room)
        return reply


def _turn(narrator: _Narrator, words: str, reply: str, move_to: str = "") -> str:
    """One turn in main_game_loop's order; returns the room message it sent."""
    tracker = _read(TRACKER)
    history = _read(HISTORY) + [
        main.build_active_pc_user_message(words, {"active_character": "pc0"})
    ]
    history = main.update_conversation_history(history, tracker, {"plotPoints": []}, {})
    history = main.update_character_data(history, tracker)
    history = main.order_conversation_messages(history, "system")
    main.save_conversation_history(history)
    main.get_ai_response(copy.deepcopy(history))
    sent = narrator.sent[-1]
    printed = [str(call) for call in builtins.print.call_args_list]
    if not any("compression applied successfully" in line for line in printed):
        raise AssertionError("the message list was not compressed")

    actions = []
    if move_to:
        actions = [{"action": "transitionLocation", "parameters": {"newLocation": move_to}}]
    main.process_ai_response(
        json.dumps({"narration": reply, "actions": actions}), tracker,
        _read(AREA)["locations"][0], history,
    )
    if move_to:
        after_move.join(WAIT)
        reloaded = main.process_conversation_history(_read(HISTORY))
        main.save_conversation_history(main.remove_duplicate_messages(reloaded))
        main.needs_conversation_history_update = False

    rooms = [m["content"] for m in sent if m["content"].startswith("Current Location:")]
    if len(rooms) != 1:
        raise AssertionError("expected one room message, got %d" % len(rooms))
    return rooms[0]


def _room(message: str) -> dict:
    return json.loads(message.split("\n", 1)[1])


class LastHeardMessageBuildTests(unittest.TestCase):
    def test_there_and_back(self):
        for party_size in (1, 4):
            narrator = _Narrator()
            with self.subTest(party_size=party_size), _sandbox(party_size), _model(narrator), \
                    mock.patch.object(tempfile, "gettempdir", return_value=str(Path.cwd())), \
                    mock.patch.object(utils.llm_router.llm, "call", new=narrator), \
                    mock.patch.object(main, "action_handler", action_handler), \
                    mock.patch.dict(sys.modules, {"main": main}):
                area = _read(AREA)
                for room, other in zip(area["locations"], ("A02", "A01")):
                    room.update(connectivity=[other], areaConnectivity=[], areaConnectivityId=[])
                _write(AREA, area)
                _write(Path("modules") / MODULE / "module_plot.json", {"plotPoints": []})
                graph = main.LocationGraph()
                with mock.patch.dict(graph.load_module_data.__globals__, {"write_debug": lambda _: None}):
                    graph.load_module_data()

                main.location_graph = graph
                _turn(narrator, "Look around.", HALL)
                _turn(narrator, "North.", GALLERY, move_to="A02")
                _turn(narrator, "Wait.", GALLERY)
                before_return = _room(_turn(narrator, "Back.", "You go back.", move_to="A01"))
                self.assertEqual(
                    before_return["playersLastHeardNextDoor"], {"Old Hall": HALL})

                for room in _read(AREA)["locations"]:
                    self.assertEqual(room["adventureSummary"], "The party passed through.")

                for words in ("What has changed?", "And now?"):
                    here = _room(_turn(narrator, words, "Nothing has."))
                    self.assertEqual(here["name"], "Old Hall")
                    self.assertEqual(here.get("playersLastHeardHere"), HALL)


if __name__ == "__main__":
    unittest.main()
