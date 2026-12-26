# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Players must not read the [ALREADY_APPLIED] marker in combat output.

The marker stays in the stored log line and in conversation history; only the
text emitted to the player is cleaned. Covers a one-PC and a four-PC party.

Usage:
    PYTHONPATH=. python -m unittest scripts.test_combat_display_tag
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.combat.commands import FastCommandIO, run_fast_commands_stage
from core.combat.display_tags import strip_already_applied_for_display
from core.combat.multi_pc.manager import MultiPCCombatManager
from core.combat.multi_pc.state import PCStatus

MARKER = "[ALREADY_APPLIED]"
ONE_PC = ["Acheron"]
FOUR_PCS = ["Acheron", "Merisiel", "Kira", "Vitreol"]
HIT_LINE = "[skipTTS][prefill:/dmg ] Dungeon Master: Hit! (Rolled 18 vs AC 15). Roll damage."
MISS_LINE = "[skipTTS]Dungeon Master: Miss. (Rolled 9 vs AC 15). Attack result committed."


class StripAlreadyAppliedForDisplayTests(unittest.TestCase):
    def test_prefill_hit_loses_only_the_marker(self):
        raw = "[skipTTS][ALREADY_APPLIED][prefill:/dmg ] Dungeon Master: Hit! (Rolled 18 vs AC 15). Roll damage."
        self.assertEqual(strip_already_applied_for_display(raw), HIT_LINE)

    def test_marker_and_following_spaces_are_removed(self):
        raw = "[skipTTS][ALREADY_APPLIED] Dungeon Master: Miss. (Rolled 9 vs AC 15). Attack result committed."
        self.assertEqual(strip_already_applied_for_display(raw), MISS_LINE)

    def test_text_without_marker_is_unchanged(self):
        raw = "[skipTTS] Dungeon Master: Healing applied.  Keep  spacing."
        self.assertEqual(strip_already_applied_for_display(raw), raw)


class CombatOutputDisplayTests(unittest.TestCase):
    def _attack(self, pc_names, attack_line, history):
        manager = MultiPCCombatManager()
        party = {"partyMembers": list(pc_names), "active_character": "Acheron"}
        manager.initialize_from_party(party)
        manager._state.current_pc_name = "Acheron"
        for name in pc_names:
            pc = manager._state.pc_states[name]
            pc.initiative_modifier = 2
            pc.current_hp = 20
            pc.max_hp = 20
            pc.status = PCStatus.READY
        encounter = {
            "id": "DISPLAY-1",
            "creatures": [{
                "name": "Goblin",
                "type": "enemy",
                "initiative": 12,
                "armorClass": 15,
                "currentHitPoints": 12,
                "maxHitPoints": 12,
                "status": "alive",
            }],
        }
        manager.initialize_turn_queue(encounter)
        emitted = []
        io = FastCommandIO(
            emit=emitted.append,
            flush=lambda: None,
            debug=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            save_json=lambda path, data: None,
            persist_encounter=lambda encounter_id, data: True,
        )
        run_fast_commands_stage(
            cmd="/att",
            clean_input=attack_line,
            user_input_text=attack_line,
            input_actor_name="Acheron",
            multi_pc_manager=manager,
            encounter_data=encounter,
            encounter_id="DISPLAY-1",
            party_tracker_data=party,
            conversation_history=history,
            conversation_history_file="unused_display_history.json",
            io=io,
        )
        return emitted

    def test_hit_line_shown_to_player_has_no_marker(self):
        for pc_names in (ONE_PC, FOUR_PCS):
            with self.subTest(party_size=len(pc_names)):
                history = []
                emitted = self._attack(pc_names, "/att Goblin 18", history)
                self.assertEqual(emitted, [HIT_LINE])
                self.assertNotIn(MARKER, "".join(emitted))

    def test_miss_line_shown_to_player_has_no_marker_but_history_keeps_it(self):
        for pc_names in (ONE_PC, FOUR_PCS):
            with self.subTest(party_size=len(pc_names)):
                history = []
                emitted = self._attack(pc_names, "/att Goblin 9", history)
                self.assertEqual(emitted[0], MISS_LINE)
                self.assertFalse(any(MARKER in line for line in emitted))
                self.assertEqual(len(history), 1)
                self.assertTrue(history[0]["content"].startswith(f"{MARKER} [System: Acheron attacked Goblin"))


if __name__ == "__main__":
    unittest.main()
