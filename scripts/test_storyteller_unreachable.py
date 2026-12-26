# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A provider failure never ends the game loop, at startup or on a turn.

The real main_game_loop runs in a temporary campaign. Only the router call is
stubbed, raising the real openai exceptions; sockets are blocked.
"""

import json
import os
import socket
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest import mock

import httpx
import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.test_prompt_assembly_goldens import (
    _make_config_stub,
    _temporary_fixture_directory,
    _write_live_note_fixture,
    _write_json,
    main,
)
import model_config
from utils import location_path_finder
from utils.llm_router import GameLLMTerminalError, LLMRouter
from utils.turn_fallback import LOST_THREAD_LINE, UNREACHABLE_LINE

PLAYER = "I look around."
OLD_REPLY = json.dumps({"narration": "Dust covers the old hall.", "actions": []})
REPLY = json.dumps({"narration": "The hall is quiet.", "actions": []})
REQUEST = httpx.Request("POST", "http://model.invalid/v1/chat/completions")
FAILURES = {
    "connection": lambda: openai.APIConnectionError(request=REQUEST),
    "timeout": lambda: openai.APITimeoutError(request=REQUEST),
}


def _no_network(*args, **_kwargs):
    raise AssertionError("this test module never uses the network: %r" % (args,))


_NETWORK_BLOCK = [
    mock.patch.object(socket.socket, "connect", _no_network),
    mock.patch.object(socket.socket, "connect_ex", _no_network),
    mock.patch.object(socket.socket, "sendto", _no_network),
    mock.patch.object(socket, "create_connection", _no_network),
    mock.patch.object(socket, "getaddrinfo", _no_network),
]


def setUpModule():
    for blocked in _NETWORK_BLOCK:
        blocked.start()


def tearDownModule():
    for blocked in _NETWORK_BLOCK:
        blocked.stop()


class _NextPrompt(BaseException):
    """Stop the game loop at a prompt."""


def _history() -> list:
    return json.loads(Path(main.json_file).read_text(encoding="utf-8"))


def _contents(role: str) -> list:
    return [str(m.get("content")) for m in _history() if m.get("role") == role]


def _state() -> dict:
    paths = [Path("party_tracker.json"), Path("journal.json")]
    paths += sorted(Path("characters").glob("*.json"))
    paths += sorted(Path("modules").glob("*/areas/*.json"))
    return {str(p): p.read_bytes() for p in paths if p.exists()}


class _Game:
    """The stubbed model and the typed lines for one run of the loop."""

    def __init__(self, failing_calls, task="dm_main"):
        self.failing_calls = failing_calls  # {call number of task: error factory}
        self.task = task
        self.calls = {"dm_main": 0, "dm_validation": 0}
        self.printed = []
        self.prompts = []
        self.before_failure = None
        self.rejections = 0  # validator replies that ask for a retry first

    def call(self, *args, **kwargs):
        task = kwargs.get("task") or args[0]
        self.calls[task] = self.calls.get(task, 0) + 1
        if task == self.task and self.calls[task] in self.failing_calls:
            self.before_failure = _state()
            raise self.failing_calls[self.calls[task]]()
        if task == "dm_validation" and self.rejections:
            self.rejections -= 1
            return json.dumps({"valid": False, "reason": "Describe the hall."})
        return REPLY if task == "dm_main" else json.dumps({"valid": True})

    def show(self, *args, **_kwargs):
        self.printed.append(" ".join(str(a) for a in args))

    def told(self) -> int:
        return sum(UNREACHABLE_LINE in line for line in self.printed)

    def play(self, lines):
        """Run the loop, noting what is on disk each time it asks for a line."""
        remaining = list(lines)

        def type_line(_prompt=""):
            self.prompts.append(
                {"users": _contents("user"), "assistants": _contents("assistant"),
                 "state": _state(), "told": self.told(), "calls": dict(self.calls)}
            )
            if not remaining:
                raise _NextPrompt
            return remaining.pop(0)

        def route(_router, *args, **kwargs):
            return self.call(*args, **kwargs)

        with mock.patch.object(LLMRouter, "call", route), \
                mock.patch.object(type(main.llm), "call", route), \
                mock.patch("builtins.input", side_effect=type_line), \
                mock.patch("builtins.print", side_effect=self.show):
            try:
                main.main_game_loop()
            except _NextPrompt:
                pass


@contextmanager
def _campaign(party_size: int, resumed: bool):
    from core.managers.campaign_manager import CampaignManager
    from core.memories import initialize_memories
    from utils import validation_routing

    original_cwd = Path.cwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            _write_live_note_fixture(party_size)
            # The full validator reads a room description the fixture omits.
            for area_path in Path("modules").glob("*/areas/*.json"):
                area = json.loads(area_path.read_text(encoding="utf-8"))
                for location in area.get("locations", []):
                    location.setdefault("description", "A stone room.")
                _write_json(area_path, area)
            history = [m for m in _history() if m.get("role") == "system"]
            if resumed:
                history += [
                    {"role": "user", "content": "We search the old hall."},
                    {"role": "assistant", "content": OLD_REPLY},
                ]
            _write_json(Path(main.json_file), history)
            with mock.patch.dict(sys.modules, {"config": _make_config_stub()}), \
                    mock.patch.object(model_config, "COMPRESSION_ENABLED", False), \
                    mock.patch.object(CampaignManager, "_module_scan_attempted", True), \
                    mock.patch.object(initialize_memories, "check_and_initialize_on_startup"), \
                    mock.patch.object(location_path_finder, "write_debug"), \
                    mock.patch.object(main, "recover_poisoned_creation_session_on_startup",
                                      return_value={}), \
                    mock.patch.object(main, "apply_turn_time_sync",
                                      new=partial(main.apply_turn_time_sync,
                                                  now_ts=datetime(2025, 1, 1))), \
                    mock.patch.object(validation_routing, "should_skip_llm_validation",
                                      return_value=(False, "exercise the validator")), \
                    mock.patch.object(main, "location_graph", None), \
                    mock.patch.object(main, "needs_conversation_history_update", False), \
                    mock.patch.object(main, "should_inject_creation_prompt", False), \
                    mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)):
                yield
        finally:
            os.chdir(original_cwd)


class StorytellerUnreachableTests(unittest.TestCase):
    def assert_line_played_once(self, game):
        """The typed line was answered, and history holds it exactly once."""
        after = game.prompts[-1]
        self.assertEqual(sum(PLAYER in line for line in after["users"]), 1)
        self.assertEqual(len(after["assistants"]), len(game.prompts[-2]["assistants"]) + 1)
        self.assertIn("The hall is quiet.", after["assistants"][-1])

    def test_startup_failure_opens_the_input_and_the_next_line_plays(self):
        for resumed in (False, True):
            for party_size in (1, 4):
                for kind, failure in FAILURES.items():
                    with self.subTest(resumed=resumed, party=party_size, kind=kind), \
                            _campaign(party_size, resumed):
                        game = _Game({1: failure})
                        game.play([PLAYER])

                        first = game.prompts[0]
                        self.assertEqual(first["told"], 1)
                        self.assertEqual(first["state"], game.before_failure)
                        self.assertEqual(len(first["users"]), 1 if resumed else 0)
                        self.assertEqual(first["assistants"], [OLD_REPLY] if resumed else [])
                        self.assertEqual(game.told(), 1)
                        self.assertEqual(game.calls["dm_main"], 2)
                        self.assert_line_played_once(game)
                        self.assertNotIn("SESSION RESUME RECAP", str(_history()))

    def test_terminal_outcome_at_startup_also_opens_the_input(self):
        for resumed in (False, True):
            with self.subTest(resumed=resumed), _campaign(1, resumed):
                game = _Game({1: lambda: GameLLMTerminalError("quota")})
                game.play([PLAYER])

                self.assertEqual(game.prompts[0]["told"], 1)
                self.assert_line_played_once(game)

    def test_failed_turn_leaves_nothing_behind_and_can_be_retyped(self):
        for task in ("dm_main", "dm_validation"):
            for party_size in (1, 4):
                for kind, failure in FAILURES.items():
                    with self.subTest(task=task, party=party_size, kind=kind), \
                            _campaign(party_size, resumed=False):
                        # dm_main call 1 is the opening scene, call 2 the turn.
                        game = _Game({2 if task == "dm_main" else 1: failure}, task)
                        game.play([PLAYER, PLAYER])

                        opened, failed = game.prompts[0], game.prompts[1]
                        self.assertEqual(failed["told"], 1)
                        self.assertEqual(failed["users"], opened["users"])
                        self.assertEqual(failed["assistants"], opened["assistants"])
                        self.assertEqual(failed["state"], game.before_failure)
                        self.assertEqual(game.told(), 1)
                        self.assert_line_played_once(game)

    def test_terminal_turn_takes_the_unanswered_line_back(self):
        for task in ("dm_main", "dm_validation"):
            for party_size in (1, 4):
                for kind in ("quota", "refusal"):
                    with self.subTest(task=task, party=party_size, kind=kind), \
                            _campaign(party_size, resumed=False):
                        failure = partial(GameLLMTerminalError, kind)
                        game = _Game({2 if task == "dm_main" else 1: failure}, task)
                        game.play([PLAYER, PLAYER])
                        self.assert_line_taken_back(game)

    def test_terminal_outcome_on_a_retry_takes_back_only_the_typed_line(self):
        for party_size in (1, 4):
            with self.subTest(party=party_size), _campaign(party_size, resumed=True):
                # dm_main call 1 is the recap, 2 the turn, 3 its corrected retry.
                game = _Game({3: partial(GameLLMTerminalError, "quota")})
                game.rejections = 1
                game.play([PLAYER, PLAYER])
                self.assertEqual(game.calls["dm_validation"], 2)
                self.assert_line_taken_back(game)

    def assert_line_taken_back(self, game):
        opened, failed = game.prompts[0], game.prompts[1]
        self.assertEqual(failed["users"], opened["users"])
        self.assertEqual(failed["assistants"], opened["assistants"])
        self.assertEqual(failed["state"], game.before_failure)
        self.assertEqual(sum(LOST_THREAD_LINE in line for line in game.printed), 1)
        self.assertEqual(game.told(), 0)
        self.assert_line_played_once(game)

    def test_failed_narration_after_a_resumed_fight_opens_the_input(self):
        fight = types.ModuleType("core.managers.combat_manager")
        fight.run_combat_simulation = lambda *_args: ("The fight ends.", None)

        with _campaign(4, resumed=True):
            tracker = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
            tracker["worldConditions"]["activeCombatEncounter"] = "LOC01-E1"
            _write_json(Path("party_tracker.json"), tracker)
            game = _Game({1: FAILURES["connection"]})
            with mock.patch.dict(sys.modules, {fight.__name__: fight}):
                game.play([])

            self.assertEqual(game.prompts[0]["told"], 1)
            self.assertIn("The fight ends.", game.prompts[0]["users"][-1])

    def test_programming_errors_are_not_swallowed(self):
        with _campaign(1, resumed=False):
            game = _Game({1: lambda: KeyError("bug")})
            with self.assertRaises(KeyError):
                game.play([])
            self.assertEqual(game.told(), 0)


if __name__ == "__main__":
    unittest.main()
