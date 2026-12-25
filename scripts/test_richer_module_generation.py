# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free contracts for room people and authored area detail."""

from copy import deepcopy
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

from jsonschema import validate

from scripts.core_chat_test_safety import arm_process_tripwires

ROOT = Path(__file__).resolve().parents[1]
OPENINGS = "Wants and secrets are openings for the players, not a script."


class RicherModuleGenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        arm_process_tripwires()
        self.enterContext(patch.dict(sys.modules, {"config": ModuleType("config")}))
        from core.generators import area_generator, location_generator

        self.area_generator = area_generator
        self.locations = location_generator.LocationGenerator()
        self.model = self.enterContext(patch.object(location_generator.llm, "call"))

    def _assert_person_prompt(self) -> None:
        prompt = self.model.call_args.kwargs["messages"][-1]["content"]
        for term in ("wants", "secret", "revealedWhen", OPENINGS):
            self.assertIn(term, prompt)
        self.assertIn("optional", prompt.lower())

    def test_batch_keeps_wants_and_optional_secret_pair(self) -> None:
        area = json.loads(
            (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
        )
        legacy_room = area["locations"][0]
        people = [
            {
                "name": "Mara",
                "description": "A mason.",
                "attitude": "friendly",
                "wants": "Recover her tools.",
                "secret": "Her brother took them.",
                "revealedWhen": "Someone asks who had the key.",
            },
            {
                "name": "Beren",
                "description": "A baker.",
                "attitude": "neutral",
                "wants": "Hire a courier.",
            },
        ]
        generated_room = deepcopy(legacy_room)
        generated_room["npcs"] = people
        self.model.return_value = json.dumps({"locations": [generated_room]})
        area["locations"] = [legacy_room]

        rooms = self.locations.generate_locations(area, {}, {})["locations"]

        self.model.assert_called_once()
        self._assert_person_prompt()
        self.assertEqual(rooms[0]["npcs"], people)
        room_schema = self.locations.schema["properties"]["locations"]["items"]
        area_schema = json.loads((ROOT / "schemas/locationfile_schema.json").read_text(encoding="utf-8"))
        for room in (legacy_room, rooms[0]):
            with self.subTest(generated=room is rooms[0]):
                validate(instance=room, schema=room_schema)
                validate(instance={**area, "locations": [room]}, schema=area_schema)

    def test_field_prompt_uses_same_person_contract(self) -> None:
        self.model.return_value = "[]"
        schema = self.locations.schema["properties"]["locations"]["items"]["properties"]["npcs"]

        self.assertEqual(self.locations.generate_field("npcs", schema, {}), [])

        self.model.assert_called_once()
        self._assert_person_prompt()

    def test_area_keeps_description_without_template_features_or_notes(self) -> None:
        generator = self.area_generator.AreaGenerator()
        description = "Bells thrum beneath the tide."
        self.model.return_value = json.dumps(
            {"refinedName": "The Drowned Quarter", "description": description}
        )
        map_data = {"rooms": [{"id": "R01", "name": "Quay", "type": "room"}]}
        with patch.object(generator.map_gen, "generate_layout", return_value=map_data):
            area = generator.generate_area(
                "Quay", "A01", {}, self.area_generator.AreaConfig(num_locations=1), "R"
            )

        self.model.assert_called_once()
        self.assertEqual(area["areaDescription"], description)
        self.assertNotIn("areaFeatures", area)
        self.assertNotIn("notes", area)
