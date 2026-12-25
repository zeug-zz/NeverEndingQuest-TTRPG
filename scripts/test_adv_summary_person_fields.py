# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free regression for room person fields in post-play rewrites."""

from copy import deepcopy
import json
from logging import NullHandler
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

import debug_config
from scripts.core_chat_test_safety import arm_process_tripwires

arm_process_tripwires()

ROOT = Path(__file__).resolve().parents[1]


class RoomPersonRewriteTests(unittest.TestCase):
    def test_rewrite_preserves_only_omitted_fields_for_remaining_people(self) -> None:
        schema = json.loads((ROOT / "schemas/loca_schema.json").read_text(encoding="utf-8"))
        location = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )["locations"][0]
        fields = {
            "wants": "Find a buyer.",
            "secret": "The buyer is her sister.",
            "revealedWhen": "The party finds her letter.",
        }
        location["npcs"] = [
            {"name": name, "description": "A merchant.", "attitude": "Friendly", **fields}
            for name in ("Mara", "Sabine", "Anya")
        ]
        rewritten = deepcopy(location)
        rewritten["npcs"] = [
            {"name": "mARA", "description": "A merchant.", "attitude": "Friendly"},
            {
                "name": "Sabine",
                "description": "A merchant.",
                "attitude": "Friendly",
                "wants": "Found a buyer.",
                "secret": "Now known to the party.",
            },
            {"name": "Anya Vale", "description": "A traveler.", "attitude": "Friendly"},
        ]
        expected = deepcopy(rewritten["npcs"])
        expected[0].update(fields)
        expected[1]["revealedWhen"] = fields["revealedWhen"]

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                tracker = {
                    "module": "Capture_Arena",
                    "partyMembers": [{"name": f"PC {i}"} for i in range(party_size)],
                }
                self._assert_rewrite(tracker, schema, location, rewritten, expected)

    def _assert_rewrite(
        self,
        tracker: dict[str, object],
        schema: dict[str, object],
        location: dict[str, object],
        rewritten: dict[str, object],
        expected: list[dict[str, str]],
    ) -> None:
        area = {"locations": [deepcopy(location)]}
        path_manager = Mock(module_name="Capture_Arena", module_dir="modules/Capture_Arena")
        path_manager.get_area_path.return_value = str(
            ROOT / "modules/Capture_Arena/areas/CTR001_BU.json"
        )
        with (
            patch.dict(sys.modules, {"config": ModuleType("config")}),
            patch.object(debug_config, "ERROR_LOG_FILE", "./game_errors.log"),
            patch.object(debug_config, "DEBUG_LOG_FILE", "./game_debug.log"),
            patch("logging.handlers.RotatingFileHandler", side_effect=lambda *a, **kw: NullHandler()),
        ):
            self._invoke_rewrite(tracker, schema, area, location, rewritten, expected, path_manager)

    def _invoke_rewrite(
        self,
        tracker: dict[str, object],
        schema: dict[str, object],
        area: dict[str, list[dict[str, object]]],
        location: dict[str, object],
        rewritten: dict[str, object],
        expected: list[dict[str, str]],
        path_manager: Mock,
    ) -> None:
        from core.ai import adv_summary
        from utils import encoding_utils

        with (
            patch.object(adv_summary, "debug_print"),
            patch.object(adv_summary, "get_game_time", return_value="Dawn"),
            patch.object(encoding_utils, "safe_json_load", return_value=tracker),
            patch.object(adv_summary, "load_json_file", side_effect=[schema, area]),
            patch.object(adv_summary, "ModulePathManager", return_value=path_manager) as make_path_manager,
            patch.object(adv_summary, "make_legacy_receipt_observer", return_value=Mock()),
            patch.object(adv_summary, "safe_json_dump") as write,
            patch.object(adv_summary.llm, "call", return_value=json.dumps(rewritten)) as model,
        ):
            result = adv_summary.update_location_json("The party met the merchants.", location, "CTR001")

        self.assertEqual(result["npcs"], expected)
        make_path_manager.assert_called_once_with(tracker["module"])
        write.assert_called_once_with(area, path_manager.get_area_path.return_value)
        self.assertEqual(area["locations"][0]["npcs"], expected)
        self.assertIn("unless play changed them", model.call_args.kwargs["messages"][0]["content"])
