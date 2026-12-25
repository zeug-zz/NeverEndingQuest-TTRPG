# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Outbound combat messages: active PC sheet, spoken reactions, people block."""

import copy
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.combat import request_context
from core.combat.multi_pc.manager import MultiPCCombatManager
from core.combat.prompts import (
    CombatContextDependencies,
    assemble_combat_context,
    enhance_combat_input_with_inventory,
)
from core.combat.turn import (
    CombatNormalTurnDependencies,
    CombatNormalTurnInputs,
    CombatRetryInputs,
    prepare_combat_normal_turn,
    run_combat_provider_retry_stage,
)
from utils.encoding_utils import safe_json_load
from updates.update_encounter import _normalize_enemy_defeat_states
from utils.xp import is_defeated

PARTY = ["Acheron", "Merisiel", "Kira", "Vitreol"]
HEARD = "=== WHAT THE PEOPLE HERE HAVE HEARD ===\nBram heard: the gate is open."


def _sheet(name):
    tag = name.upper()
    return {
        "name": name, "hitPoints": 9, "maxHitPoints": 12, "armorClass": 15,
        "status": "alive", "condition": "none", "condition_affected": ["prone"],
        "abilities": {"strength": 14},
        "skills": ["%s_SKILL" % tag],
        "classFeatures": [{"name": "%s_FEATURE" % tag}],
        "equipment": [{"item_name": "%s_ITEM" % tag, "quantity": 2}],
        "ammunition": [{"name": "%s_ARROWS" % tag, "quantity": 7}],
        "attacksAndSpellcasting": [{"name": "%s_BLADE" % tag, "damageDice": "1d8"}],
        "spellcasting": {
            "ability": "wisdom",
            "spells": {"level1": ["%s_SPELL" % tag]},
            "spellSlots": {"level1": {"current": 1, "max": 3}},
        },
    }


def _encounter(names):
    creatures = [
        {"type": "player", "name": name, "currentHitPoints": 9, "status": "alive"}
        for name in names
    ]
    creatures.append({"type": "enemy", "name": "Bandit", "currentHitPoints": 7,
                      "maxHitPoints": 7, "status": "alive"})
    return {"encounterId": "E1", "combat_round": 1, "creatures": creatures,
            "preroll_cache": {"round": 1, "rolls": "DICE", "preroll_id": "1-1"}}


class _Case(unittest.TestCase):
    def setUp(self):
        scratch = REPO_ROOT / "tmp"
        scratch.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(fixture.cleanup)
        previous = os.getcwd()
        os.chdir(fixture.name)
        self.addCleanup(os.chdir, previous)
        os.mkdir("characters")
        for name in PARTY:
            with open("characters/%s.json" % name.lower(), "w", encoding="utf-8") as handle:
                json.dump(_sheet(name), handle)
        Path("party_tracker.json").write_text("{}", encoding="utf-8")
        heard = mock.patch("core.memory.narrator_continuity.build_people_heard_block",
                           return_value=HEARD)
        heard.start()
        self.addCleanup(heard.stop)

    def manager(self, names, active):
        manager = MultiPCCombatManager()
        manager.initialize_from_party({"partyMembers": names})
        manager.initialize_turn_queue(_encounter(names))
        manager.set_current_pc(active)
        return manager

    def normal_turn_history(self, names, active, line, encounter, manager):
        """Run the real turn preparation; the LAST PC is the loaded player_info."""
        tracker = {"partyMembers": names, "active_character": active,
                   "partyNPCs": [], "worldConditions": {}}
        context = CombatContextDependencies(
            normalize_character_name=str.lower,
            safe_json_load=safe_json_load,
            load_npc_with_fuzzy_match=lambda *_a: (None, None),
            collect_authoritative_combat_roster=lambda data, **_k: [
                {"name": c["name"], "type": c["type"]} for c in data["creatures"]
            ],
            generate_prerolls=lambda *_a, **_k: "DICE",
            save_json_file=lambda *_a: None,
            module_path_manager_factory=lambda *_a: None,
            file_exists=os.path.exists,
            logger_debug=lambda *_a, **_k: None,
            logger_error=lambda *_a, **_k: None,
            emit=lambda *_a: None,
            random_int=lambda *_a: 1,
            fallback_initiative_tracker=lambda *_a: "[>] turn",
        )
        noop = lambda *_a, **_k: None
        dependencies = CombatNormalTurnDependencies(
            input_phase_gate=lambda text, **_k: SimpleNamespace(
                pc_phase_started=False, clean_input=text, input_actor_name=None,
                control_action=None, raw_input=text),
            phase_gate_io_factory=noop,
            initiative_gate=noop,
            fast_command_stage=lambda **k: SimpleNamespace(
                user_input_text=k["user_input_text"], control_action=None),
            fast_command_io_factory=noop,
            deterministic_command_stage=lambda **_k: SimpleNamespace(
                control_action=None, status=None),
            deterministic_command_io_factory=noop,
            character_stat_command=noop,
            character_stat_io_factory=noop,
            normalize_character_name=str.lower,
            safe_json_load=safe_json_load,
            pc_action_enabled=False,
            perf_counter=lambda: 0.0,
            trace_decision=noop,
            enhance_inventory_context=enhance_combat_input_with_inventory,
            enhance_player_input_with_inventory=lambda text, data, *_a, **_k:
                "%s [carried: %s]" % (text, data["equipment"][0]["item_name"]),
            assemble_context=lambda inputs: assemble_combat_context(inputs, context),
            clean_old_dm_notes=lambda history: history,
            clean_combat_state_blocks=lambda history: history,
            save_json=noop,
            debug=noop,
            emit=noop,
            flush=noop,
        )
        last = _sheet(names[-1])
        iteration = SimpleNamespace(
            session=SimpleNamespace(active_pc=active, set_phase=noop, bind_history=noop),
            encounter_data=encounter, multi_pc_manager=manager,
            party_tracker_data=tracker,
            conversation_history=[
                {"role": "system", "content": "RULES"},
                {"role": "system", "content": manager.format_multi_pc_head_context()},
            ],
            user_input_text=line, player_name_display=last["name"], player_info=last,
            player_file=None, fresh_player_data=last, current_hp=9, max_hp=12,
            path_manager=SimpleNamespace(
                get_character_path=lambda name: "characters/%s.json" % name),
            npc_templates={},
        )
        result = prepare_combat_normal_turn(
            CombatNormalTurnInputs(iteration, "E1", "unused", "unused", {}), dependencies)
        self.assertEqual(result.control_action, "proceed")
        return result.conversation_history, tracker

    def outbound(self, names, active, line, encounter=None, manager=None):
        """Run the real normal turn and capture what reaches the model."""
        import core.combat.combat_manager as combat_manager

        encounter = encounter or _encounter(names)
        manager = manager or self.manager(names, active)
        history, tracker = self.normal_turn_history(names, active, line, encounter, manager)
        sent = []
        dependencies = replace(
            combat_manager._build_combat_retry_dependencies(),
            llm_call=lambda _task, messages, **_kwargs: sent.append(messages)
            or '{"narration":"Bandit hesitates.","actions":[]}',
            receipt_observer_factory=lambda **_kwargs: None,
            use_gpt5_models=False,
            get_temperature=lambda *_a, **_k: 0.1,
            trace_stage=lambda *_a, **_k: None,
            emit=lambda *_a, **_k: None,
            debug=lambda *_a, **_k: None,
            check_multiple_update_encounter=lambda _actions: False,
            validate_combatant_integrity=lambda *_a, **_k: True,
            validate_combat_response=lambda *_a, **_k: True,
            update_status=lambda *_a, **_k: None,
            debug_dumps_enabled=lambda: False,
        )
        persisted = copy.deepcopy(history)
        run_combat_provider_retry_stage(
            CombatRetryInputs(
                conversation_history=history,
                initial_conversation_length=len(history),
                encounter_data=encounter,
                party_tracker_data=tracker,
                multi_pc_manager=manager,
                user_input_text=line,
                max_retries=1,
            ),
            dependencies,
        )
        self.assertEqual(history, persisted, "outbound context must not be persisted")
        self.assertEqual(len(sent), 1)
        return sent[0]


class OutboundSheetTests(_Case):
    def assert_only_sheet(self, names, active):
        text = "\n".join(m["content"] for m in self.outbound(names, active, "I attack."))
        for suffix in ("SKILL", "FEATURE", "ITEM", "ARROWS", "BLADE", "SPELL"):
            for name in PARTY:
                found = ("%s%s" % (name, suffix)).lower() in text.lower().replace("_", "")
                self.assertEqual(found, name == active, "%s %s for %s" % (name, suffix, active))
        self.assertIn("Spell Slots: L1:1/3", text)
        self.assertIn("conditions: prone", text)
        for name in names:
            if name != active:
                self.assertIn("%s: HP 9/12, AC 15, alive, conditions: prone" % name, text)

    def test_one_pc_gets_own_sheet(self):
        self.assert_only_sheet(["Acheron"], "Acheron")

    def test_each_of_four_gets_own_sheet_in_turn(self):
        for active in PARTY:
            with self.subTest(active=active):
                self.assert_only_sheet(PARTY, active)

    def test_sheet_is_read_fresh_and_never_written(self):
        sheet = _sheet("Acheron")
        sheet["hitPoints"] = 3
        path = Path("characters/acheron.json")
        path.write_text(json.dumps(sheet), encoding="utf-8")
        before = path.read_bytes()
        text = "\n".join(m["content"] for m in self.outbound(["Acheron"], "Acheron", "I look."))
        self.assertIn("HP 3/12", text)
        self.assertEqual(path.read_bytes(), before)

    def test_unreadable_sheet_is_said_not_hidden(self):
        manager = self.manager(["Acheron"], "Acheron")
        os.remove("characters/acheron.json")
        messages = request_context.with_combat_context(
            [], encounter_data=_encounter(["Acheron"]),
            party_tracker_data={}, multi_pc_manager=manager)
        text = messages[0]["content"]
        self.assertIn("Acheron: sheet unavailable", text)


class PeopleTests(_Case):
    def test_heard_block_and_instructions_reach_the_model(self):
        for names in (["Acheron"], PARTY):
            with self.subTest(party=len(names)):
                messages = self.outbound(names, "Acheron", "Yield and you live!")
                text = "\n".join(m["content"] for m in messages)
                self.assertIn(HEARD, text)
                self.assertIn("mindless creatures do not", text)
                self.assertIn('status "defeated"', text)
                self.assertIn("never a guaranteed success", text)
                self.assertIn("Yield and you live!", messages[-1]["content"])

    def test_shouted_offer_changes_no_state(self):
        for names in (["Acheron"], PARTY):
            with self.subTest(party=len(names)):
                encounter = _encounter(names)
                before = copy.deepcopy(encounter)
                manager = self.manager(names, "Acheron")
                turns = copy.deepcopy(manager._turns.turn_queue)
                self.assertTrue(turns)
                phase = manager.combat_phase
                self.outbound(names, "Acheron", "Drop it and walk away!", encounter, manager)
                self.assertEqual(encounter, before)
                self.assertEqual(manager._turns.turn_queue, turns)
                self.assertEqual(manager.combat_phase, phase)
                self.assertEqual(manager.current_pc_name, "Acheron")
                self.assertEqual(json.loads(Path("characters/acheron.json").read_text()),
                                 _sheet("Acheron"))


class SpokenReactionPromptTests(_Case):
    def test_pc_phase_allows_words_and_forbids_acting(self):
        for names in (["Acheron"], PARTY):
            with self.subTest(party=len(names)):
                prompt = self.manager(names, "Acheron").get_required_response_prompt()
                self.assertIn("may answer in words or react in one sentence", prompt)
                self.assertIn(
                    "NO movement, attack, damage, spell or state change for anyone but Acheron",
                    prompt,
                )
                self.assertIn("FORBIDDEN ACTORS (MAY NOT ACT)", prompt)
                self.assertIn("act or speak for other PCs", prompt)
                self.assertNotIn("FLAVOR TEXT", prompt)


class YieldedStatusTests(unittest.TestCase):
    def test_existing_rules_accept_defeated_with_hit_points(self):
        original = {"creatures": [{"type": "enemy", "name": "Bandit",
                                   "currentHitPoints": 7, "status": "alive"}]}
        updated = copy.deepcopy(original)
        updated["creatures"][0]["status"] = "defeated"
        _normalize_enemy_defeat_states(updated, original)
        self.assertEqual(updated["creatures"][0]["status"], "defeated")
        self.assertEqual(updated["creatures"][0]["currentHitPoints"], 7)
        self.assertTrue(is_defeated(updated["creatures"][0]["status"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
