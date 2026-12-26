# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A fight finds the NPC sheet, and a failed setup is never silent."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from scripts.test_prompt_assembly_goldens import main
with patch("logging.basicConfig"):  # its log file sits outside tmp/
    from core.generators import combat_builder, npc_builder
from scripts.core_chat_test_safety import TMP_ROOT
from utils.turn_fallback import ENCOUNTER_FAILED_LINE


def _write(slug, name, role="npc"):
    with open(f"characters/{slug}.json", "w", encoding="utf-8") as handle:
        json.dump({"name": name, "character_role": role}, handle)


def _build(name):
    """Run npc_builder.main with a stubbed model; return what it printed."""
    output = io.StringIO()
    with patch.object(npc_builder.sys, "argv", ["npc_builder.py", "x"]), \
            patch.object(npc_builder, "load_schema", return_value={"type": "object"}), \
            patch.object(npc_builder, "generate_npc", return_value={"name": name}), \
            redirect_stdout(output):
        npc_builder.main()
    return output.getvalue()


class NpcSheetTest(unittest.TestCase):
    def setUp(self):
        previous = os.getcwd()
        scratch = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(scratch.cleanup)
        self.addCleanup(os.chdir, previous)
        os.chdir(scratch.name)
        os.makedirs("characters")
        with open("party_tracker.json", "w", encoding="utf-8") as handle:
            json.dump({"module": "Test", "partyMembers": []}, handle)

    def _load(self, requested, built_name=None):
        def run(*_args, **_kwargs):
            return Mock(returncode=0, stdout=_build(built_name), stderr="")

        with patch.object(combat_builder.subprocess, "run", side_effect=run) as runner:
            return combat_builder.load_or_create_npc(requested), runner.call_count

    def test_existing_sheet_is_used_without_building(self):
        _write("ranger_thane", "Ranger Thane")
        sheet, builds = self._load("Corrupted Ranger Thane")
        self.assertEqual((sheet["name"], builds), ("Ranger Thane", 0))
        self.assertEqual(os.listdir("characters"), ["ranger_thane.json"])

    def test_new_sheet_saved_under_base_name_is_loaded_once(self):
        first, builds = self._load("Corrupted Ranger Thane", "Ranger Thane")
        self.assertEqual((first["name"], builds), ("Ranger Thane", 1))
        second, builds = self._load("Corrupted Ranger Thane", "Ranger Thane")
        self.assertEqual((second["name"], builds), ("Ranger Thane", 0))
        self.assertEqual(os.listdir("characters"), ["ranger_thane.json"])

    def test_builder_keeps_an_existing_sheet(self):
        _write("thane", "Thane")
        sheet, _ = self._load("Wounded Thane", "Thane")
        self.assertEqual(sheet["character_role"], "npc")
        self.assertEqual(os.listdir("characters"), ["thane.json"])

    def test_player_sheet_is_not_borrowed(self):
        _write("ranger_thane", "Ranger Thane", role="player")
        sheet, builds = self._load("Evil Ranger Thane", "Evil Ranger Thane")
        self.assertEqual((sheet["name"], builds), ("Evil Ranger Thane", 1))


class FailedSetupLineTest(unittest.TestCase):
    def test_line_is_shown_once_for_one_and_four_pcs(self):
        for party in (["Vitreol"], ["Vitreol", "Acheron", "Merisiel", "Sable"]):
            with self.subTest(size=len(party)):
                output = io.StringIO()
                action = Mock(return_value={"status": "error", "error_message": "no"})
                reply = json.dumps(
                    {"narration": "Blades out.", "actions": [{"action": "createEncounter"}]}
                )
                with patch.object(main, "is_creation_mode_active", return_value=False), \
                        patch.object(main, "load_json_file",
                                     return_value={"partyMembers": party}), \
                        patch.object(main, "save_conversation_history"), \
                        patch.object(main.story_moments, "capture_story_moment_turn"), \
                        patch.object(main.action_handler, "process_action",
                                     action, create=True), \
                        redirect_stdout(output):
                    main.process_ai_response(reply, {"partyMembers": party}, {}, [])
                self.assertEqual(output.getvalue().count(ENCOUNTER_FAILED_LINE), 1)
                self.assertEqual(action.call_count, 1)


if __name__ == "__main__":
    unittest.main()
