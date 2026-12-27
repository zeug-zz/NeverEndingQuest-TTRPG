# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

import unittest

from utils.level_up_notice import due_level_up_lines


class DueLevelUpLinesTests(unittest.TestCase):
    def test_single_pc_uses_bare_levelup_command(self):
        party_tracker = {"partyMembers": ["Acheron"]}
        sheets = {
            "Acheron": {
                "name": "Acheron",
                "level": 1,
                "experience_points": 300,
                "exp_required_for_next_level": 300,
            }
        }

        lines = due_level_up_lines(party_tracker, sheets.get, set())

        self.assertEqual(
            lines, ["Acheron can reach level 2. Type /levelup."]
        )

    def test_multi_pc_notices_use_names_and_announce_once(self):
        party_tracker = {
            "partyMembers": ["Acheron", "Kira Rook", "Dara", "Ezra"]
        }
        sheets = {
            "Acheron": {
                "name": "Acheron",
                "level": 1,
                "experience_points": 300,
                "exp_required_for_next_level": 300,
            },
            "Kira Rook": {
                "name": "Kira Rook",
                "level": 2,
                "experience_points": 900,
                "exp_required_for_next_level": 900,
            },
            "Dara": {
                "name": "Dara",
                "level": 1,
                "experience_points": 100,
                "exp_required_for_next_level": 300,
            },
            "Ezra": {
                "name": "Ezra",
                "level": 1,
                "experience_points": 1000,
                "exp_required_for_next_level": 1001,
            },
        }
        announced = set()

        lines = due_level_up_lines(party_tracker, sheets.get, announced)

        self.assertEqual(
            lines,
            [
                "Acheron can reach level 2. Type /levelup Acheron.",
                "Kira Rook can reach level 3. Type /levelup Kira Rook.",
            ],
        )
        self.assertEqual(due_level_up_lines(party_tracker, sheets.get, announced), [])

    def test_new_level_can_be_announced_again(self):
        party_tracker = {"partyMembers": ["Acheron"]}
        sheet = {
            "name": "Acheron",
            "level": 1,
            "experience_points": 300,
            "exp_required_for_next_level": 300,
        }
        announced = set()

        self.assertEqual(
            due_level_up_lines(party_tracker, lambda _name: sheet, announced),
            ["Acheron can reach level 2. Type /levelup."],
        )
        sheet.update(
            {
                "level": 2,
                "experience_points": 900,
                "exp_required_for_next_level": 900,
            }
        )

        self.assertEqual(
            due_level_up_lines(party_tracker, lambda _name: sheet, announced),
            ["Acheron can reach level 3. Type /levelup."],
        )

    def test_combat_suppresses_notice_without_marking_it_announced(self):
        party_tracker = {
            "partyMembers": ["Acheron"],
            "worldConditions": {"activeCombatEncounter": "encounter-1"},
        }
        sheet = {
            "name": "Acheron",
            "level": 1,
            "experience_points": 300,
            "exp_required_for_next_level": 300,
        }
        announced = set()

        self.assertEqual(
            due_level_up_lines(party_tracker, lambda _name: sheet, announced), []
        )
        self.assertEqual(announced, set())

        party_tracker["worldConditions"]["activeCombatEncounter"] = ""
        self.assertEqual(
            due_level_up_lines(party_tracker, lambda _name: sheet, announced),
            ["Acheron can reach level 2. Type /levelup."],
        )

    def test_skips_not_due_max_level_missing_and_non_numeric_sheets(self):
        party_tracker = {
            "partyMembers": [
                "NotReady",
                "MaxLevel",
                "Missing",
                "BadXP",
                "BadRequirement",
            ]
        }
        sheets = {
            "NotReady": {
                "level": 1,
                "experience_points": 299,
                "exp_required_for_next_level": 300,
            },
            "MaxLevel": {
                "level": 20,
                "experience_points": 100000,
                "exp_required_for_next_level": 100000,
            },
            "BadXP": {
                "level": 1,
                "experience_points": "300",
                "exp_required_for_next_level": 300,
            },
            "BadRequirement": {
                "level": 1,
                "experience_points": 300,
                "exp_required_for_next_level": 0,
            },
        }
        announced = set()

        lines = due_level_up_lines(party_tracker, sheets.get, announced)

        self.assertEqual(lines, [])
        self.assertEqual(announced, set())


if __name__ == "__main__":
    unittest.main()
