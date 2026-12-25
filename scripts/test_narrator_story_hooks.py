#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Module hooks follow the players, asserted on the final outbound messages."""

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.ai import conversation_utils, prompt_assembly

MARK_KEY = "offeredOnEarlierVisit"
LATER_LABEL = "[UPCOMING]: Possible later beats, not a route:"
OFFERS_LINE = (
    "Hooks are offers: never raise a declined or passed-by hook again; "
    "follow what the players chose."
)
NO_UPCOMING = "No upcoming plot beats listed."
MODULE_DIR = Path("modules/Hook_Module")


def _quest(title, status, *places):
    return {
        "id": title,
        "title": title,
        "description": f"About {title}.",
        "status": status,
        "involvedLocations": list(places),
    }


def _plot(with_active=True):
    points = [{
        "id": "PP001", "title": "Now", "description": "ACTIVE_BEAT",
        "status": "in progress" if with_active else "completed",
        "nextPoints": ["PP002", "PP003", "PP004"],
        "sideQuests": [
            _quest("OPEN_HERE", "not started", "LOC01"),
            _quest("STARTED_HERE", "in progress", "LOC01"),
            _quest("DONE_HERE", "completed", "LOC01"),
        ],
    }, {
        "id": "PP002", "title": "Later", "description": "LATER_BEAT",
        "status": "not started", "nextPoints": ["PP005", "PP006", "PP007"],
        "sideQuests": [_quest("OPEN_ELSEWHERE", "not started", "LOC02")],
    }, {
        "id": "PP003", "title": "Branch", "description": "NEXT_BRANCH",
        "status": "not started",
    }, {
        "id": "PP004", "title": "Gated", "description": "BLOCKED_BRANCH",
        "status": "not started", "prerequisites": ["PP002"],
    }, {
        "id": "PP005", "title": "Distant", "description": "FAR_BEAT",
        "status": "not started", "location": "LOC09",
    }, {
        "id": "PP006", "title": "Local", "description": "LOCAL_BEAT",
        "status": "not started", "location": "LOC01", "prerequisites": ["PP005"],
    }, {
        "id": "PP007", "title": "Area", "description": "AREA_BEAT",
        "status": "not started", "location": "AREA001",
    }, {
        "id": "PP008", "title": "Room", "description": "ROOM_BEAT",
        "status": "not started", "location": "LOC01",
    }]
    return {"plotTitle": "Fixture", "mainObjective": "Goal", "plotPoints": points}


def _entry(location="Old Mill", module="hook_module", kind="transition"):
    return {
        "location": location,
        "summary": "They left.",
        "checkpoint": {"kind": kind, "module": module, "key": "k"},
    }


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class TestHooksFollowThePlayers(unittest.TestCase):
    def setUp(self):
        scratch = Path(PROJECT_ROOT) / "tmp"
        scratch.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(fixture.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(fixture.name)
        _write(MODULE_DIR / "areas/AREA001.json", {"areaId": "AREA001", "locations": [
            {"locationId": "LOC01", "name": "Old Mill", "plotHooks": ["MILL_HOOK"]},
            {"locationId": "LOC02", "name": "Mill Loft", "plotHooks": ["LOFT_HOOK"]},
        ]})
        _write(MODULE_DIR / "areas/AREA002.json", {"areaId": "AREA002", "locations": [
            {"locationId": "LOC09", "name": "Far Ford", "plotHooks": []},
        ]})
        _write(MODULE_DIR / "module_plot.json", _plot())
        Path("modules/conversation_history").mkdir(parents=True)

    def _outbound(self, party_size, plot, location_id="LOC01", area_id="AREA001"):
        names = ["Acheron", "Merisiel", "Kira", "Vitreol"][:party_size]
        tracker = {
            "module": "Hook Module",
            "partyMembers": names,
            "partyNPCs": [],
            "worldConditions": {
                "currentArea": "Fixture", "currentAreaId": area_id,
                "currentLocationId": location_id,
            },
        }
        _write(Path("party_tracker.json"), tracker)

        class FixtureCampaignManager:
            party_tracker_data = tracker
            campaign_data = {"availableModules": [], "hubs": {}}

        campaign = types.ModuleType("core.managers.campaign_manager")
        campaign.CampaignManager = FixtureCampaignManager
        history = [{"role": "user", "content": "[Kira]: We look around."}]
        with patch.dict(sys.modules, {"core.managers.campaign_manager": campaign}), \
             patch("builtins.print"), \
             patch.object(prompt_assembly, "build_scene_cues", return_value=None), \
             patch.object(prompt_assembly, "build_continuity_block", return_value=""), \
             patch.object(prompt_assembly, "_resolve_party_entity_ids", return_value=[]):
            stored = conversation_utils.update_conversation_history(
                history, tracker, plot, {}
            )
            messages, _ = prompt_assembly.compose_narrator_prompt(
                stored, tracker, 0, None
            )
        return messages

    def _only(self, messages, start):
        found = [m["content"] for m in messages if m["content"].startswith(start)]
        self.assertEqual(len(found), 1)
        return found[0]

    def _location(self, party_size, plot=None, location_id="LOC01"):
        messages = self._outbound(party_size, _plot() if plot is None else plot, location_id)
        content = self._only(messages, "Current Location:\n")
        return json.loads(content.split("\n", 1)[1])

    def _assert_unmarked(self, location):
        self.assertEqual(location["plotHooks"], ["MILL_HOOK"])
        self.assertNotIn(MARK_KEY, location)

    def test_first_visit_offers_this_places_unstarted_quests_unmarked(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                location = self._location(party_size)
                self._assert_unmarked(location)
                self.assertEqual(
                    location["unstartedSideQuests"],
                    [{"id": "OPEN_HERE", "title": "OPEN_HERE", "description": "About OPEN_HERE."}],
                )

    def test_return_keeps_hooks_and_marks_them(self):
        for recorded in ("Old Mill", "Old Mill (LOC01)"):
            _write(Path("journal.json"), {"entries": [_entry(recorded)]})
            for party_size in (1, 4):
                with self.subTest(party_size=party_size, recorded=recorded):
                    location = self._location(party_size)
                    self.assertEqual(location["plotHooks"], ["MILL_HOOK"])
                    self.assertEqual(location["unstartedSideQuests"], [{
                        "id": "OPEN_HERE",
                        "title": "OPEN_HERE",
                        MARK_KEY: "Already offered: use only if the players ask or act on it.",
                    }])
                    self.assertIn("already offered on an earlier visit", location[MARK_KEY])
                    self.assertIn("only if the players ask or act", location[MARK_KEY])

    def _marked_quests(self, location):
        return {
            q["title"]: MARK_KEY in q for q in location.get("unstartedSideQuests", [])
        }

    def _area_plot(self):
        plot = _plot()
        plot["plotPoints"][0]["sideQuests"] = [
            _quest("AREA_QUEST", "not started", "AREA001"),
            _quest("SPREAD_QUEST", "not started", "AREA001", "AREA002"),
            _quest("FAR_QUEST", "not started", "AREA002"),
        ]
        plot["plotPoints"][1]["sideQuests"] = []
        return plot

    def test_area_quest_is_not_offered_unmarked_again_in_the_next_room(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                Path("journal.json").unlink(missing_ok=True)
                first = self._location(party_size, self._area_plot())
                self.assertEqual(
                    self._marked_quests(first),
                    {"AREA_QUEST": False, "SPREAD_QUEST": False},
                )
                _write(Path("journal.json"), {"entries": [_entry("Old Mill")]})
                loft = self._location(party_size, self._area_plot(), "LOC02")
                self.assertEqual(
                    self._marked_quests(loft),
                    {"AREA_QUEST": True, "SPREAD_QUEST": True},
                )
                self.assertEqual(loft["plotHooks"], ["LOFT_HOOK"])
                self.assertNotIn(MARK_KEY, loft)

    def test_quest_tied_to_several_places_is_marked_after_leaving_any(self):
        _write(Path("journal.json"), {"entries": [_entry("Far Ford (LOC09)")]})
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                location = self._location(party_size, self._area_plot())
                self.assertEqual(
                    location["unstartedSideQuests"],
                    [
                        {"id": "AREA_QUEST", "title": "AREA_QUEST",
                         "description": "About AREA_QUEST."},
                        {"id": "SPREAD_QUEST", "title": "SPREAD_QUEST",
                         MARK_KEY: "Already offered: use only if the players ask or act on it."},
                    ],
                )
                self.assertNotIn(MARK_KEY, location)

    def test_unreadable_area_file_does_not_stop_the_turn(self):
        _write(Path("journal.json"), {"entries": [_entry("Old Mill")]})
        (MODULE_DIR / "areas/AREA002.json").write_text("{broken", encoding="utf-8")
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                location = self._location(party_size, self._area_plot())
                self.assertEqual(
                    self._marked_quests(location),
                    {"AREA_QUEST": True, "SPREAD_QUEST": True},
                )

    def test_entries_that_are_not_this_departure_are_ignored(self):
        _write(Path("journal.json"), {"entries": [
            _entry(module="other_module"),
            _entry(location="Another Room"),
            _entry(kind="long_rest"),
            {"location": "Old Mill", "summary": "No checkpoint."},
            "not an entry",
        ]})
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                self._assert_unmarked(self._location(party_size))

    def test_missing_or_broken_journal_leaves_hooks_as_today(self):
        for journal in (None, "{broken", "[]"):
            if journal is not None:
                Path("journal.json").write_text(journal, encoding="utf-8")
            for party_size in (1, 4):
                with self.subTest(party_size=party_size, journal=journal):
                    self._assert_unmarked(self._location(party_size))

    def test_later_beats_are_listed_once_and_are_not_a_route(self):
        for with_active in (True, False):
            for party_size in (1, 4):
                with self.subTest(party_size=party_size, with_active=with_active):
                    block = self._only(
                        self._outbound(party_size, _plot(with_active)),
                        "=== ADVENTURE PLOT STATUS",
                    )
                    self.assertEqual(block.count(LATER_LABEL), 1)
                    self.assertEqual(block.count("LATER_BEAT"), 1)
                    self.assertGreater(block.index("LATER_BEAT"), block.index(LATER_LABEL))
                    for visible in ("NEXT_BRANCH", "ROOM_BEAT"):
                        self.assertIn(visible, block)
                    # An area id is not a place match, and unmet prerequisites stay hidden.
                    for hidden in ("AREA_BEAT", "LOCAL_BEAT", "FAR_BEAT"):
                        self.assertNotIn(hidden, block)
                    self.assertNotIn("BLOCKED_BRANCH", block)
                    self.assertIn(OFFERS_LINE, block)
                    self.assertNotIn(NO_UPCOMING, block)
                    self.assertNotIn("UPCOMING OBJECTIVES", block)

    def test_no_later_beats_is_still_said(self):
        plot = _plot()
        del plot["plotPoints"][1:]
        block = self._only(self._outbound(1, plot), "=== ADVENTURE PLOT STATUS")
        self.assertIn(f"[UPCOMING]: {NO_UPCOMING}", block)
        self.assertNotIn(LATER_LABEL, block)

    def test_unstarted_plot_shows_opening_beat_not_its_successors(self):
        plot = _plot()
        plot["plotPoints"][0]["status"] = "not started"
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                block = self._only(self._outbound(party_size, plot), "=== ADVENTURE PLOT STATUS")
                self.assertIn("ACTIVE_BEAT", block)
                self.assertNotIn("LATER_BEAT", block)
                self.assertNotIn("NEXT_BRANCH", block)

    def _shown_beats(self, party_size, module, area_id, location_id, status):
        """Beat ids the Narrator is shown for a real module's authored plot."""
        source = Path(PROJECT_ROOT) / "modules" / module
        plot = json.loads((source / "module_plot_BU.json").read_text(encoding="utf-8"))
        for point in plot["plotPoints"]:
            point["status"] = status.get(point["id"], point["status"])
        block = self._only(
            self._outbound(party_size, plot, location_id, area_id),
            "=== ADVENTURE PLOT STATUS",
        )
        return [p["id"] for p in plot["plotPoints"] if f"({p['id']})" in block]

    def test_real_modules_do_not_show_the_ending_in_the_opening_town(self):
        for module, area_id in (("The_Thornwood_Watch", "RO001"), ("Keep_of_Doom", "HH001")):
            source = Path(PROJECT_ROOT) / "modules" / module / "areas" / f"{area_id}_BU.json"
            rooms = json.loads(source.read_text(encoding="utf-8"))["locations"]
            early = {f"PP00{i}": "completed" for i in range(1, 4)}
            for party_size in (1, 4):
                for room in (rooms[0]["locationId"], rooms[-1]["locationId"]):
                    with self.subTest(module=module, party_size=party_size, room=room):
                        place = (party_size, module, area_id, room)
                        self.assertEqual(self._shown_beats(*place, {}), ["PP001"])
                        self.assertNotIn("PP005", self._shown_beats(*place, early))
                        self.assertIn("PP005", self._shown_beats(
                            *place, {**early, "PP004": "completed"}))

    def test_every_published_unstarted_side_quest_is_offered_with_its_id(self):
        """Each unstarted side quest reaches a room of its module, with its id."""
        plots = sorted(Path(PROJECT_ROOT, "modules").glob("*/module_plot_BU.json"))
        self.assertTrue(plots)
        for plot_path in plots:
            module_dir = plot_path.parent
            with self.subTest(module=module_dir.name):
                points = json.loads(plot_path.read_text(encoding="utf-8"))["plotPoints"]
                wanted = {
                    quest["id"]
                    for point in points
                    for quest in point.get("sideQuests", [])
                    if quest.get("status") == "not started"
                }
                offered = set()
                for area_path in sorted((module_dir / "areas").glob("*_BU.json")):
                    area_id = area_path.name[: -len("_BU.json")]
                    rooms = json.loads(area_path.read_text(encoding="utf-8"))["locations"]
                    for room in rooms:
                        offers = conversation_utils._unstarted_side_quests(
                            points, (room["locationId"], area_id), {}, set()
                        )
                        offered.update(offer["id"] for offer in offers)
                self.assertEqual(wanted - offered, set())

    def test_completed_prerequisite_opens_a_branch(self):
        plot = _plot()
        plot["plotPoints"][1]["status"] = "completed"
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                block = self._only(self._outbound(party_size, plot), "=== ADVENTURE PLOT STATUS")
                self.assertIn("BLOCKED_BRANCH", block)

    def test_local_beats_are_not_truncated_after_forty_lines(self):
        plot = _plot()
        plot["plotPoints"].extend({
            "id": f"local-{i}", "description": f"LOCAL_EXTRA_{i:02}",
            "status": "not started", "location": "LOC01",
        } for i in range(41))
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                block = self._only(self._outbound(party_size, plot), "=== ADVENTURE PLOT STATUS")
                self.assertIn("LOCAL_EXTRA_40", block)
                self.assertNotIn("FAR_BEAT", block)

    def test_bad_plot_data_does_not_stop_the_turn_or_expose_later_beats(self):
        malformed = _plot()
        malformed["plotPoints"][0]["nextPoints"] = "PP002"
        for party_size in (1, 4):
            for plot in (None, {}, {"plotPoints": None}, {"plotPoints": [None]}, malformed):
                with self.subTest(party_size=party_size, plot=plot):
                    messages = self._outbound(party_size, plot)
                    self._only(messages, "Current Location:\n")
                    self.assertNotIn("LATER_BEAT", "\n".join(m["content"] for m in messages))
                    if plot is malformed:
                        block = self._only(messages, "=== ADVENTURE PLOT STATUS")
                        self.assertIn("ACTIVE_BEAT", block)

    def test_module_files_are_not_written(self):
        _write(Path("journal.json"), {"entries": [_entry()]})
        before = {p: p.read_bytes() for p in MODULE_DIR.rglob("*.json")}
        for party_size in (1, 4):
            self._outbound(party_size, _plot())
        self.assertEqual({p: p.read_bytes() for p in MODULE_DIR.rglob("*.json")}, before)


if __name__ == "__main__":
    unittest.main()
