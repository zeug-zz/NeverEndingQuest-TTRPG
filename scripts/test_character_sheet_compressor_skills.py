# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Regression tests for skill rendering in the character sheet compressor."""

import os
import re
import sys
import unittest


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


from core.ai.character_sheet_compressor import format_flatlist


ABILITIES = {
    "strength": 14,
    "dexterity": 12,
    "constitution": 13,
    "intelligence": 10,
    "wisdom": 12,
    "charisma": 8,
}
SKILLS_PATTERN = re.compile(r"SKILLS=\{([^}]*)\}")


def _sheet(name, skills):
    return {
        "name": name,
        "level": 5,
        "race": "Human",
        "class": "Fighter",
        "abilities": dict(ABILITIES),
        "skills": skills,
    }


def _rendered_skills(character):
    match = SKILLS_PATTERN.search(format_flatlist(character))
    if match is None:
        raise AssertionError("SKILLS block missing from compressed sheet")
    return match.group(1)


class TestSkillListForm(unittest.TestCase):
    """Real sheets store skills as a list of proficient skill names."""

    def test_single_pc_list_renders_proficient_names(self):
        rendered = _rendered_skills(
            _sheet("Acheron", ["Arcana", "Deception", "Sleight of Hand"])
        )
        self.assertEqual(rendered, "Arcana,Deception,Sleight of Hand")

    def test_four_pc_party_lists_render_per_character(self):
        party = {
            "Acheron": ["Arcana", "Insight"],
            "Merisiel": ["Stealth", "Perception", "Survival"],
            "Kira": ["Athletics", "Nature"],
            "Vitreol": ["Insight", "Stealth", "Survival", "Perception"],
        }
        for name, skills in party.items():
            with self.subTest(character=name):
                self.assertEqual(
                    _rendered_skills(_sheet(name, skills)),
                    ",".join(skills),
                )

    def test_list_entries_with_values_keep_values(self):
        rendered = _rendered_skills(
            _sheet("Kira", [{"name": "Stealth", "value": 5}, "Survival"])
        )
        self.assertEqual(rendered, "Stealth:5,Survival")

    def test_empty_list_renders_empty_block(self):
        self.assertEqual(_rendered_skills(_sheet("Valor", [])), "")


class TestAttackKindFromType(unittest.TestCase):
    """Stored attack type selects the ATK kind; a stored melee keeps the heuristics."""

    def test_attack_type_field_selects_kind(self):
        character = _sheet("Kira", [])
        character["attacksAndSpellcasting"] = [
            {"name": "Fire Bolt", "type": "ranged", "description": "Cantrip, range 120."},
            {"name": "Arcane Lance", "type": "spell", "description": "Arcane lance."},
            {"name": "Light Crossbow", "type": "melee", "description": ""},
            {"name": "Shortsword", "type": "melee", "description": ""},
        ]
        self.assertIn(
            "ATK=[FireBolt:ranged:,ArcaneLance:spell:,LightCrossbow:ranged:,Shortsword:melee:];",
            format_flatlist(character),
        )


class TestSkillDictFormUnchanged(unittest.TestCase):
    """Legacy sheets map skill names to bonuses; that form keeps its output."""

    def test_legacy_dict_keeps_abbreviated_bonus_form(self):
        rendered = _rendered_skills(
            _sheet("Oswin", {"Athletics": 5, "Intimidation": 3})
        )
        self.assertEqual(rendered, "Ath:5,Int:3")

    def test_missing_skills_renders_empty_block(self):
        character = _sheet("Gunther", None)
        del character["skills"]
        self.assertEqual(_rendered_skills(character), "")


if __name__ == "__main__":
    unittest.main()
