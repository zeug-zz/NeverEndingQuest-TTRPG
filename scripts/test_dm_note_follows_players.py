# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks that the live DM note does not push the plot."""

import json
import re
import sys
import unittest
from functools import lru_cache
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import test_prompt_assembly_goldens as goldens
from core.ai.conversation_utils import _narrator_plot_points

THREAT = "Monsters should be active threats per engagement rules."
STARTS = {
    "Keep_of_Doom": ("HH001", "AE02"),
    "The_Thornwood_Watch": ("RO001", "RO01"),
}
MONSTER_ROOMS = {"Keep_of_Doom": "AE06", "The_Thornwood_Watch": "RO04"}
ENDING = "PP005"
SIZES = (1, 4)

_write_base_fixture = goldens._write_live_note_fixture


def _published(module: str, name: str):
    path = goldens.REPO_ROOT / "modules" / module / name
    return json.loads(path.read_text(encoding="utf-8"))


def _write_module_fixture(party_size, module, location_id, started_quests):
    """Replace the golden fixture's module with published start-of-game data."""
    names = _write_base_fixture(party_size)
    area_id = STARTS[module][0]
    area = _published(module, f"areas/{area_id}_BU.json")
    room = next(r for r in area["locations"] if r["locationId"] == location_id)
    plot = _published(module, "module_plot_BU.json")
    for point in plot["plotPoints"]:
        for quest in point.get("sideQuests", []):
            if quest["id"] in started_quests:
                quest["status"] = "in progress"

    tracker = json.loads(Path("party_tracker.json").read_text(encoding="utf-8"))
    tracker["module"] = module
    tracker["worldConditions"].update(
        currentArea=area["areaName"], currentAreaId=area_id,
        currentLocationId=location_id, currentLocation=room["name"],
    )
    goldens._write_json(Path("party_tracker.json"), tracker)
    target = Path("modules") / module
    goldens._write_json(target / "module_plot.json", plot)
    goldens._write_json(target / f"areas/{area_id}.json", area)
    goldens._write_json(target / f"areas/{area_id}_BU.json", area)
    goldens._write_json(
        target / "module_context.json", _published(module, "module_context.json")
    )
    goldens._write_json(target / f"{module}_module.json", {"name": module})
    goldens._write_json(Path("modules/world_registry.json"), {"modules": {module: {}}})
    return names


@lru_cache(maxsize=None)
def _note(party_size, module, location_id, started_quests=()):
    def write(size):
        return _write_module_fixture(size, module, location_id, started_quests)

    # Repeated live cases can hold another copy of the path finder; silence the
    # debug writer in the one main uses.
    graph_globals = goldens.main.LocationGraph.load_module_data.__globals__
    with (
        mock.patch.object(goldens, "_write_live_note_fixture", write),
        mock.patch.dict(graph_globals, {"write_debug": lambda *_args: None}),
    ):
        return goldens._run_live_note_case(party_size, unittest.TestCase())


def _beats(note):
    return dict(re.findall(r"- (PP\d+): [^\[\n]*\[([^\]]+)\]", note))


class DmNoteFollowsPlayersTests(unittest.TestCase):
    def test_beats_are_the_plot_block_beats_labelled_by_status(self):
        for module, here in STARTS.items():
            points = _published(module, "module_plot_BU.json")["plotPoints"]
            allowed = {
                p["id"]
                for p in _narrator_plot_points(points, (here[1], here[0]))
                if not p.get("prerequisites")
            }
            for size in SIZES:
                with self.subTest(module=module, size=size):
                    note = _note(size, module, here[1])
                    self.assertEqual(
                        _beats(note),
                        dict.fromkeys(allowed, "possible next, not a route"),
                    )
                    self.assertNotIn("Active elsewhere in module", note)

    def test_thornwood_start_shows_no_ending_beat(self):
        for size in SIZES:
            with self.subTest(size=size):
                note = _note(size, "The_Thornwood_Watch", "RO01")
                self.assertNotIn(ENDING, _beats(note))

    def test_keep_start_shows_no_ending_beat(self):
        for size in SIZES:
            self.assertNotIn(ENDING, _beats(_note(size, "Keep_of_Doom", "AE02")))

    def test_only_side_quests_in_progress_are_listed(self):
        for module, (_, location_id) in STARTS.items():
            for size in SIZES:
                with self.subTest(module=module, size=size):
                    self.assertNotRegex(_note(size, module, location_id), r"- SQ\d")
                    note = _note(size, module, location_id, ("SQ003",))
                    self.assertEqual(
                        re.findall(r"- (SQ\d+):[^\n]*\[in progress\]", note), ["SQ003"]
                    )
                    self.assertEqual(len(re.findall(r"- SQ\d", note)), 1)

    def test_one_pc_threat_line_follows_listed_monsters(self):
        for module, (_, location_id) in STARTS.items():
            with self.subTest(module=module):
                self.assertNotIn(THREAT, _note(1, module, location_id))
                self.assertIn(THREAT, _note(1, module, MONSTER_ROOMS[module]))

    def test_four_pc_threat_line_and_plot_heading_follow_the_room(self):
        for module, (_, location_id) in STARTS.items():
            with self.subTest(module=module):
                quiet = _note(4, module, location_id)
                busy = _note(4, module, MONSTER_ROOMS[module])
                self.assertNotIn(THREAT, quiet)
                self.assertIn(THREAT, busy)
                self.assertIn("Plot points:\n", busy)
                self.assertNotIn("Active plot points", busy)

    def test_one_pc_instructions_follow_the_players(self):
        note = _note(1, "Keep_of_Doom", "AE02")
        self.assertIn(
            "Build on what the player says and does, and let people in the scene "
            "speak up for their own reasons.",
            note,
        )
        self.assertIn("Update the plot when events in play change it.", note)
        self.assertNotIn("Proactively narrate", note)
        self.assertNotIn("on every action", note)


if __name__ == "__main__":
    unittest.main()
