# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Session diary MVP focused tests.

Covers Step 2 requirements:
- single active draft behavior,
- confirmed save_id idempotency,
- deterministic fallback summary generation.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.memory.session_diary as session_diary
from core.memory import story_moments
from core.memory.memory_db import init_memory_db
from core.memory.memory_ingest import ingest_journal_entry
from core.memory.session_diary import (
    build_fallback_summary,
    confirm_diary_for_exit,
    confirm_diary_for_save,
    list_diary_entries,
    refresh_draft_if_stale,
)


def _utc_now_iso() -> str:
    """Return UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


PARTY = ["Thane", "Lyra", "Bryn", "Iona"]
WORLD = {"year": 1492, "month": "Ches", "day": 26, "time": "10:00:00"}


def seed_party(count: int) -> dict:
    """Write campaign identity and sheets into the current (temporary) directory."""
    os.makedirs("characters", exist_ok=True)
    os.makedirs("modules", exist_ok=True)
    with open("modules/campaign.json", "w", encoding="utf-8") as handle:
        json.dump({"campaign_instance_id": "scope"}, handle)
    for name in PARTY:
        with open(f"characters/{name}.json", "w", encoding="utf-8") as handle:
            json.dump({"name": name, "character_id": name.lower(), "type": "player"}, handle)
    return {"partyMembers": PARTY[:count]}


def record_turn(tracker: dict, speaker: str, kind: str, words: str) -> None:
    """Deliver one player offer through the real accepted-turn path."""
    typed = f"[{speaker}]: {words}"
    response = {"narration": "So be it.", "story_moments": [{"kind": kind, "speaker": speaker, "words": words}]}
    turn = story_moments.capture_story_moment_turn(response, typed, tracker)
    entry = {"role": "assistant", "content": json.dumps(response)}
    story_moments.save_accepted_story_moment_turn(lambda _: True, [entry], entry, response, turn)


def credits(
    db_path: str, status: Optional[str] = "confirmed", checkpoint_type: Optional[str] = None
) -> list:
    """Return (kind, character, words) lists for diary rows in timeline order.

    A ``None`` filter is left open; values are bound parameters, never query text.
    """
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT contributions_json FROM session_diary_entries "
            "WHERE (? IS NULL OR status = ?) AND (? IS NULL OR checkpoint_type = ?) "
            "ORDER BY world_sort_key, diary_id",
            (status, status, checkpoint_type, checkpoint_type),
        ).fetchall()
    finally:
        conn.close()
    return [[(c["kind"], c["character"], c["words"]) for c in json.loads(row[0])] for row in rows]


class TestSessionDiaryContributions(unittest.TestCase):
    """Confirmed entries keep who added what."""

    def setUp(self) -> None:
        self.original_session_diary_llm = session_diary.ENABLE_SESSION_DIARY_LLM
        session_diary.ENABLE_SESSION_DIARY_LLM = False
        self.prev_cwd = os.getcwd()
        self.db_path = "data/memory.db"

    def tearDown(self) -> None:
        session_diary.ENABLE_SESSION_DIARY_LLM = self.original_session_diary_llm
        os.chdir(self.prev_cwd)

    def _campaign(self, count: int) -> dict:
        os.chdir(self.prev_cwd)
        sandbox = tempfile.TemporaryDirectory(prefix="neq_diary_credit_")
        self.addCleanup(sandbox.cleanup)
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, self.prev_cwd)
        self.assertTrue(init_memory_db(self.db_path))
        with open("journal.json", "w", encoding="utf-8") as handle:
            json.dump({"entries": []}, handle)
        return seed_party(count)

    def _progress(self, content: str) -> None:
        result = ingest_journal_entry(
            {"entry_ts": _utc_now_iso(), "title": content, "content": content, "source_type": "journal",
             "source_ref": content, "created_at": _utc_now_iso()},
            db_path=self.db_path,
        )
        self.assertEqual(result.get("status"), "success")

    def test_save_and_exit_carry_each_contribution_once(self) -> None:
        for count in (1, 4):
            with self.subTest(party=count):
                tracker = self._campaign(count)
                last = PARTY[count - 1]
                record_turn(tracker, "Thane", "introduction", "My aunt runs the mill.")
                record_turn(tracker, last, "decision", "We take the north road.")
                record_turn(tracker, "Thane", "oath", "I will return.")
                expected = [
                    ("introduction", "Thane", "My aunt runs the mill."),
                    ("decision", last, "We take the north road."),
                    ("oath", "Thane", "I will return."),
                ]
                self._progress("The party left the mill.")

                self.assertEqual(confirm_diary_for_save(self.db_path, "save_1", WORLD)["action"], "created")
                self.assertEqual(credits(self.db_path), [expected])

                record_turn(tracker, "Thane", "decision", "I keep the key.")
                self.assertEqual(confirm_diary_for_save(self.db_path, "save_1", WORLD)["action"], "reused")
                self.assertEqual(credits(self.db_path), [expected])

                self._progress("The party walked north.")
                later = {**WORLD, "time": "11:00:00"}
                added = [("decision", "Thane", "I keep the key.")]
                self.assertEqual(confirm_diary_for_exit(self.db_path, later)["action"], "created")
                self.assertEqual(confirm_diary_for_exit(self.db_path, later)["action"], "reused")
                self.assertEqual(credits(self.db_path), [expected, added])

    def test_an_oath_is_credited_to_the_pc_who_swore_it(self) -> None:
        for count in (1, 4):
            with self.subTest(party=count):
                tracker = self._campaign(count)
                swearer = PARTY[count - 1]
                words = "I will hold the gate."
                record_turn(tracker, swearer, "oath", words)
                self._progress("The party held the gate.")

                self.assertEqual(confirm_diary_for_save(self.db_path, "save_1", WORLD)["action"], "created")
                self.assertEqual(credits(self.db_path), [[("oath", swearer, words)]])
                entries = list_diary_entries(self.db_path)["entries"]
                self.assertEqual(
                    entries[0]["contributions"],
                    [{"kind": "oath", "character": swearer, "words": words,
                      "credit": f"{swearer} swore: {words}"}],
                )
                # Diary rebuilds place each credit by its journal position.
                conn = sqlite3.connect(self.db_path)
                try:
                    detail = conn.execute("SELECT detail_json FROM memory_events WHERE event_type = 'oath'").fetchone()
                finally:
                    conn.close()
                self.assertIn("journal_position", json.loads(detail[0]))

    def test_a_decision_is_still_credited_in_the_diary_payload(self) -> None:
        tracker = self._campaign(4)
        record_turn(tracker, "Iona", "decision", "We take the north road.")
        self._progress("The party chose a road.")
        self.assertEqual(confirm_diary_for_save(self.db_path, "save_1", WORLD)["action"], "created")
        entries = list_diary_entries(self.db_path)["entries"]
        self.assertEqual(
            entries[0]["contributions"],
            [{"kind": "decision", "character": "Iona", "words": "We take the north road.",
              "credit": "Iona decided: We take the north road."}],
        )

    def test_unavailable_contribution_evidence_never_fails_a_save(self) -> None:
        tracker = self._campaign(1)
        record_turn(tracker, "Thane", "decision", "I keep the key.")
        self._progress("The party walked north.")
        with patch.object(session_diary, "CharacterOwners", side_effect=OSError("unreadable")):
            self.assertEqual(confirm_diary_for_save(self.db_path, "save_1", WORLD)["action"], "created")
        self.assertEqual(credits(self.db_path), [[]])

    def test_rows_written_before_the_column_read_as_empty(self) -> None:
        self._campaign(1)
        self._progress("The party walked north.")
        confirm_diary_for_save(self.db_path, "save_1", WORLD)
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute("ALTER TABLE session_diary_entries DROP COLUMN contributions_json")
                conn.execute(
                    "DELETE FROM schema_migrations WHERE migration_id = ?",
                    ("009_session_diary_contributions",),
                )
        finally:
            conn.close()
        self.assertTrue(init_memory_db(self.db_path))
        self.assertEqual(credits(self.db_path), [[]])


class TestSessionDiaryMVP(unittest.TestCase):
    """Focused Step-2 tests for diary checkpoint behavior."""

    def setUp(self) -> None:
        self.original_session_diary_llm = session_diary.ENABLE_SESSION_DIARY_LLM
        session_diary.ENABLE_SESSION_DIARY_LLM = False
        self.temp_dir = tempfile.mkdtemp(prefix="neq_diary_test_")
        self.prev_cwd = os.getcwd()
        os.chdir(self.temp_dir)
        os.makedirs("modules/conversation_history", exist_ok=True)
        with open("journal.json", "w", encoding="utf-8") as handle:
            handle.write('{"journal_entries": []}')
        with open("modules/conversation_history/conversation_history.json", "w", encoding="utf-8") as handle:
            handle.write('{"conversation_history": []}')
        with open("modules/conversation_history/combat_conversation_history.json", "w", encoding="utf-8") as handle:
            handle.write('{"combat_history": []}')
        self.db_path = os.path.join(self.temp_dir, "memory_test.db")
        self.assertTrue(init_memory_db(self.db_path))

    def tearDown(self) -> None:
        import shutil

        session_diary.ENABLE_SESSION_DIARY_LLM = self.original_session_diary_llm
        os.chdir(self.prev_cwd)
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _ingest_entry(self, content: str, source_ref: str) -> None:
        result = ingest_journal_entry(
            {
                "entry_ts": _utc_now_iso(),
                "title": "Diary Source",
                "content": content,
                "source_type": "journal",
                "source_ref": source_ref,
                "created_at": _utc_now_iso(),
            },
            db_path=self.db_path,
        )
        self.assertEqual(result.get("status"), "success")

    def _count_rows(self, where_clause: str, params: tuple = ()) -> int:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(
                f"SELECT COUNT(*) FROM session_diary_entries WHERE {where_clause}",
                params,
            ).fetchone()[0]
        finally:
            conn.close()

    def test_refresh_draft_maintains_single_active_row(self) -> None:
        self._ingest_entry("Acheron entered the ruined chapel.", "journal:1")
        self._ingest_entry("Lidda uncovered a hidden reliquary.", "journal:2")

        world_conditions = {
            "year": 1492,
            "month": "Ches",
            "day": 21,
            "time": "13:10:54",
        }

        first = refresh_draft_if_stale(self.db_path, world_conditions)
        self.assertEqual(first.get("status"), "success")
        self.assertEqual(first.get("action"), "updated")
        self.assertEqual(first.get("generation_mode"), "fallback")

        second = refresh_draft_if_stale(self.db_path, world_conditions)
        self.assertEqual(second.get("status"), "success")
        self.assertEqual(second.get("action"), "unchanged")

        self.assertEqual(self._count_rows("status = 'draft'"), 1)

        self._ingest_entry("The party escaped through moonlit alleys.", "journal:3")
        third = refresh_draft_if_stale(self.db_path, world_conditions)
        self.assertEqual(third.get("status"), "success")
        self.assertEqual(third.get("action"), "updated")
        self.assertEqual(self._count_rows("status = 'draft'"), 1)

    def test_refresh_draft_includes_checkpoint_worldline_stamps(self) -> None:
        self._ingest_entry("The party entered the ossuary crypt.", "journal:meta_1")

        world_conditions = {
            "year": 1492,
            "month": "Ches",
            "day": 25,
            "time": "14:20:00",
            "module": "Night_of_the_Restless_Dead",
            "currentLocation": "Cathedral Undercroft",
            "currentLocationId": "NIG03",
            "currentArea": "Nightgrave Cathedral",
            "currentAreaId": "NIG001",
        }

        result = refresh_draft_if_stale(self.db_path, world_conditions)
        self.assertEqual(result.get("status"), "success")
        self.assertEqual(result.get("source_mode"), "journal")
        draft = result.get("draft", {})
        checkpoint = draft.get("checkpoint", {})
        self.assertEqual(checkpoint.get("module"), "Night_of_the_Restless_Dead")
        self.assertEqual(checkpoint.get("location"), "Cathedral Undercroft")
        self.assertEqual(checkpoint.get("location_id"), "NIG03")
        self.assertEqual(checkpoint.get("area"), "Nightgrave Cathedral")
        self.assertEqual(checkpoint.get("area_id"), "NIG001")

    def test_confirm_checkpoint_is_idempotent_by_save_id(self) -> None:
        self._ingest_entry("Scout Kira warned of movement at the gate.", "journal:4")

        world_conditions = {
            "year": 1492,
            "month": "Ches",
            "day": 22,
            "time": "08:01:00",
        }

        created = confirm_diary_for_save(self.db_path, "save_abc_001", world_conditions)
        self.assertEqual(created.get("status"), "success")
        self.assertEqual(created.get("action"), "created")
        self.assertEqual(created.get("generation_mode"), "fallback")

        reused = confirm_diary_for_save(self.db_path, "save_abc_001", world_conditions)
        self.assertEqual(reused.get("status"), "success")
        self.assertEqual(reused.get("action"), "reused")

        self.assertEqual(self._count_rows("status = 'confirmed' AND save_id = ?", ("save_abc_001",)), 1)

    def test_confirm_clears_draft_and_updates_checkpoint(self) -> None:
        self._ingest_entry("The group rested at Ma's Watering Hole.", "journal:5")
        refresh_result = refresh_draft_if_stale(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 23, "time": "20:00:00"},
        )
        self.assertEqual(refresh_result.get("status"), "success")
        self.assertEqual(self._count_rows("status = 'draft'"), 1)

        confirm_result = confirm_diary_for_save(
            self.db_path,
            "save_abc_002",
            {"year": 1492, "month": "Ches", "day": 23, "time": "20:15:00"},
        )
        self.assertEqual(confirm_result.get("status"), "success")
        self.assertEqual(confirm_result.get("action"), "created")
        self.assertEqual(self._count_rows("status = 'draft'"), 0)

    def test_exit_confirm_creates_one_confirmed_entry_without_save(self) -> None:
        self._ingest_entry("The party forced open the ossuary door.", "journal:6")
        refresh_result = refresh_draft_if_stale(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "09:00:00"},
        )
        self.assertEqual(refresh_result.get("status"), "success")
        self.assertEqual(self._count_rows("status = 'draft'"), 1)

        exit_result = confirm_diary_for_exit(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "09:30:00"},
        )
        self.assertEqual(exit_result.get("status"), "success")
        self.assertEqual(exit_result.get("action"), "created")
        self.assertEqual(exit_result.get("entry", {}).get("checkpoint_type"), "exit")
        self.assertEqual(exit_result.get("generation_mode"), "fallback")
        self.assertEqual(self._count_rows("status = 'confirmed' AND checkpoint_type = 'exit'"), 1)
        self.assertEqual(self._count_rows("status = 'draft'"), 0)

    def test_exit_confirm_is_idempotent_for_same_progress_window(self) -> None:
        self._ingest_entry("The chanting below the nave grew louder.", "journal:7")

        first = confirm_diary_for_exit(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "10:15:00"},
        )
        self.assertEqual(first.get("status"), "success")
        self.assertEqual(first.get("action"), "created")

        second = confirm_diary_for_exit(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "10:15:30"},
        )
        self.assertEqual(second.get("status"), "success")
        self.assertEqual(second.get("action"), "reused")
        self.assertEqual(self._count_rows("status = 'confirmed' AND checkpoint_type = 'exit'"), 1)

    def test_exit_confirm_unchanged_when_no_new_events_exist(self) -> None:
        unchanged = confirm_diary_for_exit(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "11:00:00"},
        )
        self.assertEqual(unchanged.get("status"), "success")
        self.assertEqual(unchanged.get("action"), "unchanged")
        self.assertEqual(self._count_rows("status = 'confirmed' AND checkpoint_type = 'exit'"), 0)

    def test_refresh_draft_backfills_runtime_sources_before_checkpoint(self) -> None:
        with open("journal.json", "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "journal_entries": [
                        {
                            "title": "Cathedral Descent",
                            "content": "The party descended beneath the ruined cathedral and hacked free of clinging webs.",
                            "timestamp": _utc_now_iso(),
                        }
                    ]
                },
                handle,
            )

        result = refresh_draft_if_stale(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "12:00:00"},
        )
        self.assertEqual(result.get("status"), "success")
        self.assertEqual(result.get("action"), "updated")
        self.assertIn("ruined cathedral", result.get("draft", {}).get("summary", "").lower())

    def test_refresh_draft_filters_structured_journal_payloads(self) -> None:
        self._ingest_entry('{"plan":"json leak", "actions":[{"action":"updateEncounter"}]}', "journal:structured")
        self._ingest_entry("The party crossed the broken nave and found claw marks near the altar.", "journal:clean")

        result = refresh_draft_if_stale(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "12:30:00"},
        )
        self.assertEqual(result.get("status"), "success")
        summary = result.get("draft", {}).get("summary", "")
        self.assertIn("broken nave", summary.lower())
        self.assertNotIn("updateencounter", summary.lower())
        self.assertNotIn("\"plan\"", summary)

    def test_refresh_draft_strips_journal_headers(self) -> None:
        self._ingest_entry(
            "Journal Entry - Cathedral Watch\nDate: Early Autumn\nThe party fortified the bell tower and lit warning braziers.",
            "journal:header_strip",
        )

        result = refresh_draft_if_stale(
            self.db_path,
            {"year": 1492, "month": "Ches", "day": 24, "time": "12:40:00"},
        )
        self.assertEqual(result.get("status"), "success")
        summary = result.get("draft", {}).get("summary", "")
        self.assertNotIn("journal entry", summary.lower())
        self.assertNotIn("date:", summary.lower())
        self.assertIn("bell tower", summary.lower())

    def test_build_fallback_summary_is_deterministic(self) -> None:
        events = [
            {"summary": "Acheron forced open the sealed door."},
            {"content": "The party crossed the flooded gallery."},
        ]
        summary = build_fallback_summary(events)
        self.assertEqual(
            summary,
            "At Unknown Location, Acheron forced open the sealed door. Later, The party crossed the flooded gallery.",
        )


if __name__ == "__main__":
    unittest.main()
