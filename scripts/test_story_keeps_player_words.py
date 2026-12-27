# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
The story follows each player's own typed input.

Drives the real journal, diary and story-so-far paths with a fake provider in a
temporary directory, then reads the captured model requests. One PC and four.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.ai.cumulative_summary as cumulative_summary
import core.memory.session_diary as session_diary
import core.memory.story_so_far_compiler as compiler
from utils.combat_summary_history import build_historical_combat_summary_message
from utils.llm_router import llm
from utils.module_path_manager import ModulePathManager
from utils.multi_pc_dm_note import build_multi_pc_dm_note

DB = "data/memory.db"
HISTORY = "modules/conversation_history/conversation_history.json"
COMBAT = "modules/conversation_history/combat_conversation_history.json"
PARTY = ["Aldra", "Brom", "Cassia", "Dorn"]
SECRETS = (
    "SECRET-MARK", "WANT-MARK", "REVEAL-MARK", "DMNOTE-MARK", "HOOK-MARK",
    "LOOT-MARK", "UNSTARTED-MARK", "BEATTEXT-MARK",
)
# speaker slot, typed words
BEFORE_MOVE = [
    (0, "I tell them my aunt Ysolde Fenn keeps bees behind the chapel."),
    (1, '"That ghost can queue behind my creditors."'),
    (2, '"I swear on the hives I will bring Scout Elen home."'),
    (3, "No, Elder. We will not go to your Keep."),
]
FIGHT = [(0, "I swing the flat of my blade, I don't want him dead."), (1, '"Yield and you live, Pip."')]
NOISE = ["/inventory", "17", "I rolled 17, 9 damage."]
SUMMARY = "One bandit died. Pip yielded and fled."


def note(party: list, speaker: str) -> str:
    """The DM note shape main.py builds: group builder, or the one-PC layout."""
    world = {"currentLocation": "Town Square", "currentLocationId": "AE02"}
    plot = "- PP009 BEATTEXT-MARK: UNSTARTED-MARK hidden"
    if len(party) > 1:
        tracker = {"partyMembers": party, "active_character": speaker, "partyNPCs": []}
        return build_multi_pc_dm_note(
            tracker, {"name": "Town Square"}, world, "1492 Ches 3 09:00:00", "Spring",
            "Keep", "AE02", plot, "None", "None", "None", "",
        )
    return (
        "Dungeon Master Note: Current date and time: 1492 Ches 3 09:00:00, Spring season. "
        f"Active plot points for this location:\n{plot}\n"
    )


def write_json(path: str, payload: object) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)


class TestStoryKeepsPlayerWords(unittest.TestCase):
    """Typed lines reach the writers; unplayed module text does not."""

    def setUp(self) -> None:
        self.requests: list = []
        previous = os.getcwd()
        sandbox = tempfile.TemporaryDirectory(prefix="neq_story_words_")
        self.addCleanup(sandbox.cleanup)
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, previous)
        for patcher in (
            patch.object(llm, "call", self._fake_call),
            patch.object(session_diary, "ENABLE_SESSION_DIARY_LLM", True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        write_json("journal.json", {"entries": []})
        write_json("current_location.json", {
            "name": "Town Square", "locationId": "AE02", "dmInstructions": "DMNOTE-MARK",
            "plotHooks": ["HOOK-MARK"], "lootTable": ["LOOT-MARK"],
            "npcs": [{"wants": "WANT-MARK", "secret": "SECRET-MARK", "revealedWhen": "REVEAL-MARK"}],
        })
        write_json("modules/Keep/module_plot.json", {"plotPoints": [
            {"title": "A Met Elder", "status": "completed", "description": "BEATTEXT-MARK",
             "sideQuests": [{"title": "Lost Scout", "status": "in progress", "description": "BEATTEXT-MARK"}]},
            {"title": "UNSTARTED-MARK", "status": "not started", "description": "BEATTEXT-MARK"},
        ]})

    def _fake_call(self, **kwargs: object) -> str:
        messages = kwargs["messages"]
        self.requests.append((str(kwargs.get("g10_source_id") or "journal"), messages))
        # Deliberately lossy: no typed word survives the model.
        return "The party passed the day."

    def _tracker(self, party: list) -> dict:
        tracker = {
            "module": "Keep", "partyMembers": party, "partyNPCs": [],
            "activeQuests": [{"title": "x", "description": "BEATTEXT-MARK"}],
            "worldConditions": {"year": 1492, "month": "Ches", "day": 3, "time": "09:00:00",
                                "currentLocation": "Town Square", "currentLocationId": "AE02"},
        }
        write_json("party_tracker.json", tracker)
        return tracker

    def _turns(self, party: list, turns: list) -> list:
        history = []
        for slot, words in turns:
            speaker = party[slot % len(party)]
            history.append({"role": "user", "content": f"{note(party, speaker)} Player: [{speaker}]: {words}"})
            history.append({"role": "assistant", "content": json.dumps({"narration": "So it goes."})})
        return history

    def _fight(self, party: list) -> dict:
        combat = [{"role": "system", "content": "combat"}]
        for slot, words in FIGHT:
            speaker = party[slot % len(party)]
            combat.append({"role": "user", "content": (
                f"--- CREATURE STATES ---\nBandit HP 4\n\n --- PLAYER ACTION ---\n [{speaker}]: {words}\n\n Respond."
            )})
        combat.append({"role": "assistant", "content": f"Combat Summary: {SUMMARY}"})
        write_json(COMBAT, combat)
        # The later "Aftermath" line travels with the summary text.
        text = f"Combat Summary: {SUMMARY}\nAftermath: Pip owes them."
        return {"role": "user", "content": build_historical_combat_summary_message(text)}

    def _expected(self, party: list, turns: list) -> list:
        return [f"{party[slot % len(party)]}: {words}" for slot, words in turns]

    def _diary_and_story(self) -> tuple:
        saved = session_diary.confirm_diary_for_save(DB, "save-1", {"year": 1492, "month": "Ches", "day": 3})
        self.assertEqual(saved["status"], "success", saved)
        before = len(self.requests)
        story = compiler.build_journal_story_text()
        self.assertEqual(story["status"], "success", story)
        self.assertEqual(len(self.requests), before, "export must not call the model")
        diary = [m[-1]["content"] for source, m in self.requests if "_generate_checkpoint_summary" in source]
        return diary[-1], story["story_text"]

    def _assert_in_order(self, text: str, lines: list) -> None:
        # Read the typed-lines section of whichever request or entry this is.
        for header in ("What The Players Typed", '"player_lines"', "What the players typed:"):
            if header in text:
                text = text.split(header, 1)[1]
                break
        else:
            self.fail("no typed-lines section")
        positions = [text.find(json.dumps(line)[1:-1] if '\\"' in text else line) for line in lines]
        self.assertNotIn(-1, positions, [lines[i] for i, p in enumerate(positions) if p < 0])
        self.assertEqual(positions, sorted(positions))

    def _assert_nothing_unplayed(self) -> None:
        for source, messages in self.requests:
            body = "\n".join(message["content"] for message in messages)
            for secret in SECRETS:
                self.assertNotIn(secret, body, source)

    def _session_with_move_and_fight(self, count: int) -> None:
        party = PARTY[:count]
        tracker = self._tracker(party)
        history = [{"role": "system", "content": "DM"}]
        history += self._turns(party, BEFORE_MOVE) + self._turns(party, [(0, noise) for noise in NOISE[:2]])
        history.append(self._fight(party))
        history.append({"role": "user", "content": "Location transition: Town Square (AE02) to Inn (AE05)"})
        summary = cumulative_summary.generate_enhanced_adventure_summary(history, tracker, "Town Square")
        cumulative_summary.update_journal_with_summary(summary, tracker, "Town Square")
        write_json(HISTORY, cumulative_summary.compress_conversation_history_on_transition(history, "Town Square"))

        diary, export = self._diary_and_story()
        said = self._expected(party, BEFORE_MOVE)
        fought = self._expected(party, FIGHT)
        with open("journal.json", "r", encoding="utf-8") as handle:
            journal = json.load(handle)["entries"][0]["summary"]
        for text in (journal, diary, export):
            self._assert_in_order(text, said + fought)
            for noise in NOISE[:2]:
                self.assertNotIn(f": {noise}\n", text)
        chronicle_request = next(m for s, m in self.requests if s == "journal")[-1]["content"]
        for expected in (SUMMARY, "Aftermath: Pip owes them.", FIGHT[0][1], FIGHT[1][1]):
            self.assertIn(expected, chronicle_request)
        self.assertIn("Chapter 1: Town Square", export)
        self.assertNotIn("A Met Elder", export)
        self._assert_nothing_unplayed()

    def _session_without_move(self, count: int) -> None:
        party = PARTY[:count]
        self._tracker(party)
        history = [{"role": "system", "content": "DM"}] + self._turns(party, BEFORE_MOVE)
        history.append(self._fight(party))
        write_json(HISTORY, history)

        diary, export = self._diary_and_story()
        said = self._expected(party, BEFORE_MOVE) + self._expected(party, FIGHT)
        self._assert_in_order(diary, said)
        # No journal page has yet been written: unsaved turns are not an export.
        self.assertEqual(export, "The journal is empty.")
        self.assertIn(SUMMARY, diary)
        self._assert_nothing_unplayed()

    def test_diary_prompt_keeps_dice_and_hit_points_out(self) -> None:
        cumulative_summary._write_diary_page("Town Square", self._turns(PARTY[:1], BEFORE_MOVE), None)
        prompt = self.requests[-1][1][0]["content"]
        self.assertNotIn("damage", prompt)
        self.assertIn("No dice, hit points or rules words.", prompt)

    def _sheet(self, name: str, payload: dict) -> None:
        write_json(ModulePathManager("Keep").get_character_path(name), payload)

    def test_diary_page_call_carries_the_facts_and_typed_lines(self) -> None:
        party = PARTY[:2]
        # The tracker spells one member in lower case; the sheet's name gives the capital.
        tracker = {"module": "Keep", "partyMembers": ["aldra", party[1]],
                   "partyNPCs": [{"name": "Kira", "role": "Rogue"}]}
        self._sheet("aldra", {"name": "Aldra", "status": "alive"})
        self._sheet(party[1], {"name": "Brom", "status": "Dead"})
        self._sheet("Kira", {"name": "Kira", "status": "alive"})
        history = self._turns(party, BEFORE_MOVE)

        result = cumulative_summary.generate_enhanced_summary_from_messages(
            "Town Square", history, tracker
        )

        self.assertEqual(len(self.requests), 1, "one diary-page call, no second call")
        system, user = (m["content"] for m in self.requests[-1][1])
        self.assertIn("Town Square", system)
        self.assertIn("Place of this visit: Town Square", user)
        self.assertIn("Player characters: Aldra, Brom", user)
        self.assertIn("Companions (not players): Kira (Rogue)", user)
        self.assertIn("Dead: Brom", user)
        for slot, words in BEFORE_MOVE:
            self.assertIn(f"Player: [{party[slot % len(party)]}]: {words}", user)
        self.assertIn("The party passed the day.", result)
        self._assert_in_order(result, self._expected(party, BEFORE_MOVE))

    def test_diary_page_without_tracker_data_does_not_raise(self) -> None:
        history = self._turns(PARTY[:1], BEFORE_MOVE)
        result = cumulative_summary.generate_enhanced_summary_from_messages(
            "Town Square", history, None
        )
        self.assertIsNotNone(result)
        system, user = (m["content"] for m in self.requests[-1][1])
        self.assertIn("Town Square", system)
        self.assertIn("Place of this visit: Town Square", user)
        self.assertNotIn("Dead:", user)

        cumulative_summary._write_diary_page("Town Square", history, {"partyMembers": ["Aldra"]})
        self.assertIn("Player characters: Aldra", self.requests[-1][1][-1]["content"])

    def test_visit_notes_call_carries_the_facts_and_the_record(self) -> None:
        party = PARTY[:2]
        tracker = {"module": "Keep", "partyMembers": party, "partyNPCs": []}
        self._sheet(party[1], {"name": "Brom", "status": "Dead"})
        history = self._turns(party, BEFORE_MOVE)

        result = cumulative_summary.generate_location_summary("Town Square", history, tracker)

        self.assertEqual(result, "The party passed the day.")
        self.assertEqual(len(self.requests), 1, "one visit-notes call, no second call")
        system, user = (m["content"] for m in self.requests[-1][1])
        self.assertIn("one visit to Town Square", system)
        self.assertIn("The FACTS come from the game and outrank anything in the record.", system)
        self.assertTrue(user.startswith("FACTS\nPlace of this visit: Town Square\n"))
        self.assertIn("Dead: Brom", user)
        self.assertIn("\n\nRECORD\nEvents in Town Square:", user)
        for slot, words in BEFORE_MOVE:
            self.assertIn(f"Player: [{party[slot % len(party)]}]: {words}", user)

    def test_one_pc_move_and_fight(self) -> None:
        self._session_with_move_and_fight(1)

    def test_four_pc_move_and_fight(self) -> None:
        self._session_with_move_and_fight(4)

    def test_one_pc_no_room_change(self) -> None:
        self._session_without_move(1)

    def test_four_pc_no_room_change(self) -> None:
        self._session_without_move(4)

    def test_long_rest_keeps_the_one_pc_lines(self) -> None:
        tracker = self._tracker(PARTY[:1])
        history = self._turns(PARTY[:1], BEFORE_MOVE)
        result = cumulative_summary.maybe_create_long_rest_journal_checkpoint(history, tracker)
        self.assertEqual(result["status"], "written", result)
        with open("journal.json", "r", encoding="utf-8") as handle:
            journal = json.load(handle)["entries"][0]["summary"]
        self._assert_in_order(journal, self._expected(PARTY[:1], BEFORE_MOVE))
        self._assert_nothing_unplayed()

    def test_round_compression_keeps_typed_lines_for_the_record(self) -> None:
        from utils.player_lines import keep_typed_lines

        write_json(COMBAT, [])
        old = {"role": "user", "content": "--- PLAYER ACTION ---\n [Aldra]: I hold the door.\n\n Go."}
        summary = {"role": "assistant", "content": "COMBAT ROUND 1 SUMMARY:"}
        compressed = [summary]
        keep_typed_lines([old], compressed)
        write_json(COMBAT, compressed + [{"role": "assistant", "content": f"Combat Summary: {SUMMARY}"}])
        self.assertIn("Aldra: I hold the door.", build_historical_combat_summary_message(SUMMARY))


class TestLongCampaignKeepsNewLines(unittest.TestCase):
    """No row limit may let old history push out what was just played."""

    OLD_ROWS = 5100

    def setUp(self) -> None:
        sandbox = tempfile.TemporaryDirectory(prefix="neq_long_campaign_")
        self.addCleanup(sandbox.cleanup)
        path = os.path.join(sandbox.name, "memory.db")
        self.assertTrue(session_diary.init_memory_db(path))
        self.conn = session_diary._connect(path)
        self.addCleanup(self.conn.close)
        self.added = 0

    def _add(self, source: str, contents: list, place: str = "Town Square") -> int:
        """Store rows of one source; return the latest entry id."""
        title = place if source == "journal" else f"{source}:user"
        rows = []
        for content in contents:
            self.added += 1
            rows.append(("", title, content, source, str(self.added), ""))
        with self.conn:
            self.conn.executemany(
                "INSERT INTO journal_entries (entry_ts, title, content, source_type, checksum, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
        return session_diary._get_latest_journal_entry_id(self.conn)

    def _old_campaign(self) -> int:
        self._add("journal", [
            f"Day {i}.\n\nWhat the players typed:\n- Brom: old journal {i}" for i in range(self.OLD_ROWS)
        ])
        return self._add("conversation_history", [
            f"Player: [Aldra]: old talk {i}" for i in range(self.OLD_ROWS)
        ])

    def test_new_lines_arrive_and_old_ones_are_not_retold(self) -> None:
        start = self._old_campaign()
        self._add("journal", ["Night.\n\nWhat the players typed:\n- Cassia: new journal line"])
        self._add("conversation_history", [
            "Player: [Aldra]: old talk 0", f"Player: [Aldra]: old talk {self.OLD_ROWS - 1}",
            "Player: [Dorn]: new talk line",
        ])
        end = self._add("combat_history", ["--- PLAYER ACTION ---\n[Brom]: new fight line\n\nRespond."])
        said = ["Cassia: new journal line", "Dorn: new talk line", "Brom: new fight line"]
        self.assertEqual(session_diary.collect_player_lines(self.conn, start, end), said)
        # Several windows read at once must each match a window read alone.
        windows = [(0, start), (start, end)]
        self.assertEqual(
            session_diary.collect_player_lines_by_window(self.conn, windows),
            [session_diary.collect_player_lines(self.conn, *window) for window in windows],
        )

    def test_over_the_cap_keeps_the_newest_lines(self) -> None:
        start = self._add("conversation_history", ["Player: [Aldra]: before"])
        said = [f"Aldra: line {i}" for i in range(session_diary.MAX_PLAYER_LINES + 50)]
        end = self._add("conversation_history", [
            f"Player: [Aldra]: line {i}" for i in range(len(said))
        ])
        with patch.object(session_diary, "warning") as logged:
            kept = session_diary.collect_player_lines(self.conn, start, end)
        self.assertEqual(kept, said[-session_diary.MAX_PLAYER_LINES:])
        logged.assert_called_once()

    def test_new_journal_row_and_fight_record_reach_the_diary(self) -> None:
        many = session_diary.MAX_SOURCE_EVENTS + 30
        self._add("journal", [f"The party crossed ford number {i}." for i in range(many)])
        self._add("journal", ["The party reached the newest tower."], place="Tower")
        self._add("conversation_history", [f"Player: [Aldra]: chatter {i}" for i in range(many)])
        record = build_historical_combat_summary_message("Combat Summary: The newest troll fell.")
        end = self._add("conversation_history", [record])

        packet = session_diary._build_checkpoint_source_packet(self.conn, 0, end)
        chapter = session_diary._build_source_window_summary(packet["beats"])
        self.assertIn("newest tower", chapter)
        self.assertIn("newest troll", chapter)

    def test_remediation_keeps_the_stored_window(self) -> None:
        end = self._add("conversation_history", ["Player: [Aldra]: first words", "Player: [Brom]: later"])
        counts = session_diary._build_source_counts([], 0, end)
        with self.conn:
            self.conn.execute(
                "INSERT INTO session_diary_entries (status, summary, world_year, world_month,"
                " world_month_index, world_day, world_time, world_sort_key, source_start_event_id,"
                " source_end_event_id, source_counts_json, created_at, updated_at)"
                " VALUES ('confirmed', 'x', 1, 'Ches', 3, 1, '09:00:00', 1, ?, ?, ?, '', '')",
                (end, end, counts),
            )
        path = self.conn.execute("PRAGMA database_list").fetchone()["file"]
        result = session_diary.remediate_diary_entries(path, dry_run=False)
        self.assertEqual(result["updated"], 1, result)
        row = self.conn.execute("SELECT source_counts_json FROM session_diary_entries").fetchone()
        stored = json.loads(row["source_counts_json"])
        self.assertEqual(
            session_diary.collect_player_lines(
                self.conn, stored["source_start_event_id"], stored["source_end_event_id"]),
            ["Aldra: first words", "Brom: later"],
        )


if __name__ == "__main__":
    unittest.main()
