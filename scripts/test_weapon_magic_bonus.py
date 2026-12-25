# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
"""A weapon's attack_bonus is only a magic bonus when it can be one."""

import json
import os
import tempfile
import unittest

from updates.update_character_info import (
    correct_party_weapon_totals,
    repair_character_data,
)


def _weapon(name, **fields):
    item = {
        "item_name": name, "item_type": "weapon", "description": name,
        "quantity": 1, "magical": False,
    }
    item.update(fields)
    return item


def _sheet(strength, dexterity, weapons, attacks=()):
    return {
        "abilities": {"strength": strength, "dexterity": dexterity},
        "proficiencyBonus": 2,
        "equipment": list(weapons),
        "attacksAndSpellcasting": list(attacks),
    }


def _attack(name, attack_bonus, damage_bonus):
    return {"name": name, "attackBonus": attack_bonus, "damageBonus": damage_bonus}


def _kira():
    weapons = [
        _weapon(name, damage="1d6 piercing", attack_bonus=6)
        for name in ("Shortbow", "Shortsword")
    ]
    return _sheet(10, 18, weapons, [_attack("Shortbow", 12, 10), _attack("Shortsword", 12, 10)])


def _totals(sheet):
    return {
        a["name"]: (a["attackBonus"], a["damageBonus"])
        for a in sheet["attacksAndSpellcasting"]
    }


def _rebuilt(weapon, strength=16, dexterity=10):
    repaired = repair_character_data(_sheet(strength, dexterity, [weapon]))
    return repaired["attacksAndSpellcasting"][0]


class WeaponRebuildTests(unittest.TestCase):
    def test_stored_total_is_not_counted_twice(self):
        self.assertEqual(
            _totals(repair_character_data(_kira())),
            {"Shortbow": (6, 4), "Shortsword": (6, 4)},
        )

    def test_magic_weapon_keeps_its_bonus_however_it_is_marked(self):
        for weapon in (
            _weapon("Longsword", magical=True, attack_bonus=1, damage="1d8"),
            _weapon("+1 Longsword", attack_bonus=1, damage="1d8"),
            _weapon("Longsword +1", magical=True, attack_bonus=1, damage="1d8+1"),
        ):
            with self.subTest(weapon=weapon["item_name"], damage=weapon["damage"]):
                attack = _rebuilt(weapon)
                self.assertEqual((attack["attackBonus"], attack["damageBonus"]), (6, 4))
                self.assertEqual(attack["damageDice"], "1d8")

    def test_small_bonus_on_ordinary_weapon_is_ignored(self):
        attack = _rebuilt(_weapon("Longsword", attack_bonus=2))
        self.assertEqual((attack["attackBonus"], attack["damageBonus"]), (5, 3))

    def test_ordinary_weapon_is_unchanged(self):
        attack = _rebuilt(_weapon("Longsword", damage="1d8 slashing"))
        self.assertEqual((attack["attackBonus"], attack["damageBonus"]), (5, 3))
        self.assertEqual(attack["damageDice"], "1d8")

    def test_ability_modifier_in_damage_string_is_not_counted_twice(self):
        attack = _rebuilt(_weapon("Mace", damage="1d6+2 bludgeoning", attack_bonus=4), strength=14)
        self.assertEqual((attack["damageDice"], attack["damageBonus"]), ("1d6", 2))

    def test_unexplained_damage_modifier_is_not_lost(self):
        attack = _rebuilt(_weapon("Longsword", magical=True, damage="1d8+1"))
        self.assertEqual(attack["damageDice"], "1d8+1")


class PartyStartupCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.temp = tempfile.TemporaryDirectory()
        os.chdir(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(os.chdir, self.old_cwd)
        os.mkdir("characters")
        self._write("party_tracker.json", {
            "partyMembers": ["hand_set"], "partyNPCs": [{"name": "Scout Kira"}],
        })
        self._write("characters/scout_kira.json", _kira())
        self._write("characters/hand_set.json", _sheet(
            16, 10, [_weapon("Longsword", attack_bonus=5)], [_attack("Longsword", 5, 3)],
        ))

    def _write(self, path, data):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def _read(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()

    def test_companion_is_corrected_once_and_hand_set_sheet_is_left_alone(self):
        hand_set = self._read("characters/hand_set.json")

        self.assertEqual(correct_party_weapon_totals(), 1)
        corrected = self._read("characters/scout_kira.json")
        self.assertEqual(
            _totals(json.loads(corrected)), {"Shortbow": (6, 4), "Shortsword": (6, 4)},
        )
        self.assertEqual(correct_party_weapon_totals(), 0)
        self.assertEqual(self._read("characters/scout_kira.json"), corrected)
        self.assertEqual(self._read("characters/hand_set.json"), hand_set)


if __name__ == "__main__":
    unittest.main()
