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

from core.memory.journal_pages import EMPTY_JOURNAL_MESSAGE, journal_story_text, read_journal_pages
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

    def _twin_entries(self) -> tuple[dict[str, str], dict[str, str]]:
        first = {
            "location": "Rangers' Command Post",
            "date": "1492 Springmonth 4",
            "time": "09:00:00",
            "summary": "Aria scouts the ancient forest and marks a safe route home.",
        }
        second = {
            "location": "Rangers' Command Post (RO01)",
            "date": "1492 Springmonth 4",
            "time": "09:20:00",
            "summary": (
                "Aria scouts the ancient forest and marks a safe route home. "
                "The party secures the eastern gate before sunset."
            ),
        }
        return first, second

    def _assert_both_pages_shown(self, entries: list[dict[str, str]]) -> None:
        self.write(entries)
        pages = read_journal_pages()
        self.assertEqual(len(pages), 2)
        self.assertEqual([page["heading"].split(":", 1)[0] for page in pages], ["Chapter 1", "Chapter 2"])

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
                    self.assertEqual(page["heading"], f"Chapter {i}: Hall {i-1}, Ches {58-i}, morning")
                self.assertNotIn("draft", shown)
                self.assertNotIn("players_diary", shown)
                self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in Path(".").rglob("*") if p.is_file()})
                self.model.assert_not_called()

    def test_headings_format_places_dates_and_real_time_without_changing_entries(self) -> None:
        entries = [
            {"location": "Rangers' Command Post (RO01)", "date": "1492 Springmonth 4",
             "time": "20:34:00", "summary": "First"},
            {"location": "North (Hall)(NC03)", "date": "1492 Springmonth 5",
             "time": "04:59:59", "summary": "Second"},
            {"location": "South (Hall)", "date": "1493 Ches 1",
             "time": "12:00:00", "summary": "Third"},
            {"location": "Quiet (TW05)", "date": "not a date",
             "time": "17:15:00", "summary": "Fourth"},
            {"location": "", "date": "", "time": "not a time", "summary": "Fifth"},
            {"summary": "Sixth"},
        ]
        self.write(entries)
        before = Path("journal.json").read_bytes()

        pages = read_journal_pages()

        self.assertEqual(
            [page["heading"] for page in pages],
            [
                "Chapter 1: Rangers' Command Post, Springmonth 4, evening",
                "Chapter 2: North (Hall), Springmonth 5, night",
                "Chapter 3: South (Hall), Ches 1, 1493, afternoon",
                "Chapter 4: Quiet, not a date, evening",
                "Chapter 5",
                "Chapter 6",
            ],
        )
        for page, entry in zip(pages, entries):
            for field in ("location", "date", "time", "summary"):
                self.assertEqual(page[field], entry.get(field, ""))
        self.assertEqual(Path("journal.json").read_bytes(), before)

    def test_time_ranges_use_hour_and_omit_clock_values(self) -> None:
        times = (
            ("05:00:00", "morning"),
            ("11:59:59", "morning"),
            ("12:00:00", "afternoon"),
            ("16:59:59", "afternoon"),
            ("17:00:00", "evening"),
            ("20:59:59", "evening"),
            ("21:00:00", "night"),
        )
        entries = [{"time": time} for time, _ in times]
        self.write(entries)

        pages = read_journal_pages()

        self.assertEqual(
            [page["heading"] for page in pages],
            [f"Chapter {number}: {part}" for number, (_, part) in enumerate(times, 1)],
        )

    def test_short_visit_page_is_hidden_from_diary_and_story_without_writing_journal(self) -> None:
        first, second = self._twin_entries()
        self.write([first, second])
        before = Path("journal.json").read_bytes()

        pages = read_journal_pages()

        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["location"], second["location"])
        self.assertEqual(pages[0]["summary"], second["summary"])
        expected_story = f"{pages[0]['heading']}\n\n{second['summary']}"
        self.assertEqual(journal_story_text(pages), expected_story)
        self.assertEqual(Path("journal.json").read_bytes(), before)

    def test_hidden_visit_page_does_not_leave_a_chapter_number_gap_or_year_context(self) -> None:
        first, second = self._twin_entries()
        third = {
            "location": "Town Square",
            "date": "1493 Ches 1",
            "time": "14:00:00",
            "summary": "The party returns to town.",
        }
        self.write([first, second, third])

        pages = read_journal_pages()

        self.assertEqual(
            [page["heading"] for page in pages],
            [
                "Chapter 1: Rangers' Command Post, Springmonth 4, morning",
                "Chapter 2: Town Square, Ches 1, 1493, afternoon",
            ],
        )

    def test_keeps_both_when_first_location_already_has_a_code(self) -> None:
        first, second = self._twin_entries()
        first["location"] = "Rangers' Command Post (NC03)"
        self._assert_both_pages_shown([first, second])

    def test_keeps_both_when_dates_differ(self) -> None:
        first, second = self._twin_entries()
        second["date"] = "1492 Springmonth 5"
        self._assert_both_pages_shown([first, second])

    def test_keeps_both_when_times_are_more_than_thirty_minutes_apart(self) -> None:
        first, second = self._twin_entries()
        second["time"] = "09:31:00"
        self._assert_both_pages_shown([first, second])

    def test_keeps_both_when_fuller_summary_is_not_one_and_a_half_times_long(self) -> None:
        first, second = self._twin_entries()
        first["summary"] = "amber birch copper dragon ember forest garden harbor"
        second["summary"] = "amber birch copper dragon ember forest garden harbor meadow ocean quartz"
        self._assert_both_pages_shown([first, second])

    def test_keeps_both_when_short_summary_has_player_lines(self) -> None:
        first, second = self._twin_entries()
        first["summary"] = (
            "A quiet ranger studies old maps.\n\n"
            "What the players typed:\n- Aria: hello there."
        )
        second["summary"] = (
            "A quiet ranger studies old maps. The party guards the old tower through dawn "
            "under clear skies while everyone rests.\n\n"
            "What the players typed:\n- Aria: hello there."
        )
        self._assert_both_pages_shown([first, second])

    def test_keeps_both_when_too_few_distinct_words_are_shared(self) -> None:
        first, second = self._twin_entries()
        first["summary"] = "amber birch copper dragon ember forest garden harbor island jungle"
        second["summary"] = (
            "amber birch copper meadow ocean prairie quartz river silver temple "
            "under velvet willow xenon yellow zephyr"
        )
        self._assert_both_pages_shown([first, second])

        first["summary"] = "a to an"
        second["summary"] = "a to an of is"
        self._assert_both_pages_shown([first, second])

    def test_hidden_candidate_entries_are_still_validated(self) -> None:
        first, second = self._twin_entries()
        second["summary"] = 7
        self.write([first, second])

        with self.assertRaisesRegex(ValueError, "Journal summary must be text"):
            read_journal_pages()

    def test_display_summary_cleans_prose_but_keeps_player_block_exact(self) -> None:
        player_block = (
            "What the players typed:\n"
            "- Aria: **#3** remains exactly as typed.\n"
            "# **Player heading** remains exact too.\n"
        )
        summary = (
            "## **Journal Entry: Springmonth 4**\n\n"
            "**The party** entered.\n"
            "# A heading\n"
            "A #3 remains in prose.\n"
            "Date: keep this line.\n\n"
            + player_block
        )
        self.write([{"summary": summary}])
        before = Path("journal.json").read_bytes()

        page = read_journal_pages()[0]

        self.assertEqual(
            page["summary"],
            "The party entered.\n"
            "A heading\n"
            "A #3 remains in prose.\n"
            "Date: keep this line.\n\n"
            + player_block,
        )
        self.assertEqual(Path("journal.json").read_bytes(), before)

    def test_long_or_noninitial_journal_entry_lines_remain_as_prose(self) -> None:
        long_title = "Journal Entry " + "x" * (121 - len("Journal Entry "))
        entries = [
            {"summary": f"**{long_title}**\n## **Still prose**"},
            {"summary": "Opening prose.\n\n# Journal Entry: not the first line"},
            {"summary": "**Journal Entry**"},
        ]
        self.write(entries)

        pages = read_journal_pages()

        self.assertEqual(
            [page["summary"] for page in pages],
            [
                f"{long_title}\nStill prose",
                "Opening prose.\n\nJournal Entry: not the first line",
                "",
            ],
        )

    def test_opening_date_time_lines_are_removed_but_later_prose_and_player_block_stay_exact(self) -> None:
        player_block = (
            "What the players typed:\r\n"
            "- Aria:  **Date:** keep   \r\n"
            "# **Player heading** remains exact.\r\n"
        )
        date_at_limit = "Date: " + "x" * (120 - len("Date: "))
        long_date = "Date: " + "x" * (121 - len("Date: "))
        entries = [
            {
                "summary": (
                    "\n## **Journal Entry: Springmonth 4**\n\n"
                    "  **DATE:** Early Autumn\n\n"
                    "\tTime: [Insert Date]\n\n"
                    "The party enters the forest.\n"
                    "Date: keep this later line.\n\n"
                    + player_block
                )
            },
            {"summary": f"{date_at_limit}\nTime: [Insert Date]\n\nThe next paragraph."},
            {"summary": f"{long_date}\nTime: keep this line too.\nThe next paragraph."},
        ]
        self.write(entries)

        pages = read_journal_pages()

        self.assertEqual(
            [page["summary"] for page in pages],
            [
                "The party enters the forest.\nDate: keep this later line.\n\n" + player_block,
                "The next paragraph.",
                f"{long_date}\nTime: keep this line too.\nThe next paragraph.",
            ],
        )

    def test_missing_and_empty_journal_are_a_plain_sentence(self) -> None:
        for missing in (True, False):
            with self.subTest(missing=missing):
                if not missing:
                    self.write([])
                payload = self.client.get("/api/journal/diary").get_json()
                self.assertEqual(payload, {"status": "success", "entries": [], "message": EMPTY_JOURNAL_MESSAGE})
                self.assertEqual(build_journal_story_text()["story_text"], EMPTY_JOURNAL_MESSAGE)
                self.assertEqual(journal_story_text(read_journal_pages()), EMPTY_JOURNAL_MESSAGE)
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
