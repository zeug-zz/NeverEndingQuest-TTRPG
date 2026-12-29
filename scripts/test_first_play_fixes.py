# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""
First-play fixes: the travel note on a player's turn must not trigger a
model call per other module; it uses only the saved startingLocation.
"""

import ast
import json
import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core.toolkit import image_model
from utils import startup_wizard
import web.web_interface as web_interface

# Importing main through the prompt-assembly owner arms provider-free tripwires.
from scripts.test_prompt_assembly_goldens import main

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_CALL = "get_module_starting_location"


class TestSavedStartText(unittest.TestCase):
    """The travel-note helper formats the saved start and never invents one."""

    def test_saved_start_text_formats_saved_entry_and_omits_when_absent(self):
        saved = {
            "startingLocation": {
                "locationId": "V04",
                "locationName": "Village Square",
                "areaId": "BOO001",
                "areaName": "Boomtown",
            }
        }
        self.assertEqual(
            main._saved_start_text(saved),
            " (Starting location: Village Square [V04] in Boomtown [BOO001])",
        )
        self.assertEqual(main._saved_start_text({}), "")
        partial = {"startingLocation": {"locationId": "V04"}}
        self.assertEqual(main._saved_start_text(partial), "")


class TestTravelNoteNeverCallsModel(unittest.TestCase):
    """Static guard: main.py has no call to the model-backed starting lookup."""

    def test_main_has_no_get_module_starting_location_call(self):
        source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        offending = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == FORBIDDEN_CALL:
                offending.append(node.lineno)
        self.assertEqual(offending, [], f"{FORBIDDEN_CALL} called at lines {offending}")


class TestImageModelPinned(unittest.TestCase):
    """Every image call uses the configured model; a missing model fails once."""

    def test_model_pinned_and_missing_model_fails_once(self):
        calls = []
        failures = []

        def generate(**kwargs):
            calls.append(kwargs)
            if failures:
                raise RuntimeError(failures[0])
            return "ok"

        fake = SimpleNamespace(images=SimpleNamespace(generate=generate))
        images = image_model.pin_image_client(fake).images
        with mock.patch.object(image_model, "_model_missing", False):
            images.generate(model="gpt-image-1", quality="auto", style="vivid")
            self.assertEqual(
                calls[0], {"model": "gpt-image-2.6-flare", "quality": "medium"}
            )
            failures.append("content_policy_violation")
            with self.assertRaises(RuntimeError):
                images.generate()
            failures[0] = "The model 'x' does not exist"
            for _ in range(2):
                with self.assertRaisesRegex(
                    image_model.ImageModelUnavailableError, "IMAGE_GENERATION_MODEL"
                ):
                    images.generate()
            self.assertEqual(len(calls), 3)


class TestOpeningSceneNote(unittest.TestCase):
    """A new game gets the naming note for one call; a played history is untouched."""

    def test_note_for_new_game_and_unchanged_for_played_history(self):
        history = [{"role": "system", "content": "sys"}]
        result = main._opening_scene_messages(history, ["Kira", "Tamsin"])
        self.assertEqual(history, [{"role": "system", "content": "sys"}])
        self.assertEqual(result[:1], history)
        self.assertEqual(result[-1]["role"], "user")
        self.assertIn("Speak to Kira, Tamsin by name", result[-1]["content"])
        played = [{"role": "user", "content": "I search"}]
        self.assertIs(main._opening_scene_messages(played, ["Kira"]), played)


class TestNewPlayerGreetedOnce(unittest.TestCase):
    """An empty roster returns create_new with no model call and no greeting."""

    def test_empty_roster_returns_create_new_without_model_call(self):
        conversation = []
        with mock.patch.object(
            startup_wizard, "get_ai_response", side_effect=AssertionError("model called")
        ):
            result = startup_wizard.present_character_options(conversation, [], "X")
        self.assertEqual(result, "create_new")
        self.assertEqual(conversation, [])


def _calls_named(nodes, name):
    return [
        node
        for stmt in nodes
        for node in ast.walk(stmt)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    ]


RESTART_ORDER = ("emit", "socketio.sleep", "_clear_message_cache", "os._exit")


def _call_name(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return f"{func.value.id}.{func.attr}"
    return None


def _restore_complete_emits(nodes):
    return [
        call
        for call in _calls_named(nodes, "emit")
        if call.args
        and isinstance(call.args[0], ast.Constant)
        and call.args[0].value == "restore_complete"
    ]


class TestRestoreClearsScreenHistory(unittest.TestCase):
    """Only a successful Load clears the transcript cache, last, right before exit."""

    def test_success_branches_clear_cache_before_reload_and_failure_keeps_it(self):
        tree = ast.parse((REPO_ROOT / "web" / "web_interface.py").read_text(encoding="utf-8"))
        helper = "_clear_message_cache"
        success_ifs = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "success"
            and _restore_complete_emits(node.body)
        ]
        self.assertEqual(len(success_ifs), 2, "expected restoreGame and restoreArchiveZip")
        for node in success_ifs:
            calls = sorted(
                (call.lineno, _call_name(call))
                for stmt in node.body
                for call in ast.walk(stmt)
                if isinstance(call, ast.Call)
            )
            ordered = [name for _, name in calls if name in RESTART_ORDER]
            self.assertEqual(ordered, list(RESTART_ORDER))
            self.assertEqual(_calls_named(node.orelse, helper), [])

        helper_defs = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == helper
        ]
        self.assertEqual(len(helper_defs), 1)
        body_calls = {
            f"{call.func.value.id}.{call.func.attr}"
            if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
            else getattr(call.func, "id", None)
            for call in ast.walk(helper_defs[0])
            if isinstance(call, ast.Call)
        }
        self.assertIn("message_cache.clear", body_calls)
        self.assertIn("save_message_cache", body_calls)


class TestSaveLoadChapterNotice(unittest.TestCase):
    def test_notice_is_emitted_before_waiting_only_with_pending_work(self):
        for action, method, verb in (
            ("saveGame", "create_save_game", "saving"),
            ("restoreGame", "restore_save_game", "loading"),
            ("restoreGame", "restore_save_game_global", "loading"),
            ("restoreArchiveZip", "restore_save_game_archive", "loading"),
        ):
            for has_work, running in ((False, False), (True, False), (False, True)):
                with self.subTest(method=method, has_work=has_work, running=running):
                    events = mock.Mock()
                    manager = mock.Mock()
                    setattr(manager, method, events.operation)
                    events.operation.return_value = (False, "Stopped for test")
                    parameters = {"sourceModule": "test"} if method.endswith("_global") else {}
                    with (
                        mock.patch.object(web_interface, "debug"),
                        mock.patch.object(web_interface, "emit", events.emit),
                        mock.patch.object(web_interface, "socketio", events.socketio),
                        mock.patch.object(
                            web_interface,
                            "after_move",
                            mock.Mock(
                                has_work=lambda: has_work,
                                running=lambda: running,
                            ),
                        ),
                        mock.patch(
                            "updates.save_game_manager.SaveGameManager",
                            return_value=manager,
                        ),
                    ):
                        web_interface.handle_action(
                            {"action": action, "parameters": parameters}
                        )
                    expected = []
                    if running or has_work:
                        expected += [
                            mock.call.emit("system_message", {"content":
                                f"Finishing your last chapter before {verb}. This can take a minute."}),
                            mock.call.socketio.sleep(0),
                        ]
                    operation = next(call for call in events.mock_calls if call[0] == "operation")
                    self.assertEqual(events.mock_calls[:-1], [*expected, operation])
                    self.assertEqual(events.mock_calls[-1][1][0], "error")


if __name__ == "__main__":
    unittest.main()
