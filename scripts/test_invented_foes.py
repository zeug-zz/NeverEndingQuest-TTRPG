# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests for combat-only stand-ins and the failure handoff."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.core_chat_test_safety import TMP_ROOT
from scripts.test_encounter_npc_sheet import _action_handler, _sheet, combat_builder
from utils import module_monster_authority as authority


def _write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _block(name, cr=0.25, hp=11):
    return {"name": name, "size": "Medium", "alignment": "Unaligned",
            "armorClass": 13, "hitPoints": hp, "challengeRating": cr}


class InventedFoesTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(scratch.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(scratch.name)
        Path("characters").mkdir()
        Path("tmp").mkdir()
        self.enterContext(patch.object(tempfile, "tempdir", "tmp"))
        self.runner = self.enterContext(patch.object(
            subprocess, "run", side_effect=AssertionError("Unexpected subprocess")))
        self.enterContext(redirect_stdout(io.StringIO()))
        self._party(1)

    def _party(self, count, level=1):
        names = [f"PC {i}" for i in range(count)]
        for name in names:
            _sheet(name, role="player")
            path = Path(f"characters/{combat_builder.format_type_name(name)}.json")
            _write(path, dict(json.loads(path.read_text(encoding="utf-8")), level=level))
        tracker = {"module": "Here", "partyMembers": names, "active_character": names[0],
                   "worldConditions": {"currentLocationId": "RO01"}}
        _write("party_tracker.json", tracker)
        return tracker

    def test_dog_variants_keep_names_and_duplicates_without_generation(self):
        _write("modules/Elsewhere/monsters/wolf.json", _block("Wolf"))
        self.assertFalse(authority.resolve_authorized_monster_reference("Here", "Dog")["authorized"])
        party = self._party(4)
        encounter = combat_builder.generate_encounter(
            {"player": party["active_character"], "npcs": [], "monsters": ["Dog", "Dog", "Wild Dogs"]})
        enemies = [creature for creature in encounter["creatures"] if creature["type"] == "enemy"]
        self.assertEqual(
            [(c["name"], c["monsterType"], c["maxHitPoints"]) for c in enemies],
            [("Dog", "wolf", 11), ("Dog_2", "wolf", 11), ("Wild Dogs", "wolf", 11)],
        )
        self.runner.assert_not_called()

    def test_local_block_wins_and_dry_run_does_not_copy(self):
        local_path = Path("modules/Here/monsters/wolf.json")
        remote_path = Path("modules/Elsewhere/monsters/wolf.json")
        _write(remote_path, _block("Wolf", hp=15))
        result = authority.materialize_authorized_monster_file(
            "Here", "Dog", "", stand_in=True, dry_run=True)
        self.assertEqual(result["source"], "reuse")
        self.assertFalse(local_path.exists())
        _write(local_path, _block("Wolf", hp=19))
        result = combat_builder.load_or_create_monster("Dog")
        self.assertEqual(result["monster_data"]["hitPoints"], 19)
        self.runner.assert_not_called()

    def test_low_level_parties_skip_strong_and_leader_blocks(self):
        _write("modules/Early/monsters/jackal.json", _block("Jackal", cr=2))
        _write("modules/Early/monsters/mastiff.json", _block("Mastiff Captain"))
        _write("modules/Early/monsters/wolf.json", {"name": "Incomplete Wolf"})
        _write("modules/Later/monsters/wolf.json", _block("Wolf"))
        _write("modules/Here/monsters/bandit_captain.json", _block("Bandit Captain"))
        _write("modules/Here/monsters/bandit.json", _block("Bandit"))
        for count in (1, 4):
            with self.subTest(count=count):
                self._party(count)
                for label, slug in (("Dog", "wolf"), ("Dog Captain", "wolf"),
                                    ("Wild Bandit Captain", "bandit")):
                    result = authority.resolve_authorized_monster_reference("Here", label, stand_in=True)
                    self.assertEqual(result["canonical_slug"], slug)
                self.assertEqual(combat_builder.load_or_create_monster("Dog")["monster_data"]["hitPoints"], 11)

    def test_ambiguous_authored_candidates_use_nearest(self):
        for name in ("Bandit", "Wolf"):
            _write(f"modules/Here/monsters/{name.lower()}.json", _block(name))
        self.assertFalse(authority.resolve_authorized_monster_reference(
            "Here", "Bandit Wolf")["authorized"])
        result = authority.resolve_authorized_monster_reference("Here", "Bandit Wolf", stand_in=True)
        self.assertEqual(result["canonical_slug"], "bandit")

    def test_authored_variants_are_not_replaced_even_above_party_cr_or_without_stats(self):
        _write("modules/Here/monsters/corrupted_owlbear.json", _block("Corrupted Owlbear", cr=3))
        _write("modules/Here/monsters_seed.json", {"monsters": ["Moon Boar"]})
        for count in (1, 4):
            self._party(count)
            for label, slug in (("Wild Corrupted Owlbear", "corrupted_owlbear"),
                                ("Wild Moon Boar", "moon_boar")):
                with self.subTest(count=count, label=label):
                    legacy = authority.resolve_authorized_monster_reference("Here", label)
                    self.assertEqual((legacy["resolution_mode"], legacy["canonical_slug"]),
                                     ("subset_unique", slug))
                    self.assertEqual(authority.resolve_authorized_monster_reference(
                        "Here", label, stand_in=True), legacy)

    def test_bestiary_same_family_keeps_the_legacy_level_gate(self):
        _write("data/bestiary/monster_compendium.json",
               {"monsters": [_block("Bandit"), _block("Bandit Captain", cr=2)]})
        for count in (1, 4):
            for level, slug in ((1, "bandit"), (3, "bandit_captain")):
                with self.subTest(count=count, level=level):
                    self._party(count, level)
                    legacy = authority.resolve_authorized_monster_reference("Here", "Bandit Leader")
                    self.assertEqual((legacy["resolution_mode"], legacy["canonical_slug"]),
                                     ("same_family", slug))
                    self.assertEqual(authority.resolve_authorized_monster_reference(
                        "Here", "Bandit Leader", stand_in=True), legacy)

    def test_authored_npc_uses_role_or_commoner(self):
        _write("modules/Here/module_context.json",
               {"npcs": [{"name": "Scout Fen"}, {"name": "Mara"}]})
        _write("modules/Elsewhere/monsters/scout.json", _block("Scout"))
        _write("modules/Here/monsters/commoner.json", _block("Commoner", cr=0))
        for name, slug in (("Scout Fen", "scout"), ("Mara", "commoner")):
            result = combat_builder.load_or_create_monster(name)
            self.assertEqual((result["display_name"], result["canonical_monster_type"]), (name, slug))
        self.runner.assert_not_called()

    def test_no_fit_uses_existing_generation_path(self):
        _write("modules/Elsewhere/monsters/glimmerbug.json", _block("Glimmerbug", cr=4))

        def generate(args, **kwargs):
            self.assertTrue(args[1].endswith("monster_builder.py"))
            self.assertEqual(args[2:5], ["Glimmerbug", "--module", "Here"])
            _write("modules/Here/monsters/glimmerbug.json", _block("Glimmerbug"))
            return subprocess.CompletedProcess(args, 0, "", "")

        self.runner.side_effect = generate
        result = combat_builder.load_or_create_monster("Glimmerbug")
        self.assertEqual(result["display_name"], "Glimmerbug")
        self.runner.assert_called_once()

    def test_failed_builder_requests_one_note_then_returns_error(self):
        handler = _action_handler()
        tracker = self._party(4)
        note = ("[SYSTEM] No fight could be set up. Your narration was already shown; "
                "do not repeat it. Tell what happens next without a fight, and do not send "
                "createEncounter for this.")
        for fault in (None, subprocess.CalledProcessError(1, "combat_builder.py"),
                      RuntimeError("Builder crashed")):
            with self.subTest(fault=fault), patch.object(
                handler, "_is_tabletop_ownership_guard_active", return_value=False
            ):
                self.runner.side_effect = fault
                self.runner.return_value = subprocess.CompletedProcess([], 1, "", "Builder failed")

                def act(history):
                    action = {"action": "createEncounter", "parameters": {
                        "player": tracker["active_character"], "npcs": [], "monsters": ["Dog"]}}
                    return handler.process_action(action, tracker, {}, history)

                history = [{"role": "user", "content": "What was that?"}]
                first = act(history)
                self.assertEqual(first["status"], "needs_response")
                self.assertEqual(first["response_data"]["note_after_reply"], note)
                second = act(history + [{"role": "system", "content": note}])
                self.assertEqual(second["status"], "error")
                self.assertNotIn("response_data", second)
