# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Memory backfill source selection and portability tests.
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import importlib.util
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.memory.memory_db import init_memory_db
from core.memory.memory_ingest import backfill_memory_db_from_histories, ingest_journal_entry
from core.memory.memory_portability import (
    export_memory_db_package,
    import_memory_db_package,
    validate_memory_package,
)

BACKFILL_SCRIPT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backfill_memory_db.py")
_spec = importlib.util.spec_from_file_location("backfill_memory_db", BACKFILL_SCRIPT_PATH)
_module = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_module)
parse_sources_arg = _module.parse_sources_arg


class TestMemoryBackfillPortability(unittest.TestCase):
    def setUp(self) -> None:
        root = os.getcwd()
        self.temp_dir = os.path.abspath(tempfile.mkdtemp(dir="tmp", prefix="neq_memory_portability_test_"))
        self.addCleanup(shutil.rmtree, self.temp_dir)
        self.addCleanup(os.chdir, root)
        os.chdir(self.temp_dir)
        self.db_path = os.path.join(self.temp_dir, "memory.db")
        self.journal_path = os.path.join(self.temp_dir, "journal.json")
        self.conversation_path = os.path.join(self.temp_dir, "conversation_history.json")
        self.combat_path = os.path.join(self.temp_dir, "combat_history.json")

        with open(self.journal_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "journal_entries": [
                        {
                            "timestamp": "2026-02-13T10:00:00Z",
                            "title": "Watch Log",
                            "content": "Acheron reviewed watch rotations.",
                        }
                    ]
                },
                handle,
            )

        with open(self.conversation_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "conversation_history": [
                        {"role": "user", "content": "Acheron asks about the north road."},
                        {"role": "assistant", "content": "The road is blocked by fallen pines."},
                    ]
                },
                handle,
            )

        with open(self.combat_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "conversation_history": [
                        {"role": "user", "content": "Acheron attacks the shadow."},
                        {"role": "assistant", "content": "The shadow reels and retreats."},
                    ]
                },
                handle,
            )

    def test_parse_sources_valid_and_invalid(self) -> None:
        self.assertEqual(parse_sources_arg("journal"), ["journal"])
        self.assertEqual(parse_sources_arg("journal,combat"), ["journal", "combat"])

        with self.assertRaises(ValueError):
            parse_sources_arg("journal,foo")

    def test_selective_backfill_journal_only(self) -> None:
        result = backfill_memory_db_from_histories(
            db_path=self.db_path,
            journal_path=self.journal_path,
            conversation_path=self.conversation_path,
            combat_history_path=self.combat_path,
            sources=["journal"],
        )
        self.assertEqual(result.get("status"), "success")
        self.assertEqual(result.get("sources_ingested", {}).get("journal"), 1)
        self.assertEqual(result.get("sources_ingested", {}).get("conversation_history"), 0)
        self.assertEqual(result.get("sources_ingested", {}).get("combat_history"), 0)

        # Idempotency: second run does not duplicate journal entry rows.
        second = backfill_memory_db_from_histories(
            db_path=self.db_path,
            journal_path=self.journal_path,
            conversation_path=self.conversation_path,
            combat_history_path=self.combat_path,
            sources=["journal"],
        )
        self.assertEqual(second.get("status"), "success")

        import sqlite3

        conn = sqlite3.connect(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
        conn.close()
        self.assertEqual(count, 1)

    def test_export_import_portability_safety(self) -> None:
        # Seed DB first.
        seed_result = backfill_memory_db_from_histories(
            db_path=self.db_path,
            journal_path=self.journal_path,
            conversation_path=self.conversation_path,
            combat_history_path=self.combat_path,
            sources=["journal", "conversation", "combat"],
        )
        self.assertEqual(seed_result.get("status"), "success")

        package_dir = os.path.join(self.temp_dir, "package")
        export_result = export_memory_db_package(self.db_path, package_dir, overwrite=False)
        self.assertEqual(export_result.get("status"), "success")
        self.assertTrue(os.path.exists(os.path.join(package_dir, "manifest.json")))
        self.assertTrue(os.path.exists(os.path.join(package_dir, "memory.db")))

        # Non-destructive default: existing target blocks import.
        target_db_path = os.path.join(self.temp_dir, "target_existing.db")
        shutil.copy2(self.db_path, target_db_path)
        blocked = import_memory_db_package(package_dir, target_db_path, overwrite=False, dry_run=False)
        self.assertEqual(blocked.get("status"), "error")

        # Dry-run import validates but does not write.
        target_new = os.path.join(self.temp_dir, "target_new.db")
        dry_run = import_memory_db_package(package_dir, target_new, overwrite=False, dry_run=True)
        self.assertEqual(dry_run.get("status"), "success")
        self.assertTrue(dry_run.get("dry_run"))
        self.assertFalse(os.path.exists(target_new))

        # Incompatible schema version is rejected.
        manifest_path = os.path.join(package_dir, "manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        manifest["schema_version"] = "memory-db-package/v999"
        with open(manifest_path, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2)

        validation = validate_memory_package(package_dir)
        self.assertEqual(validation.get("status"), "error")

    def _backfill(self, **kwargs):
        return backfill_memory_db_from_histories(
            self.db_path, self.journal_path, self.conversation_path, self.combat_path, **kwargs,
        )

    def _query(self, sql):
        with closing(sqlite3.connect(self.db_path)) as conn:
            return conn.execute(sql).fetchall()

    def test_preview_reports_selected_rows_without_writing(self):
        Path(self.journal_path).write_text(json.dumps([
            None, {"content": "A guard fell.", "timestamp": "2026-02-13"},
        ]))
        before = {p.name: p.read_bytes() for p in Path(".").iterdir()}
        result = self._backfill(sources=["journal"], preview=True, max_rows=2)
        self.assertEqual(result["selected_sources"], ["journal"])
        self.assertEqual(result["rows_examined"], 2)
        self.assertEqual(result["proposed_entries"], 1)
        self.assertEqual(result["error_items"][0]["source_ref"], f"{self.journal_path}:0")
        self.assertIn("time", result["unresolved_items"][0])
        self.assertEqual({p.name: p.read_bytes() for p in Path(".").iterdir()}, before)

        self._backfill(sources=["journal"])
        db_before = Path(self.db_path).read_bytes()
        self._backfill(sources=["journal"], preview=True)
        self.assertEqual(Path(self.db_path).read_bytes(), db_before)

    def test_resume_replays_committed_rows_and_retries_failed_write(self):
        Path(self.journal_path).write_text(json.dumps([
            {"content": "A"}, False, {"content": "B"}, {"content": "C"},
        ]))
        first = self._backfill(sources=["journal", "conversation"], max_rows=1)
        cursor = first["next_cursor"]
        self.assertFalse(first["complete"])
        self.assertIsNotNone(cursor)

        # Simulate a process interruption after B was committed but before C.
        from core.memory import memory_ingest

        create_event = memory_ingest._create_event_for_entry

        def interrupted(*args, **kwargs):
            if kwargs["summary"] == "C":
                raise KeyboardInterrupt
            return create_event(*args, **kwargs)

        with patch.object(memory_ingest, "_create_event_for_entry", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self._backfill(sources=["conversation", "journal"], cursor=cursor, batch_size=1)
        self.assertEqual(self._query("SELECT content FROM journal_entries ORDER BY entry_id"), [("A",), ("B",)])

        def storage_failure(*args, **kwargs):
            if kwargs["summary"] == "C":
                raise sqlite3.OperationalError("test write failure")
            return create_event(*args, **kwargs)

        with patch.object(memory_ingest, "_create_event_for_entry", side_effect=storage_failure):
            failed = self._backfill(sources=["journal", "conversation"], cursor=cursor)
        self.assertEqual(failed["status"], "error")
        self.assertFalse(failed["complete"])
        self.assertEqual(failed["error_items"][0]["source_ref"], f"{self.journal_path}:1")
        self.assertEqual(failed["error_items"][1]["source_ref"], f"{self.journal_path}:3")
        self.assertEqual(failed["events_created"], 0)
        self.assertEqual(self._query("SELECT content FROM journal_entries ORDER BY entry_id"), [("A",), ("B",)])

        resumed = self._backfill(sources=["journal", "conversation"], cursor=failed["next_cursor"])
        self.assertTrue(resumed["complete"])
        self.assertEqual(resumed["events_created"], 3)
        with patch.object(memory_ingest, "_utc_now_iso", return_value="2099-01-01T00:00:00Z"):
            replay = self._backfill(sources=["journal", "conversation"])
        self.assertEqual(replay["events_created"], 0)
        self.assertEqual(self._query("SELECT count(*) FROM journal_entries"), [(5,)])
        self.assertEqual(self._query("SELECT count(*) FROM memory_events"), [(5,)])
        self.assertEqual(self._query(
            "SELECT count(*) FROM journal_entries WHERE created_at = '2099-01-01T00:00:00Z'",
        ), [(0,)])

    def test_cursor_cannot_resume_with_a_changed_source_snapshot(self):
        first = self._backfill(sources=["conversation"], max_rows=1)
        cursor = first["next_cursor"]
        different = self._backfill(sources=["combat"], cursor=cursor)
        self.assertEqual(different["status"], "error")
        Path(self.conversation_path).write_text("[]")
        changed = self._backfill(sources=["conversation"], cursor=cursor)
        self.assertEqual(changed["status"], "error")
        self.assertEqual(self._query("SELECT count(*) FROM journal_entries"), [(1,)])

    def test_cli_preview_cursor_does_not_skip_writes(self):
        args = [
            "backfill_memory_db.py", "--db-path", self.db_path,
            "--conversation-path", self.conversation_path, "--sources", "conversation", "--max-rows", "1",
        ]
        with patch.object(sys, "argv", args + ["--dry-run"]), redirect_stdout(StringIO()) as stdout:
            self.assertEqual(_module.main(), 0)
        preview = json.loads(stdout.getvalue())
        self.assertTrue(preview["dry_run"])
        self.assertFalse(preview["complete"])
        self.assertFalse(Path(self.db_path).exists())
        with patch.object(sys, "argv", args + ["--cursor", preview["next_cursor"]]), redirect_stdout(StringIO()):
            self.assertEqual(_module.main(), 1)
        self.assertFalse(Path(self.db_path).exists())

    def test_history_sync_drains_all_bounded_pages(self):
        from core.memory import memory_ingest

        def bounded_refresh(**kwargs):
            self.assertTrue(Path(self.db_path).is_file())
            self.assertEqual(kwargs["batch_size"], 100)
            self.assertFalse(kwargs["include_system_messages"])
            self.assertEqual(kwargs["sources"], ["journal", "conversation", "combat"])
            return self._backfill(**{key: value for key, value in kwargs.items() if key != "db_path"}, max_rows=1)

        with patch.object(memory_ingest, "backfill_memory_db_from_histories", side_effect=bounded_refresh):
            result = memory_ingest.sync_memory_from_histories(self.db_path)
        self.assertTrue(result["complete"])
        self.assertEqual(self._query("SELECT count(*) FROM journal_entries"), [(5,)])

    def test_backfill_skips_rows_already_imported_under_another_timestamp(self):
        # Older imports stored a "now" entry_ts; undated backfill rows now carry "",
        # so their checksums differ. Same source_type/source_ref/content must not be
        # inserted again, while the same source_ref with different content is imported.
        init_memory_db(self.db_path)
        Path(self.journal_path).write_text(json.dumps([
            {"content": "A guard fell."}, {"content": "Second watch."},
        ]))
        for index, content in ((0, "A guard fell."), (1, "Stale text from an older import.")):
            stored = ingest_journal_entry(
                {
                    "entry_ts": "2026-01-01T00:00:00Z", "content": content,
                    "source_type": "journal", "source_ref": f"{self.journal_path}:{index}",
                },
                db_path=self.db_path,
            )
            self.assertEqual(stored["status"], "success")

        result = self._backfill(sources=["journal"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["error_items"], [])
        self.assertEqual(result["events_created"], 1)
        self.assertEqual(
            sorted(self._query("SELECT content FROM journal_entries")),
            [("A guard fell.",), ("Second watch.",), ("Stale text from an older import.",)],
        )
        self.assertEqual(self._query("SELECT count(*) FROM memory_events"), [(1,)])

    def test_source_time_and_legacy_attribution_for_one_and_four_pcs(self):
        Path("characters").mkdir()
        Path("modules").mkdir()
        Path("modules/campaign.json").write_text('{"campaign_instance_id":"backfill-test"}')
        Path("characters/twin-a.json").write_text('{"name":"Twin","character_id":"a"}')
        Path("characters/twin-b.json").write_text('{"name":"Twin","character_id":"b"}')
        Path(self.conversation_path).write_text(json.dumps([
            {"role": "system", "content": "Skip this"},
            {
                "role": "assistant", "content": "Twin died. I swear to return.",
                "entry_ts": "2026-01-01T00:00:00Z", "timestamp": "2026-01-02T00:00:00Z",
            },
            {"role": "assistant", "content": "Dawn broke.", "timestamp": "2026-01-01T00:00:00Z"},
        ]))
        for count in (1, 4):
            with self.subTest(count=count):
                pcs = [f"PC{index}" for index in range(count)]
                for name in pcs:
                    Path(f"characters/{name}.json").write_text(json.dumps({"name": name, "character_id": name}))
                Path("party_tracker.json").write_text(json.dumps({
                    "partyMembers": pcs, "partyNPCs": ["Twin"],
                }))
                self.db_path = f"memory-{count}.db"
                preview = self._backfill(sources=["conversation"], preview=True)
                result = self._backfill(sources=["conversation"])
                self.assertEqual(result["unresolved_items"], preview["unresolved_items"])
                self.assertEqual(result["unresolved_items"][0]["identity"], ["Twin"])
                self.assertIn("time", result["unresolved_items"][0])
                self.assertEqual(result["sources_ingested"]["conversation_history"], 2)
                rows = self._query("SELECT entry_ts, created_at, source_ref FROM journal_entries ORDER BY entry_id")
                self.assertEqual(rows[0][0], "")
                self.assertTrue(rows[0][1])
                self.assertTrue(rows[0][2].endswith(":1"))
                self.assertEqual(rows[1][0], "2026-01-01T00:00:00Z")
                self.assertNotEqual(rows[1][0], rows[1][1])
                saved_issue, = self._query("SELECT metadata_json FROM journal_entries WHERE entry_ts = ''")
                self.assertEqual(
                    json.loads(saved_issue[0])["backfill_unresolved"]["time"],
                    result["unresolved_items"][0]["time"],
                )
                self.assertEqual(self._query("SELECT event_ts FROM memory_events ORDER BY entry_id"), [
                    ("",), ("2026-01-01T00:00:00Z",),
                ])
                self.assertEqual(self._query("SELECT count(*) FROM memory_links"), [(0,)])
                self.assertEqual(self._query("SELECT count(*) FROM committed_events"), [(0,)])


if __name__ == "__main__":
    unittest.main()
