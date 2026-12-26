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


if __name__ == "__main__":
    unittest.main()
