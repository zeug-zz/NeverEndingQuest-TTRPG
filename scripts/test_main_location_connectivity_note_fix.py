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

    def test_concealed_ways_do_not_leak_through_duplicate_edges_or_landmarks(self):
        location = {
            "locationId": "L01", "name": "Lonely Hill",
            "connectivity": ["L02", "L03", "L04"],
            "doors": [
                {"name": "Hearth Hatch", "type": "secret", "locationId": "L02"},
                {"name": "Oak Door", "description": "Leads to the Unseen Treasury."},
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
            {"locationId": "L02", "name": "Smugglers' Cellar"},
            {"locationId": "L03", "name": "Market"},
            {"locationId": "L04", "name": "Royal Vault", "secret": True},
        ]}
        packet = build_authoritative_state_packet(_party_tracker(PARTIES[0]), area_data=area)
        place = packet["place"]
        self.assertIn("Smugglers' Cellar", [row["destination_name"] for row in place["exits"]])
        note = format_dm_note_place(place)
        self.assertIn("Old Well (By the bank)", note)
        self.assertIn("Market [L03]", note)
        self.assertIn("Oak Door (unexplored)", note)
        for secret in (
            "Hearth Hatch", "False Wall", "Smugglers' Cellar", "L02",
            "Burial Urn", "hidden chest", "Unseen Treasury", "Royal Vault", "L04",
        ):
            self.assertNotIn(secret, note)


if __name__ == "__main__":
    unittest.main(verbosity=2)
