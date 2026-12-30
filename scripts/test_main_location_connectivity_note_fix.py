#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Regressions for shared DM-note place facts, including isolated locations."""

import ast
import os
import unittest

from utils.authoritative_state_packet import build_authoritative_state_packet
from utils.dm_note_place import format_dm_note_place

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_PATH = os.path.join(PROJECT_ROOT, "main.py")


def _function_node(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError("function not found: %s" % name)


def _party_tracker(members):
    return {
        "module": "Fixture_Module",
        "partyMembers": list(members),
        "activeCharacter": members[0],
        "worldConditions": {
            "currentAreaId": "FX01",
            "currentArea": "Fixture Area",
            "currentLocationId": "L01",
            "currentLocation": "Lonely Hill",
        },
    }


PARTIES = (["Acheron"], ["Acheron", "Merisiel", "Kira", "Vitreol"])


class TestMainLocationConnectivityNoteFix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MAIN_PATH, "r", encoding="utf-8") as handle:
            cls.main_source = handle.read()
        cls.tree = ast.parse(cls.main_source)

    def test_main_game_loop_has_no_unbound_packet_location(self):
        loop = _function_node(self.tree, "main_game_loop")
        assigned = {
            target.id
            for node in ast.walk(loop)
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            if isinstance(target, ast.Name)
        }
        loaded = {
            node.id
            for node in ast.walk(loop)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        module_names = {
            node.name for node in self.tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
        }
        for name in ("packet_location", "packet_topology", "packet_world"):
            if name in loaded:
                self.assertTrue(name in assigned or name in module_names, name)

    def test_real_packet_builder_on_isolated_location_does_not_raise(self):
        location = {"locationId": "L01", "name": "Lonely Hill", "connectivity": []}
        area = {"areaId": "FX01", "locations": [location]}
        for members in PARTIES:
            with self.subTest(party_size=len(members)):
                packet = build_authoritative_state_packet(_party_tracker(members), area_data=area)
                note = format_dm_note_place(packet["place"])
                self.assertIn("Place: Lonely Hill in Fixture Area.", note)
                self.assertIn("Exits: None listed.", note)

    def test_farther_visited_places_exclude_here_and_exits_and_cap_at_twelve(self):
        rooms = [
            {"locationId": f"L{i:02}", "name": f"Room {i}: Place {i}",
             "encounters": [{"encounterId": f"E{i}"}]}
            for i in range(1, 17)
        ]
        rooms[0].update(connectivity=["L02"], doors=[{"locationId": "L03", "type": "secret"}])
        for members in PARTIES:
            with self.subTest(party_size=len(members)):
                packet = build_authoritative_state_packet(
                    _party_tracker(members), area_data={"locations": rooms},
                )
                note = format_dm_note_place(packet["place"])
                (line,) = (line for line in note.splitlines() if line.startswith("Farther visited places:"))
                expected = "; ".join(f"Place {i} [L{i:02}]" for i in range(4, 16))
                self.assertEqual(line, f"Farther visited places: {expected}.")

    def test_concealed_entries_are_retained_separately_in_both_notes(self):
        location = {
            "locationId": "L01", "name": "Lonely Hill",
            "connectivity": ["L02", "L03", "L04", "L05"],
            "areaConnectivity": [
                {"name": "River Walk", "description": "A hidden alcove overlooks it."},
                {"name": "Hidden Passage"},
            ],
            "doors": [
                {"name": "Hearth Hatch", "type": "secret", "locationId": "L02"},
                {"name": "Oak Door", "description": "Leads to the hidden treasury."},
                {"name": "False Wall", "isHidden": True},
            ],
            "features": [
                {"name": "Old Well", "description": "By the bank."},
                {"name": "Burial Urn", "hidden": True},
                "A hidden chest under the bench",
            ],
        }
        area = {"locations": [
            location,
            {"locationId": "L02", "name": "Smugglers' Cellar", "npcs": ["Hatch Keeper"]},
            {"locationId": "L03", "name": "Market"},
            {"locationId": "L04", "name": "Royal Vault", "secret": True, "npcs": ["Vault Keeper"]},
            {"locationId": "L05", "name": "Secret Garden"},
        ]}
        notes = [
            format_dm_note_place(build_authoritative_state_packet(_party_tracker(members), area_data=area)["place"])
            for members in PARTIES
        ]
        self.assertEqual(notes[0], notes[1])
        self.assertNotIn("Keeper", notes[0])
        self.assertNotIn("only on arrival", notes[0])
        lines = dict(line.split(": ", 1) for line in notes[0].splitlines() if ": " in line)
        self.assertEqual(lines["Landmarks"], "Old Well (By the bank); A hidden chest under the bench.")
        self.assertEqual(lines["Doors"], "Oak Door.")
        self.assertEqual(lines["Exits"], "Market [L03]; River Walk (unexplored).")
        self.assertEqual(
            lines["Concealed (Narrator only, reveal when found)"],
            "Burial Urn; Smugglers' Cellar [L02]; Royal Vault [L04]; Secret Garden [L05]; Hidden Passage (unexplored); "
            "Smugglers' Cellar [L02] via Hearth Hatch; False Wall.",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
