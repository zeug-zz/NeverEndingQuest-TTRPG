# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
"""Travel narration is written on first need, not while analyzing a module."""

import json
import os
import tempfile
import unittest
from unittest import mock

from core.generators import module_stitcher


class LazyTravelNarrationTest(unittest.TestCase):
    def _stitcher(self, root):
        stitcher = module_stitcher.ModuleStitcher.__new__(module_stitcher.ModuleStitcher)
        stitcher.modules_dir = root
        stitcher.provider_stage_errors = []
        stitcher.world_registry_file = os.path.join(root, "world_registry.json")
        with open(stitcher.world_registry_file, "w", encoding="utf-8") as handle:
            json.dump({"modules": {"Keep": {"moduleName": "Keep"}}, "areas": {}}, handle)
        stitcher.world_registry = stitcher._load_world_registry()
        return stitcher

    def test_written_once_on_first_need(self) -> None:
        with tempfile.TemporaryDirectory(dir=".") as root:
            os.mkdir(os.path.join(root, "Keep"))
            stitcher = self._stitcher(root)
            reply = '{"travelNarration":"A long road.","dmGuidance":"Go."}'
            with mock.patch.object(module_stitcher.llm, "call", return_value=reply) as call:
                self.assertNotIn("travelNarration", stitcher.analyze_module("Keep"))
                call.assert_not_called()
                for _ in range(2):
                    result = stitcher.get_module_travel_narration("Keep")
                    self.assertEqual(result["travelNarration"], "A long road.")
                call.assert_called_once()
            saved = stitcher._load_world_registry()["modules"]["Keep"]
            self.assertEqual(saved["travelNarration"]["travelNarration"], "A long road.")

    def test_failure_keeps_fallback_and_saves_nothing(self) -> None:
        with tempfile.TemporaryDirectory(dir=".") as root:
            stitcher = self._stitcher(root)
            with mock.patch.object(module_stitcher.llm, "call", side_effect=RuntimeError("down")):
                result = stitcher.get_module_travel_narration("Keep")
            self.assertIn("new", result["travelNarration"])
            saved = stitcher._load_world_registry()["modules"]["Keep"]
            self.assertNotIn("travelNarration", saved)


if __name__ == "__main__":
    unittest.main()
