# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free Narrator P1 regressions against disposable state."""

import ast
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import closing, contextmanager, redirect_stdout
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from core.memory import memory_db, story_moments
from core.memory import party_transition_memory as transitions
from core.memory.memory_ingest import backfill_memory_db_from_histories
from core.memory.memory_portability import export_memory_db_package, import_memory_db_package
from core.memory.narrator_continuity import STORY_MOMENT_INSTRUCTION
from utils import pc_manager
from utils.encoding_utils import safe_json_dump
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


def _import_main_owner():
    """Import the real host with provider-facing startup dependencies stubbed."""
    config_stub = types.ModuleType("config")
    config_stub.OPENAI_API_KEY = ""
    config_stub.OPENROUTER_API_KEY = ""
    config_stub.DM_MAIN_MODEL = "fixture-main"
    config_stub.DM_SUMMARIZATION_MODEL = "fixture-summary"
    config_stub.DM_VALIDATION_MODEL = "fixture-validation"
    config_stub.MULTIPLAYER_MODE = True
    config_stub.__getattr__ = lambda name: "" if name.endswith("_API_KEY") else False
    combat_stub = types.ModuleType("core.managers.combat_manager")
    combat_stub.run_combat_simulation = lambda *_args, **_kwargs: None
    web_stub = types.ModuleType("web.web_interface")
    web_stub.__getattr__ = lambda _name: None
    stubs = {
        "config": config_stub,
        "core.managers.combat_manager": combat_stub,
        "core.ai.action_handler": types.ModuleType("core.ai.action_handler"),
        "web.web_interface": web_stub,
    }
    with patch.dict(sys.modules, stubs):
        import utils.ai_client_factory as ai_client_factory

        with patch.object(ai_client_factory, "create_chat_client", return_value=None):
            import main
    return main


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
                # A legacy sheet: written before sheets got an ID at creation.
                Path(f"characters/{filename}.json").write_text(json.dumps({"name": "Twin"}))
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
            self.assertEqual(result["migrations_applied"], 4)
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
                        Path(path).parent.mkdir(parents=True, exist_ok=True)
                        Path(path).write_text(json.dumps({"name": name}))  # a legacy sheet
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


class TestLifeTransitionSource(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd()
        self.enterContext(isolated_campaign())
        self.path = "characters/hero.json"
        self.alive = {"name": "Hero", "character_id": "hero-id", "status": "normal", "hitPoints": 10}
        self.dead = dict(self.alive, status="dead", hitPoints=0)
        self.assertTrue(safe_write_json(self.path, self.alive))

    def records(self):
        return safe_read_json(self.path).get("_life_transitions", [])

    def test_death_edges_in_one_and_four_pc_parties(self):
        members = ["Hero"]
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                while len(members) < party_size:
                    name = f"Ally{len(members)}"
                    members.append(name)
                    self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", {"name": name}))
                self.assertIsNotNone(pc_manager.replace_party_tracker_data({"partyMembers": members}))
                self.assertTrue(safe_write_json(self.path, self.alive))
                downed = dict(self.alive, status="unconscious", hitPoints=0, deathSaves={"failures": 2})
                previous = self.records()
                self.assertTrue(safe_write_json(self.path, downed))
                self.assertEqual(self.records(), previous)
                dead = self.dead if party_size == 1 else dict(downed, deathSaves={"failures": 3})
                self.assertTrue(safe_write_json(self.path, dead))
                record = self.records()[-1]
                self.assertEqual(record["transition"], "died")
                self.assertEqual(record["seq"], len(previous) + 1)
                self.assertEqual(UUID(record["transition_id"]).version, 4)
                self.assertTrue(record["timestamp"].endswith("Z"))
                self.assertEqual(record["before"], {"status": "unconscious", "failures": 2})
                self.assertEqual(record["after"], {
                    "status": dead["status"], "failures": 0 if party_size == 1 else 3,
                })
                self.assertTrue(safe_write_json(self.path, dead))
                self.assertEqual(self.records(), [*previous, record])
                for name in members[1:]:
                    self.assertNotIn("_life_transitions", safe_read_json(f"characters/{name.lower()}.json"))

    def test_untrusted_history_cannot_be_inserted_edited_or_removed(self):
        forged = dict(self.alive, _life_transitions=[{"transition_id": "forged"}])
        for path in (self.path, "characters/new.json", "characters/unreadable.json"):
            with self.subTest(path=path):
                if path.endswith("unreadable.json"):
                    Path(path).write_text("{broken", encoding="ascii")
                self.assertTrue(safe_write_json(path, forged))
                self.assertNotIn("_life_transitions", safe_read_json(path))
        stale_sheet = dict(safe_read_json(self.path), _life_transitions=[])
        self.assertTrue(safe_write_json(self.path, self.dead))
        original = self.records()
        self.assertTrue(safe_write_json(self.path, dict(stale_sheet, status="dead", hitPoints=0)))
        self.assertEqual(self.records(), original)
        self.assertTrue(safe_write_json(self.path, dict(self.dead, _life_transitions=[
            dict(original[0], transition="resurrected"),
        ])))
        self.assertTrue(safe_write_json(self.path, self.dead))
        self.assertEqual(self.records(), original)

    def test_provider_forged_history_is_ignored_without_retrying_the_update(self):
        from updates import update_character_info as character_updates

        self.assertTrue(safe_write_json(self.path, self.dead))
        original = self.records()
        schema = json.loads((self.root / "schemas/char_schema.json").read_text(encoding="ascii"))
        with (
            patch.object(character_updates, "load_schema", return_value=schema),
            patch.object(character_updates, "get_character_path", return_value=self.path),
            patch.object(character_updates, "validate_character_data", return_value=(True, "")),
            patch.object(character_updates, "load_conversation_history", return_value=[]),
            patch.object(character_updates, "AICharacterValidator") as validator,
            patch.object(character_updates, "AICharacterEffectsValidator") as effects,
            patch.object(character_updates, "warning") as warning,
            patch.object(character_updates.llm, "call", return_value=(
                '{"armorClass": 16, "_life_transitions": [{"transition_id": "forged"}]}'
            )) as provider,
        ):
            validator.return_value.validate_and_correct_character_smart.side_effect = lambda sheet: sheet
            effects.return_value.validate_character_effects_safe.return_value = ({}, True)
            self.assertTrue(character_updates.update_character_info("Hero", "Set armor class to 16", "npc"))
        provider.assert_called_once()
        self.assertTrue(any("_life_transitions" in call.args[0] for call in warning.call_args_list))
        self.assertEqual(safe_read_json(self.path)["armorClass"], 16)
        self.assertEqual(self.records(), original)

    def test_failed_atomic_write_leaves_no_death_record(self):
        with patch("utils.file_operations.os.replace", side_effect=OSError("test replace failure")):
            self.assertFalse(safe_write_json(self.path, self.dead, create_backup=False))
        self.assertEqual(safe_read_json(self.path), self.alive)

    def test_only_accepted_resurrection_records_the_alive_edge(self):
        from core.ai.action_handler import _process_resurrect_character
        from updates import update_character_info as character_updates

        action = {"character": "Hero", "mode": "ordinary_resurrection", "hitPoints": 10, "source": "ritual"}
        self.assertFalse(_process_resurrect_character(action, {})["applied"])
        self.assertTrue(safe_write_json(self.path, self.dead))
        before = self.records()
        with patch.object(character_updates, "update_character_info", return_value=False):
            self.assertFalse(_process_resurrect_character(action, {})["applied"])
        self.assertEqual(self.records(), before)
        self.assertTrue(safe_write_json(self.path, self.alive))
        self.assertEqual(self.records(), before)
        self.assertTrue(safe_write_json(self.path, self.dead))

        def commit_provider_result(_name, _description, *, _accepted_resurrection):
            self.assertTrue(_accepted_resurrection)
            return safe_write_json(self.path, self.alive, _life_transition_context="resurrection")

        with patch.object(character_updates, "update_character_info", side_effect=commit_provider_result):
            self.assertTrue(_process_resurrect_character(action, {})["applied"])
        self.assertEqual([row["transition"] for row in self.records()], ["died", "died", "resurrected"])
        self.assertEqual(self.records()[-1]["before"]["status"], "dead")
        self.assertEqual(self.records()[-1]["after"]["status"], "normal")

    def test_prune_removes_only_acknowledged_old_records(self):
        for _ in range(11):
            self.assertTrue(safe_write_json(self.path, self.dead))
            self.assertTrue(safe_write_json(self.path, self.alive))
        records = self.records()
        ids = frozenset(record["transition_id"] for record in records[1:])
        self.assertTrue(pc_manager.prune_delivered_life_transitions(self.path, ids))
        self.assertEqual(self.records(), [records[0], *records[-8:]])
        self.assertTrue(safe_write_json(self.path, self.dead))
        self.assertEqual(self.records()[-1]["seq"], 12)

    def test_level_up_interview_and_validation_hide_raw_evidence(self):
        from core.managers import level_up_manager

        self.assertTrue(safe_write_json(self.path, self.dead))
        sheet = safe_read_json(self.path)
        session = level_up_manager.LevelUpSession.__new__(level_up_manager.LevelUpSession)
        session.character_data = sheet
        session.character_name = "Hero"
        session.current_level, session.new_level = 1, 2
        with (
            patch.object(session, "_load_system_prompts", return_value=("interview", "validator", "rules")),
            patch.object(level_up_manager.llm, "call", return_value="VALID") as call,
        ):
            session._initialize_conversation()
            session._get_ai_response()
            self.assertTrue(session._validate_level_up_response("{}")[0])
        self.assertEqual(call.call_count, 2)
        for request in call.call_args_list:
            text = "\n".join(message["content"] for message in request.kwargs["messages"])
            self.assertIn('"name": "Hero"', text)
            self.assertNotIn("_life_transitions", text)
            self.assertNotIn(self.records()[0]["transition_id"], text)
        self.assertEqual(session.character_data, safe_read_json(self.path))

    def test_updater_prompt_and_legacy_player_socket_hide_raw_evidence(self):
        from updates.update_character_info import _character_update_sheet_context

        sandbox = Path.cwd()
        try:
            os.chdir(self.root)
            from web import web_interface
        finally:
            os.chdir(sandbox)
        self.assertTrue(safe_write_json(self.path, self.dead))
        sheet = safe_read_json(self.path)
        record_id = self.records()[0]["transition_id"]
        prompt = _character_update_sheet_context(sheet)
        self.assertIn('"name": "Hero"', prompt)
        self.assertNotIn("_life_transitions", prompt)
        self.assertNotIn(record_id, prompt)

        with (
            patch.object(web_interface.pc_manager, "get_party_tracker", return_value={"partyMembers": ["Hero"]}),
            patch.object(web_interface, "emit") as emit,
        ):
            web_interface.handle_player_data_request({"dataType": "spells"})
        event, response = emit.call_args.args
        self.assertEqual(event, "player_data_response")
        self.assertEqual(response["data"]["name"], "Hero")
        self.assertNotIn("_life_transitions", response["data"])
        self.assertEqual(safe_read_json(self.path), sheet)

    def test_combat_npc_template_prompts_hide_raw_evidence(self):
        from core.combat import combat_manager
        from core.combat.session import CombatSession
        from core.combat.turn import CombatTurnIterationInputs, begin_combat_turn_iteration

        self.assertTrue(safe_write_json(self.path, self.dead))
        npc = safe_read_json(self.path)
        record_id = npc["_life_transitions"][0]["transition_id"]
        encounter = {"creatures": [{"name": "Hero", "type": "npc"}]}
        session = CombatSession(encounter)
        party = {"worldConditions": {}}

        def load_state(path):
            return {
                "party_tracker.json": party,
                "modules/encounters/encounter_test.json": encounter,
                "player.json": {"name": "Player"},
            }[path]

        dependencies = replace(
            combat_manager._build_turn_iteration_dependencies(load_state),
            trace_enabled=lambda: False,
            trace_stage=lambda *args: None,
            trace_file_operation=lambda *args: None,
            emit=lambda message: None,
            update_status=lambda *args: None,
            sync_active_encounter=lambda *args: None,
            format_character=lambda *args, **kwargs: "Current player",
            load_npc_with_fuzzy_match=lambda name, path: (npc, "hero.json"),
            read_input=lambda prompt: "",
            save_json=lambda path, history: None,
        )

        initial = session.history_payloads(
            head_context="", monster_templates={}, location={},
            npc_templates={"hero.json": npc},
            filter_dynamic_fields=combat_manager.filter_dynamic_fields,
        )["npc_templates"]
        history = [{"role": "system", "content": "NPC Templates: stale"}]
        session.bind_history(history)
        for party_size in (1, 4):
            names = ["Player"] if party_size == 1 else ["Player", "Two", "Three", "Four"]
            party.update(partyMembers=names, active_character=names[-1])
            manager = None if party_size == 1 else SimpleNamespace(
                combat_phase="PC_PHASE", set_current_pc=lambda name: None,
                format_multi_pc_head_context=lambda: "Current party",
                get_next_pending_death_save_pc=lambda: None,
            )
            history[0]["content"] = "NPC Templates: stale"
            inputs = CombatTurnIterationInputs(
                session=session, encounter_id="test", encounter_data=encounter,
                multi_pc_manager=manager, party_tracker_data=party,
                path_manager=SimpleNamespace(get_character_path=lambda name: "player.json"),
                json_file_path="modules/encounters/encounter_test.json",
                conversation_history=history, conversation_history_file="history.json",
                npc_templates={}, player_info={"name": names[-1]}, player_file="player.json",
                fresh_player_data=None, current_hp=10, max_hp=10,
            )
            result = begin_combat_turn_iteration(inputs, dependencies)
            self.assertTrue(result.continue_loop)
            for path, content in (("session", initial), ("turn", history[0]["content"])):
                with self.subTest(path=path, party_size=party_size):
                    self.assertTrue(content.startswith("NPC Templates:\n"))
                    template = json.loads(content.split("\n", 1)[1])["hero.json"]
                    self.assertEqual(template["name"], "Hero")
                    self.assertNotIn("_life_transitions", template)
                    self.assertNotIn(record_id, content)
                    self.assertNotIn("hitPoints", template)
        self.assertIn("_life_transitions", npc)
        self.assertEqual(safe_read_json(self.path), npc)

    def test_narrator_party_and_npc_context_hides_raw_evidence(self):
        from core.ai.conversation_utils import update_character_data

        sheet = dict(
            self.alive, character_type="player", level=1, race="Human", alignment="Neutral",
            background="Guide", armorClass=12, speed=30, condition="normal", condition_affected=[],
            abilities=dict.fromkeys(("strength", "dexterity", "constitution", "intelligence",
                                     "wisdom", "charisma"), 10),
            skills={}, savingThrows=[], proficiencyBonus=2, senses={}, languages=[],
            proficiencies={}, damageVulnerabilities=[], damageResistances=[], damageImmunities=[],
            conditionImmunities=[], classFeatures=[], racialTraits=[], equipment=[],
            attacksAndSpellcasting=[], currency={"gold": 0, "silver": 0, "copper": 0},
            experience_points=0, personality_traits="", ideals="", bonds="", flaws="",
        )
        sheet["class"] = "Fighter"
        self.assertTrue(safe_write_json(self.path, sheet))
        self.assertTrue(safe_write_json(self.path, dict(sheet, status="dead", hitPoints=0)))
        scout_path = "characters/scout.json"
        scout = dict(sheet, name="Scout", character_type="npc", character_id="scout-id")
        self.assertTrue(safe_write_json(scout_path, scout))
        self.assertTrue(safe_write_json(scout_path, dict(scout, status="dead", hitPoints=0)))
        record_ids = [safe_read_json(path)["_life_transitions"][0]["transition_id"]
                      for path in (self.path, scout_path)]
        extra_names = ["Two", "Three", "Four"]
        for name in extra_names:
            extra = dict(sheet, name=name, character_id=f"{name.lower()}-id")
            self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", extra))
        for names in (["Hero"], ["Hero", *extra_names]):
            with self.subTest(party_size=len(names)):
                history = update_character_data([], {
                    "module": "Test", "partyMembers": names,
                    "partyNPCs": [{"name": "Scout", "role": "Guide"}],
                })
                self.assertEqual(len(history), len(names) + 1)
                self.assertIn("CHAR: Hero", history[0]["content"])
                self.assertIn("NPC: Scout", history[-1]["content"])
                self.assertIn("STATUS: dead", history[0]["content"])
                self.assertIn("STATUS: dead", history[-1]["content"])
                for message in history:
                    self.assertEqual(message["role"], "system")
                    self.assertNotIn("_life_transitions", message["content"])
                    for record_id in record_ids:
                        self.assertNotIn(record_id, message["content"])

    def test_single_sheet_backup_restores_state_not_history(self):
        from updates import update_character_info as character_updates

        self.assertTrue(safe_write_json(self.path, self.dead))
        self.assertTrue(safe_write_json(self.path, self.alive))
        original = self.records()
        self.assertEqual(len(original), 1)
        self.assertTrue(safe_write_json(self.path + ".backup_latest", self.dead))
        with patch.object(character_updates, "get_character_path", return_value=self.path):
            self.assertTrue(character_updates.restore_character_from_backup("Hero", character_role="player"))
        self.assertEqual(self.records(), original)
        self.assertEqual(safe_read_json(self.path)["status"], "dead")

    def test_full_restore_discards_later_record_without_reusing_its_id(self):
        from updates.save_game_manager import SaveGameManager

        Path("saved/characters").mkdir(parents=True)
        self.assertTrue(safe_write_json("saved/" + self.path, self.alive))
        self.assertTrue(safe_write_json(self.path, self.dead))
        discarded = self.records()[0]
        manager = SaveGameManager()
        with patch.object(manager, "_import_memory_package", return_value={"status": "skipped"}):
            ok, message = manager._execute_restore_core("saved", {})
        self.assertTrue(ok, message)
        self.assertEqual(self.records(), [])
        self.assertTrue(safe_write_json(self.path, self.dead))
        self.assertEqual(len(self.records()), 1)
        self.assertNotEqual(self.records()[0]["transition_id"], discarded["transition_id"])

    def test_combat_recovery_skips_the_already_written_sheet_with_extra_evidence(self):
        from core.combat.bootstrap import recover_pending_combat_turn
        from core.combat.turn_commit import (
            COMBAT_TURN_COMMIT_MANIFEST_KEY, TurnCharacterEffect, TurnCommitError,
            commit_combat_turn, read_turn_receipts,
        )

        encounter = {"encounterId": "arena", "combat_round": 1, "combat_phase": "PC_PHASE", "creatures": []}
        self.assertTrue(safe_write_json("arena.json", encounter))
        self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "scope"}))
        self.assertTrue(memory_db.init_memory_db())

        def life_event_keys():
            with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
                return conn.execute(
                    "SELECT source_key FROM committed_events WHERE source_kind = 'life_transition'"
                ).fetchall()

        def save_manifest(manifest):
            self.assertEqual(life_event_keys(), [])
            return safe_write_json("history.json", [{
                "role": "user", "turn_id": manifest["turn_id"],
                COMBAT_TURN_COMMIT_MANIFEST_KEY: manifest,
            }])

        def fail_receipt(path, data):
            return path != "arena.json" and safe_write_json(path, data)

        with self.assertRaisesRegex(TurnCommitError, "encounter_write"):
            commit_combat_turn(
                "arena", "1b987c93-daa2-44ff-be33-0163fb025db3", "arena.json", encounter,
                [TurnCharacterEffect("Hero", self.path, lambda _: self.dead)],
                read_json=safe_read_json, write_json=fail_receipt, validate_character=lambda *_: True,
                manifest_details={"path": "normal", "success_narration": "The turn ended."},
                manifest_writer=save_manifest,
            )
        history = safe_read_json("history.json")
        self.assertNotIn("_life_transitions", history[0][COMBAT_TURN_COMMIT_MANIFEST_KEY]["character_effects"][0]["payload"])
        committed_sheet = safe_read_json(self.path)
        self.assertEqual(len(committed_sheet["_life_transitions"]), 1)
        self.assertFalse(read_turn_receipts(safe_read_json("arena.json")))
        event_keys = [(committed_sheet["_life_transitions"][0]["transition_id"],)]
        self.assertEqual(life_event_keys(), event_keys)
        writes = []

        def track_write(path, data):
            writes.append(path)
            return safe_write_json(path, data)

        recovered = recover_pending_combat_turn(
            encounter_id="arena", encounter_path="arena.json", history=history,
            path_manager=SimpleNamespace(get_character_path=lambda _: self.path),
            encounter_data=safe_read_json("arena.json"), party_tracker_data={},
            session=None, multi_pc_manager=None,
            dependencies=SimpleNamespace(
                safe_json_load=safe_read_json, write_json=track_write,
                validate_character=lambda *_: True, publish_narration=lambda *_, **__: None,
            ),
        )
        self.assertTrue(recovered.recovered)
        self.assertEqual(writes, ["arena.json"])
        self.assertEqual(safe_read_json(self.path), committed_sheet)
        self.assertEqual(read_turn_receipts(safe_read_json("arena.json"))[0]["applied_id"], recovered.applied_id)
        self.assertEqual(life_event_keys(), event_keys)


class TestLifeTransitionDelivery(unittest.TestCase):
    path = "characters/hero0.json"

    def setup_campaign(self, count=1):
        self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "scope"}))
        for index in range(count):
            self.assertTrue(safe_write_json(
                f"characters/hero{index}.json",
                {"name": f"Hero{index}", "character_id": f"pc-{index}", "status": "alive"},
            ))
        self.assertIsNotNone(pc_manager.replace_party_tracker_data({
            "partyMembers": [f"Hero{index}" for index in reversed(range(count))],
        }))

    def write_status(self, status, context="gameplay"):
        self.assertTrue(safe_write_json(
            self.path, {**safe_read_json(self.path), "status": status},
            _life_transition_context=context,
        ))

    def recover(self):
        from core.memory.life_transition_delivery import deliver_life_transitions

        deliver_life_transitions()

    def events(self):
        with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
            return conn.execute(
                "SELECT source_order, event_type, summary, attribution, link_role, opaque_id "
                "FROM committed_events JOIN memory_events USING(event_id) "
                "JOIN memory_links USING(event_id) JOIN entities USING(entity_id) "
                "WHERE source_kind = 'life_transition' ORDER BY source_order"
            ).fetchall()

    def test_write_delivers_death_then_resurrection_without_inferred_witnesses(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                self.setup_campaign(count)
                self.assertTrue(memory_db.init_memory_db())
                self.write_status("dead")
                self.assertEqual(self.events(), [(1, "died", "Hero0 died.", "unresolved", "subject", "pc-0")])
                self.write_status("alive", "resurrection")
                self.assertEqual(self.events()[1:], [
                    (2, "resurrected", "Hero0 was returned to life.", "unresolved", "subject", "pc-0"),
                ])
                self.assertEqual(safe_read_json(self.path)["status"], "alive")

    def test_crash_after_sheet_commit_recovers_without_gameplay_replay(self):
        with isolated_campaign():
            self.setup_campaign()
            self.assertTrue(memory_db.init_memory_db())
            with patch("core.memory.life_transition_delivery.deliver_life_transitions",
                       side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    self.write_status("dead")
            committed = Path(self.path).read_bytes()
            self.assertEqual(self.events(), [])
            self.recover()
            self.recover()
            self.assertEqual(len(self.events()), 1)
            self.assertEqual(Path(self.path).read_bytes(), committed)

            renamed = {**safe_read_json(self.path), "name": "Renamed"}
            self.assertTrue(safe_write_json(self.path, renamed))
            self.recover()
            self.assertEqual(self.events()[0][2], "Hero0 died.")
            with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM committed_event_conflicts").fetchone(), (0,))

    def test_hook_exception_and_unavailable_db_leave_committed_source_for_recovery(self):
        with isolated_campaign():
            self.setup_campaign()
            self.write_status("dead")
            self.assertFalse(Path(memory_db.DEFAULT_MEMORY_DB_PATH).exists())
            self.assertTrue(memory_db.init_memory_db())
            with patch("core.memory.life_transition_delivery.deliver_life_transitions",
                       side_effect=RuntimeError("injected hook failure")):
                self.write_status("alive", "resurrection")
            self.assertEqual(len(safe_read_json(self.path)["_life_transitions"]), 2)
            self.assertEqual(self.events(), [])
            self.recover()
            self.assertEqual([row[1] for row in self.events()], ["died", "resurrected"])

    def test_locked_db_does_not_wait_on_gameplay_write(self):
        with isolated_campaign():
            self.setup_campaign()
            self.assertTrue(memory_db.init_memory_db())
            with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as lock:
                lock.execute("BEGIN IMMEDIATE")
                with patch("core.memory.committed_events.sqlite3.connect", wraps=sqlite3.connect) as connect:
                    self.write_status("dead")
                self.assertEqual(connect.call_count, 1)
                self.assertEqual(connect.call_args.kwargs["timeout"], 0)
                self.assertEqual(self.events(), [])
            self.recover()
            self.assertEqual(len(self.events()), 1)

    def test_prune_retains_conflict_and_missing_identity_until_repair(self):
        with isolated_campaign():
            self.setup_campaign(4)
            path = Path(self.path)
            sheet = safe_read_json(path)
            del sheet["character_id"]
            path.write_text(json.dumps(sheet))
            self.assertTrue(memory_db.init_memory_db())
            for _ in range(6):
                self.write_status("dead")
                self.write_status("alive", "resurrection")
            self.recover()
            self.assertEqual(self.events(), [])
            sheet = safe_read_json(path)
            original = sheet["_life_transitions"]
            self.assertEqual(len(original), 12)
            character_id = pc_manager.get_or_create_character_id(self.path)
            self.assertTrue(character_id)
            from core.memory.committed_events import record_committed_event

            earliest = original[0]
            self.assertEqual(record_committed_event(
                memory_db.DEFAULT_MEMORY_DB_PATH, source_kind="life_transition",
                source_key=earliest["transition_id"], campaign_scope="scope",
                source_ts=earliest["timestamp"], source_order=earliest["seq"],
                event_kind="died", verification_class="canonical_commit",
                payload={**earliest, "before": {"status": "alive", "failures": 1}},
                summary="Hero0 died.", subjects=(character_id,),
            ).status, "recorded")
            lock_path = Path(f"{self.path}.lock")
            lock_path.touch()
            with patch("utils.file_operations.time.sleep", side_effect=AssertionError("prune waited")):
                self.recover()
            self.assertEqual(safe_read_json(path)["_life_transitions"], original)
            lock_path.unlink()
            self.recover()
            self.assertEqual(len(self.events()), 12)
            self.assertEqual(safe_read_json(path)["_life_transitions"], original[:1] + original[-8:])
            with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
                self.assertEqual(conn.execute(
                    "SELECT source_key, detail_json FROM committed_event_conflicts "
                    "JOIN committed_events USING(source_key) JOIN memory_events USING(event_id)"
                ).fetchall(), [(
                    earliest["transition_id"],
                    json.dumps({**earliest, "before": {"status": "alive", "failures": 1}},
                               sort_keys=True, separators=(",", ":")),
                )])


class TestCommittedEvent(unittest.TestCase):
    def _campaign(self, count=1):
        self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "scope"}))
        for index in range(count):
            self.assertTrue(safe_write_json(
                f"characters/hero{index}.json",
                {"name": f"Hero{index}", "character_id": f"pc-{index}", "status": "alive"},
            ))
        self.assertIsNotNone(pc_manager.replace_party_tracker_data({
            "partyMembers": [f"Hero{index}" for index in range(count)],
            "active_character": "Hero0",
        }))
        self.assertTrue(memory_db.init_memory_db("memory.db"))

    def _life_event(self, index=0):
        path = f"characters/hero{index}.json"
        self.assertTrue(safe_write_json(path, {**safe_read_json(path), "status": "dead"}))
        transition = safe_read_json(path)["_life_transitions"][-1]
        return {
            "source_kind": "life_transition", "source_key": transition["transition_id"],
            "campaign_scope": "scope", "source_ts": transition["timestamp"],
            "source_order": transition["seq"], "event_kind": transition["transition"],
            "verification_class": "canonical_commit", "payload": transition,
            "summary": f"Hero{index} died.", "subjects": (f"pc-{index}",),
        }

    def _record(self, event, db_path="memory.db"):
        from core.memory.committed_events import record_committed_event

        return record_committed_event(db_path, **event)

    def test_pre008_copy_preserves_prior_records(self):
        with isolated_campaign():
            TestNarratorIdentity()._legacy_db()
            with closing(memory_db._connect("legacy.db")) as conn, conn:
                memory_db._apply_migration(
                    conn, "007_typed_entity_identity", memory_db.MIGRATION_007_TYPED_ENTITY_IDENTITY,
                )
                conn.execute("UPDATE entities SET owner_scope='scope', opaque_id='old-id'")
                conn.execute(
                    "INSERT INTO journal_entries (entry_ts, content, source_type, source_ref, checksum, created_at)"
                    " VALUES ('t','prior','journal','source','checksum','t')"
                )
                conn.execute("UPDATE memory_events SET entry_id=1 WHERE event_id='old-event'")
            shutil.copy2("legacy.db", "copy.db")
            self.assertEqual(memory_db.run_memory_migrations("copy.db")["migrations_applied"], 3)
            self.assertEqual(memory_db.run_memory_migrations("copy.db")["migrations_applied"], 0)
            with closing(sqlite3.connect("copy.db")) as conn:
                self.assertEqual(conn.execute(
                    "SELECT e.event_id, n.opaque_id, j.source_ref FROM memory_events e"
                    " JOIN journal_entries j ON j.entry_id=e.entry_id"
                    " JOIN memory_links l USING(event_id) JOIN entities n USING(entity_id)"
                ).fetchall(), [("old-event", "old-id", "source")])
                self.assertEqual(conn.execute("SELECT * FROM committed_events").fetchall(), [])

    def test_retry_conflict_correction_and_package_round_trip(self):
        with isolated_campaign():
            self._campaign()
            event = self._life_event()
            first = self._record(event)
            self.assertEqual(first.status, "recorded")
            self.assertNotEqual(first.event_id, event["source_key"])
            retry = self._record(event)
            self.assertEqual((retry.status, retry.event_id), ("duplicate", first.event_id))
            conflict = self._record({**event, "payload": {**event["payload"], "before": {
                "status": "alive", "failures": 1,
            }}})
            self.assertEqual((conflict.status, conflict.event_id), ("conflict", first.event_id))

            correction = {
                **event, "source_kind": "accepted_utterance", "source_key": "story-moment-1",
                "event_kind": "oath", "verification_class": "accepted_speech",
                "payload": {"words": "I will bring her back."}, "summary": "An oath was spoken.",
                "actors": ("npc-1",), "witnesses": ("pc-0",), "attribution": "individual",
                "source_order": 2, "session_id": "session-1", "world_time": "dawn",
                "supersedes_event_id": first.event_id,
            }
            self.assertTrue(safe_write_json("characters/npc.json", {"name": "Priest", "character_id": "npc-1"}))
            second = self._record(correction)
            self.assertEqual(second.status, "recorded")
            self.assertNotIn(second.event_id, (first.event_id, correction["source_key"]))
            exported = export_memory_db_package("memory.db", "package")
            self.assertEqual(exported["status"], "success", exported)
            self.assertEqual(exported["row_counts"]["committed_events"], 2)
            self.assertEqual(exported["row_counts"]["committed_event_conflicts"], 1)
            self.assertEqual(import_memory_db_package("package", "restored.db")["status"], "success")
            self.assertEqual(self._record(event, "restored.db"), retry)
            with closing(sqlite3.connect("restored.db")) as conn:
                self.assertEqual(conn.execute(
                    "SELECT e.event_id, e.summary, c.supersedes_event_id, c.source_order,"
                    " c.session_id, c.world_time FROM memory_events e"
                    " JOIN committed_events c USING(event_id) ORDER BY c.source_order"
                ).fetchall(), [
                    (first.event_id, event["summary"], None, 1, None, None),
                    (second.event_id, correction["summary"], first.event_id, 2, "session-1", "dawn"),
                ])
                self.assertEqual(conn.execute(
                    "SELECT c.event_id, c.payload_hash != x.incoming_payload_hash"
                    " FROM committed_events c JOIN committed_event_conflicts x USING(source_key)"
                ).fetchall(), [(first.event_id, 1)])
                self.assertEqual(conn.execute(
                    "SELECT kind.opaque_id, link.link_role FROM memory_links link"
                    " JOIN entities kind USING(entity_id) WHERE link.event_id=? ORDER BY link.link_role",
                    (second.event_id,),
                ).fetchall(), [("npc-1", "actor"), ("pc-0", "subject"), ("pc-0", "witness")])
                self.assertEqual(json.loads(conn.execute(
                    "SELECT detail_json FROM memory_events WHERE event_id=?", (second.event_id,),
                ).fetchone()[0]), correction["payload"])

    def test_missing_or_wrong_scope_identity_and_unverified_source_fail_closed(self):
        with isolated_campaign():
            self._campaign()
            event = self._life_event()
            for changes, status in (
                ({"campaign_scope": "other"}, "unresolved"),
                ({"subjects": ()}, "unresolved"),
                ({"subjects": ("Hero0",)}, "unresolved"),
                ({"witnesses": ("not-an-owner",), "attribution": "individual"}, "unresolved"),
                ({"source_key": "turn-instead-of-transition-id"}, "rejected"),
                ({"source_ts": "2026-12-25T00:00:00"}, "rejected"),
                ({"verification_class": "denied"}, "rejected"),
                ({"supersedes_event_id": "unresolved-event"}, "unresolved"),
            ):
                with self.subTest(changes=changes):
                    result = self._record({**event, **changes})
                    self.assertEqual((result.status, result.event_id), (status, None))
                    self.assertTrue(result.reason)
            with closing(sqlite3.connect("memory.db")) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM memory_events").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM entities").fetchone(), (0,))

    def test_accepted_utterance_waits_briefly_for_busy_database(self):
        with isolated_campaign():
            self._campaign()
            self.assertTrue(safe_write_json("characters/npc.json", {"name": "Priest", "character_id": "npc-1"}))
            oath = {
                **self._life_event(), "source_kind": "accepted_utterance", "source_key": "story-moment-1",
                "event_kind": "oath", "verification_class": "accepted_speech",
                "payload": {"words": "I will bring her back."}, "summary": "An oath was spoken.",
                "actors": ("npc-1",), "witnesses": ("pc-0",), "attribution": "individual",
                "source_order": 2,
            }
            with patch("core.memory.committed_events.sqlite3.connect", wraps=sqlite3.connect) as connect:
                self.assertEqual(self._record(oath).status, "recorded")
            self.assertEqual(connect.call_count, 1)
            self.assertEqual(connect.call_args.kwargs["timeout"], 1.0)

    def test_life_transition_does_not_wait_on_busy_database(self):
        with isolated_campaign():
            self._campaign()
            event = self._life_event()
            with patch("core.memory.committed_events.sqlite3.connect", wraps=sqlite3.connect) as connect:
                self.assertEqual(self._record(event).status, "recorded")
            self.assertEqual(connect.call_count, 1)
            self.assertEqual(connect.call_args.kwargs["timeout"], 0.0)

    def test_life_edges_sort_by_occurrence_even_when_delivered_out_of_order(self):
        with isolated_campaign():
            self._campaign()
            death = self._life_event()
            path = "characters/hero0.json"
            self.assertTrue(safe_write_json(
                path, {**safe_read_json(path), "status": "alive"}, _life_transition_context="resurrection",
            ))
            transition = safe_read_json(path)["_life_transitions"][-1]
            revived = self._record({
                **death, "source_key": transition["transition_id"], "source_ts": transition["timestamp"],
                "source_order": transition["seq"], "event_kind": transition["transition"],
                "summary": "Hero0 returned.", "payload": transition,
            })
            died = self._record(death)
            self.assertEqual((revived.status, died.status), ("recorded", "recorded"))
            with closing(sqlite3.connect("memory.db")) as conn:
                self.assertEqual(conn.execute(
                    "SELECT e.event_type, e.event_id, c.source_order, c.source_ts <= c.recorded_at"
                    " FROM committed_events c JOIN memory_events e USING(event_id)"
                    " ORDER BY c.source_ts, c.source_order"
                ).fetchall(), [("died", died.event_id, 1, 1), ("resurrected", revived.event_id, 2, 1)])

    def test_c04_death_witness_does_not_carry_over_to_resurrection(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                self._campaign(count)
                self.assertTrue(safe_write_json("characters/priest.json", {
                    "name": "Priest", "character_id": "npc-1", "type": "npc",
                }))
                index = count - 1
                path = Path(f"characters/hero{index}.json")
                death = self._life_event(index)
                # Only the envelope API can take separately verified witness evidence.
                recorded = self._record({**death, "witnesses": ("npc-1",), "attribution": "individual"})
                self.assertEqual(recorded.status, "recorded")
                self.assertEqual(safe_read_json(path)["status"], "dead")
                self.assertTrue(safe_write_json(
                    path, {**safe_read_json(path), "status": "alive"}, _life_transition_context="resurrection",
                ))
                before_delivery = safe_read_json(path)
                revival = before_delivery["_life_transitions"][-1]
                self.assertEqual(self._record({
                    **death, "source_key": revival["transition_id"], "source_ts": revival["timestamp"],
                    "source_order": revival["seq"], "event_kind": revival["transition"],
                    "summary": f"Hero{index} returned.", "payload": revival,
                }).status, "recorded")
                self.assertEqual(safe_read_json(path), before_delivery)
                with closing(sqlite3.connect("memory.db")) as conn:
                    rows = conn.execute(
                        "SELECT c.source_key, c.source_order, me.event_type, c.attribution,"
                        " json_extract(me.detail_json, '$.before.status'),"
                        " json_extract(me.detail_json, '$.after.status'), l.link_role, e.opaque_id"
                        " FROM committed_events c JOIN memory_events me USING(event_id)"
                        " JOIN memory_links l USING(event_id) JOIN entities e USING(entity_id)"
                        " ORDER BY c.source_order, l.link_role"
                    ).fetchall()
                    self.assertEqual(rows, [
                        (death["source_key"], 1, "died", "individual", "alive", "dead", "subject", f"pc-{index}"),
                        (death["source_key"], 1, "died", "individual", "alive", "dead", "witness", "npc-1"),
                        (revival["transition_id"], 2, "resurrected", "unresolved",
                         "dead", "alive", "subject", f"pc-{index}"),
                    ])

    def test_c05_spoken_claim_and_correction_keep_separate_provenance(self):
        # The envelope can preserve accepted words and a caller-supplied correction
        # reference, not decide whether a rumour is true or who privately believes it.
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                self._campaign(count)
                self.assertTrue(safe_write_json("characters/priest.json", {
                    "name": "Priest", "character_id": "npc-1", "type": "npc",
                }))
                original = {
                    "source_kind": "accepted_utterance", "source_key": "accepted_utterance:rumour:0",
                    "campaign_scope": "scope", "source_ts": "2026-01-01T00:00:00Z",
                    "source_order": 1, "event_kind": "oath", "verification_class": "accepted_speech",
                    "payload": {"words": "I swear I heard the vault key was stolen. Tell no one."},
                    "summary": "The priest spoke an oath.", "subjects": (),
                    "actors": ("npc-1",), "recipients": (f"pc-{count - 1}",), "attribution": "individual",
                }
                first = self._record(original)
                self.assertEqual(first.status, "recorded")
                sql = (
                    "SELECT c.source_key, c.source_order, c.source_kind, c.verification_class,"
                    " c.attribution, c.supersedes_event_id, c.payload_hash, me.detail_json"
                    " FROM committed_events c JOIN memory_events me USING(event_id)"
                    " ORDER BY c.source_order"
                )
                with closing(sqlite3.connect("memory.db")) as conn:
                    before = conn.execute(sql).fetchall()
                    second = self._record({
                        **original, "source_key": "accepted_utterance:correction:0", "source_order": 2,
                        "source_ts": "2026-01-01T00:01:00Z", "supersedes_event_id": first.event_id,
                        "payload": {"words": "I swear I was mistaken; the key was not stolen."},
                        "recipients": (), "attribution": "group",
                    })
                    self.assertEqual(second.status, "recorded")
                    after = conn.execute(sql).fetchall()
                    self.assertEqual(after[:1], before)
                    self.assertEqual([row[:6] for row in after], [
                        ("accepted_utterance:rumour:0", 1, "accepted_utterance", "accepted_speech",
                         "individual", None),
                        ("accepted_utterance:correction:0", 2, "accepted_utterance", "accepted_speech",
                         "group", first.event_id),
                    ])
                    self.assertNotEqual(after[0][6], after[1][6])
                    self.assertEqual([json.loads(row[7]) for row in after], [
                        original["payload"], {"words": "I swear I was mistaken; the key was not stolen."},
                    ])
                    self.assertEqual(conn.execute(
                        "SELECT c.source_order, l.link_role, e.opaque_id FROM committed_events c"
                        " JOIN memory_links l USING(event_id) JOIN entities e USING(entity_id)"
                        " ORDER BY c.source_order, l.link_role"
                    ).fetchall(), [(1, "actor", "npc-1"), (1, "recipient", f"pc-{count - 1}"),
                                   (2, "actor", "npc-1")])

    def test_missing_db_and_mid_transaction_failure_do_not_claim_delivery(self):
        with isolated_campaign():
            self._campaign()
            event = self._life_event()
            result = self._record(event, "missing/memory.db")
            self.assertEqual((result.status, result.event_id), ("not_delivered", None))
            with closing(sqlite3.connect("memory.db")) as conn, conn:
                conn.execute(
                    "CREATE TRIGGER fail_link BEFORE INSERT ON memory_links BEGIN"
                    " SELECT RAISE(ABORT, 'test write failure'); END"
                )
                result = self._record(event)
                self.assertEqual((result.status, result.event_id), ("not_delivered", None))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM memory_events").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM committed_events").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM entities").fetchone(), (0,))
                conn.execute("DROP TRIGGER fail_link")
            self.assertEqual(self._record(event).status, "recorded")

    def test_one_and_four_pc_retrieval_without_witness_fallback(self):
        from core.memory.memory_retrieval import get_context_memories

        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                self._campaign(count)
                event = self._life_event(count - 1)
                result = self._record({**event, "attribution": "group"})
                self.assertEqual(result.status, "recorded")
                with closing(sqlite3.connect("memory.db")) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT e.opaque_id, l.link_role, c.attribution FROM memory_links l"
                        " JOIN entities e USING(entity_id) JOIN committed_events c USING(event_id)"
                    ).fetchall(), [(f"pc-{count - 1}", "subject", "group")])
                memories = get_context_memories("combat", [f"hero{count - 1}"], db_path="memory.db")
                self.assertEqual([row["event_id"] for row in memories], [result.event_id])
                if count == 4:
                    self.assertEqual(get_context_memories("combat", ["hero0"], db_path="memory.db"), [])


class TestStoryMoments(unittest.TestCase):
    def _campaign(self, count=1):
        self.assertTrue(safe_write_json("modules/campaign.json", {"campaign_instance_id": "scope"}))
        self.assertTrue(memory_db.init_memory_db("memory.db"))
        pcs = ["Thane", "Lyra", "Bryn", "Iona"]
        for name in [*pcs, "Elder Mira"]:
            role = "player" if name in pcs else "npc"
            self.assertTrue(safe_write_json(f"characters/{name}.json", {
                "name": name, "character_id": name.lower(), "type": role,
            }))
        return {"partyMembers": pcs[:count], "active_character": pcs[0]}

    def _moment(self, **changes):
        return {
            "kind": "oath", "speaker": "Elder Mira", "words": "I'll hold the gate.",
            "about": ["Thane"], "hearers": ["Thane"], **changes,
        }

    def _deliver(self, tracker, moments, *, typed="", narration="I'll hold the gate.", scope="scope"):
        from core.memory.story_moments import UtteranceSource, deliver_story_moments

        return deliver_story_moments(
            {"narration": narration, "story_moments": moments}, typed, tracker,
            UtteranceSource("turn-1", scope, "2026-01-01T00:00:00Z", 11), db_path="memory.db",
        )

    def _rows(self, sql):
        with closing(sqlite3.connect("memory.db")) as conn:
            return conn.execute(sql).fetchall()

    def _host(self):
        """Return the real host with its side-effecting globals patched for this test."""
        main = _import_main_owner()
        self.enterContext(patch.multiple(
            main,
            location_graph=None,
            json_file="transcript.json",
            needs_conversation_history_update=False,
            safe_json_dump=safe_json_dump,  # not main's: an earlier subTest may mock it
            colored=lambda text, _: text,
            debug=Mock(), info=Mock(), warning=Mock(), error=Mock(),
            is_creation_mode_active=Mock(return_value=False),
            handle_character_creation_response=Mock(return_value="not_candidate"),
            ENABLE_SEAMLESS_TRANSITION_POSTPROCESSOR=False,
            IncrementalLocationCompressor=Mock(return_value=Mock(
                should_compress=Mock(return_value=False))),
            action_handler=SimpleNamespace(process_action=Mock(return_value=True)),
            load_json_file=Mock(return_value={}),
            extract_atomic_tracked_transfer_pairs=lambda actions, _: ([], actions),
            get_ai_response=Mock(side_effect=AssertionError("unexpected provider call")),
            trace_combat_exit_complete=Mock(),
        ))
        self.enterContext(patch.object(
            main.process_ai_response, "_just_finished_combat", False, create=True,
        ))
        return main

    def _assert_loop_passes_raw_tagged_input(self):
        # Static check of the call site: the loop itself cannot run in a test.
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
        loop = next(node for node in tree.body if getattr(node, "name", None) == "main_game_loop")
        calls = [
            node.value for node in ast.walk(loop)
            if isinstance(node, ast.Assign)
            and [ast.unparse(target) for target in node.targets] == ["final_result"]
            and isinstance(node.value, ast.Call)
            and ast.unparse(node.value.func) == "process_ai_response"
        ]
        self.assertEqual(len(calls), 1)
        self.assertEqual([ast.unparse(arg) for arg in calls[0].args], [
            "ai_response_content", "party_tracker_data", "location_data", "conversation_history",
        ])
        self.assertEqual(
            {keyword.arg: ast.unparse(keyword.value) for keyword in calls[0].keywords},
            {"ordinary_player_input":
             "user_input_text if not should_inject_creation_prompt else None",
             None: "{'road': road} if road else {}"},
        )

    def test_ordinary_host_delivery_requires_confirmed_write(self):
        from core.validation.dm_response_validator import DMResponseValidator

        self._assert_loop_passes_raw_tagged_input()
        for count, write_ok, delivery_error in (
            (1, True, False), (4, True, False), (4, False, False), (1, True, True),
        ):
            with self.subTest(count=count, write_ok=write_ok,
                              delivery_error=delivery_error), isolated_campaign():
                tracker = self._campaign(count)
                roster_before = tracker["partyMembers"][:]
                typed = "[Thane]: I promise to stay."
                moment = self._moment(
                    speaker="Thane", words="I promise to stay.", hearers=["Thane", "Lyra"],
                )
                payload = {"narration": "Mira nods.", "story_moments": [moment]}
                host = self._host()
                if count == 4:
                    payload["actions"] = [{"updateTime": {"timeEstimate": 5}}]
                    host.action_handler.process_action.side_effect = (
                        lambda *_: tracker["partyMembers"].remove("Lyra")
                    )
                valid, fixed, reason = host.validate_json_structure(json.dumps(payload))
                self.assertTrue(valid, reason)
                valid, errors, parsed = DMResponseValidator().validate_response(fixed)
                self.assertTrue(valid, errors)
                self.assertEqual(parsed["story_moments"], [moment])
                if not write_ok:
                    host.safe_json_dump = Mock(return_value=False)
                original_delivery = story_moments.deliver_story_moments

                def deliver(*args):
                    self.assertTrue(Path("transcript.json").exists())
                    if delivery_error:
                        raise RuntimeError("delivery unavailable")
                    return original_delivery(*args, db_path="memory.db")

                history = [{"role": "user", "content": typed + "\nDM Note: extra"}]
                with patch.object(story_moments, "deliver_story_moments", side_effect=deliver) as delivery:
                    with redirect_stdout(io.StringIO()) as output:
                        host.process_ai_response(
                            fixed, tracker, {}, history, ordinary_player_input=typed,
                        )
                    self.assertIn("Dungeon Master: Mira nods.", output.getvalue())
                    self.assertNotIn("I promise", output.getvalue())
                    self.assertEqual(delivery.call_count, int(write_ok))
                events = self._rows("SELECT source_key FROM committed_events")
                if not write_ok:
                    self.assertEqual(events, [])
                    self.assertFalse(Path("transcript.json").exists())
                    self.assertEqual(history[-1]["content"], fixed)
                    continue
                saved = safe_read_json("transcript.json")[-1]
                self.assertEqual(saved, {"role": "assistant", "content": fixed})
                parsed_arg, typed_arg, tracker_arg, source = delivery.call_args.args
                self.assertEqual((parsed_arg, typed_arg), (parsed, typed))
                self.assertEqual(tracker_arg["partyMembers"], roster_before)
                self.assertEqual(source.source_key, sha256(
                    json.dumps(["scope", saved["content"]]).encode("utf-8")
                ).hexdigest())
                self.assertEqual(events, [] if delivery_error else [
                    (f"accepted_utterance:{source.source_key}:0",),
                ])
                if not delivery_error:
                    replay = deliver(*delivery.call_args.args)
                    self.assertEqual(replay.deliveries[0].status, "duplicate")
                    later = deliver(parsed_arg, typed_arg, tracker_arg,
                                    source._replace(source_order=source.source_order + 1))
                    self.assertEqual(later.deliveries[0].status, "conflict")
                    self.assertEqual(self._rows("SELECT source_key FROM committed_events"), events)

    def test_location_change_and_encounter_host_turns_deliver_npc_oaths(self):
        for count in (1, 4):
            for action_name in ("transitionLocation", "createEncounter"):
                with self.subTest(count=count, action=action_name), isolated_campaign():
                    tracker = self._campaign(count)
                    narration = "Elder Mira says, 'I'll hold the gate until you return.'"
                    moment = self._moment(words="I'll hold the gate until you return.")
                    payload = {
                        "narration": narration,
                        "story_moments": [moment],
                        "actions": [{
                            "action": action_name,
                            "parameters": {"newLocation": "North Gate"},
                        }],
                    }
                    host = self._host()
                    original_delivery = story_moments.deliver_story_moments

                    def deliver(*args):
                        return original_delivery(*args, db_path="memory.db")

                    with patch.object(
                        story_moments, "deliver_story_moments", side_effect=deliver
                    ) as delivery:
                        with redirect_stdout(io.StringIO()):
                            host.process_ai_response(
                                json.dumps(payload), tracker, {}, [],
                                ordinary_player_input="[Thane]: We leave now.",
                            )

                    delivery.assert_called_once()
                    parsed_response = delivery.call_args.args[0]
                    self.assertEqual(parsed_response["narration"], narration)
                    self.assertEqual(
                        self._rows("SELECT summary FROM memory_events"),
                        [("Elder Mira spoke an oath.",)],
                    )

    def test_combat_followup_does_not_deliver_original_response_oath(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                tracker = self._campaign(count)
                host = self._host()
                host.action_handler.process_action.return_value = {
                    "status": "needs_post_combat_narration",
                }
                host.get_ai_response = Mock(return_value=json.dumps({
                    "narration": "The clash is over.",
                    "actions": [],
                }))
                payload = {
                    "narration": "Elder Mira says, 'I'll hold the gate.'",
                    "story_moments": [self._moment()],
                    "actions": [{
                        "action": "createEncounter",
                        "parameters": {},
                    }],
                }

                with patch.object(story_moments, "deliver_story_moments") as delivery:
                    with redirect_stdout(io.StringIO()):
                        host.process_ai_response(
                            json.dumps(payload), tracker, {}, [],
                            ordinary_player_input="[Thane]: Fight them.",
                        )

                delivery.assert_not_called()

    def test_action_followup_terminal_outcomes_return_to_player(self):
        from utils.llm_router import GameLLMTerminalError
        from utils.turn_fallback import UNREACHABLE_LINE

        cases = ((count, kind, seamless) for count in (1, 4)
                 for kind in ("quota", "refusal", "content_filter")
                 for seamless in (False, True))
        for count, kind, seamless in cases:
            with self.subTest(count=count, kind=kind, seamless=seamless), isolated_campaign():
                tracker = self._campaign(count)
                host = self._host()
                host.ENABLE_SEAMLESS_TRANSITION_POSTPROCESSOR = seamless
                host.action_handler.process_action.return_value = (
                    {"needs_dm_response": True} if seamless else {"status": "needs_response"}
                )
                host.get_ai_response.side_effect = GameLLMTerminalError(kind)
                history = [{"role": "user", "content": "[Thane]: Go on."}]
                host.load_json_file.return_value = history
                payload = {
                    "narration": "The road leads north.",
                    "actions": [{
                        "action": "transitionLocation" if seamless else "updateTime",
                        "parameters": {},
                    }],
                }
                with redirect_stdout(io.StringIO()) as output:
                    result = host.process_ai_response(json.dumps(payload), tracker, {}, history)
                self.assertIsNone(result)
                self.assertEqual(output.getvalue().count(UNREACHABLE_LINE), 1)
                host.get_ai_response.assert_called_once_with(history)

    def test_combat_followup_terminal_outcome_returns_to_player(self):
        from utils.llm_router import GameLLMTerminalError
        from utils.turn_fallback import UNREACHABLE_LINE

        for count, kind in ((count, kind) for count in (1, 4)
                            for kind in ("quota", "refusal", "content_filter")):
            with self.subTest(count=count, kind=kind), isolated_campaign():
                tracker = self._campaign(count)
                host = self._host()
                host.action_handler.process_action.return_value = {
                    "status": "needs_post_combat_narration",
                }
                host.get_ai_response.side_effect = GameLLMTerminalError(kind)
                payload = {
                    "narration": "The fight ends.",
                    "actions": [{"action": "createEncounter", "parameters": {}}],
                }
                with redirect_stdout(io.StringIO()) as output:
                    result = host.process_ai_response(
                        json.dumps(payload), tracker, {}, [],
                        ordinary_player_input="[Thane]: Fight them.",
                    )
                self.assertIsNone(result)
                self.assertEqual(output.getvalue().count(UNREACHABLE_LINE), 1)
                host.get_ai_response.assert_called_once()
                host.trace_combat_exit_complete.assert_called_once_with()
                self.assertFalse(host.process_ai_response._just_finished_combat)

    def test_pending_module_archive_turn_delivers_npc_oath(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                tracker = self._campaign(count)
                pending_archive = {
                    "from_module": "Old Module",
                    "to_module": "New Module",
                    "party_tracker_data": tracker,
                }
                host = self._host()

                def process_action(action, *_):
                    if action.get("action") == "transitionLocation":
                        return {"response_data": {"pending_archive": pending_archive}}
                    return True

                host.action_handler.process_action.side_effect = process_action
                narration = "Elder Mira says, 'I'll hold the gate until you return.'"
                payload = {
                    "narration": narration,
                    "story_moments": [
                        self._moment(words="I'll hold the gate until you return.")
                    ],
                    "actions": [{
                        "action": "transitionLocation",
                        "parameters": {"newLocation": "North Gate"},
                    }],
                }
                original_delivery = story_moments.deliver_story_moments

                def deliver(*args):
                    return original_delivery(*args, db_path="memory.db")

                with patch(
                    "core.managers.campaign_manager.CampaignManager"
                ) as campaign_manager_class:
                    campaign_manager_class.return_value._archive_conversation_history.return_value = False
                    with patch.object(
                        story_moments, "deliver_story_moments", side_effect=deliver
                    ) as delivery:
                        with redirect_stdout(io.StringIO()):
                            host.process_ai_response(
                                json.dumps(payload), tracker, {}, [],
                                ordinary_player_input="[Thane]: We leave now.",
                            )

                delivery.assert_called_once()
                self.assertEqual(
                    delivery.call_args.args[0]["narration"], narration
                )
                self.assertEqual(
                    self._rows("SELECT summary FROM memory_events"),
                    [("Elder Mira spoke an oath.",)],
                )

    def test_nonordinary_host_responses_do_not_deliver(self):
        for count in (1, 4):
            for kind in (
                "startup_or_followup", "createNewModule", "levelUp",
                "creation", "error", "invalid_json",
            ):
                with self.subTest(count=count, kind=kind), isolated_campaign():
                    tracker = self._campaign(count)
                    host = self._host()
                    payload = {
                        "narration": "I'll hold the gate.",
                        "story_moments": [self._moment()],
                        "actions": [],
                    }
                    kwargs = {"ordinary_player_input": "[Thane]: Go on."}
                    if kind == "startup_or_followup":
                        kwargs.clear()
                    elif kind == "creation":
                        host.is_creation_mode_active.return_value = True
                    else:
                        payload["actions"] = [{
                            "action": kind if kind != "error" else "updateTime",
                            "parameters": {},
                        }]
                    if kind == "error":
                        host.action_handler.process_action.return_value = {
                            "status": "error",
                        }
                    response = "not JSON" if kind == "invalid_json" else json.dumps(payload)
                    with patch.object(story_moments, "deliver_story_moments") as delivery:
                        with redirect_stdout(io.StringIO()):
                            host.process_ai_response(response, tracker, {}, [], **kwargs)
                        delivery.assert_not_called()

    def test_transcript_writer_reports_actual_success_and_failure(self):
        with isolated_campaign():
            host = self._host()
            self.assertIs(host.save_conversation_history([]), True)
            host.safe_json_dump = Mock(return_value=False)
            self.assertIs(host.save_conversation_history([]), False)
            host.safe_json_dump = Mock(side_effect=OSError)
            self.assertIs(host.save_conversation_history([]), False)

    def test_npc_oath_preserves_spoken_fact_and_known_hearers_in_both_party_shapes(self):
        for count, witnesses in ((1, ["thane"]), (4, ["lyra", "thane"])):
            with self.subTest(count=count), isolated_campaign():
                tracker = self._campaign(count)
                moment = self._moment(hearers=["Thane", "Lyra"], about=["Unknown"])
                first = self._deliver(tracker, [moment], narration="Mira says: \u201cI\u2019LL hold\n the gate.\u201d")
                self.assertEqual(first.deliveries[0].status, "recorded")
                second = self._deliver(tracker, [moment], narration="Mira says: \u201cI\u2019LL hold\n the gate.\u201d")
                self.assertEqual(second.deliveries[0].status, "duplicate")
                self.assertEqual(first.deliveries[0].event_id, second.deliveries[0].event_id)
                self.assertEqual(self._rows(
                    "SELECT source_kind, source_key, source_order, attribution FROM committed_events"
                ), [("accepted_utterance", "accepted_utterance:turn-1:0", 11,
                     "individual" if count == 4 else "unresolved")])
                self.assertEqual(self._rows(
                    "SELECT opaque_id, link_role FROM memory_links JOIN entities USING(entity_id)"
                    " ORDER BY link_role, opaque_id"
                ), [("elder mira", "actor"), *((name, "witness") for name in witnesses)])
                summary, detail = self._rows("SELECT summary, detail_json FROM memory_events")[0]
                self.assertEqual(summary, "Elder Mira spoke an oath.")
                self.assertEqual(json.loads(detail), {
                    **moment, "unresolved_about": ["Unknown"],
                    "unresolved_hearers": ["Lyra"] if count == 1 else [],
                })

    def test_c03_one_npc_keeps_pc_attribution_separate_from_legacy_fallback(self):
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                tracker = self._campaign(count)
                self.assertIsNotNone(pc_manager.replace_party_tracker_data(tracker))
                self.assertTrue(safe_write_json("journal.json", [{
                    "timestamp": "2026-01-01T00:00:00Z", "content": "The gate remains shut.",
                }]))
                legacy = backfill_memory_db_from_histories("memory.db", sources=["journal"])
                self.assertEqual(legacy["status"], "success", legacy)
                self.assertEqual(self._rows("SELECT event_id FROM memory_links"), [])
                self.assertEqual(self._rows("SELECT event_id FROM committed_events"), [])
                # Simulate an older database that already contained an inferred witness.
                with closing(sqlite3.connect("memory.db")) as conn, conn:
                    conn.execute(
                        "INSERT INTO memory_links (event_id, entity_id, link_role, link_salience, metadata_json)"
                        " SELECT event_id, entity_id, 'witness', 0.2, '{\"inferred\":true}'"
                        " FROM memory_events CROSS JOIN entities WHERE opaque_id='thane'"
                    )
                self.assertEqual(self._rows(
                    "SELECT opaque_id, link_role, json_extract(memory_links.metadata_json, '$.inferred')"
                    " FROM memory_links JOIN entities USING(entity_id)"
                ), [("thane", "witness", 1)])

                result = self._deliver(tracker, [
                    self._moment(about=["Thane"], hearers=["Thane"]),
                    self._moment(words="I'll return your favor.", about=["Lyra"], hearers=["Lyra"]),
                    self._moment(words="I'll keep watch alone.", about=["Thane"], hearers=[]),
                ], narration="I'll hold the gate. I'll return your favor. I'll keep watch alone.")
                self.assertEqual([event.status for event in result.deliveries], ["recorded"] * 3)
                self.assertEqual(self._rows(
                    "SELECT source_key, attribution, link_role, opaque_id FROM committed_events"
                    " JOIN memory_links USING(event_id) JOIN entities USING(entity_id)"
                    " ORDER BY source_key, link_role, opaque_id"
                ), [
                    ("accepted_utterance:turn-1:0", "individual", "actor", "elder mira"),
                    ("accepted_utterance:turn-1:0", "individual", "subject", "thane"),
                    ("accepted_utterance:turn-1:0", "individual", "witness", "thane"),
                    ("accepted_utterance:turn-1:1", "individual" if count == 4 else "unresolved",
                     "actor", "elder mira"),
                    ("accepted_utterance:turn-1:1", "individual" if count == 4 else "unresolved",
                     "subject", "lyra"),
                    *([("accepted_utterance:turn-1:1", "individual", "witness", "lyra")] if count == 4 else []),
                    ("accepted_utterance:turn-1:2", "unresolved", "actor", "elder mira"),
                    ("accepted_utterance:turn-1:2", "unresolved", "subject", "thane"),
                ])
                self.assertEqual(self._rows(
                    "SELECT COUNT(*) FROM memory_links WHERE event_id NOT IN (SELECT event_id FROM committed_events)"
                ), [(1,)])

    def test_pc_requires_own_input_even_if_narration_or_another_player_has_the_words(self):
        with isolated_campaign():
            tracker = self._campaign(4)
            moment = self._moment(speaker="Thane", about=[], hearers=[])
            for typed in ("[Thane]: I wait.", "[Lyra]: I'll hold the gate.",
                          "[Lyra]: I wait.\n[Thane]: I'll hold the gate.", "I'll hold the gate."):
                with self.subTest(typed=typed):
                    self.assertEqual(self._deliver(tracker, [moment], typed=typed).drops,
                                     {"words_not_in_player_input": 1})
            self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])
            result = self._deliver(tracker, [moment], typed="[Thane]: \u2018I\u2019ll hold\n the gate.\u2019",
                                   narration="Thane stays silent in the narration.")
            self.assertEqual(result.deliveries[0].status, "recorded")
            self.assertEqual(self._rows("SELECT attribution FROM committed_events"), [("unresolved",)])
            self.assertEqual(self._rows(
                "SELECT opaque_id, link_role FROM memory_links JOIN entities USING(entity_id)"
            ), [("thane", "actor")])

    def test_typed_evidence_only_and_drop_counts(self):
        with isolated_campaign():
            tracker = self._campaign()
            self.assertEqual(self._deliver(tracker, None).drops, {"malformed_story_moments": 1})
            result = self._deliver(tracker, [
                self._moment(kind="rumour"), self._moment(speaker="Unsheeted NPC"),
                self._moment(about="Thane"), self._moment(),
            ])
            self.assertEqual(result.drops, {
                "unknown_kind": 1, "unresolved_speaker": 1, "malformed_entry": 1, "limit": 1,
            })
            self.assertEqual(self._deliver(tracker, [self._moment()], narration="Nothing said.").drops,
                             {"words_not_in_narration": 1})
            self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])
            result = self._deliver(tracker, [self._moment()] * 5)
            self.assertEqual(result.drops, {"limit": 2})
            self.assertEqual([event.status for event in result.deliveries], ["recorded"] * 3)

    def _offer(self, kind, words, speaker="Thane"):
        return {"kind": kind, "speaker": speaker, "words": words}

    def test_player_offers_are_recorded_from_the_players_own_words(self):
        typed = "[Thane]: My uncle Tobin runs the mill.  We go \u201cNorth\u201d first."
        for count in (1, 4):
            with self.subTest(count=count), isolated_campaign():
                tracker = self._campaign(count)
                offers = [
                    self._offer("introduction", "my uncle tobin runs the mill."),
                    self._offer("decision", 'We go "north" first.'),
                ]
                result = self._deliver(tracker, offers, typed=typed, narration="Thane speaks.")
                self.assertEqual(result.drops, {})
                self.assertEqual([event.status for event in result.deliveries], ["recorded"] * 2)
                self.assertEqual(self._rows(
                    "SELECT event_type, summary, persistence_class, importance FROM memory_events"
                    " ORDER BY event_type"
                ), [
                    ("decision", "Thane made a decision.", "ambient", 0),
                    ("introduction", "Thane introduced something.", "ambient", 0),
                ])
                self.assertEqual(self._rows(
                    "SELECT opaque_id, link_role FROM memory_links JOIN entities USING(entity_id)"
                ), [("thane", "actor")] * 2)
                replay = self._deliver(tracker, offers, typed=typed, narration="Thane speaks.")
                self.assertEqual([event.status for event in replay.deliveries], ["duplicate"] * 2)

    def test_player_offer_needs_one_known_player_and_their_own_words(self):
        words = "The bridge is rotten."
        cases = (
            ("Lyra", f"[Thane]: {words}", "words_not_in_player_input"),
            ("Thane", "[Thane]: The bridge is fine.", "words_not_in_player_input"),
            ("Thane", words, "words_not_in_player_input"),
            ("Thane", "", "words_not_in_player_input"),
            ("Elder Mira", f"[Elder Mira]: {words}", "speaker_not_player"),
            ("Thane and Lyra", f"[Thane]: {words}", "unresolved_speaker"),
            ("Narrator", f"[Thane]: {words}", "unresolved_speaker"),
        )
        for kind in ("introduction", "decision"):
            for speaker, typed, reason in cases:
                with self.subTest(kind=kind, speaker=speaker, typed=typed), isolated_campaign():
                    tracker = self._campaign(4)
                    with patch.object(story_moments, "warning") as logged:
                        result = self._deliver(
                            tracker, [self._offer(kind, words, speaker)], typed=typed, narration=words,
                        )
                    self.assertEqual(result.drops, {reason: 1})
                    self.assertIn(reason, logged.call_args.args[0])
                    self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])

    def test_two_sheets_with_one_name_are_ambiguous_for_offers(self):
        with isolated_campaign():
            tracker = self._campaign()
            self.assertTrue(safe_write_json("characters/other-thane.json", {
                "name": "Thane", "character_id": "other-thane", "type": "player",
            }))
            with patch.object(story_moments, "warning") as logged:
                result = self._deliver(
                    tracker, [self._offer("decision", "We wait.")], typed="[Thane]: We wait.",
                )
            self.assertEqual(result.drops, {"unresolved_speaker": 1})
            logged.assert_called_once()
            self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])

    def test_player_offers_are_capped_and_never_fail_the_turn(self):
        with isolated_campaign():
            tracker = self._campaign()
            words = ["One gate.", "Two gates.", "Three gates.", "Four gates."]
            offers = [self._offer("introduction", item) for item in words]
            typed = f"[Thane]: {' '.join(words)}"
            with closing(sqlite3.connect("memory.db")) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                busy = self._deliver(tracker, offers[:1], typed=typed)
                self.assertEqual(busy.drops, {"storage_unavailable": 1})
            result = self._deliver(tracker, offers, typed=typed)
            self.assertEqual(result.drops, {"limit": 1})
            self.assertEqual([event.status for event in result.deliveries], ["recorded"] * 3)

    def test_wrong_scope_and_generic_assistant_prose_create_no_events(self):
        from core.memory.story_moments import UtteranceSource, deliver_story_moments

        with isolated_campaign():
            tracker = self._campaign()
            result = deliver_story_moments(
                {"narration": "Elder Mira says: I'll hold the gate."}, "", tracker,
                UtteranceSource("turn-1", "scope", "2026-01-01T00:00:00Z", 11), db_path="memory.db",
            )
            self.assertEqual(result.deliveries, ())
            result = deliver_story_moments(
                {"narration": "I'll hold the gate.", "story_moments": [self._moment()]},
                "", tracker, None, db_path="memory.db",
            )
            self.assertEqual(result.drops, {"invalid_source": 1})
            self.assertEqual(self._deliver(tracker, [self._moment()], scope="wrong").drops,
                             {"wrong_campaign_scope": 1})
            self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])

    def test_normalized_roster_and_player_tag_match_full_display_name(self):
        names = (("Thane Ironfist", "thane_ironfist"), ("Keira O'Neil", "keira_o_neil"))
        for count in (1, 4):
            for name, normalized in names:
                with self.subTest(count=count, name=name), isolated_campaign():
                    tracker = self._campaign(count)
                    tracker["partyMembers"][0] = normalized
                    self.assertTrue(safe_write_json(f"characters/{normalized}.json", {
                        "name": name, "character_id": "speaker-pc", "type": "player",
                    }))
                    moment = self._moment(speaker=name, about=[], hearers=[name])
                    result = self._deliver(tracker, [moment], typed=f"[{normalized}]: {moment['words']}",
                                           narration="Silence.")
                    self.assertEqual(result.drops, {})
                    self.assertEqual(result.deliveries[0].status, "recorded")
                    self.assertEqual(self._rows("SELECT attribution FROM committed_events"), [("individual",)])
                    self.assertEqual(self._rows(
                        "SELECT opaque_id, link_role FROM memory_links JOIN entities USING(entity_id)"
                        " ORDER BY link_role"
                    ), [("speaker-pc", "actor"), ("speaker-pc", "witness")])

    def test_ambiguous_names_are_not_guessed(self):
        with isolated_campaign():
            tracker = self._campaign()
            self.assertTrue(safe_write_json("characters/other-thane.json", {
                "name": "Thane", "character_id": "other-thane", "type": "player",
            }))
            result = self._deliver(tracker, [self._moment(speaker="Thane"), self._moment()])
            self.assertEqual(result.drops, {"unresolved_speaker": 1})
            self.assertEqual([event.status for event in result.deliveries], ["unresolved", "recorded"])
            self.assertEqual(self._rows("SELECT link_role FROM memory_links"), [("actor",)])
            detail = json.loads(self._rows("SELECT detail_json FROM memory_events")[0][0])
            self.assertEqual(detail["unresolved_hearers"], ["Thane"])
            self.assertEqual(detail["unresolved_about"], ["Thane"])

    def test_busy_delivery_leaves_transcript_success_independent_of_memory(self):
        with isolated_campaign():
            tracker = self._campaign()
            with closing(sqlite3.connect("memory.db")) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                result = self._deliver(tracker, [self._moment()])
                self.assertEqual(result.deliveries[0].status, "not_delivered")
                self.assertEqual(result.drops, {"storage_unavailable": 1})
            self.assertEqual(self._rows("SELECT event_id FROM memory_events"), [])
            self.assertEqual(self._deliver(tracker, [self._moment()]).deliveries[0].status, "recorded")


class TestNextNarratorRequest(unittest.TestCase):
    """What the Narrator is actually sent on the very next turn."""

    WORDS = "I will hold the gate."

    def _request(self, size, setup=None):
        from scripts.test_prompt_assembly_goldens import _run_narrator_case

        return _run_narrator_case(size, "ordinary", setup=setup)["messages"]

    def _lines(self, messages):
        blocks = [msg["content"] for msg in messages
                  if msg["content"].startswith("=== COMMITTED CONTINUITY ===")]
        self.assertEqual(len(blocks), 1)
        return [line for line in blocks[0].splitlines() if line.startswith("- ")]

    def _prepare(self, tracker):
        """Campaign DB, live sheets for the party, an NPC and an absent PC."""
        campaign = safe_read_json("modules/campaign.json") or {}
        self.assertTrue(safe_write_json(
            "modules/campaign.json", {**campaign, "campaign_instance_id": "scope"},
        ))
        self.assertTrue(memory_db.init_memory_db(memory_db.DEFAULT_MEMORY_DB_PATH))
        Path("characters").mkdir(exist_ok=True)
        for name in [*tracker["partyMembers"], "Mira", "Absent PC"]:
            path = Path(f"characters/{name.lower().replace(' ', '_')}.json")
            sheet = safe_read_json(path) if path.exists() else {}
            self.assertTrue(safe_write_json(path, {
                "status": "alive", **sheet, "name": name, "character_id": name,
                "type": "npc" if name == "Mira" else "player",
            }))

    def _life(self, seq, kind, witnesses=(), supersedes=None, stamp=None, subject="Acheron"):
        from core.memory.committed_events import record_committed_event

        before, after = ("alive", "dead") if kind == "died" else ("dead", "alive")
        stamp = stamp or f"2026-01-01T00:00:0{seq}Z"
        result = record_committed_event(
            memory_db.DEFAULT_MEMORY_DB_PATH, source_kind="life_transition",
            source_key=f"life-{seq}", campaign_scope="scope", source_ts=stamp, source_order=seq,
            event_kind=kind, verification_class="canonical_commit", subjects=(subject,),
            witnesses=witnesses, attribution="individual" if witnesses else "unresolved",
            supersedes_event_id=supersedes, summary=kind, payload={"transition_id": f"life-{seq}", "transition": kind,
                                   "seq": seq, "timestamp": stamp,
                                   "before": {"status": before, "failures": 0},
                                   "after": {"status": after, "failures": 0}},
        )
        self.assertEqual(result.status, "recorded")
        return result.event_id

    def _oath(self, tracker, hearers):
        from core.memory.story_moments import UtteranceSource, deliver_story_moments

        result = deliver_story_moments(
            {"narration": self.WORDS, "story_moments": [{
                "kind": "oath", "speaker": "Mira", "words": self.WORDS,
                "about": ["Acheron"], "hearers": hearers,
            }]}, "", tracker, UtteranceSource("turn-2", "scope", "2026-01-01T00:00:03Z", 3),
        )
        self.assertEqual(result.deliveries[0].status, "recorded")

    def test_death_then_resurrection_is_ordered_plain_english(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died", ("Mira",))
            self._life(2, "resurrected")

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lines(self._request(size, setup)), [
                    "- Acheron died earlier but is alive now. (seen by: Mira)",
                    "- Acheron was brought back from death earlier and is alive now.",
                ])

    def test_current_sheet_wins_over_the_latest_recorded_event(self):
        cases = (
            (("died",), "alive", ["- Acheron died earlier but is alive now."]),
            (("died", "resurrected"), "dead", [
                "- Acheron died earlier and is dead now.",
                "- Acheron was brought back from death earlier but is dead now.",
            ]),
        )
        for size in (1, 4):
            for kinds, status, expected in cases:
                def setup(tracker):
                    self._prepare(tracker)
                    for seq, kind in enumerate(kinds, 1):
                        self._life(seq, kind)
                    # A raw edit: the sheet disagrees with the journal (no new event).
                    path = Path("characters/acheron.json")
                    path.write_text(json.dumps({**safe_read_json(path), "status": status}))

                with self.subTest(size=size, status=status):
                    self.assertEqual(self._lines(self._request(size, setup)), expected)

    def test_spoken_oath_names_only_the_hearers_who_were_there(self):
        for size, hearers in ((1, ["Acheron"]), (4, ["Acheron", "Vitreol"])):
            def setup(tracker):
                self._prepare(tracker)
                self._oath(tracker, [*hearers, "Missing", "Absent PC"])

            with self.subTest(size=size):
                line, = self._lines(self._request(size, setup))
                prefix = f'- Mira swore to Acheron: "{self.WORDS}" (heard by: '
                self.assertTrue(line.startswith(prefix), line)
                self.assertCountEqual(line.removeprefix(prefix).rstrip(")").split(", "), hearers)

    def test_oath_without_hearers_claims_no_knowledge(self):
        def setup(tracker):
            self._prepare(tracker)
            self._oath(tracker, [])

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lines(self._request(size, setup)),
                                 [f'- Mira swore to Acheron: "{self.WORDS}"'])

    def test_correction_is_said_in_words(self):
        def setup(tracker):
            self._prepare(tracker)
            first = self._life(1, "died")
            self._life(2, "resurrected", supersedes=first)

        self.assertEqual(self._lines(self._request(1, setup)), [
            "- An earlier record that Acheron died was later corrected; their state now: alive.",
            "- Acheron was brought back from death earlier and is alive now."
            " (This corrects an earlier record.)",
        ])

    def test_overflow_is_bounded_and_said_out_loud(self):
        def setup(tracker):
            self._prepare(tracker)
            for seq in range(1, 27):
                stamp = f"2026-01-01T00:00:{seq:02d}Z"
                self._life(seq, "died" if seq % 2 else "resurrected", stamp=stamp)

        messages = self._request(4, setup)
        block, = [msg["content"] for msg in messages
                  if msg["content"].startswith("=== COMMITTED CONTINUITY ===")]
        self.assertEqual(len(self._lines(messages)), 24)
        self.assertIn("This list is incomplete", block)
        self.assertLessEqual(len(block), 4096)

    def _offer(self, tracker, kind, words, order=1, speaker="Acheron"):
        from core.memory.story_moments import UtteranceSource, deliver_story_moments

        result = deliver_story_moments(
            {"narration": "So be it.",
             "story_moments": [{"kind": kind, "speaker": speaker, "words": words}]},
            f"[{speaker}]: {words}", tracker,
            UtteranceSource(f"offer-{order}", "scope", f"2026-01-02T00:00:{order:02d}Z", order),
        )
        self.assertEqual(result.deliveries[0].status, "recorded")

    def test_player_offer_returns_after_save_and_reload_with_credit(self):
        from updates.save_game_manager import SaveGameManager

        def setup(tracker):
            self._prepare(tracker)
            typed = "[Acheron]: My sister Ilse keeps the ferry, and we go there first."
            response = {"narration": "The ferry it is.", "story_moments": [
                {"kind": "introduction", "speaker": "Acheron", "words": "My sister Ilse keeps the ferry"},
                {"kind": "decision", "speaker": "Acheron", "words": "we go there first"},
            ]}
            turn = story_moments.capture_story_moment_turn(response, typed, tracker)
            entry = {"role": "assistant", "content": json.dumps(response)}
            story_moments.save_accepted_story_moment_turn(
                lambda history: safe_write_json("transcript.json", history),
                [entry], entry, response, turn,
            )
            save = SaveGameManager()
            with (
                patch.object(save, "get_save_directory", return_value="modules/saved_games"),
            ):
                ok, message = save.create_save_game()
                self.assertTrue(ok, message)
                saved = next(Path("modules/saved_games").iterdir())
                os.remove(memory_db.DEFAULT_MEMORY_DB_PATH)
                ok, message = save.restore_save_game(saved.name)
                self.assertTrue(ok, message)

        for size in (1, 4):
            with self.subTest(size=size):
                messages = self._request(size, setup)
                self.assertEqual(self._lines(messages), [
                    '- Acheron\'s player introduced: "My sister Ilse keeps the ferry"',
                    '- Acheron\'s player decided: "we go there first"',
                ])
                block, = [msg["content"] for msg in messages
                          if msg["content"].startswith("=== COMMITTED CONTINUITY ===")]
                self.assertIn("not settled fact", block)

    def test_offers_never_crowd_out_deaths_returns_or_oaths(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died")
            self._oath(tracker, [])
            for order in range(1, 31):
                self._offer(tracker, "introduction", f"Stone {order} is here.", order)

        for size in (1, 4):
            with self.subTest(size=size), patch(
                "core.memory.narrator_continuity.warning"
            ) as logged:
                lines = self._lines(self._request(size, setup))
                self.assertEqual(len(lines), 24)
                self.assertIn("Acheron died earlier", lines[0])
                self.assertTrue(lines[1].startswith("- Mira swore"), lines)
                # Newest offers fill what is left, still oldest first.
                self.assertEqual(lines[2:], [
                    f'- Acheron\'s player introduced: "Stone {order} is here."'
                    for order in range(9, 31)
                ])
                logged.assert_not_called()

    def _moment(self, tracker, order, kind, speaker, words, hearers=None):
        """One story moment per utterance: oaths are narrated NPC words, the rest typed PC words."""
        from core.memory.story_moments import UtteranceSource, deliver_story_moments

        moment = {"kind": kind, "speaker": speaker, "words": words}
        if hearers is not None:
            moment.update(about=["Acheron"], hearers=hearers)
        narration, typed = (words, "") if kind == "oath" else ("So be it.", f"[{speaker}]: {words}")
        result = deliver_story_moments(
            {"narration": narration, "story_moments": [moment]}, typed,
            # Recorded elsewhere, so these tier-order cases see no same-place match.
            {**tracker, "worldConditions": {**tracker["worldConditions"], "currentLocationId": "LOC02"}},
            UtteranceSource(f"moment-{order}", "scope", f"2026-01-02T00:00:{order:02d}Z", order),
        )
        self.assertEqual(result.deliveries[0].status, "recorded")

    def test_old_death_survives_newer_oaths_and_player_lines(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died", stamp="2026-01-01T00:00:01Z")
            for order in range(1, 31):
                self._moment(tracker, order, "oath", "Mira", f"Oath {order} holds.", hearers=[])
            for order in range(31, 51):
                self._moment(tracker, order, "introduction", "Acheron", f"Stone {order} is here.")
            path = Path("characters/acheron.json")
            path.write_text(json.dumps({**safe_read_json(path), "status": "dead"}))

        for size in (1, 4):
            with self.subTest(size=size):
                messages = self._request(size, setup)
                self.assertEqual(self._lines(messages), [
                    "- Acheron died earlier and is dead now.",
                    *[f'- Mira swore to Acheron: "Oath {order} holds."' for order in range(8, 31)],
                ])
                block, = [msg["content"] for msg in messages
                          if msg["content"].startswith("=== COMMITTED CONTINUITY ===")]
                self.assertIn("This list is incomplete", block)

    def test_newest_life_event_per_character_survives_newer_life_events_of_another(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died", stamp="2026-01-01T00:00:01Z")
            for seq in range(2, 32):
                kind = "died" if seq % 2 == 0 else "resurrected"
                self._life(seq, kind, subject="Mira", stamp=f"2026-01-01T00:00:{seq:02d}Z")
            path = Path("characters/acheron.json")
            path.write_text(json.dumps({**safe_read_json(path), "status": "dead"}))

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup))
                self.assertEqual(len(lines), 24)
                self.assertEqual(lines[0], "- Acheron died earlier and is dead now.")
                self.assertEqual(
                    lines[-1], "- Mira was brought back from death earlier and is alive now.")

    def test_oaths_outrank_newer_player_lines(self):
        def setup(tracker):
            self._prepare(tracker)
            for order in range(1, 6):
                self._moment(tracker, order, "oath", "Mira", f"Oath {order} holds.", hearers=[])
            for order in range(6, 36):
                self._moment(tracker, order, "introduction", "Acheron", f"Stone {order} is here.")

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lines(self._request(size, setup)), [
                    *[f'- Mira swore to Acheron: "Oath {order} holds."' for order in range(1, 6)],
                    *[f'- Acheron\'s player introduced: "Stone {order} is here."'
                      for order in range(17, 36)],
                ])

    def test_early_introduction_survives_thirty_newer_decisions(self):
        intro = '- Acheron\'s player introduced: "My sister Ilse keeps the ferry."'

        def setup(tracker):
            self._prepare(tracker)
            self._moment(tracker, 1, "introduction", "Acheron", "My sister Ilse keeps the ferry.")
            for order in range(2, 32):
                self._moment(tracker, order, "decision", "Acheron", f"Gate {order} is ours.")

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup))
                self.assertEqual(lines[0], intro)
                self.assertIn('- Acheron\'s player decided: "Gate 31 is ours."', lines)

    def test_overflow_is_debug_only_while_real_failures_still_warn(self):
        def setup(tracker):
            self._prepare(tracker)
            for seq in range(1, 27):
                self._life(seq, "died" if seq % 2 else "resurrected",
                           stamp=f"2026-01-01T00:00:{seq:02d}Z")

        def unreadable(tracker):
            self._prepare(tracker)
            Path(memory_db.DEFAULT_MEMORY_DB_PATH).write_text("not a database")

        for size in (1, 4):
            with self.subTest(size=size, case="overflow"), patch(
                "core.memory.narrator_continuity.warning"
            ) as warned, patch("core.memory.narrator_continuity.debug") as debugged:
                self.assertEqual(len(self._lines(self._request(size, setup))), 24)
                warned.assert_not_called()
                debugged.assert_called()
            with self.subTest(size=size, case="unreadable"), patch(
                "core.memory.narrator_continuity.warning"
            ) as warned:
                self._request(size, unreadable)
                warned.assert_called_once()

    def test_offers_stay_out_of_campaign_milestones(self):
        from core.memory.memory_retrieval import build_campaign_milestones

        with isolated_campaign():
            tracker = {"partyMembers": ["Acheron"]}
            self._prepare(tracker)
            self._offer(tracker, "decision", "We hold.")
            with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
                entity, = conn.execute("SELECT entity_id FROM entities").fetchone()
            self.assertEqual(build_campaign_milestones([entity]), "")

    def test_json_only_restart_keeps_the_game_going(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died")
            os.remove(memory_db.DEFAULT_MEMORY_DB_PATH)

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._request(size), self._request(size, setup))

    def test_no_events_or_unreadable_db_add_only_the_static_instruction(self):
        def unreadable(tracker):
            self._prepare(tracker)
            Path(memory_db.DEFAULT_MEMORY_DB_PATH).write_text("not a database")

        for size in (1, 4):
            with self.subTest(size=size):
                baseline = self._request(size)
                self.assertFalse(any("=== COMMITTED CONTINUITY ===" in msg["content"]
                                     for msg in baseline))
                self.assertEqual(
                    sum(msg["content"] == STORY_MOMENT_INSTRUCTION for msg in baseline), 1,
                )
                self.assertEqual(baseline, self._request(size, unreadable))
                self.assertEqual(baseline, self._request(size, self._prepare))


class TestSceneRecall(unittest.TestCase):
    """Scene-matched events in the final outbound messages (v2-long-memory 1.1)."""

    _prepare = TestNextNarratorRequest._prepare
    _life = TestNextNarratorRequest._life
    _lines = TestNextNarratorRequest._lines
    AREA = "modules/Prompt_Assembly_Golden/areas/AREA01.json"
    OATH = '- Mira swore an oath: "I will watch the ford." (heard by: Acheron)'

    def _request(self, size, setup, typed="I look around."):
        import scripts.test_prompt_assembly_goldens as goldens

        write = goldens._write_narrator_fixture

        def with_typed(*args):
            fixture = write(*args)
            fixture[2].append(goldens.main.build_active_pc_user_message(
                f"Dungeon Master Note: carry on. Player: [Acheron]: {typed}",
                {"active_character": "Acheron"},
            ))
            return fixture

        with patch.object(goldens, "_write_narrator_fixture", with_typed):
            return goldens._run_narrator_case(size, "ordinary", setup=setup)["messages"]

    def _unmatched(self, size, setup, typed="I look around."):
        import scripts.test_prompt_assembly_goldens as goldens

        # The object main calls; a fresh import can be a different one.
        with patch.object(goldens.main.prompt_assembly, "build_scene_cues", return_value=None):
            return self._request(size, setup, typed)

    def _said(self, tracker, order, words, kind="oath", speaker="Mira",
              about=(), hearers=(), location="LOC02", scope="scope"):
        world = {**tracker["worldConditions"], "currentLocationId": location}
        spoken_by_npc = speaker == "Mira"
        result = story_moments.deliver_story_moments(
            {"narration": words if spoken_by_npc else "So be it.", "story_moments": [{
                "kind": kind, "speaker": speaker, "words": words,
                "about": list(about), "hearers": list(hearers),
            }]},
            "" if spoken_by_npc else f"[{speaker}]: {words}",
            {**tracker, "worldConditions": world},
            story_moments.UtteranceSource(
                f"scene-{scope}-{order}", scope,
                f"2026-01-02T00:{order // 60:02d}:{order % 60:02d}Z", order,
            ),
        )
        self.assertEqual(result.deliveries[0].status, "recorded", result)

    def _crowd(self, tracker, count=30):
        for order in range(100, 100 + count):
            self._said(tracker, order, f"Filler {order} holds.")

    def _old(self, **changes):
        """One early event buried under a full block of newer oaths."""
        def setup(tracker):
            self._prepare(tracker)
            self._said(tracker, 1, **{"words": "I will watch the ford.", "hearers": ["Acheron"], **changes})
            self._crowd(tracker)

        return setup

    def _add_area_npc(self, name):
        area = safe_read_json(self.AREA)
        area["locations"][0]["npcs"] = [{"name": name}]
        self.assertTrue(safe_write_json(self.AREA, area))

    def test_old_oath_returns_when_the_player_names_its_subject(self):
        for size in (1, 4):
            with self.subTest(size=size):
                setup = self._old(about=["Brannoc"])
                self.assertNotIn(self.OATH, self._lines(self._unmatched(size, setup)))
                lines = self._lines(self._request(size, setup, "Is Brannoc still alive?"))
                self.assertEqual(lines[0], self.OATH)
                self.assertEqual(len(lines), 24)

    def test_old_player_invention_returns_with_its_credit(self):
        setup = self._old(
            words="The Salt Lantern is my uncle's inn.", kind="introduction",
            speaker="Acheron", about=["the Salt Lantern"], hearers=[],
        )
        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup, "We head for the salt lantern."))
                self.assertEqual(
                    lines[0], '- Acheron\'s player introduced: "The Salt Lantern is my uncle\'s inn."')

    def test_invention_named_in_about_returns_through_the_real_path(self):
        words = "My aunt tends a blue light by the quay."

        def setup(tracker):
            self._prepare(tracker)
            elsewhere = {**tracker, "worldConditions": {
                **tracker["worldConditions"], "currentLocationId": "LOC02"}}
            response = {"narration": "So be it.", "story_moments": [{
                "kind": "introduction", "speaker": "Acheron", "words": words,
                "about": ["the Blue Lantern"],
            }]}
            turn = story_moments.capture_story_moment_turn(response, f"[Acheron]: {words}", elsewhere)
            entry = {"role": "assistant", "content": json.dumps(response)}
            story_moments.save_accepted_story_moment_turn(
                lambda _history: True, [entry], entry, response, turn)
            self._crowd(tracker)

        line = f'- Acheron\'s player introduced: "{words}"'
        for size in (1, 4):
            with self.subTest(size=size):
                self.assertNotIn(line, self._lines(self._unmatched(size, setup)))
                messages = self._request(size, setup, "Where is the Blue Lantern?")
                self.assertIn(line, self._lines(messages))
                instruction, = [msg["content"] for msg in messages
                                if msg["content"].startswith("=== STORY MOMENTS ===")]
                self.assertIn(
                    'For an introduction or decision, "about" names the people, places or things '
                    "it concerns, as the player typed them.", instruction)

    def test_back_at_the_same_place(self):
        for size in (1, 4):
            with self.subTest(size=size):
                setup = self._old(location="LOC01")
                self.assertNotIn(self.OATH, self._lines(self._unmatched(size, setup)))
                self.assertEqual(self._lines(self._request(size, setup))[0], self.OATH)

    def test_present_npc_matches_without_being_credited_as_a_hearer(self):
        def setup(tracker):
            self._old(about=["Brannoc"])(tracker)
            self._add_area_npc("Old Brannoc")

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lines(self._request(size, setup))[0], self.OATH)

    def test_present_companion_matches(self):
        def setup(tracker):
            self._old(about=["Brannoc"])(tracker)
            tracker["partyNPCs"] = [{"name": "Brannoc"}]
            self.assertIsNotNone(pc_manager.replace_party_tracker_data(tracker))

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lines(self._request(size, setup))[0], self.OATH)

    def test_another_campaign_is_excluded(self):
        def setup(tracker):
            self._old()(tracker)
            campaign = safe_read_json("modules/campaign.json")
            self.assertTrue(safe_write_json(
                "modules/campaign.json", {**campaign, "campaign_instance_id": "other"}))
            self._said(tracker, 2, "Brannoc is mine.", about=["Brannoc"], location="LOC01",
                       scope="other")
            self.assertTrue(safe_write_json("modules/campaign.json", campaign))

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(
                    self._request(size, setup, "Brannoc?"), self._unmatched(size, setup, "Brannoc?"))

    def test_bytes_unchanged_with_no_match_or_when_everything_fits(self):
        def all_fit(tracker):
            self._prepare(tracker)
            self._said(tracker, 1, "I will watch the ford.", about=["Brannoc"])
            self._said(tracker, 2, "Later oath.")

        for size in (1, 4):
            for case, setup, typed in (
                ("no match", self._old(about=["Brannoc"]), "I look around."),
                ("all fit", all_fit, "Brannoc?"),
            ):
                with self.subTest(size=size, case=case):
                    self.assertEqual(
                        self._request(size, setup, typed), self._unmatched(size, setup, typed))

    def test_unreadable_area_file_leaves_the_other_scene_facts(self):
        import scripts.test_prompt_assembly_goldens as goldens

        cue_globals = goldens.main.prompt_assembly.build_scene_cues.__globals__

        def setup(tracker):
            self._old(about=["Brannoc"])(tracker)
            self._add_area_npc("Brannoc")
            Path("broken.json").write_text("not json")

        broken = SimpleNamespace(get_area_path=lambda _area: "broken.json")
        for size in (1, 4):
            with self.subTest(size=size), patch.dict(
                cue_globals, {"ModulePathManager": lambda _module: broken},
            ):
                self.assertEqual(self._request(size, setup), self._unmatched(size, setup))
                self.assertEqual(self._lines(self._request(size, setup, "Brannoc?"))[0], self.OATH)

    def test_party_names_count_only_when_typed(self):
        def setup(tracker):
            self._old(about=["Acheron"])(tracker)
            self._add_area_npc("Acheron")

        for size in (1, 4):
            with self.subTest(size=size):
                # The "[Acheron]:" tag on the input is not a typed name.
                self.assertEqual(self._request(size, setup), self._unmatched(size, setup))
                lines = self._lines(self._request(size, setup, "Acheron remembers."))
                self.assertEqual(lines[0], self.OATH.replace("an oath", "to Acheron"))

    def test_twelve_matches_at_most_and_the_newest_death_stays(self):
        def setup(tracker):
            self._prepare(tracker)
            self._life(1, "died")
            for order in range(1, 21):
                self._said(tracker, order, f"Ford {order} is watched.", about=["Brannoc"])
            self._crowd(tracker)

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup, "Brannoc?"))
                self.assertEqual(len(lines), 24)
                self.assertIn("Acheron died earlier", lines[0])
                self.assertEqual(
                    [line.split('"')[1] for line in lines if "is watched" in line],
                    [f"Ford {order} is watched." for order in range(9, 21)],
                )

    def test_typed_pc_does_not_hide_an_older_promise_about_a_typed_place(self):
        def setup(tracker):
            self._old(about=["Grey Ferry"])(tracker)
            for order in range(200, 220):
                self._said(tracker, order, f"Road {order} it is.", kind="decision", speaker="Acheron")

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup, "Acheron and I go back to the Grey Ferry."))
                self.assertIn(self.OATH, lines)

    def test_group_words_count_as_the_party(self):
        def setup(tracker):
            self._old(about=["Grey Ferry"])(tracker)
            for order in range(200, 220):
                self._said(tracker, order, f"Watch {order} is set.",
                           hearers=["the party", "Everyone"])

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(
                    size, setup, "Everyone in the party goes to the Grey Ferry."))
                self.assertIn(self.OATH, lines)

    def test_present_companion_does_not_hide_an_older_event_here(self):
        def setup(tracker):
            self._prepare(tracker)
            tracker["partyNPCs"] = [{"name": "Brannoc"}]
            self.assertIsNotNone(pc_manager.replace_party_tracker_data(tracker))
            self._said(tracker, 1, "I will watch the ford.", hearers=["Acheron"], location="LOC01")
            for order in range(100, 130):
                self._said(tracker, order, f"Filler {order} holds.", hearers=["Brannoc"])

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertIn(self.OATH, self._lines(self._request(size, setup)))

    def test_one_distinctive_word_of_a_name_finds_it(self):
        for name, typed, found in (
            ("Grey Ferry", "Back to the ferry.", True),
            ("Captain Marta", "Where is Marta?", True),
            ("Captain Marta", "Ask the captain.", False),
        ):
            for size in (1, 4):
                with self.subTest(size=size, typed=typed):
                    lines = self._lines(self._request(size, self._old(about=[name]), typed))
                    self.assertEqual(self.OATH in lines, found)

    def test_one_overlong_line_does_not_stop_the_block(self):
        def setup(tracker):
            self._old(about=["Grey Ferry"])(tracker)
            self._said(tracker, 200, "Long " * 900, about=["Grey Ferry"])

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lines(self._request(size, setup, "The Grey Ferry."))
                self.assertIn(self.OATH, lines)
                self.assertEqual(len(lines), 24)
                self.assertFalse(any(len(line) > 1024 for line in lines))


class TestLookupRecall(unittest.TestCase):
    """lookupMemory also returns committed events (v2-long-memory 3.1)."""

    _prepare = TestNextNarratorRequest._prepare
    _said = TestSceneRecall._said
    _crowd = TestSceneRecall._crowd
    INTRO = '- Acheron\'s player introduced: "The Grey Ferry is my uncle\'s."'

    def _lookup(self, size, entities, timeline=None, setup=None):
        from core.ai.action_handler import process_action
        from core.memory import memory_retrieval

        names = ["Acheron", "Kira", "Thorn", "Wren"][:size]
        tracker = {"partyMembers": names, "module": "Ford", "worldConditions": {}}
        with isolated_campaign():
            self._prepare(tracker)
            self._said(tracker, 1, "The Grey Ferry is my uncle's.", kind="introduction",
                       speaker="Acheron", about=["the Grey Ferry"])
            if setup:
                setup(tracker)
            rows = timeline() if timeline else []
            with patch.object(memory_retrieval, "get_entity_timeline", return_value=rows):
                result = process_action(
                    {"action": "lookupMemory", "parameters": {"entities": entities}}, {}, {}, [])
        return (result.get("response_data") or {}).get("memory_context", "").splitlines()[1:]

    @staticmethod
    def _committed_rows():
        """Timeline-shaped rows for every stored event, plus one that is not committed."""
        with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn:
            rows = conn.execute("SELECT event_id, summary FROM memory_events").fetchall()
        rows.append(("legacy-1", "X" * 300))
        return [{"event_id": event_id, "summary": summary, "event_ts": "2026-05-01",
                 "retrieval_score": 50} for event_id, summary in rows]

    def test_invented_name_with_no_sheet_is_found_with_attribution(self):
        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lookup(size, ["grey_ferry"]), [self.INTRO])
                self.assertEqual(self._lookup(size, ["the lantern"]), [])

    def test_another_campaign_is_excluded_from_both_sources(self):
        def setup(tracker):
            campaign = safe_read_json("modules/campaign.json")
            self.assertTrue(safe_write_json(
                "modules/campaign.json", {**campaign, "campaign_instance_id": "other"}))
            self._said(tracker, 2, "Brannoc is mine.", about=["Brannoc"], scope="other")
            self.assertTrue(safe_write_json("modules/campaign.json", campaign))

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lookup(size, ["Brannoc"], setup=setup), [])
                lines = self._lookup(size, ["Brannoc"], self._committed_rows, setup)
                self.assertEqual(lines, [self.INTRO, "  [2026-05-01] " + "X" * 150])

    def test_event_in_both_sources_appears_once_and_committed_come_first(self):
        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lookup(size, ["Grey Ferry"], self._committed_rows)
                self.assertEqual(lines, [self.INTRO, "  [2026-05-01] " + "X" * 150])

    def test_eight_events_at_most_and_long_lines_stay_whole(self):
        words = "The Grey Ferry " + "sails on. " * 30

        def setup(tracker):
            for order in range(2, 12):
                self._said(tracker, order, f"{words}{order}", about=["Grey Ferry"])

        for size in (1, 4):
            with self.subTest(size=size):
                lines = self._lookup(size, ["Grey Ferry"], self._committed_rows, setup)
                self.assertEqual(lines, [
                    f'- Mira swore an oath: "{words}{order}"' for order in range(4, 12)])

    def test_one_distinctive_word_finds_the_invention(self):
        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lookup(size, ["ferry"]), [self.INTRO])

    def test_over_long_record_is_omitted_and_others_still_listed(self):
        def setup(tracker):
            self._said(tracker, 2, "Never " * 200, about=["Grey Ferry"])

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._lookup(size, ["Grey Ferry"], setup=setup), [self.INTRO])


class TestPeopleHereHeard(unittest.TestCase):
    HEADER = "=== WHAT THE PEOPLE HERE HAVE HEARD ==="
    _request = TestNextNarratorRequest._request
    _prepare = TestNextNarratorRequest._prepare
    _said = TestSceneRecall._said
    AREA = Path(TestSceneRecall.AREA)
    PLAN = "We take the river path."

    def _cast(self, tracker):
        from scripts.test_prompt_assembly_goldens import _character_fixture

        self._prepare(tracker)
        tracker["partyNPCs"] = [{"name": name, "role": "Guide"}
                                for name in ("Mira", "New Companion")]
        for entry in tracker["partyNPCs"]:
            name = entry["name"]
            self.assertTrue(safe_write_json(f"characters/{name.lower().replace(' ', '_')}.json", {
                **_character_fixture(name), "character_id": name, "character_type": "npc",
            }))
        self.assertIsNotNone(pc_manager.replace_party_tracker_data(tracker))
        area = safe_read_json(self.AREA)
        area["locations"][0]["npcs"] = [
            {"name": "Ferryman", "wants": "A safe crossing", "secret": "A hidden boat",
             "revealedWhen": "Asked about the old dock"},
            {"name": "Late Guard"}, {"name": "Double"}, {"name": " double "},  # Repeat in npcs.
        ]
        area["locations"][0]["monsters"] = [
            {"name": "Malarok the Corruptor", "quantity": {"min": 1, "max": 1}},
        ]
        self.assertTrue(safe_write_json(self.AREA, area))
        return {**tracker, "partyNPCs": tracker["partyNPCs"][:1]}

    def _decision(self, tracker, order, words, hearers, **where):
        self._said(tracker, order, words, kind="decision", speaker="Acheron",
                   hearers=hearers, **where)

    def _blocks(self, messages):
        return [msg["content"] for msg in messages
                if msg["role"] == "system" and msg["content"].startswith(self.HEADER)]

    def test_reported_hearers_only_across_rooms_within_campaign_and_module(self):
        def setup(tracker):
            earlier = self._cast(tracker)
            self._decision(earlier, 1, self.PLAN,
                           [" FERRYMAN ", "Malarok the Corruptor", "Mira", "Double",
                            "New Companion", "Late"])  # No exact match for Late Guard.
            self._decision(earlier, 2, "Whisper the password.", ["Mira"], location="LOC01")
            self._decision({**earlier, "module": "Different"}, 3, "Other module.",
                           ["Ferryman", "Mira"])
            campaign = safe_read_json("modules/campaign.json")
            self.assertTrue(safe_write_json(
                "modules/campaign.json", {**campaign, "campaign_instance_id": "other"}))
            self._decision(earlier, 4, "Other campaign.", ["Ferryman"], scope="other")
            self.assertTrue(safe_write_json("modules/campaign.json", campaign))

        for size in (1, 4):
            with self.subTest(size=size):
                messages = self._request(size, setup)
                blocks = self._blocks(messages)
                self.assertEqual(len(blocks), 1)
                self.assertCountEqual(blocks[0].splitlines()[1:], [
                    f'- Acheron said: "{self.PLAN}" (heard by: Ferryman)',
                    f'- Acheron said: "{self.PLAN}" (heard by: Malarok the Corruptor)',
                    f'- Acheron said: "{self.PLAN}" (heard by: Mira)',
                    '- Acheron said: "Whisper the password." (heard by: Mira)',
                ])
                instruction, = [msg["content"] for msg in messages
                                if msg["content"].startswith("=== STORY MOMENTS ===")]
                for phrase in ("everyone able to hear", "whisper reaches only its listener",
                               "aims are openings", "saw, heard or were told",
                               "Narrator's knowledge", "revealedWhen"):
                    self.assertIn(phrase, instruction)

    def test_most_recent_three_per_person_even_without_recorded_area(self):
        def setup(tracker):
            earlier = self._cast(tracker)
            earlier["worldConditions"] = {**earlier["worldConditions"], "currentAreaId": ""}
            for order in range(1, 5):
                self._decision(earlier, order, f"Plan {order}.", ["Ferryman"])

        for size in (1, 4):
            with self.subTest(size=size):
                blocks = self._blocks(self._request(size, setup))
                self.assertEqual(len(blocks), 1)
                self.assertEqual(blocks[0].splitlines()[1:], [
                    f'- Acheron said: "Plan {order}." (heard by: Ferryman)'
                    for order in (4, 3, 2)
                ])

    def test_oaths_come_first_within_the_same_three_per_person(self):
        def setup(tracker):
            earlier = self._cast(tracker)
            self._said(earlier, 1, "I swear I will return.", speaker="Acheron",
                       about=["Ferryman"], hearers=["Ferryman", "Mira"])
            for order in range(2, 6):
                self._decision(earlier, order, f"Plan {order}.", ["Ferryman"])
            # Sworn to by name, but not reported as hearing it.
            self._said(earlier, 6, "On my life, the boat is yours.", about=["Late Guard"])

        for size in (1, 4):
            with self.subTest(size=size):
                blocks = self._blocks(self._request(size, setup))
                self.assertEqual(len(blocks), 1)
                self.assertEqual(blocks[0].splitlines()[1:], [
                    '- Acheron swore: "I swear I will return." (heard by: Ferryman)',
                    '- Acheron swore: "I swear I will return." (heard by: Mira)',
                    '- Acheron said: "Plan 5." (heard by: Ferryman)',
                    '- Acheron said: "Plan 4." (heard by: Ferryman)',
                ])

    def test_missing_or_bad_evidence_does_not_stop_the_request(self):
        for size in (1, 4):
            for failure in ("missing DB", "bad DB", "bad event", "missing area", "bad area"):
                def setup(tracker):
                    earlier = self._cast(tracker)
                    self._decision(earlier, 1, self.PLAN, ["Ferryman", "Mira"])
                    db = Path(memory_db.DEFAULT_MEMORY_DB_PATH)
                    if failure in ("missing DB", "bad DB"):
                        db.unlink()
                        if failure == "bad DB":
                            db.write_text("not SQLite")
                    elif failure == "bad event":
                        with closing(sqlite3.connect(db)) as conn, conn:
                            conn.execute("UPDATE memory_events SET detail_json = '{}'")
                    elif failure == "missing area":
                        self.AREA.unlink()
                    else:
                        self.AREA.write_text("not JSON")

                with self.subTest(size=size, failure=failure):
                    messages = self._request(size, setup)
                    self.assertTrue(any(msg["role"] == "user" for msg in messages))
                    self.assertEqual(self._blocks(messages), [])

    def _damage(self, words, detail_json=None, links=0):
        """Corrupt one stored decision in place, as a damaged or hand-edited row would be."""
        with closing(sqlite3.connect(memory_db.DEFAULT_MEMORY_DB_PATH)) as conn, conn:
            event_id, = conn.execute(
                "SELECT event_id FROM memory_events WHERE detail_json LIKE ?", (f"%{words}%",),
            ).fetchone()
            if detail_json is not None:
                conn.execute("UPDATE memory_events SET detail_json = ? WHERE event_id = ?",
                             (detail_json, event_id))
            for index in range(links):
                entity_id = memory_db.resolve_entity_id(
                    conn, entity_kind="character", owner_scope="scope",
                    opaque_id=f"crowd-{index}", display_name=f"Crowd {index}",
                )
                conn.execute("INSERT INTO memory_links (event_id, entity_id, link_role)"
                             " VALUES (?, ?, 'witness')", (event_id, entity_id))

    def test_one_damaged_decision_does_not_hide_the_others(self):
        damage = (
            ("malformed JSON", "{", 0),
            ("missing speaker", json.dumps({"words": "Bad plan.", "hearers": ["Ferryman"]}), 0),
            ("non-list hearers", json.dumps({"speaker": "Acheron", "words": "Bad plan.",
                                             "hearers": "Ferryman"}), 0),
            ("non-dict place", json.dumps({"speaker": "Acheron", "words": "Bad plan.",
                                           "hearers": ["Ferryman"], "place": "here"}), 0),
            ("too many links", None, 33),  # One more than the reader's 32-link cap.
        )
        for size in (1, 4):
            for label, detail_json, links in damage:
                with self.subTest(size=size, damage=label):
                    # The damaged row is newer, so the scan meets it before the good one.
                    def setup(tracker, detail_json=detail_json, links=links):
                        earlier = self._cast(tracker)
                        self._decision(earlier, 1, "Good plan.", ["Ferryman"])
                        self._decision(earlier, 2, "Bad plan.", ["Ferryman"])
                        self._damage("Bad plan.", detail_json, links)

                    blocks = self._blocks(self._request(size, setup))
                    self.assertEqual(len(blocks), 1)
                    self.assertEqual(blocks[0].splitlines()[1:], [
                        '- Acheron said: "Good plan." (heard by: Ferryman)',
                    ])

    # Canonical rooms that list one person in both npcs and monsters (real module data).
    REPO = Path(__file__).resolve().parents[1]
    REAL_ROOMS = {
        "Bandit Captain Gorvek": ("modules/The_Thornwood_Watch/areas/TW001_BU.json", "TW05"),
        "Corrupted Ranger Thane": ("modules/The_Thornwood_Watch/areas/NCW001_BU.json", "NC04"),
        "Malarok the Corruptor": ("modules/The_Thornwood_Watch/areas/NCW001_BU.json", "NC05"),
    }

    def _real_room(self, person, npcs=(), monsters=()):
        """Install the canonical room for this person, with extra list entries appended."""
        relative, location = self.REAL_ROOMS[person]
        source = safe_read_json(self.REPO / relative)  # Absolute: the sandbox changes cwd.
        room, = [entry for entry in source["locations"] if entry.get("locationId") == location]
        self.assertIn(person, [entry["name"] for entry in room["npcs"]])
        self.assertIn(person, [entry["name"] for entry in room["monsters"]])
        area = safe_read_json(self.AREA)
        area["locations"][0] = {
            **room, "locationId": area["locations"][0]["locationId"],
            "npcs": [*room["npcs"], *({"name": name} for name in npcs)],
            "monsters": [*room["monsters"], *({"name": name} for name in monsters)],
        }
        self.assertTrue(safe_write_json(self.AREA, area))

    def test_person_listed_once_in_npcs_and_once_in_monsters_hears(self):
        for person in self.REAL_ROOMS:
            for size in (1, 4):
                with self.subTest(size=size, person=person):
                    def setup(tracker, person=person):
                        earlier = self._cast(tracker)
                        self._real_room(person)
                        self._decision(earlier, 1, self.PLAN, [person])

                    blocks = self._blocks(self._request(size, setup))
                    self.assertEqual(len(blocks), 1)
                    self.assertEqual(blocks[0].splitlines()[1:], [
                        f'- Acheron said: "{self.PLAN}" (heard by: {person})',
                    ])

    def test_companion_listed_once_in_each_room_list_still_hears(self):
        for size in (1, 4):
            with self.subTest(size=size):
                def setup(tracker):
                    earlier = self._cast(tracker)
                    self._real_room("Bandit Captain Gorvek", npcs=["Mira"], monsters=["Mira"])
                    self._decision(earlier, 1, self.PLAN, ["Mira"])

                blocks = self._blocks(self._request(size, setup))
                self.assertEqual(len(blocks), 1)
                self.assertEqual(blocks[0].splitlines()[1:], [
                    f'- Acheron said: "{self.PLAN}" (heard by: Mira)',
                ])

    def test_repeat_inside_one_list_stays_ambiguous(self):
        cases = (
            ("person twice in npcs", "Bandit Captain Gorvek", [" BANDIT captain gorvek "], []),
            ("person twice in monsters", "Bandit Captain Gorvek", [], ["Bandit Captain Gorvek"]),
            ("companion twice in npcs", "Mira", ["Mira", "mira "], []),
        )
        for size in (1, 4):
            for label, hearer, npcs, monsters in cases:
                with self.subTest(size=size, case=label):
                    def setup(tracker, hearer=hearer, npcs=npcs, monsters=monsters):
                        earlier = self._cast(tracker)
                        self._real_room("Bandit Captain Gorvek", npcs=npcs, monsters=monsters)
                        self._decision(earlier, 1, self.PLAN, [hearer])

                    self.assertEqual(self._blocks(self._request(size, setup)), [])


class TestNextRequestCompanions(unittest.TestCase):
    """The companion block the next Narrator request is built from."""

    HEADER = "=== COMPANION MEMORIES (Compressed) ==="
    DATA = Path("data/companion_memories")

    def _remember(self, tracker, text):
        """Save owner state through the real companion-memory owner."""
        from core.memories.companion_memory import CompanionMemoryManager

        manager = CompanionMemoryManager(mode="refresh", data_dir=str(self.DATA))
        manager.process_journal_entry(
            {"date": "1492 Springmonth 1", "time": "10:00:00", "location": "Gate", "summary": text},
            ["Blarg"], party_members=[{"display_name": name} for name in tracker["partyMembers"]],
        )
        manager.save_all_memories()

    def _stale_packet(self):
        packet = self.DATA / "memories_compressed.json"
        self.DATA.mkdir(parents=True, exist_ok=True)
        self.assertTrue(safe_write_json(packet, {"npcs": [{
            "n": "Blarg", "ti": 1, "es": [0.9, 0, 0, 0, 0], "bm": [0, 0, 0, 0, 0],
            "mem": [], "rm": ["STALE"],
        }]}))
        os.utime(packet, (1, 1))

    def _companions(self, size, setup):
        from scripts.test_prompt_assembly_goldens import _run_narrator_case

        messages = _run_narrator_case(size, "ordinary", setup=setup)["messages"]
        blocks = [msg["content"] for msg in messages if msg["content"].startswith(self.HEADER)]
        self.assertLessEqual(len(blocks), 1)
        return json.loads(blocks[0].splitlines()[1]) if blocks else []

    def test_stale_packet_is_rebuilt_before_the_next_request(self):
        def setup(tracker):
            self._remember(tracker, "Acheron comforted Blarg and offered reassurance.")
            self._stale_packet()

        for size in (1, 4):
            with self.subTest(size=size):
                npc, = self._companions(size, setup)
                self.assertNotIn("STALE", json.dumps(npc))
                # Acheron is the active PC only in the 1-PC party.
                self.assertIn("Acheron", npc["ap" if size == 1 else "sp"])
                self.assertEqual("ap" in npc, size == 1)

    def test_unrefreshable_packet_is_unavailable_and_the_turn_continues(self):
        def setup(tracker):
            self._stale_packet()
            (self.DATA / "blarg_memories.json").write_text("not json")

        for size in (1, 4):
            with self.subTest(size=size):
                self.assertEqual(self._companions(size, setup), [])

    def test_another_sentences_actions_stay_with_the_group(self):
        def setup(tracker):
            self._remember(tracker, "Acheron scouted the ridge alone. "
                           "A stranger comforted Blarg and offered reassurance.")

        for size in (1, 4):
            with self.subTest(size=size):
                npc, = self._companions(size, setup)
                self.assertNotIn("ap", npc)
                self.assertNotIn("sp", npc)
                self.assertGreater(max(npc["gs"]), 0)


if __name__ == "__main__":
    unittest.main()
