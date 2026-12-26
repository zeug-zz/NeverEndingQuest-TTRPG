# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks for one journal.json entry per visit."""

import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.memory.session_diary import _dedupe_source_beats
from utils.llm_router import llm


def beat(entry_id: int, title: str) -> dict:
    """Build one diary source beat with a unique signature."""
    return {
        "entry_id": entry_id,
        "title_key": title,
        "summary_text": f"Visit {entry_id} to {title}.",
        "signature": str(entry_id),
    }


class DiaryBeatTests(unittest.TestCase):
    def test_quick_return_is_kept(self) -> None:
        beats = [beat(1, "a"), beat(2, "b"), beat(3, "a")]
        self.assertEqual(_dedupe_source_beats(beats), beats)

    def test_adjacent_pair_from_old_journals_collapses(self) -> None:
        beats = [beat(1, "a"), beat(2, "a"), beat(3, "b"), beat(4, "b")]
        kept = _dedupe_source_beats(beats)
        self.assertEqual([item["title_key"] for item in kept], ["a", "b"])


class AdventureSummaryScriptTests(unittest.TestCase):
    def test_updates_location_without_writing_journal(self) -> None:
        previous = os.getcwd()
        (ROOT / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            os.chdir(scratch)
            try:
                self._run_script()
            finally:
                os.chdir(previous)

    def _run_script(self) -> None:
        location = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )["locations"][0]
        os.makedirs("schemas")
        os.makedirs("modules/logs")
        os.makedirs("modules/Capture_Arena/areas")
        shutil.copy(ROOT / "schemas/loca_schema.json", "schemas/loca_schema.json")
        area_path = Path("modules/Capture_Arena/areas/CTR001.json")
        journal = {"module": "Capture_Arena", "entries": []}
        for path, data in (
            (area_path, {"locations": [location]}),
            (Path("journal.json"), journal),
            (Path("party_tracker.json"), {"module": "Capture_Arena", "worldConditions": {}}),
            (Path("history.json"), [{"role": "assistant", "content": "The party waits."}]),
        ):
            path.write_text(json.dumps(data), encoding="utf-8")
        rewritten = dict(location, adventureSummary="The party waited.")
        argv = ["adv_summary.py", "history.json", "current_location.json",
                location["name"], "CTR001"]

        with patch.object(sys, "argv", argv), patch.object(
            llm, "call", side_effect=["The party waited here.", json.dumps(rewritten)]
        ) as model:
            runpy.run_path(str(ROOT / "core/ai/adv_summary.py"), run_name="__main__")

        self.assertEqual(model.call_count, 2)
        area = json.loads(area_path.read_text(encoding="utf-8"))
        self.assertEqual(area["locations"][0]["adventureSummary"], "The party waited.")
        self.assertEqual(json.loads(Path("journal.json").read_text(encoding="utf-8")), journal)


if __name__ == "__main__":
    unittest.main()
