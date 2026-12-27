# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free journal chapter/route regressions."""

import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask

from core.memory.journal_pages import EMPTY_JOURNAL_MESSAGE, read_journal_pages
from core.memory.story_so_far_compiler import build_journal_story_text
from utils.llm_router import llm
from web.routes.memory_routes import register_memory_routes


class JournalChaptersTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path("tmp").resolve()
        root.mkdir(exist_ok=True)
        sandbox = tempfile.TemporaryDirectory(prefix="journal-pages-", dir=root)
        self.addCleanup(sandbox.cleanup)
        previous = os.getcwd()
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, previous)
        app = Flask(__name__)
        register_memory_routes(app)
        self.client = app.test_client()
        guard = patch.object(llm, "call", side_effect=AssertionError("model called on read"))
        self.model = guard.start()
        self.addCleanup(guard.stop)

    def write(self, entries: object) -> None:
        Path("journal.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")

    def test_57_entries_read_in_order_in_under_two_seconds_without_writes(self) -> None:
        for party in (["Aria"], ["Aria", "Bram", "Cass", "Dov"]):
            with self.subTest(pcs=len(party)):
                # Deliberately non-date-sorted: journal order, not a second chronology.
                entries = [{
                    "location": f"Hall {i}", "date": f"1492 Ches {57-i}", "time": "09:15:00",
                    "summary": f"Visit {i}. Caf\u00e9 \u201cunchanged\u201d\n\nWhat the players typed:\n" + "\n".join(
                        f'- {name}:  <script>alert("no")</script> **unchanged**  ' for name in party
                    ),
                } for i in range(57)]
                self.write(entries)
                before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in Path(".").rglob("*") if p.is_file()}
                start = time.perf_counter()
                response = self.client.get("/api/journal/diary?limit=1&include_draft=true")
                elapsed = time.perf_counter() - start
                self.assertLess(elapsed, 1.0, f"57-entry read took {elapsed:.3f}s")
                self.assertEqual(response.status_code, 200)
                shown = response.get_json()
                self.assertEqual(len(shown["entries"]), 57)
                for i, (page, entry) in enumerate(zip(shown["entries"], entries), 1):
                    self.assertEqual(page["summary"], entry["summary"])
                    self.assertEqual(page["heading"], f"Chapter {i}: Hall {i-1}, 1492 Ches {58-i} at 09:15:00")
                self.assertNotIn("draft", shown)
                self.assertNotIn("players_diary", shown)
                self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in Path(".").rglob("*") if p.is_file()})
                self.model.assert_not_called()

    def test_missing_and_empty_journal_are_a_plain_sentence(self) -> None:
        for missing in (True, False):
            with self.subTest(missing=missing):
                if not missing:
                    self.write([])
                payload = self.client.get("/api/journal/diary").get_json()
                self.assertEqual(payload, {"status": "success", "entries": [], "message": EMPTY_JOURNAL_MESSAGE})
                self.assertEqual(build_journal_story_text()["story_text"], EMPTY_JOURNAL_MESSAGE)
        self.model.assert_not_called()

    def test_error_is_not_disguised_as_an_empty_journal(self) -> None:
        for invalid in ({}, ["not an entry"], [{"summary": 7}]):
            with self.subTest(invalid=invalid):
                self.write(invalid)
                response = self.client.get("/api/journal/diary")
                self.assertEqual(response.status_code, 500)
                self.assertEqual(response.get_json()["message"], "Journal diary unavailable")

    def test_read_does_not_use_memory_db_or_legacy_rewrite(self) -> None:
        Path("data").mkdir()
        Path("data/players_diary.md").write_text("STALE", encoding="utf-8")
        self.write([{"summary": "The journal itself.", "location": "Harbor"}])
        self.assertEqual(read_journal_pages()[0]["summary"], "The journal itself.")
        self.assertEqual(self.client.get("/api/journal/players-diary").status_code, 404)
        self.assertFalse(Path("data/memory.db").exists())


if __name__ == "__main__":
    unittest.main()
