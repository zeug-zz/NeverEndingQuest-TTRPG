# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.
"""A party that has left the fight may exit with enemies still alive."""

import unittest

from utils.combat_phase_integrity_precheck import validate_combat_phase_integrity_precheck

NAMES = ("Ash", "Birch", "Cedar", "Dell")


def _encounter(size, **first):
    party = [{"name": n, "type": "player", "status": "alive", "currentHitPoints": 10}
             for n in NAMES[:size]]
    party[0].update(first)
    wolf = {"name": "Wolf", "type": "enemy", "status": "alive", "currentHitPoints": 4}
    return {"creatures": party + [wolf]}


def _reply(reason, *extra):
    return {"actions": list(extra) + [{"action": "exit", "parameters": {"reason": reason}}]}


class PartyLeftExitTest(unittest.TestCase):
    def _accepted(self, reply, encounter):
        return validate_combat_phase_integrity_precheck(reply, encounter)[0]

    def test_party_left_with_living_enemy_is_accepted(self):
        for size in (1, 4):
            self.assertTrue(self._accepted(_reply("party_left"), _encounter(size)))

    def test_other_exit_with_living_enemy_is_still_refused(self):
        for size in (1, 4):
            self.assertFalse(self._accepted(_reply("All enemies defeated"), _encounter(size)))

    def test_down_member_has_not_left(self):
        for size in (1, 4):
            for status in ("alive", "unconscious"):
                down = _encounter(size, currentHitPoints=0, status=status)
                self.assertFalse(self._accepted(_reply("party_left"), down))

    def test_member_downed_in_the_same_reply_has_not_left(self):
        blow = {"action": "updateCharacterInfo", "parameters": {
            "characterName": "Ash", "ops": [{"op": "hp_delta", "delta": -10}]}}
        for size in (1, 4):
            self.assertFalse(self._accepted(_reply("party_left", blow), _encounter(size)))

    def test_dead_member_does_not_hold_the_others(self):
        dead = _encounter(4, currentHitPoints=0, status="dead")
        self.assertTrue(self._accepted(_reply("party_left"), dead))


if __name__ == "__main__":
    unittest.main()
