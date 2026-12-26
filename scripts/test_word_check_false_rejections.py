#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Word checks must not throw away good narration (live-session rejections)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.deterministic_mechanics_precheck import (
    has_explicit_bookkeeping_correction_claim,
    validate_deterministic_mechanics_precheck,
)
from utils.npc_arrival_validator import validate_npc_arrival_state_sync

PARTIES = {
    "one_pc": ["acheron"],
    "four_pc": ["acheron", "merisiel", "kira", "vitreol"],
}

# Real rejected narrations, cut to the sentences that tripped the checks.
NOT_MONEY = [
    'Vitreol steps forward. "Oi! Put it down, and I\'ll buy the next round. Deal?" '
    "The room watches the way a room watches a coin flip. Kira has not moved.",
    '"Fine. I\'ll put it down." He does. "Next round, then. And I want it known I lost '
    'it fair." The patron watches the party the way a man watches a coin he suspects.',
    "You deliver it to Cira: 'Why did the ferryman cross the river? Because you still "
    "hadn't paid him.' Cira shakes her head. 'A ferryman who does not get paid is "
    "liable to come back for his coin.'",
    "You hear silver bells in the lane.",
    "You find a silver bell on the sill.",
    "The room costs 2 silver a night.",
    "You promise you will pay 5 gp tomorrow.",
    "You owe the ferryman 3 silver.",
    "The smith offers to sell you a dagger for 2 gp.",
]

MONEY = [
    "You pay 5 gp.",
    "You hand over 3 silver to the innkeeper.",
    "Acheron receives a healing potion.",
    'Cira smiles. "Done." You pay 2 gp for the room.',
    "The smith hands you a dagger.",
]

NPCS = {
    "Elder Mirna Harrow",
    "Scout Elen",
    "Sergeant Mara Feld",
    "Cira the innkeeper",
    "Harrow's Hollow East Gate Guards",
    "Patched-Leather Town Guards",
    "Hooded Stranger",
    "Old Card Player",
}

NOT_ARRIVAL = [
    "Scout Elen came through here a fortnight ago. It comes out near the East Gate.",
    "Acheron steps out into the evening air of Harrow's Hollow.",
    "You step up to Harrow's Hollow General Store as the East Gate guards arrive.",
    '"Start with Elder Mirna Harrow, and Sergeant Feld for patrols." Cira steps back.',
    "Elen's trail enters the smugglers' passage.",
    "The hooded figure at the window has turned toward them, and the old card player "
    "stops whispering. Kira steps out from behind the card table.",
    "Mirna sets her pen down as a patron approaches.",
    "Fenwick steps closer. Harrow's Hollow has seen disappearances.",
    "Mind the step by their door. Elder Mirna keeps the ledger.",
]

ARRIVAL = [
    "Elder Mirna Harrow walks in.",
    "Mirna arrives.",
    "In walks Scout Elen. Then Elen enters the room.",
    "Sergeant Mara Feld, rain on her cloak, steps into the inn.",
]


def _tracker(party):
    return {"partyMembers": PARTIES[party], "partyNPCs": []}


def _arrival(narration, party):
    return validate_npc_arrival_state_sync(
        {"narration": narration, "actions": []}, _tracker(party), {"npcs": []}, NPCS
    )


class TestMoneyWords(unittest.TestCase):
    def test_coin_words_are_not_money_changes(self):
        for party in PARTIES:
            for narration in NOT_MONEY:
                with self.subTest(party=party, narration=narration):
                    valid, reason = validate_deterministic_mechanics_precheck(
                        {"narration": narration, "actions": []}, _tracker(party)
                    )
                    self.assertTrue(valid, reason)

    def test_own_money_or_goods_change_needs_an_action(self):
        for party in PARTIES:
            for narration in MONEY:
                with self.subTest(party=party, narration=narration):
                    valid, _ = validate_deterministic_mechanics_precheck(
                        {"narration": narration, "actions": []}, _tracker(party)
                    )
                    self.assertFalse(valid)

    def test_party_member_name_is_a_subject(self):
        response = {"narration": "Vitreol hands over 3 silver.", "actions": []}
        for names, expected in ((PARTIES["four_pc"], True), (PARTIES["one_pc"], False)):
            self.assertEqual(
                has_explicit_bookkeeping_correction_claim(response, party_member_names=names),
                expected,
            )

    def test_matching_action_satisfies_the_check(self):
        response = {
            "narration": "Kira receives a healing potion.",
            "actions": [{
                "action": "updateCharacterInfo",
                "parameters": {"characterName": "kira", "ops": [{"op": "inventory_add"}]},
            }],
        }
        valid, reason = validate_deterministic_mechanics_precheck(response, _tracker("four_pc"))
        self.assertTrue(valid, reason)


class TestArrivalWords(unittest.TestCase):
    def test_mentions_and_place_names_are_not_arrivals(self):
        for party in PARTIES:
            for narration in NOT_ARRIVAL:
                with self.subTest(party=party, narration=narration):
                    valid, reason = _arrival(narration, party)
                    self.assertTrue(valid, reason)

    def test_named_person_arriving_is_rejected(self):
        for party in PARTIES:
            for narration in ARRIVAL:
                with self.subTest(party=party, narration=narration):
                    self.assertFalse(_arrival(narration, party)[0])

    def test_only_the_arriving_npc_is_reported(self):
        valid, reason = _arrival("Mirna arrives. Cira wipes the bar.", "four_pc")
        self.assertFalse(valid)
        self.assertIn("Elder Mirna Harrow", reason)
        self.assertNotIn("Cira", reason)


if __name__ == "__main__":
    unittest.main()
