# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""
First-play fixes: the travel note on a player's turn must not trigger a
model call per other module; it uses only the saved startingLocation.
"""

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core.toolkit import image_model
from utils import startup_wizard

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


if __name__ == "__main__":
    unittest.main()
