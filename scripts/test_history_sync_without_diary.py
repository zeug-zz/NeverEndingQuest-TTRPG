# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks for memory sync at the three lifecycle boundaries."""

import ast
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from types import CodeType, FunctionType, SimpleNamespace
from unittest.mock import Mock, call, patch

from core.memory import memory_ingest
from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH, init_memory_db
from updates.save_game_manager import SaveGameManager
from utils.file_operations import safe_read_json, safe_write_json
from utils.llm_router import llm
from utils.pc_manager import replace_party_tracker_data

ROOT = Path(__file__).resolve().parents[1]
DB = DEFAULT_MEMORY_DB_PATH
HISTORIES = Path("modules/conversation_history")
PARTY = ["Ayla", "Borin", "Cass", "Dain"]


def _web_handlers() -> dict:
    # Execute the real handler bodies without importing the web host or starting
    # its game thread, changing process I/O, or shutting down this process.
    path = ROOT / "web/web_interface.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {"handle_start_game", "handle_user_exit"}
    handlers = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for handler in handlers:
        handler.decorator_list = []
    context = {
        "startup_in_progress": False, "game_thread": None, "startup_guard_lock": nullcontext(),
        "emit": Mock(), "uninstall_debug_interceptor": Mock(), "sys": SimpleNamespace(),
        "WebOutputCapture": Mock(), "WebInput": Mock(), "debug_output_queue": Mock(),
        "original_stdout": Mock(), "original_stderr": Mock(), "user_input_queue": Mock(),
        "threading": SimpleNamespace(Thread=Mock()), "run_game_loop": Mock(),
        "after_move": Mock(), "debug": Mock(), "socketio": Mock(),
        "_stop_player_dev_listener": Mock(), "os": SimpleNamespace(_exit=Mock()),
    }
    code = compile(ast.Module(body=handlers, type_ignores=[]), str(path), "exec")
    for constant in code.co_consts:
        if isinstance(constant, CodeType) and constant.co_name in names:
            context[constant.co_name] = FunctionType(constant, context)
    return context


class HistorySyncWithoutDiaryTests(unittest.TestCase):
    def setUp(self) -> None:
        root = tempfile.TemporaryDirectory(dir=ROOT / "tmp", prefix="history-sync-")
        self.addCleanup(root.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root.name)
        model = patch.object(llm, "call", side_effect=AssertionError("unexpected model call"))
        self.model_call = model.start()
        self.addCleanup(model.stop)
        self.addCleanup(self.model_call.assert_not_called)

    def _seed(self, count: int) -> None:
        HISTORIES.mkdir(parents=True, exist_ok=True)
        Path("characters").mkdir(exist_ok=True)
        for name in PARTY[:count]:
            self.assertTrue(safe_write_json(f"characters/{name.lower()}.json", {"name": name}))
        self.assertTrue(replace_party_tracker_data({
            "module": "Test_Module", "partyMembers": PARTY[:count], "partyNPCs": [],
            "worldConditions": {},
        }))
        self.assertTrue(safe_write_json("journal.json", {"entries": []}))
        self.assertTrue(safe_write_json(str(HISTORIES / "conversation_history.json"), [
            {"role": "system", "content": "Do not remember this"},
            {"role": "user", "content": "The party vowed to return."},
        ]))
        self.assertTrue(safe_write_json(str(HISTORIES / "combat_conversation_history.json"), [
            {"role": "assistant", "content": "The guard surrendered."},
        ]))

    def _rows(self, query: str, path: str = DB) -> list:
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute(query).fetchall()

    def _assert_histories_synced(self, path: str = DB) -> None:
        self.assertEqual(self._rows(
            "SELECT j.content FROM journal_entries j JOIN memory_events e ON e.entry_id = j.entry_id"
            " ORDER BY j.content", path,
        ), [("The guard surrendered.",), ("The party vowed to return.",)])

    def test_save_syncs_once_before_export_for_one_and_four_pcs(self) -> None:
        for count in (1, 4):
            with self.subTest(count=count):
                self._seed(count)
                manager = SaveGameManager()
                timeline = Mock()
                timeline.sync.side_effect = memory_ingest.sync_memory_from_histories
                timeline.export.side_effect = manager._export_memory_package
                with patch.object(memory_ingest, "sync_memory_from_histories", timeline.sync), \
                        patch.object(manager, "_export_memory_package", timeline.export):
                    ok, message = manager.create_save_game(f"party of {count}")
                self.assertTrue(ok, message)
                self.assertEqual(timeline.mock_calls, [call.sync(DB), call.export(manager.last_save_path)])
                metadata = safe_read_json(f"{manager.last_save_path}/save_metadata.json")
                self.assertNotIn("session_diary", metadata)
                self.assertNotIn("session_diary_memory_refresh", metadata)
                self.assertNotIn("Diary checkpoint:", message)
                self._assert_histories_synced()

    def test_start_and_exit_sync_for_one_and_four_pcs(self) -> None:
        for count in (1, 4):
            for event in ("start_game", "user_exit"):
                with self.subTest(count=count, event=event):
                    self._seed(count)
                    Path(DB).unlink(missing_ok=True)
                    web = _web_handlers()
                    timeline = Mock()
                    timeline.sync.side_effect = memory_ingest.sync_memory_from_histories
                    web["after_move"].join = timeline.join
                    with patch.object(memory_ingest, "sync_memory_from_histories", timeline.sync), \
                            patch("web.extensions.start_game_preflight.run_start_game_module_preflight",
                                  return_value={"status": "pass"}), patch("time.sleep"):
                        web[f"handle_{event}"]()
                    if event == "start_game":
                        self.assertEqual(timeline.mock_calls, [call.sync(DB)])
                        web["emit"].assert_called_once_with("game_started", {"message": "Game started successfully"})
                    else:
                        self.assertEqual(timeline.mock_calls, [call.join(), call.sync(DB)])
                        web["socketio"].stop.assert_called_once_with()
                        web["os"]._exit.assert_called_once_with(91)
                    self._assert_histories_synced()

    def test_sync_failure_does_not_abort_save_start_or_exit(self) -> None:
        self._seed(1)
        web = _web_handlers()
        with patch.object(memory_ingest, "sync_memory_from_histories", side_effect=OSError("test failure")) as sync, \
                patch("web.extensions.start_game_preflight.run_start_game_module_preflight",
                      return_value={"status": "pass"}), patch("time.sleep"):
            ok, message = SaveGameManager().create_save_game("best effort")
            self.assertTrue(ok, message)
            web["handle_start_game"]()
            web["handle_user_exit"]()
        self.assertEqual(sync.call_args_list, [call(DB)] * 3)
        self.assertEqual(web["emit"].call_args_list, [
            call("game_started", {"message": "Game started successfully"}),
            call("exit_acknowledged", {"message": "Exit acknowledged"}),
        ])
        web["socketio"].stop.assert_called_once_with()
        web["os"]._exit.assert_called_once_with(91)

    def test_legacy_diary_rows_are_preserved_in_save_and_after_load(self) -> None:
        self._seed(4)
        self.assertTrue(init_memory_db(DB))
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.executemany(
                "INSERT INTO session_diary_entries (status, world_year, world_month, world_month_index, "
                "world_day, world_time, world_sort_key, summary, created_at, updated_at) "
                "VALUES ('confirmed', 1492, 'Ches', 3, ?, '09:00', ?, ?, 'old', 'old')",
                [(1, 1, "First old entry"), (2, 2, "Second old entry")],
            )
        query = "SELECT * FROM session_diary_entries ORDER BY diary_id"
        original = self._rows(query)
        manager = SaveGameManager()
        ok, message = manager.create_save_game("with legacy entries")
        self.assertTrue(ok, message)
        self.assertEqual(self._rows(query), original)
        package_db = Path(manager.last_save_path) / "memory_db_package" / "memory.db"
        self.assertTrue(package_db.is_file(), package_db)
        self.assertEqual(self._rows(query, str(package_db)), original)
        self._assert_histories_synced(str(package_db))
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.execute("UPDATE session_diary_entries SET summary = 'later live data'")
        ok, message = manager.restore_save_game(Path(manager.last_save_path).name)
        self.assertTrue(ok, message)
        self.assertEqual(self._rows(query), original)
