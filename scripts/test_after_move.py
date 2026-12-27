# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks of the after-move background job."""

import copy
import json
import os
import sys
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.test_prompt_assembly_goldens import (
    _make_config_stub,
    _temporary_fixture_directory,
    _write_live_note_fixture,
    _write_json,
    main,
)
import core.managers
import model_config

# The fixture import of main restores sys.modules afterwards. Keep the one
# after_move instance the game uses for every module imported from here on.
after_move = main.after_move
sys.modules[after_move.__name__] = after_move
core.managers.after_move = after_move

from core.managers import status_manager
from utils import location_path_finder
from utils.encoding_utils import safe_json_dump

PLAYER = "I look around."
SUMMARY = "The party searched the hall and left together."
OLD_LINE = "We search the old hall."
TRANSITION = "Location transition: Old Hall (A01) to Quiet Gallery (LOC01)"
WAIT = 10


class _NextPrompt(BaseException):
    """Stop the game loop at a prompt."""


@contextmanager
def _scene(party_size: int):
    original_cwd = Path.cwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            _write_live_note_fixture(party_size)
            history = json.loads(Path(main.json_file).read_text(encoding="utf-8"))
            history += [
                {"role": "user", "content": OLD_LINE},
                {"role": "assistant", "content": "Dust covers the old hall."},
                {"role": "user", "content": TRANSITION},
                {"role": "assistant", "content": "You arrive in the Quiet Gallery."},
            ]
            _write_json(Path(main.json_file), history)
            with _stubs():
                yield history
        finally:
            after_move.join(WAIT)
            os.chdir(original_cwd)


@contextmanager
def _stubs():
    from core.managers.campaign_manager import CampaignManager
    from core.memories import initialize_memories

    with (
        mock.patch.dict(sys.modules, {"config": _make_config_stub()}),
        mock.patch.object(model_config, "COMPRESSION_ENABLED", False),
        mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False, create=True),
        mock.patch.object(CampaignManager, "_module_scan_attempted", True),
        mock.patch.object(initialize_memories, "check_and_initialize_on_startup"),
        mock.patch.object(location_path_finder, "write_debug"),
        mock.patch.object(main, "recover_poisoned_creation_session_on_startup", return_value={}),
        mock.patch.object(main, "check_and_inject_return_message",
                          new=lambda history, **_: (history, False)),
        mock.patch.object(main, "apply_turn_time_sync",
                          new=partial(main.apply_turn_time_sync, now_ts=datetime(2025, 1, 1))),
        mock.patch.object(main, "location_graph", None),
        mock.patch.object(main, "needs_conversation_history_update", False),
        mock.patch.object(main, "should_inject_creation_prompt", False),
        mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)),
        mock.patch.object(main, "get_ai_response",
                          return_value=json.dumps({"narration": "Stone.", "actions": []})),
        mock.patch.object(main, "process_ai_response", return_value="exit"),
        mock.patch("builtins.print"),
    ):
        yield


def _history() -> list:
    return json.loads(Path(main.json_file).read_text(encoding="utf-8"))


def _text(history: list) -> str:
    return "\n".join(str(message.get("content")) for message in history)


def _journal() -> list:
    path = Path("journal.json")
    if not path.exists():
        return []
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
    return [(e["location"], e["summary"], e["date"], e["time"]) for e in entries]


def _state_files() -> dict:
    paths = [Path(main.json_file), Path("journal.json")]
    paths += sorted(Path("data").glob("**/*.json"))
    return {str(p): p.read_bytes() for p in paths if p.exists()}


class _Model:
    """A stubbed model whose chosen call blocks until released."""

    def __init__(self, block_call=None, fail=False):
        self.block_call = block_call
        self.fail = fail
        self.calls = 0
        self.blocked = threading.Event()
        self.release = threading.Event()

    def __call__(self, **_kwargs):
        self.calls += 1
        if self.calls == self.block_call:
            self.blocked.set()
            self.release.wait(WAIT)
        if self.fail:
            raise RuntimeError("fixture model failure")
        return SUMMARY


def _start_job(model):
    party = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
    history = _history()
    index, key = main._unprocessed_location_transition(history)
    after_move.start(partial(main._summarize_transitions, history, party, index, {}), key=key)


class AfterMoveLoopTests(unittest.TestCase):
    def test_input_opens_first_and_the_next_line_does_not_wait(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _scene(party_size):
                model = _Model(block_call=1)
                seen = {}

                def type_line(_prompt=""):
                    if "open" in seen:
                        raise _NextPrompt
                    self.assertTrue(model.blocked.wait(WAIT))
                    seen["open"] = after_move.running()
                    seen["status"] = status_manager.status_manager.is_processing()
                    return PLAYER

                def narrate(history, *_args, **_kwargs):
                    seen["running"] = after_move.running()
                    seen["history"] = _text(history)
                    seen["journal"] = _journal()
                    return json.dumps({"narration": "Stone.", "actions": []})

                with (
                    mock.patch.object(main.llm, "call", new=model),
                    mock.patch.object(main, "status_processing_ai") as thinking,
                    mock.patch.object(main, "get_ai_response", new=narrate),
                    mock.patch.object(main, "process_ai_response", return_value="exit"),
                    mock.patch("builtins.input", side_effect=type_line),
                ):
                    try:
                        main.main_game_loop()
                    finally:
                        model.release.set()
                        after_move.join(WAIT)

                self.assertTrue(seen["open"])
                self.assertFalse(seen["status"])
                thinking.assert_not_called()
                self.assertTrue(seen["running"])
                self.assertNotIn("=== LOCATION SUMMARY ===", seen["history"])
                self.assertIn(PLAYER, seen["history"])
                self.assertIn(OLD_LINE, seen["history"])
                self.assertEqual(seen["journal"], [])
                self.assertIn(PLAYER, _text(_history()))
                self.assertNotIn(OLD_LINE, _text(_history()))
                self.assertEqual(len(_journal()), 1)

    def test_result_equals_the_synchronous_path(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                with _scene(party_size), mock.patch.object(main.llm, "call", new=_Model()):
                    party = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
                    history = _history()
                    index, _ = main._unprocessed_location_transition(history)
                    main._summarize_transitions(history, party, index, {})()
                    expected = (_history(), _journal())
                with _scene(party_size), mock.patch.object(main.llm, "call", new=_Model()), \
                        mock.patch("builtins.input", side_effect=_NextPrompt):
                    with self.assertRaises(_NextPrompt):
                        main.main_game_loop()
                    after_move.join(WAIT)
                    self.assertEqual((_history(), _journal()), expected)

    def test_without_a_transition_no_job_starts(self):
        with _scene(1) as history:
            _write_json(Path(main.json_file), history[:-2])
            with mock.patch.object(after_move, "start") as start, \
                    mock.patch("builtins.input", side_effect=_NextPrompt):
                with self.assertRaises(_NextPrompt):
                    main.main_game_loop()
            start.assert_not_called()


class AfterMoveJoinTests(unittest.TestCase):
    def _assert_waits(self, action):
        model = _Model(block_call=1)
        with mock.patch.object(main.llm, "call", new=model):
            _start_job(model)
            self.assertTrue(model.blocked.wait(WAIT))
            seen = []
            caller = threading.Thread(
                target=lambda: seen.append(action()), daemon=True
            )
            caller.start()
            caller.join(0.2)
            self.assertTrue(caller.is_alive(), "did not wait for the job")
            model.release.set()
            caller.join(WAIT)
            self.assertFalse(caller.is_alive())
        return seen

    def test_save_waits_and_copies_the_finished_history(self):
        from updates.save_game_manager import SaveGameManager

        with _scene(1):
            manager = SaveGameManager()
            result = self._assert_waits(
                lambda: manager.create_save_game("after move", confirm_diary=False)
            )
            self.assertTrue(result[0][0], result[0][1])
            saved = Path(manager.last_save_path) / main.json_file
            self.assertIn("=== LOCATION SUMMARY ===", saved.read_text(encoding="utf-8"))

    def test_load_reset_and_history_swaps_wait(self):
        from updates.save_game_manager import SaveGameManager
        from utils import character_creator, reset_campaign

        def reset():
            with mock.patch.object(reset_campaign, "create_backup", side_effect=RuntimeError("stop")):
                try:
                    reset_campaign.perform_reset_logic()
                except RuntimeError:
                    return "stopped"

        actions = {
            "load": lambda: SaveGameManager().restore_save_game("absent"),
            "load_global": lambda: SaveGameManager().restore_save_game_global("absent", "absent"),
            "reset": reset,
            "backup": character_creator.backup_conversation_history,
            "restore": character_creator.restore_conversation_history,
        }
        for name, action in actions.items():
            with self.subTest(name), _scene(1):
                self._assert_waits(action)


class AfterMoveFailureTests(unittest.TestCase):
    def test_a_failed_job_loses_no_history(self):
        for failure in ("model", "crash"):
            with self.subTest(failure), _scene(4) as before:
                crash = mock.patch.object(
                    main, "check_and_process_location_transitions",
                    side_effect=RuntimeError("fixture crash"),
                )
                with mock.patch.object(main.llm, "call", new=_Model(fail=True)):
                    if failure == "crash":
                        crash.start()
                        self.addCleanup(crash.stop)
                    _start_job(None)
                    after_move.join(WAIT)
                    self.assertFalse(after_move.take_reload())
                self.assertEqual(_history(), before)
                self.assertEqual(_journal(), [])

    def test_a_timed_out_job_writes_nothing_afterwards(self):
        # Both staged model calls must finish before any journal/history write.
        for block_call in (1, 2):
            with self.subTest(block_call=block_call), _scene(4):
                model = _Model(block_call=block_call)
                with mock.patch.object(main.llm, "call", new=model):
                    _start_job(model)
                    job = after_move._jobs[-1]
                    self.assertTrue(model.blocked.wait(WAIT))
                    after_move.join(0.01)
                    self.assertFalse(after_move.running())
                    safe_json_dump(_history() + [{"role": "user", "content": "newer"}], main.json_file)
                    newer = _state_files()
                    model.release.set()
                    self.assertTrue(job.done.wait(WAIT))
                self.assertEqual(_state_files(), newer)

    def test_join_does_not_wait_out_a_long_held_write_lock(self):
        held, release = threading.Event(), threading.Event()
        wrote = []

        def work():
            with after_move.writing():
                held.set()
                release.wait(WAIT)
            with after_move.writing():
                wrote.append(True)

        after_move.start(work)
        job = after_move._jobs[-1]
        try:
            self.assertTrue(held.wait(WAIT))
            started = time.monotonic()
            after_move.join(0.1)
            self.assertLess(time.monotonic() - started, 2.0)
        finally:
            release.set()
        self.assertTrue(job.done.wait(WAIT))
        self.assertEqual(wrote, [])

    def test_job_status_never_reaches_the_open_input(self):
        status_manager.status_ready()
        after_move.start(status_manager.status_updating_journal)
        after_move.join(WAIT)
        self.assertFalse(status_manager.status_manager.is_processing())


if __name__ == "__main__":
    unittest.main()
