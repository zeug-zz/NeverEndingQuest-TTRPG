#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Three faults found by upgrading an old campaign, on the outbound prompt."""

import copy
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

from core.ai import action_handler, conversation_utils, prompt_assembly
from utils.authoritative_state_packet import build_authoritative_state_packet

NAMES = ["Acheron", "Merisiel", "Kira", "Vitreol"]


def _system(text):
    return {"role": "system", "content": text}


def _player(words):
    return {"role": "user", "content": f"Dungeon Master Note: x. Player: {words}"}


def _sheet(name):
    lists = (
        "condition_affected savingThrows damageVulnerabilities damageResistances "
        "damageImmunities conditionImmunities classFeatures racialTraits equipment "
        "attacksAndSpellcasting"
    ).split()
    texts = (
        "character_type level race class alignment background armorClass speed status "
        "condition proficiencyBonus experience_points personality_traits ideals bonds flaws"
    ).split()
    sheet = {key: [] for key in lists} | {key: "none" for key in texts}
    abilities = "strength dexterity constitution intelligence wisdom charisma".split()
    return sheet | {
        "name": name, "skills": {}, "senses": {}, "languages": [], "proficiencies": {},
        "abilities": dict.fromkeys(abilities, 10),
        "currency": {"gold": 0, "silver": 0, "copper": 0},
    }


class TestUpgradeRehearsalFixes(unittest.TestCase):
    def setUp(self):
        scratch = Path(PROJECT_ROOT) / "tmp"
        scratch.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(fixture.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(fixture.name)

    def _tracker(self, party_size, companions=()):
        return {
            "module": "Fixture_Module",
            "partyMembers": NAMES[:party_size],
            "partyNPCs": [{"name": name, "role": "Scout"} for name in companions],
            "worldConditions": {
                "currentArea": "Fixture", "currentAreaId": "AREA001",
                "currentLocationId": "LOC01",
            },
        }

    def test_failures_before_the_latest_player_turn_are_not_sent(self):
        stale = [
            _system("[SYSTEM] party_npc_missing_name: updatePartyNPCs requires an NPC name."),
            _system("[SYSTEM] Path Validation: no path"),
            _system("[SYSTEM] I could not process that turn right now. Please try."),
        ]
        kept = [
            _system("[SYSTEM] Long rest completed for 1 character(s):"),
            _system("[SYSTEM] Resurrection applied: raise on Kira via scroll."),
            _system("[SYSTEM] Campaign memory -- Python-authoritative record:"),
            _system("[SYSTEM] Violence resolved without formal combat for helpless scene entity: Rat"),
        ]
        fresh = _system("[SYSTEM] Resurrection failed: no diamond")
        history = [_player("go"), *stale, *kept, _player("again"), fresh]
        stored = copy.deepcopy(history)

        sent = prompt_assembly._sanitize_narrator_payload(history)

        self.assertEqual(sent, [history[0], *kept, history[-2], fresh])
        self.assertEqual(history, stored)

    def test_finished_beats_keep_outcomes_and_close_the_goal(self):
        def point(number, status):
            return {
                "id": f"PP{number:03}", "title": f"Beat {number}", "description": "d",
                "status": status, "nextPoints": [],
                "plotImpact": f"OUTCOME{number} " + "long " * 80,
            }

        campaign = types.ModuleType("core.managers.campaign_manager")
        campaign.CampaignManager = lambda: types.SimpleNamespace(
            party_tracker_data={}, campaign_data={"availableModules": [], "hubs": {}}
        )
        for party_size in (1, 4):
            for last, closed in (("completed", True), ("in progress", False)):
                with self.subTest(party_size=party_size, last=last):
                    points = [point(n, "completed") for n in range(1, 10)]
                    points.append(point(10, last))
                    plot = {"mainObjective": "Stop the villain", "plotPoints": points}
                    tracker = self._tracker(party_size)
                    with patch.dict(sys.modules, {campaign.__name__: campaign}), \
                         patch("builtins.print"):
                        history = conversation_utils.update_conversation_history(
                            [_player("look")], tracker, plot, {}
                        )
                    block = next(
                        m["content"] for m in prompt_assembly._sanitize_narrator_payload(history)
                        if m["content"].startswith("=== ADVENTURE PLOT STATUS")
                    )
                    self.assertEqual("MAIN GOAL: [ACHIEVED" in block, closed)
                    outcomes = [l for l in block.splitlines() if l.startswith("  - Beat ")]
                    self.assertLessEqual(max(map(len, outcomes)), 160)
                    self.assertLessEqual(sum(len(l) + 1 for l in outcomes), 960)
                    self.assertTrue(outcomes[-1].startswith(
                        "  - Beat 10: OUTCOME10" if closed else "  - Beat 9: OUTCOME9"
                    ))
                    self.assertNotIn("OUTCOME1 ", block)

    def test_partly_finished_plot_keeps_the_goal_as_first_given(self):
        titles = [
            "Hear the rumour", "Reach the ruined mill", "Free the captives",
            "Find the ledger", "Report to the commander",
        ]

        def point(number, status):
            return {
                "id": f"PP{number:03}", "title": titles[number - 1], "description": "d",
                "status": status, "nextPoints": [], "plotImpact": f"OUTCOME{number}",
            }

        campaign = types.ModuleType("core.managers.campaign_manager")
        campaign.CampaignManager = lambda: types.SimpleNamespace(
            party_tracker_data={}, campaign_data={"availableModules": [], "hubs": {}}
        )
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                statuses = ["completed"] * 4 + ["not started"]
                points = [point(n, status) for n, status in enumerate(statuses, 1)]
                plot = {"mainObjective": "Stop the smugglers", "plotPoints": points}
                tracker = self._tracker(party_size)
                with patch.dict(sys.modules, {campaign.__name__: campaign}), \
                     patch("builtins.print"):
                    history = conversation_utils.update_conversation_history(
                        [_player("look")], tracker, plot, {}
                    )
                block = next(
                    m["content"] for m in prompt_assembly._sanitize_narrator_payload(history)
                    if m["content"].startswith("=== ADVENTURE PLOT STATUS")
                )
                self.assertIn(
                    "MAIN GOAL: [GOAL AS FIRST GIVEN - finished beats below show which parts "
                    "are already done] Stop the smugglers",
                    block,
                )
                self.assertNotIn("[ACHIEVED", block)

    def test_a_companion_stored_twice_is_not_added_or_shown_twice(self):
        Path("characters").mkdir()
        sheet = Path("characters/scout_kira.json")
        sheet.write_text(json.dumps(_sheet("Scout Kira")), encoding="utf-8")
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                tracker = self._tracker(party_size, ["Scout Kira"])
                self.assertIsNone(
                    action_handler.update_party_npcs(tracker, "add", {"name": "scout kira"})
                )
                self.assertEqual(len(tracker["partyNPCs"]), 1)
                self.assertFalse(Path("party_tracker.json").exists())

                tracker = self._tracker(party_size, ["Scout Kira", "scout kira"])
                stored = copy.deepcopy(tracker)
                with patch("builtins.print"):
                    history = conversation_utils.update_character_data([], tracker)
                    packet = build_authoritative_state_packet(tracker)
                sheets = [m for m in history if m["content"].startswith("Here's the NPC data")]
                self.assertEqual(len(sheets), 1)
                self.assertEqual(packet["party"]["party_npc_names"], ["Scout Kira"])
                self.assertEqual(tracker, stored)


if __name__ == "__main__":
    unittest.main()
