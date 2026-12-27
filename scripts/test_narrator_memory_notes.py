# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Visit notes and whole chronicles stay intact in narrator history."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.ai.cumulative_summary as cumulative_summary
import utils.compression.conversation_compressor_parallel as parallel_module
from utils.compression.conversation_compressor_parallel import ParallelConversationCompressor
from utils.compression.multi_pc_conversation_compressor import MultiPCConversationCompressor


def _chronicle(number: int) -> dict:
    location_id = "A0%d" % number
    return {
        "role": "assistant",
        "content": (
            "=== LOCATION SUMMARY ===\n\n"
            "Room (%s): Chronicle %d keeps its facts.\n\n"
            "[AI-Generated Chronicle Summary]"
        ) % (location_id, number),
    }


def _history() -> list:
    history = [
        {
            "role": "assistant",
            "content": "=== LOCATION SUMMARY ===\n\nOld Room (A00): old prose summary.",
        },
        {
            "role": "assistant",
            "content": (
                "=== LOCATION SUMMARY ===\n"
                "[LOCATION_PROVENANCE module=Keep area=CTR001 "
                "location=A05 kind=location_summary]\n\n"
                "New visit notes with provenance."
            ),
        },
    ]
    history.extend(_chronicle(number) for number in range(1, 5))
    for number in range(18):
        history.extend(
            [
                {"role": "user", "content": "Recent player line %d." % number},
                {"role": "assistant", "content": "Recent reply %d." % number},
            ]
        )
    return history


class NarratorMemoryNotesTests(unittest.TestCase):
    def test_only_newest_whole_chronicle_is_exempt_for_both_compressors(self) -> None:
        history = _history()
        for compressor_type in (ParallelConversationCompressor, MultiPCConversationCompressor):
            with self.subTest(compressor=compressor_type.__name__):
                compressor = compressor_type(cache_file="tmp/narrator_memory_notes_cache.json")
                sections = compressor.extract_all_sections(history)
                section_matches = [
                    full_match
                    for message_sections in sections.values()
                    for _, _, full_match, _ in message_sections
                ]
                combined = "\n".join(section_matches)

                self.assertIn("old prose summary", combined)
                for number in (1, 2, 3):
                    self.assertIn("Chronicle %d keeps its facts" % number, combined)
                self.assertNotIn("New visit notes with provenance", combined)
                self.assertNotIn("Chronicle 4 keeps its facts", combined)

    def test_cached_squeeze_does_not_replace_newest_whole_chronicle(self) -> None:
        history = _history()
        newest_index = 5
        newest_content = history[newest_index]["content"]
        newest_narrative = "Room (A04): Chronicle 4 keeps its facts."

        with tempfile.TemporaryDirectory(dir="tmp") as scratch:
            history_path = Path(scratch) / "history.json"
            history_path.write_text(json.dumps(history), encoding="utf-8")
            for compressor_type in (ParallelConversationCompressor, MultiPCConversationCompressor):
                with self.subTest(compressor=compressor_type.__name__):
                    compressor = compressor_type(
                        cache_file=str(Path(scratch) / (compressor_type.__name__ + ".json"))
                    )
                    sections = compressor.extract_all_sections(history)
                    for message_sections in sections.values():
                        for _, section_id, _, narrative in message_sections:
                            compressor.cache[compressor._cache_key(section_id, narrative)] = {
                                "original": narrative,
                                "compressed": "CACHED-SQUEEZE",
                            }

                    newest_section_id = (
                        "Location_A04_PC_party"
                        if compressor_type is MultiPCConversationCompressor
                        else "Location_A04"
                    )
                    compressor.cache[compressor._cache_key(newest_section_id, newest_narrative)] = {
                        "original": newest_narrative,
                        "compressed": "STALE-CACHED-CHRONICLE",
                    }
                    with (
                        mock.patch.object(compressor, "save_cache"),
                        mock.patch.object(
                            parallel_module,
                            "CharacterSheetConversationCompressor",
                        ) as character_compressor,
                    ):
                        character_compressor.return_value.compress_conversation_history.side_effect = (
                            lambda messages: messages
                        )
                        result = compressor.process_conversation_history(str(history_path))

                    self.assertEqual(result[newest_index]["content"], newest_content)
                    self.assertNotIn(
                        "STALE-CACHED-CHRONICLE",
                        result[newest_index]["content"],
                    )

    def test_visit_notes_prompt_accepts_one_and_four_pc_trackers(self) -> None:
        for party in (["Aldra"], ["Aldra", "Brom", "Cassia", "Dorn"]):
            with self.subTest(party_size=len(party)):
                tracker = {"partyMembers": party, "partyNPCs": []}
                history = [
                    {"role": "user", "content": "Player: We cross the square."},
                    {"role": "assistant", "content": "You cross the square."},
                ]
                with mock.patch.object(
                    cumulative_summary.llm,
                    "call",
                    return_value="The party crossed the square.",
                ) as call:
                    result = cumulative_summary.generate_location_summary(
                        "Town Square",
                        history,
                        tracker,
                    )

                self.assertEqual(result, "The party crossed the square.")
                call.assert_called_once()
                system, user = (message["content"] for message in call.call_args.kwargs["messages"])
                self.assertIn(
                    "- Spell every name as the FACTS spell it, with the same capitals.",
                    system,
                )
                self.assertIn("- Where a price or amount changed, the last one is the price.", system)
                self.assertIn("Player characters: " + ", ".join(party), user)


if __name__ == "__main__":
    unittest.main()
