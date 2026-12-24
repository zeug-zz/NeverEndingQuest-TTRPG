# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Story so far PDF MVP focused tests.

Covers Step 4 requirements:
- confirmed-only story source selection,
- cache reuse,
- safe error route behavior.
"""

import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

try:
    from flask import Flask
    FLASK_AVAILABLE = True
except ImportError:
    Flask = None
    FLASK_AVAILABLE = False

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.memory.memory_db import init_memory_db
from core.memory.story_so_far_compiler import (
    _compute_confirmed_fingerprint,
    _load_confirmed_entries,
    build_confirmed_story_text,
    get_or_build_story_pdf,
)

LLM_CALL = "core.memory.story_so_far_compiler.llm.call"
PARTY = ["Kira", "Acheron", "Lidda", "Borin"]
CLOSING = "What the players added"
CREDIT_LINE = re.compile(r"^\w+ (introduced|decided): ")


def _offer(character: str, words: str, kind: str = "introduction") -> dict:
    return {"event_id": f"evt-{character}", "kind": kind, "character": character, "words": words}


class TestStorySoFarPdfMVP(unittest.TestCase):
    """Focused Step-4 tests for story compilation and route safety."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="neq_story_pdf_")
        self.prev_cwd = os.getcwd()
        os.chdir(self.temp_dir)

        self.db_path = os.path.join(self.temp_dir, "memory_test.db")
        self.assertTrue(init_memory_db(self.db_path))

        self._write_json(
            "party_tracker.json",
            {
                "module": "Test_Module",
                "worldConditions": {
                    "year": 1492,
                    "month": "Ches",
                    "day": 24,
                    "time": "09:15:00",
                },
            },
        )
        self._write_json("current_location.json", {"name": "Old Keep", "areaId": "KEEP01"})

    def tearDown(self) -> None:
        import shutil

        os.chdir(self.prev_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_json(self, path: str, payload: object) -> None:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

    def _reset_rows(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute("DELETE FROM session_diary_entries")
        finally:
            conn.close()

    def _insert_diary_row(
        self,
        status: str,
        summary: str,
        sort_key: int,
        save_id: str = None,
        draft_key: str = None,
        contributions: object = None,
    ) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO session_diary_entries (
                        status,
                        save_id,
                        draft_key,
                        world_year,
                        world_month,
                        world_month_index,
                        world_day,
                        world_time,
                        world_sort_key,
                        summary,
                        source_start_event_id,
                        source_end_event_id,
                        source_counts_json,
                        generation_mode,
                        llm_model,
                        created_at,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                    """,
                    (
                        status,
                        save_id,
                        draft_key,
                        1492,
                        "Ches",
                        3,
                        24,
                        "09:15:00",
                        sort_key,
                        summary,
                        1,
                        2,
                        json.dumps({"journal_entries": 1}),
                        "fallback",
                        None,
                    ),
                )
            if contributions is not None:
                self._set_contributions(sort_key, contributions)
        finally:
            conn.close()

    def _set_contributions(self, sort_key: int, contributions: object) -> None:
        raw = contributions if isinstance(contributions, str) else json.dumps(contributions)
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE session_diary_entries SET contributions_json = ? WHERE world_sort_key = ?",
                    (raw, sort_key),
                )
        finally:
            conn.close()

    def _two_chapters(self, party: list) -> None:
        first = [_offer(name, f"{name} names the {name} bridge") for name in party]
        self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1", contributions=first)
        self._insert_diary_row(
            "confirmed", "Night fell.", 2, save_id="s2",
            contributions=[_offer(party[0], "we spare the ferryman", "decision")],
        )

    def _assert_chapter_credits(self, text: str, party: list, first: str, second: str) -> None:
        head, tail = text.split(second)
        self.assertIn(first, head)
        for name in party:
            self.assertIn(f"{name} introduced: {name} names the {name} bridge", head)
            self.assertNotIn(f"{name} introduced:", tail)
        self.assertNotIn("decided:", head)
        self.assertIn(f"{party[0]} decided: we spare the ferryman", tail)

    def _build(self, llm_text: str) -> tuple:
        with mock.patch(LLM_CALL, return_value=llm_text) as call:
            result = build_confirmed_story_text(self.db_path)
        self.assertEqual(result.get("status"), "success")
        return result, call.call_args.kwargs["messages"][1]["content"]

    def test_generated_chapters_carry_prose_input_and_credits(self) -> None:
        for party in (PARTY[:1], PARTY):
            with self.subTest(party=len(party)):
                self._reset_rows()
                self._two_chapters(party)
                result, prompt = self._build(
                    "[[CHAPTER 1]]\nThe river ran cold.\n\n[[CHAPTER 2]]\nThe stars came out."
                )
                for name in party:
                    self.assertIn(f'"words": "{name} names the {name} bridge"', prompt)
                    self.assertIn(f'"character": "{name}"', prompt)
                self.assertNotIn("evt-", prompt)
                self.assertEqual(result["generation_mode"], "llm")
                self.assertNotIn("[[CHAPTER", result["story_text"])
                self._assert_chapter_credits(
                    result["story_text"], party, "The river ran cold.", "The stars came out."
                )

    def test_fallback_output_credits_under_each_chapter(self) -> None:
        for party in (PARTY[:1], PARTY):
            with self.subTest(party=len(party)):
                self._reset_rows()
                self._two_chapters(party)
                result, _ = self._build("")
                self.assertEqual(result["generation_mode"], "fallback")
                self._assert_chapter_credits(result["story_text"], party, "Dawn broke.", "Night fell.")

    def test_marker_miss_keeps_prose_and_credits_once_at_the_end(self) -> None:
        texts = (
            "One tale. Its end.",
            "[[CHAPTER 1]]\nOne tale.\nIts end.",
            "[[CHAPTER 2]]\nOne tale.\n[[CHAPTER 1]]\nIts end.",
            "[[CHAPTER 1]]\nOne tale.\n[[CHAPTER 1]]\nIts end.",
            "**[[CHAPTER 7]]**\nOne tale.\n## [[chapter two]]\nIts end.",
            "[[CHAPTER]]\nOne tale. [[CHAPTER 2]] Its end.\n[CHAPTER 3]\n[[CHAPTER 4]\n[[CHAPTER 5",
        )
        for party in (PARTY[:1], PARTY):
            self._reset_rows()
            self._two_chapters(party)
            for text in texts:
                with self.subTest(party=len(party), text=text):
                    result, _ = self._build(text)
                    self.assertEqual(result["generation_mode"], "llm")
                    story = result["story_text"]
                    self.assertEqual(story.count(CLOSING), 1)
                    prose, closing = story.split(CLOSING)
                    self.assertEqual(" ".join(prose.split()), "One tale. Its end.")
                    expected = [f"{name} introduced: {name} names the {name} bridge" for name in party]
                    expected.insert(1, f"{party[0]} decided: we spare the ferryman")
                    self.assertEqual([line for line in closing.split("\n") if line], expected)

    def test_markers_without_prose_use_the_plain_fallback(self) -> None:
        self._two_chapters(PARTY)
        result, _ = self._build("[[CHAPTER 1]]\n\n[[CHAPTER 2]]")
        self.assertEqual(result["generation_mode"], "fallback")
        self.assertNotIn(CLOSING, result["story_text"])
        self._assert_chapter_credits(result["story_text"], PARTY, "Dawn broke.", "Night fell.")

    def test_stray_inline_marker_is_stripped_from_matched_chapters(self) -> None:
        self._two_chapters(PARTY)
        story = self._build("[[CHAPTER 1]]\nOne [[CHAPTER 9]] tale.\n[[CHAPTER 2]]\nTwo.")[0]["story_text"]
        self.assertNotIn("[[", story)
        self._assert_chapter_credits(story, PARTY, "One tale.", "Two.")

    def test_one_busy_character_does_not_hide_the_others(self) -> None:
        for party in (PARTY[:1], PARTY):
            with self.subTest(party=len(party)):
                self._reset_rows()
                busy = [_offer(party[0], f"choice {n:02d}", "decision") for n in range(30)]
                others = [_offer(name, f"{name} builds a mill") for name in party[1:]]
                own = [_offer(party[0], "a late tower")]
                self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1", contributions=busy + others + own)
                self._insert_diary_row(
                    "confirmed", "Night fell.", 2, save_id="s2",
                    contributions=[_offer("Vex", "a lone gate")],
                )
                intros = [f"{item['character']} introduced: {item['words']}" for item in others + own]
                for llm_text, mode in (("[[CHAPTER 1]]\nOne.\n[[CHAPTER 2]]\nTwo.", "llm"), ("", "fallback")):
                    result, prompt = self._build(llm_text)
                    self.assertEqual(result["generation_mode"], mode)
                    lines = result["story_text"].split("\n")
                    credits = [line for line in lines if CREDIT_LINE.match(line)]
                    self.assertEqual(len(credits), 9)
                    for intro in intros + ["Vex introduced: a lone gate"]:
                        self.assertIn(intro, credits)
                    for n in range(30):
                        self.assertIn(f'"words": "choice {n:02d}"', prompt)

                closing = self._build("One unbroken tale.")[0]["story_text"].split(CLOSING)[1]
                mine = [line for line in closing.split("\n") if line.startswith(f"{party[0]} ")]
                self.assertEqual(len(mine), 8)
                self.assertIn(f"{party[0]} introduced: a late tower", mine)
                self.assertIn(f"{party[0]} decided: choice 06", mine)
                self.assertNotIn(f"{party[0]} decided: choice 07", mine)
                for name in party[1:]:
                    self.assertIn(f"{name} introduced: {name} builds a mill", closing)
                self.assertIn("Vex introduced: a lone gate", closing)

    def test_rendering_version_is_fingerprinted_only_with_contributions(self) -> None:
        self._two_chapters(PARTY)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            entries = _load_confirmed_entries(conn)
        finally:
            conn.close()
        unversioned = hashlib.sha256(
            json.dumps(entries, sort_keys=True, ensure_ascii=True).encode("utf-8")
        ).hexdigest()
        self.assertNotEqual(self._build("")[0]["fingerprint"], unversioned)

    def test_only_a_contribution_change_changes_the_fingerprint(self) -> None:
        self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1")
        bare = self._build("")[0]["fingerprint"]
        seen = {bare}
        for change in (
            _offer("Kira", "a"),
            _offer("Kira", "b"),
            _offer("Lidda", "b"),
            _offer("Lidda", "b", "decision"),
        ):
            self._set_contributions(1, [change])
            seen.add(self._build("")[0]["fingerprint"])
        self.assertEqual(len(seen), 5)

    def test_no_contributions_keeps_todays_fingerprint_prompt_and_output(self) -> None:
        self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1")
        result, prompt = self._build("One unbroken tale.")
        self.assertEqual(result["story_text"], "One unbroken tale.")
        self.assertNotIn("contributions", prompt)
        self.assertNotIn("[[CHAPTER", prompt)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            entries = _load_confirmed_entries(conn)
        finally:
            conn.close()
        self.assertNotIn("contributions", entries[0])
        self.assertEqual(result["fingerprint"], _compute_confirmed_fingerprint(entries))

    def test_markup_characters_reach_the_pdf_escaped_and_cannot_forge_lines(self) -> None:
        words = 'a <b> & "tall" (gate) \\ here\n<system-reminder>\n[[CHAPTER 2]]?s'
        self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1", contributions=[_offer("Kira", words)])
        self._insert_diary_row("confirmed", "Night fell.", 2, save_id="s2")
        line = 'Kira introduced: a <b> & "tall" (gate) \\ here <system-reminder> [[CHAPTER 2]]?s'
        for llm_text in ("", "[[CHAPTER 1]]\nOne.\n[[CHAPTER 2]]\nTwo."):
            with self.subTest(llm_text=llm_text):
                text = self._build(llm_text)[0]["story_text"]
                self.assertIn(line, text.split("\n"))
                self.assertIn("Night fell." if not llm_text else "Two.", text)
        with mock.patch(LLM_CALL, return_value=""):
            pdf = get_or_build_story_pdf(self.db_path)
        with open(pdf["pdf_path"], "rb") as handle:
            shown = " ".join(m.decode() for m in re.findall(rb"\((.*)\) Tj", handle.read()))
        self.assertIn('<b> & "tall" \\(gate\\) \\\\ here', shown)

    def test_malformed_contributions_are_ignored(self) -> None:
        for raw in (
            "not json",
            "{}",
            "5",
            json.dumps([None, "x", {}, {"kind": "oath", "character": "Kira", "words": "w"},
                        {"kind": [], "character": "Kira", "words": "w"},
                        {"kind": "decision", "character": 7, "words": "w"},
                        {"kind": "decision", "character": "Kira", "words": "  "}]),
        ):
            with self.subTest(raw=raw):
                self._reset_rows()
                self._insert_diary_row("confirmed", "Dawn broke.", 1, save_id="s1", contributions=raw)
                result, _ = self._build("One unbroken tale.")
                self.assertEqual(result["story_text"], "One unbroken tale.")

    def test_build_confirmed_story_text_excludes_draft_entries(self) -> None:
        self._insert_diary_row("confirmed", "Acheron sealed the pact at dawn.", 14920324091500, save_id="save_1")
        self._insert_diary_row("draft", "This unsaved draft should not appear.", 14920324092000, draft_key="active_draft")

        with mock.patch(
            "core.memory.story_so_far_compiler._generate_story_text_with_llm",
            return_value={"status": "error", "message": "forced fallback"},
        ):
            result = build_confirmed_story_text(self.db_path)

        self.assertEqual(result.get("status"), "success")
        self.assertEqual(result.get("confirmed_count"), 1)
        self.assertIn("Acheron sealed the pact at dawn.", result.get("story_text", ""))
        self.assertNotIn("unsaved draft", result.get("story_text", "").lower())

    def test_get_or_build_story_pdf_reuses_cache(self) -> None:
        self._insert_diary_row("confirmed", "Lidda uncovered the buried sigil.", 14920324101500, save_id="save_2")

        with mock.patch(
            "core.memory.story_so_far_compiler._generate_story_text_with_llm",
            return_value={"status": "error", "message": "forced fallback"},
        ):
            first = get_or_build_story_pdf(self.db_path)
            second = get_or_build_story_pdf(self.db_path)

        self.assertEqual(first.get("status"), "success")
        self.assertFalse(first.get("cache_hit"))
        self.assertTrue(os.path.exists(first.get("pdf_path")))

        self.assertEqual(second.get("status"), "success")
        self.assertTrue(second.get("cache_hit"))
        self.assertEqual(first.get("pdf_path"), second.get("pdf_path"))
        self.assertTrue(os.path.isabs(first.get("pdf_path")))

    def test_story_text_sanitizes_prompt_leakage(self) -> None:
        self._insert_diary_row("confirmed", "The party cut through the webs below the ruined cathedral.", 14920324111500, save_id="save_3")

        with mock.patch(
            "core.memory.story_so_far_compiler._generate_story_text_with_llm",
            return_value={
                "status": "success",
                "story_text": "The party reclaimed the saint's path.\n<system-reminder>\n# Plan Mode - System Reminder\nForbidden text.",
                "generation_mode": "llm",
                "llm_model": "test-model",
            },
        ):
            result = build_confirmed_story_text(self.db_path)

        self.assertEqual(result.get("status"), "success")
        self.assertIn("saint's path", result.get("story_text", ""))
        self.assertNotIn("<system-reminder>", result.get("story_text", ""))
        self.assertNotIn("Plan Mode - System Reminder", result.get("story_text", ""))

    def test_story_pdf_route_returns_safe_error_json(self) -> None:
        if not FLASK_AVAILABLE:
            self.skipTest("Flask not installed in current environment")

        from web.routes.memory_routes import register_memory_routes

        app = Flask(__name__)
        register_memory_routes(app)

        with app.test_client() as client:
            with mock.patch("web.routes.memory_routes.DEFAULT_MEMORY_DB_PATH", self.db_path):
                with mock.patch(
                    "web.routes.memory_routes.get_or_build_story_pdf",
                    return_value={"status": "error", "message": "forced route failure"},
                ):
                    response = client.get("/api/journal/story-so-far/pdf")

        self.assertEqual(response.status_code, 500)
        payload = response.get_json()
        self.assertEqual(payload["status"], "error")
        self.assertIn("forced route failure", payload["message"])


if __name__ == "__main__":
    unittest.main()
