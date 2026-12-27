#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Current area detail is added to the location message without filler."""

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.ai import conversation_utils

FEATURE_FILLER = (
    "ancient murals",
    "mysterious mechanisms",
    "forgotten shrines",
    "hidden passages",
    "ancient trees",
    "rock formations",
    "water sources",
    "animal dens",
    "market square",
    "local tavern",
    "guard posts",
    "merchant quarter",
    "ruins",
    "bridges",
    "crossroads",
    "landmarks",
    "interesting locations",
)

NOTE_FILLER = (
    "Consider lighting sources and trap placement. Underground areas may have limited resources.",
    "Weather and terrain should affect travel times. Random encounters keep exploration tense.",
    "NPCs should have daily routines. Political factions create roleplay opportunities.",
    "Balance combat, exploration, and social encounters. Transitions between areas should feel natural.",
    "Customize this area to fit your module's needs.",
)

EMPTY_LOCATION_BYTES = (
    b'Current Location:\n{"locationId":"LOC001","name":"West Gallery"}\n'
)

AREA_PROSE_ABOUT = (
    "Written before play; what has happened since takes precedence."
)


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class TestNarratorAreaContext(unittest.TestCase):
    def setUp(self):
        scratch = PROJECT_ROOT / "tmp"
        scratch.mkdir(exist_ok=True)
        fixture = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(fixture.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(fixture.name)

    def _area(self, area_id="AREA001", **fields):
        area = {
            "areaId": area_id,
            "locations": [{"locationId": "LOC001", "name": "West Gallery"}],
        }
        area.update(fields)
        return area

    def _location_message(
        self,
        area_files,
        party_size=1,
        current_area_id="AREA001",
        module_name="Fixture Module",
        location_id="LOC001",
        world_conditions=None,
    ):
        module_slug = module_name.replace(" ", "_")
        for area_id, area_data in area_files.items():
            _write_json(
                Path("modules") / module_slug / "areas" / f"{area_id}.json",
                area_data,
            )

        tracker = {
            "module": module_name,
            "partyMembers": [f"PC {index}" for index in range(1, party_size + 1)],
            "partyNPCs": [],
            "worldConditions": {
                "currentArea": "Fixture",
                "currentAreaId": current_area_id,
                "currentLocationId": location_id,
                **(world_conditions or {}),
            },
        }
        _write_json(Path("party_tracker.json"), tracker)

        class FixtureCampaignManager:
            def __init__(self):
                self.party_tracker_data = tracker
                self.campaign_data = {"availableModules": [], "hubs": {}}

        campaign = types.ModuleType("core.managers.campaign_manager")
        campaign.CampaignManager = FixtureCampaignManager
        with patch.dict(sys.modules, {"core.managers.campaign_manager": campaign}), \
             patch.object(conversation_utils, "build_atlas_for_module", return_value=None), \
             patch.object(conversation_utils, "inject_campaign_summaries"), \
             patch.object(conversation_utils, "generate_chat_history"), \
             patch.object(conversation_utils, "_departed_places", return_value=set()), \
             patch("builtins.print"):
            history = conversation_utils.update_conversation_history(
                [{"role": "user", "content": "We look around."}],
                tracker,
                {},
                {},
            )

        messages = [
            message["content"]
            for message in history
            if message.get("role") == "system"
            and message.get("content", "").startswith("Current Location:\n")
        ]
        self.assertEqual(len(messages), 1)
        return messages[0]

    def _location_payload(self, content):
        return json.loads(content.split("\n", 1)[1])

    def test_area_without_fields_keeps_location_message_bytes_for_one_and_four_pc(self):
        area = self._area()
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                message = self._location_message(
                    {"AREA001": area}, party_size=party_size
                )
                self.assertEqual(message.encode("utf-8"), EMPTY_LOCATION_BYTES)
                self.assertNotIn("area", self._location_payload(message))

    def test_only_generator_filler_keeps_location_message_bytes_unchanged(self):
        for note in NOTE_FILLER:
            area = self._area(areaFeatures=list(FEATURE_FILLER), notes=note)
            for party_size in (1, 4):
                with self.subTest(note=note, party_size=party_size):
                    message = self._location_message(
                        {"AREA001": area}, party_size=party_size
                    )
                    self.assertEqual(message.encode("utf-8"), EMPTY_LOCATION_BYTES)
                    self.assertNotIn("area", self._location_payload(message))

    def test_area_detail_is_filtered_and_limited_to_current_area_for_one_and_four_pc(self):
        area = self._area(
            areaDescription="AUTHORED_AREA_DESCRIPTION",
            areaFeatures=[*FEATURE_FILLER, "AUTHORED_FEATURE"],
            notes="AUTHORED_AREA_NOTE",
            secret="AREA_SECRET_MUST_NOT_BE_SENT",
            npcs=[{"name": "Person", "secret": "PERSON_SECRET_MUST_NOT_BE_SENT"}],
        )
        other_area = self._area(
            area_id="AREA002",
            areaDescription="OTHER_AREA_MUST_NOT_BE_SENT",
        )

        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                message = self._location_message(
                    {"AREA001": area, "AREA002": other_area},
                    party_size=party_size,
                    world_conditions={"season": "Spring", "weather": "Rain"},
                )
                self.assertTrue(
                    message.startswith('Current Location:\n{"locationId"')
                )
                payload = self._location_payload(message)
                self.assertEqual(payload["today"], "Spring (game date), weather: Rain. This overrides season or weather words in the place text.")
                self.assertEqual(list(payload)[-1], "area")
                self.assertEqual(list(payload["area"])[0], "about")
                self.assertEqual(payload["area"], {
                    "about": AREA_PROSE_ABOUT,
                    "areaDescription": "AUTHORED_AREA_DESCRIPTION",
                    "areaFeatures": ["AUTHORED_FEATURE"],
                    "notes": "AUTHORED_AREA_NOTE",
                })
                self.assertNotIn("AREA_SECRET_MUST_NOT_BE_SENT", message)
                self.assertNotIn("PERSON_SECRET_MUST_NOT_BE_SENT", message)
                self.assertNotIn("OTHER_AREA_MUST_NOT_BE_SENT", message)

    def test_filler_matching_is_exact(self):
        area = self._area(
            areaFeatures=["ancient murals "],
            notes=NOTE_FILLER[0] + " Add spare torches.",
        )
        message = self._location_message({"AREA001": area})
        payload = self._location_payload(message)
        self.assertEqual(payload["area"], {
            "about": AREA_PROSE_ABOUT,
            "areaFeatures": ["ancient murals "],
            "notes": NOTE_FILLER[0] + " Add spare torches.",
        })

    def test_real_published_area_excludes_filler_and_keeps_authored_text(self):
        module_name = "The_Ancients_Lab"
        catalog = json.loads(
            (PROJECT_ROOT / "modules" / "published_modules.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn(module_name, catalog["modules"])
        source_path = (
            PROJECT_ROOT
            / "modules"
            / module_name
            / "areas"
            / "FG001.json"
        )
        area = json.loads(source_path.read_text(encoding="utf-8"))
        location_id = area["locations"][0]["locationId"]
        message = self._location_message(
            {area["areaId"]: area},
            module_name="The Ancients Lab",
            current_area_id=area["areaId"],
            location_id=location_id,
        )

        payload = self._location_payload(message)
        self.assertEqual(list(payload)[-1], "area")
        area_context = payload["area"]
        self.assertEqual(list(area_context)[0], "about")
        self.assertEqual(area_context["about"], AREA_PROSE_ABOUT)
        self.assertEqual(area_context["areaDescription"], area["areaDescription"])
        self.assertNotIn("areaFeatures", area_context)
        self.assertNotIn("notes", area_context)
        self.assertTrue(set(area["areaFeatures"]).issubset(set(FEATURE_FILLER)))
        self.assertIn(area["notes"], NOTE_FILLER)


if __name__ == "__main__":
    unittest.main()
