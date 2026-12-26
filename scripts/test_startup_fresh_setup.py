# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Fresh-install setup and character-correction limit tests.

Every test runs in an empty temporary folder with a fake model and no network.
"""

import copy
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from utils import startup_wizard

MODULE_NAME = "Test_Module"


def _sheet(name):
    with patch("sys.stdout", new_callable=io.StringIO):
        sheet = startup_wizard.create_fallback_character({"name": MODULE_NAME})
    sheet = copy.deepcopy(sheet)
    sheet["name"] = name
    return sheet


class _FreshFolder(unittest.TestCase):
    def setUp(self):
        previous = os.getcwd()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.addCleanup(os.chdir, previous)
        os.chdir(folder)
        shutil.copytree(REPO_ROOT / "schemas", "schemas")
        os.makedirs(f"modules/{MODULE_NAME}/areas")
        Path(f"modules/{MODULE_NAME}/areas/A01.json").write_text(
            json.dumps({"areaId": "A01", "areaName": "Town", "locations": []}),
            encoding="utf-8",
        )
        os.makedirs("modules/conversation_history")
        refuse = patch.object(socket.socket, "connect", side_effect=AssertionError("network"))
        refuse.start()
        self.addCleanup(refuse.stop)


class TestFreshSetup(_FreshFolder):
    def _run_setup(self, names):
        sheets = [json.dumps(_sheet(name)) for name in names]
        location = json.dumps({
            "areaId": "A01", "areaName": "Town", "locationId": "L1",
            "locationName": "Inn", "weather": "Fair", "politicalClimate": "Calm",
        })

        def fake_model(task, messages, **kwargs):
            if kwargs.get("json_contract"):
                return location
            if len(messages) == 2 and messages[1]["role"] == "user":
                return sheets.pop(0)
            return "Let us make a character."

        answers = ["y"] * (len(names) - 1) + ["n"]
        module = {"name": MODULE_NAME, "display_name": "Test Module", "description": "d"}
        with patch.object(startup_wizard.llm, "call", side_effect=fake_model), \
             patch.object(startup_wizard, "scan_available_modules", return_value=[module]), \
             patch("builtins.input", side_effect=answers), \
             patch("sys.stdout", new_callable=io.StringIO) as output:
            result = startup_wizard.run_startup_sequence()
        return result, output.getvalue()

    def _assert_saved_party(self, names):
        self.assertFalse(os.path.exists("party_tracker.json"))
        result, output = self._run_setup(names)
        self.assertTrue(result, output)
        party = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
        slugs = [name.lower() for name in names]
        self.assertEqual(party["module"], MODULE_NAME)
        self.assertEqual(party["partyMembers"], slugs)
        self.assertEqual(party["active_character"], slugs[0])
        self.assertIs(party["startup_incomplete"], False)
        self.assertEqual(party["worldConditions"]["currentAreaId"], "A01")
        for slug in slugs:
            self.assertTrue(os.path.exists(f"characters/{slug}.json"))
        self.assertFalse(startup_wizard.startup_required())

    def test_one_character_from_empty_folder(self):
        self._assert_saved_party(["Ada"])

    def test_four_characters_from_empty_folder(self):
        self._assert_saved_party(["Ada", "Bram", "Cole", "Dara"])

    def test_unreadable_party_file_is_untouched_and_setup_fails(self):
        broken = b'{"module": "Kept", "partyMembers": ["someone"'
        Path("party_tracker.json").write_bytes(broken)
        result, output = self._run_setup(["Ada"])
        self.assertFalse(result, output)
        self.assertEqual(Path("party_tracker.json").read_bytes(), broken)


class TestNameAlreadyUsed(_FreshFolder):
    def _create(self, members, incomplete, played=0, answers=()):
        startup_wizard._made_this_setup.clear()
        os.makedirs("characters")
        old = dict(_sheet("Brenna"), experience_points=played, personality_traits="old")
        Path("characters/brenna.json").write_text(json.dumps(old), encoding="utf-8")
        Path("party_tracker.json").write_text(
            json.dumps({"partyMembers": members, "startup_incomplete": incomplete}),
            encoding="utf-8",
        )
        new = dict(_sheet("Brenna"), personality_traits="new")
        with patch.object(startup_wizard, "ai_character_interview", return_value=new), \
             patch("builtins.input", side_effect=list(answers)), \
             patch("sys.stdout", new_callable=io.StringIO):
            slug = startup_wizard.create_new_character([], {"name": MODULE_NAME})
        sheet = json.loads(Path("characters/brenna.json").read_text(encoding="utf-8"))
        return slug, sheet["personality_traits"]

    def test_unfinished_sheet_is_replaced(self):
        self.assertEqual(self._create(["brenna"], True), ("brenna", "new"))

    def test_finished_sheet_is_kept_and_another_name_asked(self):
        for members, incomplete, played in (
            (["brenna"], False, 0),
            (["brenna"], True, 300),
            ([], True, 0),
        ):
            with self.subTest(members=members, incomplete=incomplete, played=played):
                shutil.rmtree("characters", ignore_errors=True)
                result = self._create(members, incomplete, played, ["", "Wren"])
                self.assertEqual(result, ("wren", "old"))

    def test_second_player_cannot_replace_the_first(self):
        self._create(["brenna"], True)
        new = _sheet("Brenna")
        with patch.object(startup_wizard, "ai_character_interview", return_value=new), \
             patch("builtins.input", side_effect=["[GM]: Wren"]), \
             patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(startup_wizard.create_new_character([], {"name": MODULE_NAME}), "wren")


class TestCorrectionLimit(_FreshFolder):
    def test_hands_back_after_three_corrections_and_resets(self):
        bad = _sheet("Ada")
        del bad["backstory"]
        bad_reply = json.dumps(bad)
        calls = []
        inputs_at = []
        histories = []

        def fake_model(task, messages, **kwargs):
            calls.append(None)
            histories.append([dict(message) for message in messages])
            return bad_reply if len(calls) <= 8 else json.dumps(_sheet("Ada"))

        replies = iter(["My hero is an elf", "Elf, as I said"])

        def fake_input(prompt=""):
            inputs_at.append((len(calls), prompt.strip()))
            return next(replies)

        with patch.object(startup_wizard.llm, "call", side_effect=fake_model), \
             patch("builtins.input", side_effect=fake_input), \
             patch("sys.stdout", new_callable=io.StringIO) as output:
            result = startup_wizard.ai_character_interview([], {"name": MODULE_NAME})

        self.assertEqual(result["name"], "Ada", output.getvalue())
        # One first attempt plus three automatic corrections, then the player.
        self.assertEqual(inputs_at, [(4, "Your response:"), (8, "Your response:")])
        handbacks = [
            line for line in output.getvalue().splitlines()
            if "still missing" in line
        ]
        self.assertEqual(len(handbacks), 2)
        self.assertIn("backstory", handbacks[0])
        final = histories[-1]
        self.assertEqual(final[: len(histories[4])], histories[4])
        said = [m["content"] for m in final if m["role"] == "user"]
        self.assertIn("My hero is an elf", said)
        self.assertIn("Elf, as I said", said)


if __name__ == "__main__":
    unittest.main()
