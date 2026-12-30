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
    def test_rewrite_does_not_add_people_listed_in_other_rooms(self) -> None:
        schema = json.loads((ROOT / "schemas/loca_schema.json").read_text(encoding="utf-8"))
        location = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )["locations"][0]
        resident, stranger, *intruders = [
            {"name": name, "description": "A local.", "attitude": "Friendly"}
            for name in ("Ranger Marcus", "New Stranger", "Tom", "Brann", "Finn", "Jeb")
        ]
        location["npcs"] = [resident]
        rewritten = dict(location, npcs=[resident, *intruders, stranger])
        other_rooms = (
            {"locationId": "RO02", "npcs": [
                {"name": "Quartermaster Brann"}, "Dock Worker Finn", "Apprentice Jeb", resident,
            ]},
            {"locationId": "RO03", "npcs": [{"name": "Messenger Tom"}]},
        )
        for size in (1, 4):
            with self.subTest(size=size):
                tracker = {"module": "Capture_Arena", "partyMembers": [f"PC {i}" for i in range(size)]}
                self._assert_rewrite(
                    tracker, schema, location, rewritten, [resident, stranger], other_rooms=other_rooms,
                )

    def test_rewrite_does_not_add_party_companions(self) -> None:
        schema = json.loads((ROOT / "schemas/loca_schema.json").read_text(encoding="utf-8"))
        location = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )["locations"][0]
        existing, departing, newcomer, traveler, alias = [
            {"name": name, "description": "A merchant.", "attitude": "Friendly"}
            for name in ("Merchant Vera", "Thane", "Merchant Kael", "Scout Kira", "Vera")
        ]
        location["npcs"] = [existing, departing]
        rewritten = dict(location, npcs=[existing, traveler, newcomer, alias])
        for size in (1, 4):
            tracker = {
                "module": "Capture_Arena",
                "partyMembers": [f"PC {i}" for i in range(size)],
                "partyNPCs": ["Kira", {"name": "Vera"}],
            }
            with self.subTest(size=size):
                self._assert_rewrite(tracker, schema, location, rewritten, [existing, newcomer])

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

    def test_rewrite_restores_omitted_monster_fields_by_name(self) -> None:
        schema = json.loads((ROOT / "schemas/loca_schema.json").read_text(encoding="utf-8"))
        location = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )["locations"][0]
        quantity = {"min": 1, "max": 1}
        location["monsters"] = [
            {
                "name": "The Entity",
                "quantity": quantity,
                "disposition": "imprisoned",
                "wants": "Freedom.",
                "secret": "A fragment of the imprisoned being.",
                "revealedWhen": "The binding staff is used.",
            },
            {
                "name": "Shadow of Sir Garran",
                "quantity": quantity,
                "disposition": "guardian",
                "wants": "Guard the journal.",
                "secret": "Not Sir Garran himself.",
            },
            {"name": "Barrow Guardian", "quantity": quantity, "wants": "Hold the inner door."},
            {"name": "Barrow Guardian", "quantity": quantity, "wants": "Second copy."},
        ]
        rewritten = deepcopy(location)
        rewritten["monsters"] = [
            {"name": "the ENTITY", "quantity": quantity, "disposition": "imprisoned"},
            {
                "name": "Shadow of Sir Garran",
                "quantity": quantity,
                "disposition": "guardian",
                "wants": "Keep the journal hidden.",
            },
            {"name": "Barrow Guardian", "quantity": quantity, "disposition": "protective"},
            {"name": "Wight", "quantity": quantity, "disposition": "hostile"},
        ]
        expected = deepcopy(rewritten["monsters"])
        expected[0].update(
            {
                "wants": "Freedom.",
                "secret": "A fragment of the imprisoned being.",
                "revealedWhen": "The binding staff is used.",
            }
        )
        expected[1]["secret"] = "Not Sir Garran himself."

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                tracker = {
                    "module": "Capture_Arena",
                    "partyMembers": [{"name": f"PC {i}"} for i in range(party_size)],
                }
                self._assert_rewrite(
                    tracker, schema, location, rewritten, expected, key="monsters"
                )

    def _assert_rewrite(
        self,
        tracker: dict[str, object],
        schema: dict[str, object],
        location: dict[str, object],
        rewritten: dict[str, object],
        expected: list[dict[str, str]],
        key: str = "npcs",
        *,
        other_rooms: tuple[dict[str, object], ...] = (),
    ) -> None:
        area = {"locations": deepcopy([location, *other_rooms])}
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
            self._invoke_rewrite(
                tracker, schema, area, location, rewritten, expected, path_manager, key
            )
        self.assertEqual(area["locations"][1:], list(other_rooms))

    def _invoke_rewrite(
        self,
        tracker: dict[str, object],
        schema: dict[str, object],
        area: dict[str, list[dict[str, object]]],
        location: dict[str, object],
        rewritten: dict[str, object],
        expected: list[dict[str, str]],
        path_manager: Mock,
        key: str,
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

        self.assertEqual(result[key], expected)
        make_path_manager.assert_called_once_with(tracker["module"])
        write.assert_called_once_with(area, path_manager.get_area_path.return_value)
        self.assertEqual(area["locations"][0][key], expected)
        self.assertIn("unless play changed them", model.call_args.kwargs["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
