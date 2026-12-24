# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free Narrator P1 regressions against disposable state."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from core.memory import memory_db
from core.memory import party_transition_memory as transitions
from core.memory.memory_ingest import backfill_memory_db_from_histories
from core.memory.memory_portability import export_memory_db_package, import_memory_db_package
from utils import pc_manager
from utils.file_operations import safe_read_json, safe_write_json


@contextmanager
def isolated_campaign():
    root = Path.cwd()
    with tempfile.TemporaryDirectory(dir="tmp", prefix="narrator_p1_") as sandbox:
        try:
            os.chdir(sandbox)
            Path("characters").mkdir()
            Path("modules").mkdir()
            yield
        finally:
            os.chdir(root)


class TestNarratorIdentity(unittest.TestCase):
    def test_backfill_links_only_unique_legacy_owner_and_preserves_history(self):
        with isolated_campaign():
            self._legacy_db()
            self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "test"}))
            self.assertTrue(safe_write_json("characters/legacy.json", {"name": "Legacy"}))
            companion = Path("data/companion_memories/memories_compressed.json")
            companion.parent.mkdir(parents=True)
            self.assertTrue(safe_write_json(companion, {
                "legacy": {"summary": "Prior relationship"},
            }))
            companion_before = companion.read_bytes()
            for filename in ("twin", "other_twin"):
                self.assertTrue(safe_write_json(f"characters/{filename}.json", {"name": "Twin"}))
            with closing(sqlite3.connect("legacy.db")) as conn, conn:
                conn.executemany(
                    "INSERT INTO entities VALUES (?,?,'character',0,'t','t',NULL)",
                    [("twin", "Twin"), ("missing", "Missing")],
                )
                role_before = conn.execute("SELECT * FROM entity_roles").fetchall()
                links_before = conn.execute("SELECT * FROM memory_links").fetchall()
                conn.execute(
                    "INSERT INTO entity_aliases (entity_id, alias_name, created_at)"
                    " VALUES ('legacy', 'Old nickname', 't')"
                )
                aliases_before = conn.execute("SELECT * FROM entity_aliases").fetchall()

            for linked in (1, 0):
                result = backfill_memory_db_from_histories("legacy.db", sources=["journal"])
                self.assertEqual(result["status"], "success", result)
                self.assertEqual(result["identity_linking"], {
                    "linked": linked, "unresolved": {"twin": "ambiguous_owner", "missing": "missing_owner"},
                })
                with closing(sqlite3.connect("legacy.db")) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT entity_id, owner_scope, opaque_id FROM entities ORDER BY entity_id"
                    ).fetchall(), [
                        ("legacy", "test", safe_read_json("characters/legacy.json")["character_id"]),
                        ("missing", None, None), ("twin", None, None),
                    ])
                    self.assertEqual(conn.execute("SELECT * FROM entity_roles").fetchall(), role_before)
                    self.assertEqual(conn.execute("SELECT * FROM memory_links").fetchall(), links_before)
                    self.assertEqual(conn.execute("SELECT * FROM entity_aliases").fetchall(), aliases_before)
                self.assertEqual(companion.read_bytes(), companion_before)
            self.assertNotIn("character_id", safe_read_json("characters/twin.json"))
            with patch.object(transitions, "DEFAULT_MEMORY_DB_PATH", "legacy.db"):
                result = transitions.record_pc_return("Twin", {"partyMembers": ["Twin"]})
                self.assertEqual(result["status"], "error")
                self.assertIsNone(result["event_id"])
                self.assertIsNone(transitions.build_return_memory_pack("Twin", {})["entity_id"])

    def test_rename_role_return_and_name_reuse_for_one_and_four_pc_parties(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                db_path = "memory.db"
                self.assertTrue(memory_db.init_memory_db(db_path))
                self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "test"}))
                old_path = Path("characters/testcharacter.json")
                renamed = Path("characters/renamed.json")
                self.assertTrue(safe_write_json(old_path, {"name": "TestCharacter", "character_id": "old-id"}))
                allies = [f"Ally{n}" for n in range(count - 1)]
                for name in allies:
                    self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", {"name": name}))
                tracker = {"partyMembers": ["TestCharacter", *allies]}
                self.assertIsNotNone(pc_manager.replace_party_tracker_data(tracker))
                self.assertTrue(safe_write_json("journal.json", [{
                    "timestamp": "2026-01-01T00:00:00Z", "content": "TestCharacter made a promise.",
                }]))
                first = backfill_memory_db_from_histories(db_path, sources=["journal"])
                self.assertEqual(first["status"], "success", first)
                self.assertEqual(first["links_created"], 1)
                with patch.object(transitions, "DEFAULT_MEMORY_DB_PATH", db_path):
                    retired = transitions.record_pc_retirement("TestCharacter", tracker)
                    self.assertEqual(retired["status"], "success", retired)
                    self.assertEqual(retired["entity_id"], "testcharacter")
                    self.assertEqual(retired["links_created"], count)

                    old_path.rename(renamed)
                    self.assertTrue(safe_write_json(renamed, {"name": "Renamed", "type": "npc"}))
                    self.assertIsNotNone(pc_manager.replace_party_tracker_data({
                        "partyMembers": allies, "partyNPCs": [{"name": "Renamed"}],
                    }))
                    self.assertEqual(backfill_memory_db_from_histories(
                        db_path, sources=["journal"],
                    )["status"], "success")

                    self.assertTrue(safe_write_json(old_path, {"name": "TestCharacter", "character_id": "new-id"}))
                    self.assertTrue(safe_write_json(renamed, {"name": "Renamed", "type": "player"}))
                    next_tracker = {"partyMembers": ["Renamed", *allies]}
                    self.assertIsNotNone(pc_manager.replace_party_tracker_data(next_tracker))
                    returned = transitions.record_pc_return("Renamed", next_tracker)
                    self.assertEqual(returned["entity_id"], retired["entity_id"], returned)
                    pack = transitions.build_return_memory_pack("Renamed", next_tracker)
                    self.assertIn(retired["event_id"], {row["event_id"] for row in pack["transition_memories"]})
                    self.assertIsNotNone(pc_manager.replace_party_tracker_data({
                        "partyMembers": ["Renamed", "TestCharacter", *allies],
                    }))
                    self.assertEqual(backfill_memory_db_from_histories(
                        db_path, sources=["journal"],
                    )["status"], "success")

                with closing(sqlite3.connect(db_path)) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT opaque_id, is_retired FROM entities WHERE entity_id='testcharacter'"
                    ).fetchone(), ("old-id", 0))
                    self.assertEqual(conn.execute(
                        "SELECT role FROM entity_roles WHERE entity_id='testcharacter' ORDER BY role_id"
                    ).fetchall(), [("player",), ("npc_companion",), ("player",)])
                    self.assertEqual(conn.execute(
                        "SELECT entity_id FROM entities WHERE opaque_id='new-id'"
                    ).fetchone(), ("new-id",))
                    self.assertEqual(conn.execute(
                        "SELECT l.entity_id FROM memory_links l JOIN memory_events e USING(event_id)"
                        " WHERE e.event_type='milestone'"
                    ).fetchall(), [("testcharacter",)])

    def _legacy_db(self):
        migration_names = (
            "INITIAL_SCHEMA", "READINESS_TABLES", "WORLD_NARRATIVE_TABLES",
            "SESSION_DIARY_TABLES", "SESSION_DIARY_CHECKPOINT_IDENTITY",
            "SESSION_DIARY_WORLDLINE_STAMPS",
        )
        with closing(memory_db._connect("legacy.db")) as conn, conn:
            memory_db._create_schema_migrations_table(conn)
            for number, name in enumerate(migration_names, 1):
                memory_db._apply_migration(
                    conn, f"{number:03d}_{name.lower()}",
                    getattr(memory_db, f"MIGRATION_{number:03d}_{name}"),
                )
            conn.execute(
                "INSERT INTO entities VALUES ('legacy','Legacy','character',1,'t','t',NULL)"
            )
            conn.execute(
                "INSERT INTO entity_roles (entity_id, role, start_ts) VALUES ('legacy','pc','t')"
            )
        memory_db.create_memory_event("legacy.db", {
            "event_id": "old-event", "event_type": "milestone", "summary": "Legacy oath",
            "event_ts": "2026-01-01T00:00:00Z",
        })
        memory_db.create_memory_link("legacy.db", {
            "event_id": "old-event", "entity_id": "legacy", "link_role": "actor",
        })

    def test_pre007_copy_and_package_round_trip(self):
        with isolated_campaign():
            self._legacy_db()
            shutil.copy2("legacy.db", "copy.db")
            result = memory_db.run_memory_migrations("copy.db")
            self.assertEqual(result["status"], "success", result)
            self.assertEqual(result["migrations_applied"], 1)
            self.assertEqual(memory_db.run_memory_migrations("copy.db")["migrations_applied"], 0)
            with closing(sqlite3.connect("copy.db")) as conn:
                self.assertEqual(conn.execute(
                    "SELECT entity_id, is_retired, owner_scope, opaque_id FROM entities"
                ).fetchall(), [("legacy", 1, None, None)])
                self.assertEqual(
                    conn.execute("SELECT entity_id FROM entity_roles").fetchall(),
                    [("legacy",)],
                )
                self.assertEqual(
                    conn.execute("SELECT entity_id FROM memory_links").fetchall(),
                    [("legacy",)],
                )
            for source, package, target in (
                ("copy.db", "modern", "modern-import.db"),
                ("legacy.db", "old", "old-import.db"),
            ):
                with closing(sqlite3.connect(source)) as conn:
                    if source == "copy.db":
                        # Keep the writer open so the exported identity is still in the WAL.
                        conn.execute("UPDATE entities SET owner_scope='scope', opaque_id=' Pc-ID '")
                        conn.commit()
                    self.assertEqual(export_memory_db_package(source, package)["status"], "success")
                self.assertEqual(import_memory_db_package(package, target)["status"], "success")
                with closing(sqlite3.connect(target)) as conn:
                    expected = ("scope", " Pc-ID ") if source == "copy.db" else (None, None)
                    self.assertEqual(conn.execute(
                        "SELECT owner_scope, opaque_id FROM entities WHERE entity_id='legacy'"
                    ).fetchone(), expected)

    def test_name_reuse_and_typed_scope_collision(self):
        with isolated_campaign():
            self.assertTrue(memory_db.init_memory_db("memory.db"))
            with closing(sqlite3.connect("memory.db")) as conn, conn:
                def resolve(scope, opaque, name=None):
                    return memory_db.resolve_entity_id(
                        conn, entity_kind="character", owner_scope=scope,
                        opaque_id=opaque, display_name=name,
                    )
                first = resolve("campaign-a", " Id-X ", "TestCharacter")
                second = resolve("campaign-a", "Id-Y", "TestCharacter")
                third = resolve("campaign-b", " Id-X ", "TestCharacter")
                self.assertEqual(first, "testcharacter")
                self.assertEqual(len({first, second, third}), 3)
                self.assertEqual(resolve("campaign-a", " Id-X "), first)
                self.assertIsNone(resolve("campaign-b", "Id-Y"))
                self.assertIsNone(resolve("campaign-a", "", "TestCharacter"))
                conn.execute(
                    "INSERT INTO entities (entity_id, display_name, entity_kind, created_at, updated_at)"
                    " VALUES ('unlinked', 'Unlinked', 'character', 't', 't')"
                )
                self.assertNotEqual(resolve("campaign-a", "Id-Z", "Unlinked"), "unlinked")
                self.assertEqual(conn.execute(
                    "SELECT opaque_id FROM entities WHERE entity_id='unlinked'"
                ).fetchone(), (None,))
                # Another kind may have the same owner/opaque pair.
                sql = """
                    INSERT INTO entities (entity_id, display_name, entity_kind, created_at,
                                          updated_at, owner_scope, opaque_id)
                    VALUES (?, 'Other', ?, 't', 't', 'campaign-a', ' Id-X ')
                """
                conn.execute(sql, ("other", "item_instance"))
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(sql, ("duplicate", "character"))

    def test_import_replaces_uncheckpointed_target_with_open_wal_connection(self):
        with isolated_campaign():
            for path in ("source.db", "target.db"):
                self.assertTrue(memory_db.init_memory_db(path))
            with closing(sqlite3.connect("source.db")) as source, source:
                memory_db.resolve_entity_id(
                    source, entity_kind="character", owner_scope="saved",
                    opaque_id="saved-id", display_name="Saved",
                )
            result = export_memory_db_package("source.db", "package")
            self.assertEqual(result["status"], "success", result)

            with closing(sqlite3.connect("target.db")) as target:
                self.assertEqual(target.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                target.execute("PRAGMA wal_autocheckpoint=0")
                memory_db.resolve_entity_id(
                    target, entity_kind="character", owner_scope="current",
                    opaque_id="current-id", display_name="Current",
                )
                target.commit()
                self.assertGreater(Path("target.db-wal").stat().st_size, 0)

                result = import_memory_db_package("package", "target.db", overwrite=True)
                self.assertEqual(result["status"], "success", result)
                self.assertEqual(target.execute(
                    "SELECT entity_id, owner_scope, opaque_id FROM entities"
                ).fetchall(), [("saved", "saved", "saved-id")])

    def test_restore_character_backup_replaces_corrupted_sheet_without_minting(self):
        from updates.update_character_info import restore_character_from_backup

        for corrupt in ("{broken", '["not a sheet"]'):
            with self.subTest(corrupt=corrupt), isolated_campaign():
                path = Path("characters/pc.json")
                restored = {"name": "PC", "character_id": " Backup-ID ", "hitPoints": 7}
                self.assertTrue(safe_write_json(f"{path}.backup_latest", restored))
                path.write_text(corrupt, encoding="ascii")
                self.assertFalse(safe_write_json(path, {}, _mint_character_id=True))
                self.assertEqual(path.read_text(encoding="ascii"), corrupt)
                self.assertTrue(restore_character_from_backup("PC", character_role="player"))
                self.assertEqual(safe_read_json(path), restored)

    def test_mint_once_and_preserve_ids_for_one_and_four_pc_parties(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                names = [f"pc{n}" for n in range(count)]
                self.assertIsNotNone(pc_manager.replace_party_tracker_data({"partyMembers": names}))
                for name in names + ["npc"]:
                    path = f"characters/{name}.json"
                    with patch.object(pc_manager, "_get_character_path", return_value=path):
                        self.assertIsNone(pc_manager.get_or_create_character_id(path))
                        self.assertTrue(safe_write_json(path, {"name": name}))
                        with patch.object(pc_manager, "safe_write_json", return_value=False):
                            self.assertIsNone(pc_manager.get_or_create_character_id(path))
                        self.assertNotIn("character_id", safe_read_json(path))
                        opaque_id = pc_manager.get_or_create_character_id(path)
                        self.assertTrue(opaque_id)
                        self.assertTrue(pc_manager.update_character_state(name, {
                            "name": f"{name} Renamed", "character_id": "replacement",
                        }))
                        self.assertTrue(safe_write_json(path, {"name": name}))
                        self.assertEqual(pc_manager.get_or_create_character_id(path), opaque_id)
                        self.assertEqual(safe_read_json(path)["character_id"], opaque_id)

    def test_campaign_save_restore_rewrite_and_reset(self):
        from core.managers.campaign_manager import CampaignManager
        from updates.save_game_manager import SaveGameManager
        from utils.campaign_identity import get_or_create_campaign_instance_id
        from utils.reset_campaign import reset_global_state

        with isolated_campaign(), patch.object(CampaignManager, "_module_scan_attempted", True):
            CampaignManager()
            original = get_or_create_campaign_instance_id()
            self.assertTrue(original)
            self.assertIsNotNone(pc_manager.replace_party_tracker_data({"module": "Test"}))
            save = SaveGameManager()
            with (
                patch.object(save, "get_save_directory", return_value="modules/saved_games"),
                patch.object(save, "_confirm_session_diary_checkpoint", return_value={}),
                patch("updates.save_game_manager.MEMORY_PARITY_ENABLED", False),
            ):
                ok, message = save.create_save_game()
                self.assertTrue(ok, message)
                saved = next(Path("modules/saved_games").iterdir())
                reset_global_state()
                stale = CampaignManager()
                self.assertNotEqual(get_or_create_campaign_instance_id(), original)
                ok, message = save.restore_save_game(saved.name)
                self.assertTrue(ok, message)
                stale.transition_module("Before", "Restored")
                self.assertEqual(get_or_create_campaign_instance_id(), original)
                self.assertEqual(safe_read_json("modules/campaign.json")["currentModule"], "Restored")

    def test_unavailable_sqlite_does_not_break_sheet_updates(self):
        with isolated_campaign():
            path = "characters/pc.json"
            self.assertTrue(safe_write_json(path, {"name": "PC"}))
            identity = pc_manager.get_or_create_character_id(path)
            with patch.object(memory_db.sqlite3, "connect", side_effect=sqlite3.OperationalError):
                self.assertFalse(memory_db.init_memory_db("memory.db"))
                self.assertTrue(safe_write_json(path, {"hitPoints": 5}))
            self.assertTrue(identity)
            self.assertEqual(safe_read_json(path), {"hitPoints": 5, "character_id": identity})


if __name__ == "__main__":
    unittest.main()
