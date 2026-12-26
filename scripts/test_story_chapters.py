# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
"Story so far" is written one stored chapter per sitting.

Fake provider, temporary databases. One PC and four.
"""

import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.memory.story_so_far_compiler as compiler
from core.memory.memory_db import init_memory_db
from core.memory.memory_portability import export_memory_db_package, import_memory_db_package
from utils.llm_router import llm

DB = "data/memory.db"
PARTY = ["Aldra", "Brom", "Cassia", "Dorn"]
SECRETS = (
    "SECRET-MARK", "WANT-MARK", "REVEAL-MARK", "DMNOTE-MARK", "HOOK-MARK",
    "LOOT-MARK", "UNSTARTED-MARK", "BEATTEXT-MARK",
)
CURRENT_ONLY = ("NOW-PLACE", "A Met Elder", "LATE-NPC")


def write_json(path: str, payload: object) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)


class TestStoryChapters(unittest.TestCase):
    """One call per new or changed session, and only for that session."""

    def setUp(self) -> None:
        self.requests: list = []
        self.failing = ""
        previous = os.getcwd()
        sandbox = tempfile.TemporaryDirectory(prefix="neq_story_chapters_")
        self.addCleanup(sandbox.cleanup)
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, previous)
        patcher = patch.object(llm, "call", self._fake_call)
        patcher.start()
        self.addCleanup(patcher.stop)
        write_json("current_location.json", {
            "name": "NOW-PLACE", "dmInstructions": "DMNOTE-MARK", "plotHooks": ["HOOK-MARK"],
            "lootTable": ["LOOT-MARK"],
            "npcs": [{"wants": "WANT-MARK", "secret": "SECRET-MARK", "revealedWhen": "REVEAL-MARK"}],
        })
        write_json("modules/Keep/module_plot.json", {"plotPoints": [
            {"title": "A Met Elder", "status": "completed", "description": "BEATTEXT-MARK"},
            {"title": "UNSTARTED-MARK", "status": "not started", "description": "BEATTEXT-MARK"},
        ]})

    def _fake_call(self, **kwargs: object) -> str:
        prompt = kwargs["messages"][-1]["content"]
        self.requests.append(prompt)
        if self.failing and self.failing in prompt:
            raise RuntimeError("provider down")
        return f"Prose of call {len(self.requests)}. It ended at dusk {len(self.requests)}."

    def _campaign(self, size: int, sessions: int) -> None:
        write_json("party_tracker.json", {
            "module": "Keep", "partyMembers": PARTY[:size], "partyNPCs": [{"name": "LATE-NPC"}],
        })
        if os.path.exists(DB):
            os.remove(DB)
        self.assertTrue(init_memory_db(DB))
        self.requests.clear()
        with closing(sqlite3.connect(DB)) as conn, conn:
            for number in range(sessions):
                speaker = PARTY[number % size]
                row = conn.execute(
                    "INSERT INTO journal_entries (entry_ts, title, content, source_type, checksum, created_at)"
                    " VALUES ('', 'conversation_history:user', ?, 'conversation_history', ?, '')",
                    (f"Player: [{speaker}]: typed-{number:02d} words", str(number)),
                ).lastrowid
                conn.execute(
                    "INSERT INTO session_diary_entries (status, save_id, summary, world_year, world_month,"
                    " world_month_index, world_day, world_time, world_sort_key, source_counts_json,"
                    " checkpoint_module, checkpoint_location, created_at, updated_at)"
                    " VALUES ('confirmed', ?, ?, 1492, 'Ches', 3, 1, '09:00:00', ?, ?, 'Keep', ?, '', '')",
                    (
                        f"save-{number}", f"SESSION-{number:02d} happened.", number,
                        json.dumps({"source_start_event_id": row - 1, "source_end_event_id": row}),
                        f"Hall {number:02d}",
                    ),
                )

    def _save_times(self, *stamps: str, modules: tuple = (), rebuilt: tuple = ()) -> None:
        with closing(sqlite3.connect(DB)) as conn, conn:
            for number, stamp in enumerate(stamps):
                conn.execute(
                    "UPDATE session_diary_entries SET created_at = ?, checkpoint_module = ?"
                    " WHERE save_id = ?",
                    (stamp, modules[number] if modules else "Keep", f"save-{number}"),
                )
            for number in rebuilt:
                conn.execute(
                    "UPDATE session_diary_entries SET source_counts_json = ? WHERE save_id = ?",
                    (json.dumps({"source_mode": "journal_chapter_rebuild"}), f"save-{number}"),
                )

    def _sent(self) -> list:
        return [
            [int(number) for number in sorted(set(re.findall(r"SESSION-(\d\d)", request)))]
            for request in self.requests
        ]

    def _build(self, **kwargs: object) -> dict:
        result = compiler.build_confirmed_story_text(DB, **kwargs)
        self.assertEqual(result["status"], "success", result)
        return result

    def _change(self, number: int) -> None:
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.execute(
                "UPDATE session_diary_entries SET summary = ? WHERE save_id = ?",
                (f"SESSION-{number:02d} happened differently.", f"save-{number}"),
            )

    def test_forty_sessions_send_each_entry_once(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 40)
                story = self._build()["story_text"]
                self.assertEqual(len(self.requests), 40)
                for number, request in enumerate(self.requests):
                    for mark in (f"SESSION-{number:02d}", f"typed-{number:02d}"):
                        self.assertEqual(request.count(mark), 1, mark)
                        self.assertEqual(sum(mark in other for other in self.requests), 1, mark)
                    if number:
                        self.assertIn(f"It ended at dusk {number}.", request)
                    self.assertIn(f"Chapter {number + 1}: Hall {number:02d}", story)
                    self.assertIn(f"Prose of call {number + 1}.", story)
                again = self._build()["story_text"]
                self.assertEqual(len(self.requests), 40)
                self.assertEqual(again, story)
                # The next chapter saw the old ending, but must not be rewritten.
                self._change(7)
                changed = self._build()["story_text"]
                self.assertEqual(len(self.requests), 41)
                self.assertIn("SESSION-07 happened differently.", self.requests[-1])
                self.assertIn("Prose of call 41.", changed)
                self.assertNotIn("Prose of call 8.", changed)

    def test_nothing_unplayed_and_nothing_later_in_old_chapters(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 3)
                self._build()
                for request in self.requests:
                    for secret in SECRETS:
                        self.assertNotIn(secret, request)
                for request in self.requests[:-1]:
                    for later in CURRENT_ONLY:
                        self.assertNotIn(later, request)
                for current in CURRENT_ONLY:
                    self.assertIn(current, self.requests[-1])

    def test_a_failed_chapter_keeps_the_rest_and_is_retried(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 3)
                self.failing = "SESSION-01"
                first = compiler.get_or_build_story_pdf(DB)
                story = self._build()["story_text"]
                self.assertEqual(story.count(compiler.FAILED_CHAPTER_NOTICE), 1)
                middle = story.split("Chapter 2:")[1].split("Chapter 3:")[0]
                self.assertIn(compiler.FAILED_CHAPTER_NOTICE, middle)
                self.assertIn("SESSION-01 happened.", middle)
                self.assertIn("Prose of call 1.", story)
                self.assertNotIn("SESSION-00 happened.", story)
                self.failing = ""
                self.requests.clear()
                second = compiler.get_or_build_story_pdf(DB)
                self.assertEqual(len(self.requests), 1)
                self.assertFalse(second["cache_hit"])
                self.assertNotEqual(first["pdf_path"], second["pdf_path"])

    def test_more_than_ten_calls_asks_before_any_call(self) -> None:
        self._campaign(4, 11)
        asked = compiler.get_or_build_story_pdf(DB, call_limit=10)
        self.assertEqual(asked, {"status": "confirm_required", "model_calls": 11})
        self.assertEqual(self.requests, [])
        self._campaign(1, 10)
        self.assertEqual(compiler.get_or_build_story_pdf(DB, call_limit=10)["status"], "success")
        self.assertEqual(len(self.requests), 10)

    def test_route_asks_then_proceeds(self) -> None:
        from flask import Flask
        from web.routes.memory_routes import register_memory_routes

        self._campaign(4, 11)
        app = Flask(__name__)
        register_memory_routes(app)
        with patch("web.routes.memory_routes.DEFAULT_MEMORY_DB_PATH", DB), app.test_client() as client:
            asked = client.get("/api/journal/story-so-far/pdf")
            self.assertEqual(asked.status_code, 200)
            self.assertEqual(asked.get_json(), {"status": "confirm_required", "model_calls": 11})
            self.assertEqual(self.requests, [])
            done = client.get("/api/journal/story-so-far/pdf?confirmed=1")
            self.assertEqual(done.mimetype, "application/pdf")
            done.close()
            self.assertEqual(len(self.requests), 11)

    def test_route_reply_carries_no_exception_text(self) -> None:
        from flask import Flask
        from web.routes.memory_routes import register_memory_routes

        app = Flask(__name__)
        register_memory_routes(app)
        leak = "LEAK-MARK /private/path"
        build = "web.routes.memory_routes.get_or_build_story_pdf"
        with app.test_client() as client:
            asking = {"status": "confirm_required", "model_calls": 11, "message": leak}
            with patch(build, return_value=asking):
                asked = client.get("/api/journal/story-so-far/pdf")
            self.assertEqual(asked.get_json(), {"status": "confirm_required", "model_calls": 11})
            with patch(build, return_value={"status": "error", "message": leak}):
                failed = client.get("/api/journal/story-so-far/pdf")
            self.assertEqual(failed.status_code, 500)
            self.assertEqual(failed.get_json(), {"status": "error", "message": "Story PDF unavailable"})
            empty = "No confirmed diary entries available"
            with patch(build, return_value={"status": "error", "message": empty}):
                self.assertEqual(client.get("/api/journal/story-so-far/pdf").get_json()["message"], empty)

    def test_chapters_travel_with_the_memory_package(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 3)
                story = self._build()["story_text"]
                exported = export_memory_db_package(DB, f"package-{size}")
                self.assertEqual(exported["status"], "success", exported)
                self._change(0)
                self._build()
                restored = import_memory_db_package(f"package-{size}", DB, overwrite=True)
                self.assertEqual(restored["status"], "success", restored)
                self.requests.clear()
                self.assertEqual(self._build()["story_text"], story)
                self.assertEqual(self.requests, [])

    def test_package_without_chapter_columns_still_loads(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 3)
                with closing(sqlite3.connect(DB)) as conn, conn:
                    conn.execute("ALTER TABLE session_diary_entries DROP COLUMN story_chapter")
                    conn.execute("ALTER TABLE session_diary_entries DROP COLUMN story_fingerprint")
                    conn.execute(
                        "DELETE FROM schema_migrations WHERE migration_id = '010_story_chapters'"
                    )
                exported = export_memory_db_package(DB, f"old-{size}")
                self.assertEqual(exported["status"], "success", exported)
                restored = import_memory_db_package(f"old-{size}", DB, overwrite=True)
                self.assertEqual(restored["status"], "success", restored)
                self._build()
                self.assertEqual(len(self.requests), 3)

    def test_entries_saved_within_six_hours_share_a_chapter(self) -> None:
        day = "2026-01-01T{}Z"
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 8)
                # Each gap counts from the entry before; exactly six hours is a new sitting.
                self._save_times(
                    day.format("00:00:00"), day.format("05:00:00"), day.format("10:59:59"),
                    day.format("16:59:59"), day.format("17:00:00"), "not a time",
                    day.format("17:01:00"), "",
                    modules=("Keep",) * 4 + ("Fen",) * 4,
                )
                story = self._build()["story_text"]
                self.assertEqual(self._sent(), [[0, 1, 2], [3], [4], [5], [6], [7]])
                self.assertIn("Chapter 1: Hall 00", story)
                self.assertIn("Chapter 2: Hall 03", story)
                self.assertNotIn("Chapter 7:", story)
                for later in ("Hall 03", *CURRENT_ONLY):
                    self.assertNotIn(later, self.requests[0])

    def test_module_change_and_rebuild_start_new_chapters(self) -> None:
        stamp = "2026-01-01T00:00:00Z"
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 2)
                self._save_times(stamp, stamp, modules=("Keep", "Fen"))
                self._build()
                self.assertEqual(self._sent(), [[0], [1]])
                self._campaign(size, 4)
                self._save_times(stamp, stamp, stamp, stamp, rebuilt=(0, 1))
                self._build()
                self.assertEqual(self._sent(), [[0], [1], [2, 3]])

    def test_a_new_save_rewrites_only_its_own_sitting(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 4)
                times = ("2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z", "2026-01-02T00:00:00Z")
                # The fourth entry is not saved yet: hold it outside the confirmed set.
                self._save_times(*times, "2026-01-02T01:00:00Z")
                self._set_status(3, "draft")
                first = self._build()["story_text"]
                self.assertEqual(self._sent(), [[0, 1], [2]])
                self.requests.clear()
                self._set_status(3, "confirmed")
                story = self._build()["story_text"]
                self.assertEqual(self._sent(), [[2, 3]])
                self.assertEqual(story.split("Chapter 2:")[0], first.split("Chapter 2:")[0])
                self.assertNotIn("Prose of call 2.", story)
                self.assertNotIn("Chapter 3:", story)
                self.requests.clear()
                self._change(1)
                self._build()
                self.assertEqual(self._sent(), [[0, 1]])

    def test_chapters_stored_per_entry_are_not_shown_twice(self) -> None:
        for size in (1, 4):
            with self.subTest(party=size):
                self._campaign(size, 3)
                self._build()
                self._save_times(*("2026-01-01T00:00:00Z",) * 3)
                self.requests.clear()
                story = self._build()["story_text"]
                self.assertEqual(self._sent(), [[0, 1, 2]])
                self.assertEqual(story.count("Prose of call"), 1)
                self.assertEqual(self._build()["story_text"], story)
                self.assertEqual(len(self.requests), 1)

    def test_a_sitting_is_one_call_and_appends_no_credit_lines(self) -> None:
        self._campaign(4, 22)
        self._save_times(*(f"2026-01-{n // 2 + 1:02d}T00:00:00Z" for n in range(22)))
        asked = compiler.build_confirmed_story_text(DB, call_limit=10)
        self.assertEqual(asked, {"status": "confirm_required", "model_calls": 11})
        self._save_times(*("2026-01-01T00:00:00Z",) * 22)
        with closing(sqlite3.connect(DB)) as conn, conn:
            for number in range(10):
                said = [{"character": PARTY[number % 4], "kind": "introduction", "words": f"SAID-{number}"}]
                conn.execute(
                    "UPDATE session_diary_entries SET contributions_json = ? WHERE save_id = ?",
                    (json.dumps(said), f"save-{number}"),
                )
        story = self._build(call_limit=10)["story_text"]
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn("SAID-", story)
        self.assertIn("SAID-9", self.requests[0])
        self.failing = "SESSION-21"
        self._change(21)
        notes = self._build()["story_text"]
        for number in (0, 20):
            self.assertIn(f"SESSION-{number:02d} happened.", notes)

    def test_heading_covers_the_sitting_places_and_dates(self) -> None:
        self._campaign(4, 3)
        self._save_times(*("2026-01-01T00:00:00Z",) * 3)
        story = self._build()["story_text"]
        self.assertTrue(story.startswith("Chapter 1: Hall 00 to Hall 02, Ches 1, 1492\n"), story)
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.execute(
                "UPDATE session_diary_entries SET world_day = 4, checkpoint_location = 'Hall 00'"
                " WHERE save_id != 'save-0'"
            )
        story = self._build()["story_text"]
        self.assertTrue(
            story.startswith("Chapter 1: Hall 00, Ches 1, 1492 to Ches 4, 1492\n"), story
        )

    def _set_status(self, number: int, status: str) -> None:
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.execute(
                "UPDATE session_diary_entries SET status = ? WHERE save_id = ?",
                (status, f"save-{number}"),
            )


if __name__ == "__main__":
    unittest.main()
