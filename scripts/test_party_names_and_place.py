#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""The model is told sheet names, one companion per name, and the recorded place."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.test_prompt_assembly_goldens import main
from utils import multi_pc_dm_note, player_lines
from utils.module_path_manager import ModulePathManager


class TestPartyNamesAndPlace(unittest.TestCase):
    def test_tag_takes_the_sheet_name_and_combat_reads_the_tracker_name(self):
        with tempfile.TemporaryDirectory(dir="tmp") as folder:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            Path("characters").mkdir()
            Path("characters/jane_doe.json").write_text('{"name": "Jane Doe"}')
            Path("characters/kit.json").write_text('{"name": "Someone Else"}')
            self.assertEqual(player_lines.speaker_name("jane_doe"), "Jane Doe")
            for unchanged in ("kit", "nobody"):
                self.assertEqual(player_lines.speaker_name(unchanged), unchanged)
            os.chdir("..")
        for typed in ("Jane Doe", "jane_doe"):
            self.assertEqual(player_lines.party_name(typed, ["jane_doe"]), "jane_doe")

    def test_character_updates_carry_the_name_the_validator_is_shown(self):
        tracker = {"partyMembers": ["vitreol", "o_brien"], "partyNPCs": [],
                   "worldConditions": {"currentAreaId": "A01", "currentLocationId": "LOC01"}}
        with tempfile.TemporaryDirectory(dir="tmp") as folder:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            Path("characters").mkdir()
            Path("characters/vitreol.json").write_text('{"name": "Vitreol"}')
            Path("characters/o_brien.json").write_text('{"name": "O\'Brien"}')
            context = main.create_module_validation_context(
                tracker, ModulePathManager("Fixture")
            )
            for typed, shown in (("vitreol", "Vitreol"), ("Vitreol", "Vitreol"),
                                 ("O'Brien", "O'Brien")):
                response = json.dumps({"actions": [{
                    "action": "updateCharacterInfo",
                    "parameters": {"characterName": typed, "changes": "x"},
                }]})
                normalized, _ = main.normalize_character_names_in_response(response, tracker)
                name = json.loads(normalized)["actions"][0]["parameters"]["characterName"]
                self.assertEqual(name, shown)
                self.assertIn(f"- {name} (party member)", context)
                self.assertTrue(os.path.exists(
                    ModulePathManager("Fixture").get_character_path(name)))
            os.chdir("..")

    def test_duplicate_companions_collapse_without_losing_data(self):
        entries = [
            {"name": "scout kira", "role": "Rogue", "character_file_ref": "scout_kira"},
            {"name": "Scout Kira", "role": "", "source_module": "Wood"},
        ]
        tracker = {"partyNPCs": copy.deepcopy(entries)}
        cleaned, changed = main.remove_duplicate_npcs(tracker)
        self.assertTrue(changed)
        self.assertEqual(cleaned["partyNPCs"], [{
            "name": "Scout Kira", "role": "Rogue",
            "character_file_ref": "scout_kira", "source_module": "Wood",
        }])

    def test_group_note_lists_sheet_names_for_slug_members(self):
        sheets = {
            slug: {"name": slug.capitalize(), "hitPoints": 5, "maxHitPoints": 5}
            for slug in ("blairen", "vitreol")
        }
        tracker = {"partyMembers": list(sheets), "active_character": "blairen"}
        packet = {"place": {}, "party": {}, "world": {}, "module": {}}
        with mock.patch.object(multi_pc_dm_note, "load_party_character_data", return_value=sheets), \
             mock.patch.object(multi_pc_dm_note, "build_authoritative_state_packet", return_value=packet), \
             mock.patch.object(multi_pc_dm_note, "format_dm_note_place", return_value="Place."), \
             mock.patch.object(multi_pc_dm_note, "format_present_scene_followers", return_value=[]):
            note = multi_pc_dm_note.build_multi_pc_dm_note(
                tracker, {}, {}, "day 1", "Spring", "Fixture", "LOC01",
                "None", "None", "None", "None", "",
            )
        for shown in ("Blairen", "Vitreol"):
            self.assertIn(shown, note)
        for slug in sheets:
            self.assertNotIn(slug, note)

    def test_recap_request_states_the_recorded_place(self):
        history = [{"role": "user", "content": "go"}, {"role": "assistant", "content": "ok"}]
        updated, injected = main.check_and_inject_return_message(history, place="Trader's Rest")
        self.assertTrue(injected)
        self.assertIn("the party is at Trader's Rest now", updated[-1]["content"])
        self.assertIn("Do NOT infer the current place", updated[-1]["content"])


if __name__ == "__main__":
    unittest.main()
