#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Regression tests for the one movement rule: the player asks to go AND the reply
narrates arriving there.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.travel_state_sync_guard import (
    evaluate_narrated_location_arrival_decision,
    prioritize_pre_encounter_location_actions,
    evaluate_travel_state_sync_decision,
)
from utils.travel_intent_cues import classify_travel_intent


class TestNarratedLocationArrivalSyncDecision(unittest.TestCase):
    """Behavior tests for narrated arrival -> party location sync."""

    def setUp(self):
        self.module_locations = [
            {
                "id": "RO01",
                "name": "Rangers' Command Post",
                "area_id": "RO001",
                "area_name": "Rangers' Outpost",
            },
            {
                "id": "TW04",
                "name": "Hermit's Refuge",
                "area_id": "TW001",
                "area_name": "Thornwood Wilds",
            },
        ]

    def test_hermit_refuge_narrated_arrival_syncs_location(self):
        response_json = {
            "narration": (
                "At last, you push through the final screen of foliage and step into a secluded clearing. "
                "Before the Hermit's refuge, the forest falls silent."
            ),
            "actions": [],
        }

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

        self.assertEqual(decision.get("reconciliation"), "narrated_location_arrival_sync")
        inferred_actions = decision.get("inferred_actions", [])
        self.assertEqual(len(inferred_actions), 2)
        self.assertEqual(inferred_actions[0].get("action"), "updateTime")
        self.assertEqual(inferred_actions[0].get("parameters", {}).get("timeEstimate"), 20)
        self.assertEqual(inferred_actions[1].get("action"), "updatePartyTracker")
        params = inferred_actions[1].get("parameters", {})
        self.assertEqual(params.get("currentLocationId"), "TW04")
        self.assertEqual(params.get("currentLocation"), "Hermit's Refuge")

    def _decide(self, narration):
        return evaluate_narrated_location_arrival_decision(
            response_json={"narration": narration, "actions": []},
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

    def test_speech_negation_and_split_sentences_do_not_move_the_party(self):
        cases = [
            'Blairen offers her bread. "That caravan never reached us," she says. '
            '"Bandits took the wagon near Hermit\'s Refuge."',
            'The trader\'s voice drops. \u201cWe reached Hermit\u2019s Refuge at dusk.\u201d',
            "The caravan never reached Hermit's Refuge.",
            "You don't reach Hermit's Refuge before dark.",
            "You reach for the bread. Hermit's Refuge lies far to the north.",
            "Hermit's Refuge is where the road reaches its end.",
        ]
        for narration in cases:
            with self.subTest(narration=narration):
                self.assertEqual(self._decide(narration).get("inferred_actions"), [])

    def test_narrated_arrival_beside_speech_still_syncs(self):
        cases = [
            "You arrive at the Hermit's Refuge.",
            'The trader\'s dog barks. "Not far now." The party steps through the gate into Hermit\'s Refuge.',
        ]
        for narration in cases:
            with self.subTest(narration=narration):
                self.assertEqual(
                    self._decide(narration).get("reconciliation"), "narrated_location_arrival_sync"
                )

    def test_progress_only_narration_does_not_sync_location(self):
        response_json = {
            "narration": "Kira says the Hermit's refuge is just ahead and you should be there soon.",
            "actions": [],
        }

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

        self.assertEqual(decision.get("inferred_actions"), [])
        self.assertEqual(decision.get("reconciliation"), "none")

    def test_ambiguous_arrival_does_not_sync_location(self):
        response_json = {
            "narration": (
                "You arrive at the edge between the Rangers' Command Post and the Hermit's Refuge, "
                "uncertain where to settle."
            ),
            "actions": [],
        }

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

        self.assertEqual(decision.get("inferred_actions"), [])

    def test_explicit_transition_precedence_prevents_duplicate_sync(self):
        response_json = {
            "narration": "You step into Hermit's Refuge.",
            "actions": [
                {
                    "action": "transitionLocation",
                    "parameters": {"newLocation": "TW04"},
                }
            ],
        }

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

        self.assertEqual(decision.get("inferred_actions"), [])

    def test_explicit_update_time_is_authoritative_for_arrival_sync(self):
        response_json = {
            "narration": "You step into Hermit's Refuge.",
            "actions": [
                {
                    "action": "updateTime",
                    "parameters": {"timeEstimate": 12},
                }
            ],
        }

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="RO01",
            current_area_id="RO001",
            known_location_names=["Hermit's Refuge", "Rangers' Command Post"],
            module_locations=self.module_locations,
        )

        inferred_actions = decision.get("inferred_actions", [])
        self.assertEqual(len(inferred_actions), 1)
        self.assertEqual(inferred_actions[0].get("action"), "updatePartyTracker")

    def test_room_prefix_stripped_alias_commits_priest_lodging(self):
        response_json = {
            "narration": "You push open the warped door and step into the priest's lodging.",
            "actions": [],
        }

        module_locations = [
            {
                "id": "NIG01",
                "name": "Room 1: Ma's Watering Hole",
                "area_id": "NIG001",
                "area_name": "Night_of_the_Restless_Dead Main Area",
                "source_room_title": "Ma's Watering Hole",
            },
            {
                "id": "NIG04",
                "name": "Room 4: Priest's Lodging",
                "area_id": "NIG001",
                "area_name": "Night_of_the_Restless_Dead Main Area",
                "source_room_title": "Priest's Lodging",
            },
        ]

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="NIG01",
            current_area_id="NIG001",
            known_location_names=["Room 1: Ma's Watering Hole", "Room 4: Priest's Lodging"],
            module_locations=module_locations,
        )

        self.assertEqual(decision.get("reconciliation"), "narrated_location_arrival_sync")
        inferred_actions = decision.get("inferred_actions", [])
        self.assertEqual(len(inferred_actions), 2)
        self.assertEqual(inferred_actions[1].get("action"), "updatePartyTracker")
        self.assertEqual(inferred_actions[1].get("parameters", {}).get("currentLocationId"), "NIG04")

    def test_ambiguous_alias_fails_open_without_commit(self):
        response_json = {
            "narration": "You arrive at the shrine and hold your breath.",
            "actions": [],
        }

        module_locations = [
            {
                "id": "A01",
                "name": "Room 1: Shrine",
                "area_id": "A001",
                "area_name": "Area A",
                "source_room_title": "Shrine",
            },
            {
                "id": "B02",
                "name": "Room 2: Shrine",
                "area_id": "B001",
                "area_name": "Area B",
                "source_room_title": "Shrine",
            },
        ]

        decision = evaluate_narrated_location_arrival_decision(
            response_json=response_json,
            user_input="Let's go back.",
            current_location_id="A01",
            current_area_id="A001",
            known_location_names=["Room 1: Shrine", "Room 2: Shrine"],
            module_locations=module_locations,
        )

        self.assertEqual(decision.get("reconciliation"), "none")
        self.assertEqual(decision.get("inferred_actions"), [])


class TestOneMovementRule(unittest.TestCase):
    """Python moves the party only when the line asks to go and the reply arrives."""

    SPEAKERS = ("", "[Acheron]: ", "[Vitreol]: ")

    def setUp(self):
        self.module_locations = [
            {"id": "HO01", "name": "The Dry Well", "area_id": "HO001", "connectivity": ["HO02"]},
            {"id": "HO02", "name": "Trader's Rest", "area_id": "HO001", "connectivity": ["HO01"]},
            {"id": "HO03", "name": "The Waystation", "area_id": "HO001", "connectivity": ["HO01"]},
            {"id": "HO04", "name": "The Shrine", "area_id": "HO001", "connectivity": ["HO01"]},
        ]
        self.names = [location["name"] for location in self.module_locations]

    def _decide(self, user_input, narration):
        return evaluate_narrated_location_arrival_decision(
            response_json={"narration": narration, "actions": []},
            user_input=user_input,
            current_location_id="HO01",
            current_area_id="HO001",
            known_location_names=self.names,
            module_locations=self.module_locations,
        )

    def test_lines_that_do_not_ask_to_go_never_move(self):
        cases = [
            ("I check the dry well.", "Far below the well, you reach into Trader's Rest's old cistern."),
            ("I check the dry well.", "You step down and reach the Shrine carved below."),
            ("I ask the trader about the caravan.", "The trader says it never reached the Waystation."),
            ("I ask the trader about the caravan.", "The trader nods: the caravan reached the Waystation."),
            ("I look toward the shrine.", "Your eyes reach the Shrine on the ridge."),
            ("I share bread with the trader.", "You reach the Waystation in the trader's tale."),
            ("I attack the bandit!", "Your charge reaches the Shrine steps."),
        ]
        for speaker in self.SPEAKERS:
            for line, narration in cases:
                with self.subTest(line=speaker + line, narration=narration):
                    self.assertEqual(self._decide(speaker + line, narration)["inferred_actions"], [])

    def test_asking_to_go_needs_a_narrated_arrival(self):
        lines = [
            "We follow her to the shrine.",
            "Let's go back.",
            "Let\u2019s go back.",
            "Down the stairs.",
            "Yes, lead on.",
            "okay, let's head back to Trader's Rest",
            "Lead the way.\n[Inventory Context: rope]",
        ]
        for speaker in self.SPEAKERS:
            for line in lines:
                with self.subTest(line=speaker + line):
                    arrived = self._decide(speaker + line, "You arrive at Trader's Rest.")
                    self.assertEqual(arrived["reconciliation"], "narrated_location_arrival_sync")
                    self.assertEqual(
                        arrived["inferred_actions"][-1]["parameters"]["currentLocationId"], "HO02"
                    )
                    waiting = self._decide(speaker + line, "Trader's Rest lies an hour to the east.")
                    self.assertEqual(waiting["inferred_actions"], [])

    def test_plain_assent_and_follow_lines_ask_to_go(self):
        lines = [
            "Yes.",
            "yes",
            "Okay, yes.",
            "Yes please.",
            "Yes, lead on.",
            "Let's go.",
            "Yes, let's go!",
            "Let us go now.",
            "We follow.",
            "We follow Kira",
            "Yes, we'll follow Kira.",
            "I want to go to the shrine",
            "Yes, I want to go to the shrine.",
            "We would like to head to Trader's Rest.",
            "I'd like to go to the shrine.",
        ]
        for speaker in self.SPEAKERS:
            for line in lines:
                with self.subTest(line=speaker + line):
                    arrived = self._decide(speaker + line, "You arrive at Trader's Rest.")
                    self.assertEqual(arrived["reconciliation"], "narrated_location_arrival_sync")
                    for narration in (
                        "Trader's Rest lies an hour to the east.",
                        "You arrive at the end of the road.",
                        "You reach the Waystation and see Trader's Rest beyond.",
                    ):
                        self.assertEqual(self._decide(speaker + line, narration)["inferred_actions"], [])

    def test_questions_refusals_and_other_assent_do_not_ask(self):
        lines = [
            "",
            "Yes?",
            "Shall we go?",
            "Can you take us?",
            "Let's go?",
            "Do I want to go to the shrine?",
            "I don't want to go",
            "I don\u2019t want to go to the shrine.",
            "I want to go to the shrine, but not yet.",
            "No.",
            "No, let's not.",
            "Yes, but not yet.",
            "Yes, I will take the key.",
            "Yes, the shrine is old.",
            "I want to leave the sword.",
            "I want to know about the shrine.",
        ]
        for speaker in self.SPEAKERS:
            for line in lines:
                with self.subTest(line=speaker + line):
                    decision = self._decide(speaker + line, "You arrive at Trader's Rest.")
                    self.assertEqual(decision["inferred_actions"], [])

    def test_the_well_turn_gets_nothing_from_any_guard(self):
        narration = "Far below the dry well you reach the Shrine's old stair."
        for speaker in self.SPEAKERS:
            line = speaker + "I check the dry well."
            travel = evaluate_travel_state_sync_decision(
                response_json={"narration": narration, "actions": []},
                is_travel_intent=classify_travel_intent(line, known_location_names=self.names),
                current_location_name="The Dry Well",
                current_location_id="HO01",
                user_utterance=line,
                known_location_names=self.names,
                known_locations=self.module_locations,
                adjacent_location_ids=["HO02"],
            )
            with self.subTest(line=line):
                self.assertTrue(travel["valid"])
                self.assertEqual(travel["inferred_actions"], [])
                self.assertEqual(self._decide(line, narration)["inferred_actions"], [])


class TestNamedDepartureArrival(unittest.TestCase):
    LOCATIONS = [
        {"id": "A01", "name": "Hilltop", "connectivity": ["A02", "A04", "A06"]},
        {"id": "A02", "name": "Stone Bridge", "connectivity": ["A01", "A03"]},
        {"id": "A03", "name": "Room 3: Archer's Keep", "connectivity": ["A02"]},
        {"id": "A04", "name": "Mill Yard", "connectivity": ["A01"]},
        {"id": "A05", "name": "Lost Shrine", "connectivity": []},
        {"id": "A06", "name": "Scout's Watch", "connectivity": ["A01"]},
    ]
    LINE = '[Rook]: Rook puts away the map and says, "I know the road." The party sets out for Archer\u2019s Keep.'
    STOP = "Mara drives the wagon up the lane to Archer's Keep gate and brings it to a stop in the courtyard."

    def _moves(self, narration, line=LINE, actions=()):
        decision = evaluate_narrated_location_arrival_decision(
            {"narration": narration, "actions": list(actions)}, line, "A01",
            module_locations=self.LOCATIONS,
        )
        return [
            a["parameters"]["currentLocationId"] for a in decision["inferred_actions"]
            if a["action"] == "updatePartyTracker"
        ]

    def test_named_setout_moves_on_direct_arrival_like_any_go_line(self):
        self.assertEqual(self._moves("You arrive at Archer's Keep."), ["A03"])
        self.assertEqual(self._moves(
            "You arrive at Archer's Keep.", "We move out making for Archer's Keep at once."
        ), ["A03"])
        self.assertEqual(self._moves(self.STOP), [])

    def test_named_setout_does_not_turn_mentions_or_detours_into_arrivals(self):
        for narration in (
            "Mara drives the wagon toward Archer's Keep gate and stops short.",
            "Archer's Keep gate is visible ahead; the wagon stops on the road.",
            "Mara talks about driving the wagon to Archer's Keep gate.",
            f'Mara says, "{self.STOP}"',
            f"\u2018{self.STOP}\u2019",
            f"Perhaps {self.STOP}",
            self.STOP.replace("drives", "never drives"),
            "You arrive at Archer's Keep or Stone Bridge.",
        ):
            with self.subTest(narration=narration):
                self.assertEqual(self._moves(narration), [])
        for line in (
            'Rook says, "The party sets out for Archer\'s Keep."',
            "The party does not set out for Archer's Keep.",
            "The party sets out for Archer's Keep or Mill Yard.",
            "The party sets out for Archer's Keep?",
        ):
            with self.subTest(line=line):
                self.assertEqual(self._moves(self.STOP, line), [])

    def test_go_line_then_named_setout_moves_on_any_arrival_wording(self):
        self.assertEqual(self._moves(
            "You arrive in the Scout's Watch courtyard as the lamps are lit.",
            "Let's go to Scout's Watch. We set out for Scout's Watch",
        ), ["A06"])
        self.assertEqual(self._moves(
            "You reach Scout's Watch.", "The party sets out for Scout's Watch."
        ), ["A06"])

    def test_explicit_location_actions_win_over_named_setout(self):
        for action in (
            {"action": "transitionLocation", "parameters": {"newLocation": "A02"}},
            {"action": "updatePartyTracker", "parameters": {"currentLocationId": "A02"}},
        ):
            with self.subTest(action=action):
                self.assertEqual(self._moves(self.STOP, actions=[action]), [])


class TestSceneLocationSyncSourceContract(unittest.TestCase):
    """Source-contract checks for validator wiring."""

    def test_main_wires_the_one_movement_rule(self):
        main_py = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "main.py",
        )
        with open(main_py, "r", encoding="utf-8") as handle:
            content = handle.read()

        self.assertIn("evaluate_narrated_location_arrival_decision", content)
        self.assertIn("prioritize_pre_encounter_location_actions", content)
        self.assertIn("STATE_SYNC: Narrated location arrival injected", content)


class TestPreEncounterLocationPrioritization(unittest.TestCase):
    """Behavior tests for ordering location anchors before encounter creation."""

    def setUp(self):
        self.module_locations = [
            {
                "id": "NIG02",
                "name": "Ruined Cathedral Main Hall",
                "area_id": "NIG001",
                "area_name": "Night of the Restless Dead",
                "connectivity": ["NIG08", "NIG01", "NIG03"],
                "transition_hints": [
                    {
                        "destinationId": "NIG03",
                        "match_any": ["crevice behind the altar", "catacombs below"],
                    }
                ],
            },
            {
                "id": "NIG03",
                "name": "Cathedral Storage",
                "area_id": "NIG001",
                "area_name": "Night of the Restless Dead",
                "connectivity": ["NIG02", "NIG04"],
            },
            {
                "id": "NIG08",
                "name": "Brother Lintar's Place",
                "area_id": "NIG001",
                "area_name": "Night of the Restless Dead",
                "connectivity": ["NIG01", "NIG02"],
            },
        ]

    def test_inferred_location_commit_moves_ahead_of_create_encounter(self):
        actions = [
            {
                "action": "createEncounter",
                "parameters": {"encounterSummary": "Cultists surge from the dark."},
            },
            {
                "action": "updatePartyTracker",
                "parameters": {
                    "currentLocationId": "NIG03",
                    "currentLocation": "Cathedral Storage",
                },
            },
        ]

        prioritized = prioritize_pre_encounter_location_actions(actions)

        self.assertEqual(prioritized[0].get("action"), "updatePartyTracker")
        self.assertEqual(prioritized[1].get("action"), "createEncounter")

    def test_unrelated_actions_keep_order_when_no_location_anchor_exists(self):
        actions = [
            {"action": "updateTime", "parameters": {"timeEstimate": 5}},
            {"action": "createEncounter", "parameters": {"encounterSummary": "Battle"}},
        ]

        prioritized = prioritize_pre_encounter_location_actions(actions)
        self.assertEqual(prioritized, actions)


if __name__ == "__main__":
    unittest.main()
