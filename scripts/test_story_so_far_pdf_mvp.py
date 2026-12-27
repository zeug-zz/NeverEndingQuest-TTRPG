# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free journal PDF, existing renderer, cache and route regressions."""

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

from core.memory.journal_pages import read_journal_pages
from core.memory.memory_db import init_memory_db
from core.memory.story_so_far_compiler import (
    PDF_LAYOUT_VERSION, _build_pdf_pages, _fits_line, _pdf_bytes, build_journal_story_text,
    get_or_build_story_pdf, render_story_pdf,
)
from utils.llm_router import llm
from web.routes.memory_routes import register_memory_routes


class JournalPdfTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path("tmp").resolve()
        root.mkdir(exist_ok=True)
        sandbox = tempfile.TemporaryDirectory(prefix="journal-pdf-", dir=root)
        self.addCleanup(sandbox.cleanup)
        previous = os.getcwd()
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, previous)
        self.db = "data/memory.db"
        guard = patch.object(llm, "call", side_effect=AssertionError("export called model"))
        self.model = guard.start()
        self.addCleanup(guard.stop)
        self.write()

    def write(self, suffix: str = "") -> None:
        Path("journal.json").write_text(json.dumps({"entries": [
            {"location": "Hall", "date": "1492 Ches 3", "time": "09:15:00",
             "summary": "First.\n\nWhat the players typed:\n- Aria: Keep my words."},
            {"location": "Inn", "date": "1492 Ches 2", "time": "10:00:00",
             "summary": f"Second. {suffix}"},
        ]}), encoding="utf-8")

    def test_pdf_text_is_the_same_pages_and_headings_in_the_same_order(self) -> None:
        for party in (["Aria"], ["Aria", "Bram", "Cass", "Dov"]):
            with self.subTest(pcs=len(party)):
                payload = json.loads(Path("journal.json").read_text(encoding="utf-8"))
                payload["entries"][0]["summary"] = "What the players typed:\n" + "\n".join(
                    f"- {name}: I keep  my *words*." for name in party)
                Path("journal.json").write_text(json.dumps(payload), encoding="utf-8")
                pages = read_journal_pages()
                text = build_journal_story_text()["story_text"]
                self.assertEqual(text, "\n\n".join(f"{p['heading']}\n\n{p['summary']}" for p in pages))
                with patch("core.memory.story_so_far_compiler.render_story_pdf", wraps=render_story_pdf) as renderer:
                    result = get_or_build_story_pdf(self.db)
                self.assertEqual(result["status"], "success", result)
                self.assertEqual(renderer.call_args.args[0], text)
                pdf = Path(result["pdf_path"]).read_bytes()
                lines = [m.decode("cp1252") for m in re.findall(rb"\((.*)\) Tj", pdf)]
                expected = [line for page in _build_pdf_pages("Story So Far", text) for line in page if line]
                self.assertEqual(lines, expected)
        self.model.assert_not_called()

    def test_cache_reuses_only_unchanged_journal_and_current_layout(self) -> None:
        self.assertEqual(PDF_LAYOUT_VERSION, 4)
        self.assertTrue(init_memory_db(self.db))
        story = build_journal_story_text()
        old = hashlib.sha256(json.dumps([2, story["title"], story["story_text"]]).encode("utf-8")).hexdigest()
        Path("old.pdf").write_bytes(b"OLD REWRITE")
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "INSERT INTO story_so_far_cache (confirmed_fingerprint, pdf_path, created_at, confirmed_count)"
                " VALUES (?, ?, ?, ?)", (old, "old.pdf", "", 2))
        first = get_or_build_story_pdf(self.db)
        second = get_or_build_story_pdf(self.db)
        self.assertEqual(first["status"], "success", first)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(first["pdf_path"], second["pdf_path"])
        self.assertNotEqual(first["fingerprint"], old)
        self.write("Changed.")
        changed = get_or_build_story_pdf(self.db)
        self.assertFalse(changed["cache_hit"])
        self.assertNotEqual(first["pdf_path"], changed["pdf_path"])
        self.model.assert_not_called()

    def test_pdf_export_does_not_rewrite_session_diary(self) -> None:
        self.assertTrue(init_memory_db(self.db))
        with sqlite3.connect(self.db) as conn:
            before = conn.execute("SELECT * FROM session_diary_entries").fetchall()
        self.assertEqual(get_or_build_story_pdf(self.db)["status"], "success")
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(before, conn.execute("SELECT * FROM session_diary_entries").fetchall())

    def test_pdf_pages_keep_paragraphs_and_fit_the_page(self) -> None:
        self.assertEqual(_build_pdf_pages("Title", "First.\n\n\nSecond.\nThird."),
                         [["Title", "", "First.", "", "Second.", "Third."]])
        lines = [line for page in _build_pdf_pages("Title", "W" * 200 + "\n" + "word " * 200) for line in page]
        self.assertEqual([line for line in lines if not _fits_line(line)], [])

    def test_unmapped_characters_are_removed_before_wrapping_but_question_marks_stay(self) -> None:
        self.assertEqual(
            _build_pdf_pages("Title", "left\u4e2dright \u4e2d ?"),
            [["Title", "", "leftright ?"]],
        )
        self.assertEqual(_build_pdf_pages("Title", "a" * 69 + "\u4e2d"), [["Title", "", "a" * 69]])
        self.assertEqual(_pdf_bytes("? \u4e2d"), b"? ")

    def test_pdf_keeps_existing_encoding_and_literal_escaping(self) -> None:
        result = render_story_pdf(
            "Caf\u00e9 \u201cgreat\u201d \u2014 it\u2019s \u0101 \u4e2d \u0153 ?\n(a)\\b",
            "accents.pdf",
        )
        self.assertEqual(result["status"], "success", result)
        data = Path("accents.pdf").read_bytes()
        self.assertIn(b"/Encoding /WinAnsiEncoding", data)
        self.assertIn("Caf\u00e9 \u201cgreat\u201d \u2014 it\u2019s".encode("cp1252"), data)
        self.assertIn(b"a \x9c ?) Tj", data)
        self.assertIn(b"\\(a\\)\\\\b", data)

    def test_route_downloads_pdf_without_confirmation_and_sanitizes_errors(self) -> None:
        app = Flask(__name__)
        register_memory_routes(app)
        with app.test_client() as client, patch("web.routes.memory_routes.DEFAULT_MEMORY_DB_PATH", self.db):
            response = client.get("/api/journal/story-so-far/pdf")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/pdf")
            self.assertIn("attachment", response.headers["Content-Disposition"])
            response.close()
            with patch("web.routes.memory_routes.get_or_build_story_pdf",
                       return_value={"status": "error", "message": "PRIVATE FAILURE"}):
                failed = client.get("/api/journal/story-so-far/pdf")
            self.assertEqual(failed.status_code, 500)
            self.assertEqual(failed.get_json(), {"status": "error", "message": "Story PDF unavailable"})
        self.model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
