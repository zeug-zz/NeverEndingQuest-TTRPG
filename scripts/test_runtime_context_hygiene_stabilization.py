#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Regression tests for runtime context hygiene stabilization."""

import copy
import os
import sys
import types
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from utils.location_context_hygiene import (
    build_location_provenance_line,
    inject_location_provenance,
    is_derived_location_context_message,
    parse_location_provenance,
)


class TestLocationContextHygieneHelpers(unittest.TestCase):
    def test_summary_block_is_recognized_as_derived_location_context(self):
        msg = {
            "role": "assistant",
            "content": "[SUMMARY OF EVENTS AT THIS LOCATION]\n\nThe following is a summary of your party's activities at the current location (TW05) up to this point:\n\nBandits...",
        }
        self.assertTrue(is_derived_location_context_message(msg))

    def test_injected_provenance_round_trips(self):
        content = "=== LOCATION SUMMARY ===\n\nBandit Stronghold (TW05):\n---\nText"
        tagged = inject_location_provenance(content, "The_Thornwood_Watch", "TW001", "TW05", "location_summary")
        parsed = parse_location_provenance(tagged)
        self.assertEqual(parsed["module"], "The_Thornwood_Watch")
        self.assertEqual(parsed["area"], "TW001")
        self.assertEqual(parsed["location"], "TW05")
        self.assertEqual(parsed["kind"], "location_summary")


PAST_HEADER = "=== PAST RECORD (already happened, oldest first; not the present scene) ==="
ROLL_REQUEST = "Kira, make a DC 13 Perception check."


def _tracker(party_size):
    names = ["Acheron", "Merisiel", "Kira", "Vitreol"][:party_size]
    return {
        "module": "Fixture Module",
        "partyMembers": names,
        "partyNPCs": [],
        "worldConditions": {"currentLocationId": "LOC03", "currentAreaId": "AREA01"},
    }


def _note(party_size, words):
    """A stored user turn in the layout main.py writes for this party size."""
    if party_size == 1:
        head = "Dungeon Master Note: Current date and time: 1492 Ches 3 10:00:00"
        return f"{head}. Player: {words}"
    return (
        "--- WORLD STATE ---\n"
        "Current date and time: 1492 Ches 3 10:00:00, Spring season\n\n"
        "=== MECHANICAL STATE [CURRENT TURN] ===\nFIXTURE_STATE\n"
        f" Player: {words}"
    )


def _exchanges(party_size, count, roll_back=None):
    turns = []
    for number in range(count):
        reply = f"Reply {number}."
        if roll_back is not None and number == count - roll_back:
            reply = ROLL_REQUEST
        turns.append({"role": "user", "content": _note(party_size, f"[Kira]: words {number}")})
        turns.append({"role": "assistant", "content": reply})
    return turns


def _departed(location_id, text):
    content = f"=== LOCATION SUMMARY ===\n\nRoom ({location_id}):\n---------\n{text}"
    return {
        "role": "assistant",
        "content": inject_location_provenance(
            content, "Fixture_Module", "AREA01", location_id, "location_summary"
        ),
    }


def _in_room(location_id, text):
    content = (
        "[SUMMARY OF EVENTS AT THIS LOCATION]\n\n"
        "The following is a summary of your party's activities at the current location "
        f"({location_id}) up to this point:\n\n{text}"
    )
    return {
        "role": "assistant",
        "content": inject_location_provenance(
            content, "Fixture_Module", "AREA01", location_id, "location_summary"
        ),
    }


class TestOutboundNarratorRequest(unittest.TestCase):
    """Assert on the final outbound messages, at one and four PCs."""

    def _compose(self, history, party_size, retry=False):
        from core.ai import prompt_assembly

        with patch.object(prompt_assembly, "build_scene_cues", return_value=None), \
             patch.object(prompt_assembly, "build_continuity_block", return_value=""), \
             patch.object(prompt_assembly, "_resolve_party_entity_ids", return_value=[]):
            messages, _ = prompt_assembly.compose_narrator_prompt(
                history, _tracker(party_size), 1 if retry else 0,
                "CORRECTION" if retry else None,
            )
        return messages

    def _compress(self, history, party_size):
        with patch.dict(sys.modules, {"config": sys.modules.get("config") or types.ModuleType("config")}):
            from core.ai import incremental_compression as module
        with patch.object(module, "get_chat_model_name", return_value="fixture"), \
             patch.object(module, "safe_json_load", return_value=_tracker(party_size)), \
             patch.object(module.llm, "call", return_value="IN_ROOM_EVENTS"):
            compressor = module.IncrementalLocationCompressor()
            if not compressor.should_compress(history):
                return history
            return compressor.apply_compression_to_list(history)

    def _past_record(self, messages):
        found = [m for m in messages if PAST_HEADER in m["content"]]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["role"], "system")
        return found[0]["content"]

    def _text(self, messages):
        return "\n".join(m["content"] for m in messages)

    def test_roll_request_thirty_exchanges_back_is_sent(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                history = self._compress(_exchanges(party_size, 59, roll_back=30), party_size)
                self.assertIn(ROLL_REQUEST, self._text(self._compose(history, party_size)))

    def test_sixty_exchanges_keeps_forty_and_labels_the_summary(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                history = self._compress(_exchanges(party_size, 60, roll_back=30), party_size)
                messages = self._compose(history, party_size)
                record = self._past_record(messages)
                self.assertIn("This same place, earlier in the current visit", record)
                self.assertIn("IN_ROOM_EVENTS", record)
                self.assertIn(ROLL_REQUEST, self._text(messages))
                self.assertEqual(sum(m["role"] == "user" for m in messages), 40)
                self.assertNotIn("SUMMARY OF EVENTS", record)
                self.assertNotIn("current location", record)

    def test_departed_rooms_are_one_past_record_oldest_first(self):
        chronicle = {
            "role": "assistant",
            "content": (
                "=== LOCATION CHRONICLE: Room (LOC00) ===  # PC: Kira\n\n"
                "[IMPORTANT: This is the canonical record of actual events that occurred "
                "at this location. Reference these as historical fact when narrating.]\n\n"
                "OLDEST_EVENTS\n\n[AI-Generated Chronicle Summary]"
            ),
        }
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                history = [
                    chronicle,
                    _departed("LOC01", "TWO_ROOMS_BACK"),
                    _departed("LOC02", "ONE_ROOM_BACK"),
                    _in_room("LOC03", "SAME_VISIT"),
                ] + _exchanges(party_size, 2)
                stored = copy.deepcopy(history)
                messages = self._compose(history, party_size)
                record = self._past_record(messages)
                order = ["Room (LOC00):", "OLDEST_EVENTS", "TWO_ROOMS_BACK",
                         "ONE_ROOM_BACK", "SAME_VISIT"]
                self.assertEqual(sorted(order, key=record.index), order)
                for dropped in ("===  #", "LOCATION SUMMARY", "LOCATION CHRONICLE",
                                "PROVENANCE", "canonical record", "AI-Generated"):
                    self.assertNotIn(dropped, record)
                for text in order[1:]:
                    self.assertEqual(self._text(messages).count(text), 1)
                self.assertEqual(sum(m["role"] == "assistant" for m in messages), 2)
                self.assertEqual(history, stored)

    def test_no_summary_means_no_past_record(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                messages = self._compose(_exchanges(party_size, 2), party_size)
                self.assertNotIn(PAST_HEADER, self._text(messages))

    def test_older_notes_carry_only_the_players_words(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                history = _exchanges(party_size, 3)
                stored = copy.deepcopy(history)
                sent = [m["content"] for m in self._compose(history, party_size) if m["role"] == "user"]
                head = "Dungeon Master Note: Current date and time: 1492 Ches 3 10:00:00"
                if party_size == 4:
                    head += ", Spring season"
                self.assertEqual(sent[:2], [f"{head}. Player: [Kira]: words {n}" for n in (0, 1)])
                self.assertEqual(sent[2], stored[4]["content"])
                self.assertEqual(history, stored)

    def test_retry_matches_the_normal_turn(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                history = [_departed("LOC01", "TWO_ROOMS_BACK")] + _exchanges(party_size, 3)
                normal = self._compose(history, party_size)
                retry = self._compose(history, party_size, retry=True)
                self.assertEqual(retry[:-1], normal)
                self.assertEqual(retry[-1], {"role": "user", "content": "CORRECTION"})


class TestCampaignManagerModuleScanQuarantine(unittest.TestCase):
    def test_campaign_manager_scans_for_new_modules_only_once_per_process(self):
        from core.managers.campaign_manager import CampaignManager

        original_flag = CampaignManager._module_scan_attempted
        CampaignManager._module_scan_attempted = False
        try:
            with patch("core.managers.campaign_manager.llm.call", side_effect=AssertionError("unexpected call")), \
                 patch.object(CampaignManager, "_scan_for_new_modules") as mock_scan:
                CampaignManager()
                CampaignManager()
            self.assertEqual(mock_scan.call_count, 1)
        finally:
            CampaignManager._module_scan_attempted = original_flag


class TestSourceContracts(unittest.TestCase):
    def _read(self, relative_path):
        file_path = os.path.join(PROJECT_ROOT, relative_path)
        with open(file_path, "r", encoding="utf-8") as f:
            return f.read()

    def test_main_sanitizer_filters_derived_location_context(self):
        source = self._read("core/ai/prompt_assembly.py")
        self.assertIn("is_derived_location_context_message", source)
        self.assertIn("derived_context_matches_scene", source)
        self.assertIn("_build_past_record", source)
        main_source = self._read("main.py")
        self.assertIn("prompt_assembly.compose_narrator_prompt(", main_source)

    def test_reconciler_skips_derived_location_context_blocks(self):
        source = self._read("utils/reconcile_location_state.py")
        self.assertIn("is_derived_location_context_message", source)
        self.assertIn("Skipping derived location context block", source)

    def test_incremental_summary_emits_provenance(self):
        source = self._read("core/ai/incremental_compression.py")
        self.assertIn("inject_location_provenance", source)
        self.assertIn('"location_summary"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
