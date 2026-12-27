# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""A character keeps its character_id from creation through Save and Load."""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.memory.character_memory_identity import CharacterOwners
from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH, init_memory_db
from updates.save_game_manager import SaveGameManager
from utils.campaign_identity import CAMPAIGN_FILE, get_campaign_instance_id
from utils.file_operations import safe_read_json, safe_write_json

PCS = ["Ayla", "Borin", "Cass", "Dain"]
NPC = "Elen"


def _sheet(name: str) -> str:
    return f"characters/{name.lower()}.json"


class CharacterKeepsIdTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = os.getcwd()
        self.root = tempfile.mkdtemp(prefix="neq_keeps_id_")
        os.chdir(self.root)
        for folder in ("characters", "modules", "data"):
            os.makedirs(folder)
        init_memory_db(DEFAULT_MEMORY_DB_PATH)

    def tearDown(self) -> None:
        os.chdir(self.previous)
        shutil.rmtree(self.root, ignore_errors=True)

    def _create_party(self, pcs: list, npcs: list) -> list:
        with open("party_tracker.json", "w", encoding="utf-8") as handle:
            json.dump({
                "partyMembers": pcs, "partyNPCs": [{"name": name} for name in npcs],
                "worldConditions": {},
            }, handle)
        for name in pcs + npcs:
            self.assertTrue(safe_write_json(_sheet(name), {"name": name}))
        return pcs + npcs

    def _ids(self, names: list) -> dict:
        return {name: safe_read_json(_sheet(name)).get("character_id") for name in names}

    def _memory_entity(self, name: str, create: bool = False) -> str:
        with closing(sqlite3.connect(DEFAULT_MEMORY_DB_PATH)) as conn, conn:
            return CharacterOwners().resolve(conn, name, create=create)

    def _save(self) -> str:
        manager = SaveGameManager()
        ok, message = manager.create_save_game("keeps id", confirm_diary=False)
        self.assertTrue(ok, message)
        return manager.last_save_path

    def _load(self, save_path: str) -> None:
        metadata = safe_read_json(f"{save_path}/save_metadata.json")
        ok, message = SaveGameManager()._execute_restore_core(save_path, metadata)
        self.assertTrue(ok, message)
        self.assertNotIn("Failed to restore", message)

    def _strip_ids(self, save_path: str, names: list) -> None:
        """Make the save look like one written before sheets had IDs."""
        for name in names:
            path = f"{save_path}/{_sheet(name)}"
            data = safe_read_json(path)
            data.pop("character_id", None)
            self.assertTrue(safe_write_json(path, data))

    def _round_trip(self, pcs: list, npcs: list) -> None:
        names = self._create_party(pcs, npcs)
        ids = self._ids(names)
        self.assertEqual(len(set(filter(None, ids.values()))), len(names))
        save_path = self._save()
        for name in names:
            self.assertEqual(safe_read_json(f"{save_path}/{_sheet(name)}")["character_id"], ids[name])
        entities = {name: self._memory_entity(name, create=True) for name in names}
        save_path = self._save()
        self._load(save_path)
        self.assertEqual(self._ids(names), ids)
        for name in names:
            self.assertIsNotNone(entities[name])
            self.assertEqual(self._memory_entity(name), entities[name])

    def test_one_pc_keeps_id_and_memory(self) -> None:
        self._round_trip(PCS[:1], [])

    def test_four_pcs_and_npc_keep_ids_and_memory(self) -> None:
        self._round_trip(PCS, [NPC])

    def test_save_gives_an_id_to_a_sheet_that_has_none(self) -> None:
        self._create_party(PCS[:1], [])
        with open(_sheet(PCS[0]), "w", encoding="utf-8") as handle:
            json.dump({"name": PCS[0]}, handle)
        save_path = self._save()
        saved = safe_read_json(f"{save_path}/{_sheet(PCS[0])}")["character_id"]
        self.assertEqual(saved, self._ids(PCS[:1])[PCS[0]])
        self.assertTrue(safe_read_json(f"{save_path}/{CAMPAIGN_FILE}")["campaign_instance_id"])

    def test_old_save_keeps_running_id_and_memory(self) -> None:
        names = self._create_party(PCS, [NPC])
        ids = self._ids(names)
        entities = {name: self._memory_entity(name, create=True) for name in names}
        save_path = self._save()
        self._strip_ids(save_path, names)
        self._load(save_path)
        self.assertEqual(self._ids(names), ids)
        for name in names:
            self.assertEqual(self._memory_entity(name), entities[name])

    def test_old_save_without_campaign_record_keeps_running_id(self) -> None:
        names = self._create_party(PCS[:1], [])
        save_path = self._save()
        self._strip_ids(save_path, names)
        os.remove(f"{save_path}/{CAMPAIGN_FILE}")
        ids = self._ids(names)
        self._load(save_path)
        self.assertEqual(self._ids(names), ids)

    def test_other_campaign_id_is_not_transferred(self) -> None:
        names = self._create_party(PCS[:1], [])
        save_path = self._save()
        self._strip_ids(save_path, names)
        campaign = safe_read_json(CAMPAIGN_FILE)
        self.assertTrue(safe_write_json(CAMPAIGN_FILE, {**campaign, "campaign_instance_id": "other"}))
        self._load(save_path)
        self.assertNotEqual(get_campaign_instance_id(), "other")
        self.assertEqual(self._ids(names), {PCS[0]: None})

    def test_saved_id_and_other_name_are_left_alone(self) -> None:
        names = self._create_party(PCS[:2], [])
        save_path = self._save()
        saved = self._ids(names)
        self._strip_ids(save_path, names[1:])
        other = f"{save_path}/{_sheet(names[1])}"
        self.assertTrue(safe_write_json(other, {"name": "Someone Else"}))
        for name in names:
            os.remove(_sheet(name))
            self.assertTrue(safe_write_json(_sheet(name), {"name": name}))
        self._load(save_path)
        self.assertEqual(self._ids(names), {names[0]: saved[names[0]], names[1]: None})


if __name__ == "__main__":
    unittest.main()
