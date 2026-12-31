#!/usr/bin/env python3
"""Regression tests for derived player_quests regeneration contract (Step 3.3)."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from utils.quest_player_formatter import ensure_player_quests_file, format_quests_for_player
from web.extensions.tabletop_socket_handlers import handle_plot_data_request_impl


class TestEnsurePlayerQuestsFile(unittest.TestCase):
    """Behavior tests for derived player_quests file creation contract."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="player_quests_regen_")
        self.previous_cwd = os.getcwd()
        os.chdir(self.temp_dir)

    def tearDown(self):
        os.chdir(self.previous_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_json(self, path: Path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def test_missing_player_quests_is_regenerated_from_plot(self):
        module_dir = Path("modules") / "TestModule"
        plot_path = module_dir / "module_plot.json"
        self._write_json(
            plot_path,
            {
                "plotPoints": [
                    {
                        "id": "PP001",
                        "title": "Find the tower",
                        "description": "Travel to the old tower.",
                        "status": "not started",
                        "sideQuests": [],
                    }
                ]
            },
        )

        result = ensure_player_quests_file("TestModule")

        self.assertEqual(result["status"], "regenerated")
        player_quests_path = Path(result["path"])
        self.assertTrue(player_quests_path.exists())

        data = json.loads(player_quests_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("module"), "TestModule")
        self.assertIn("PP001", data.get("quests", {}))

    def test_existing_player_quests_is_preserved(self):
        module_dir = Path("modules") / "TestModule"
        existing_path = module_dir / "player_quests_TestModule.json"
        self._write_json(existing_path, {"module": "TestModule", "quests": {}})

        result = ensure_player_quests_file("TestModule")

        self.assertEqual(result["status"], "exists")
        self.assertEqual(Path(result["path"]), existing_path)

    def test_missing_plot_yields_failed_status(self):
        result = ensure_player_quests_file("TestModule")
        self.assertEqual(result["status"], "failed")


class TestPlotDataRequestRegenerationFallback(unittest.TestCase):
    """Socket handler tests for regeneration and fail-open fallback behavior."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="plot_data_req_")
        self.previous_cwd = os.getcwd()
        os.chdir(self.temp_dir)

        self.module_name = "TestModule"
        self.module_dir = Path("modules") / self.module_name
        self.module_dir.mkdir(parents=True, exist_ok=True)

        self._write_json(
            Path("party_tracker.json"),
            {
                "module": self.module_name,
                "partyMembers": ["Hero"],
                "active_character": "Hero",
                "worldConditions": {},
            },
        )

        self.plot_payload = {
            "plotPoints": [
                {
                    "id": "PP001",
                    "title": "Original Title",
                    "description": "Original plot description.",
                    "status": "in progress",
                    "sideQuests": [],
                }
            ]
        }
        self._write_json(self.module_dir / "module_plot.json", self.plot_payload)

        self.emits = []
        self.debug_messages = []

    def tearDown(self):
        os.chdir(self.previous_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_json(self, path: Path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def _emit(self, event, payload):
        self.emits.append((event, payload))

    def _debug(self, message, category=None):
        self.debug_messages.append((message, category))

    def _latest_plot_payload(self):
        for event, payload in reversed(self.emits):
            if event == "plot_data_response":
                return payload
        return None

    def test_missing_player_quests_regenerates_and_serves_player_payload(self):
        handle_plot_data_request_impl(self._emit, self._debug)

        output = self._latest_plot_payload()
        self.assertIsNotNone(output)
        self.assertIsNone(output.get("error"))

        plot_points = output.get("data", {}).get("plotPoints", [])
        self.assertEqual(len(plot_points), 1)
        self.assertEqual(plot_points[0].get("description"), "Original plot description.")

        player_quests_path = self.module_dir / f"player_quests_{self.module_name}.json"
        self.assertTrue(player_quests_path.exists())

    def test_existing_player_quests_is_used_without_regeneration(self):
        self._write_json(
            self.module_dir / f"player_quests_{self.module_name}.json",
            {
                "module": self.module_name,
                "quests": {
                    "PP001": {
                        "id": "PP001",
                        "title": "Friendly Title",
                        "playerDescription": "Friendly quest text.",
                        "originalDescription": "Original plot description.",
                        "status": "in progress",
                        "type": "main",
                        "sideQuests": {},
                    }
                },
            },
        )

        handle_plot_data_request_impl(self._emit, self._debug)
        output = self._latest_plot_payload()
        plot_points = output.get("data", {}).get("plotPoints", [])
        self.assertEqual(plot_points[0].get("description"), "Friendly quest text.")

    def test_failed_regeneration_falls_back_to_original_plot_data(self):
        with patch(
            "utils.quest_player_formatter.ensure_player_quests_file",
            return_value={
                "status": "failed",
                "path": str(self.module_dir / f"player_quests_{self.module_name}.json"),
            },
        ):
            handle_plot_data_request_impl(self._emit, self._debug)

        output = self._latest_plot_payload()
        self.assertIsNotNone(output)
        self.assertIsNone(output.get("error"))

        plot_points = output.get("data", {}).get("plotPoints", [])
        self.assertEqual(plot_points[0].get("description"), "Original plot description.")

    def test_invalid_player_quests_json_falls_back_to_original_plot_data(self):
        player_quests_path = self.module_dir / f"player_quests_{self.module_name}.json"
        player_quests_path.write_text("{not-valid-json", encoding="utf-8")

        handle_plot_data_request_impl(self._emit, self._debug)

        output = self._latest_plot_payload()
        self.assertIsNotNone(output)
        self.assertIsNone(output.get("error"))

        plot_points = output.get("data", {}).get("plotPoints", [])
        self.assertEqual(plot_points[0].get("description"), "Original plot description.")


class TestPlayerQuestWordingReuse(unittest.TestCase):
    """Unchanged quest wording is reused; only new or changed text reaches the model."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="player_quests_reuse_")
        self.previous_cwd = os.getcwd()
        os.chdir(self.temp_dir)
        self.module_dir = Path("modules") / "TestModule"
        self.player_path = self.module_dir / "player_quests_TestModule.json"

    def tearDown(self):
        os.chdir(self.previous_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_json(self, path: Path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def _read_player_quests(self):
        return json.loads(self.player_path.read_text(encoding="utf-8"))

    def _stored_player_quests(self):
        return {
            "module": "TestModule",
            "quests": {
                "PP001": {
                    "id": "PP001",
                    "title": "Find the tower",
                    "playerDescription": "Friendly A.",
                    "originalDescription": "Old text.",
                    "status": "in progress",
                    "type": "main",
                    "sideQuests": {
                        "SQ1": {
                            "id": "SQ1",
                            "title": "Side",
                            "playerDescription": "Friendly side.",
                            "originalDescription": "Side text.",
                            "status": "in progress",
                            "type": "side",
                        }
                    },
                }
            },
        }

    def _plot(self, pp001_text="Old text.", pp001_status="in progress", extra_points=()):
        return {
            "plotPoints": [
                {
                    "id": "PP001",
                    "title": "Find the tower",
                    "description": pp001_text,
                    "status": pp001_status,
                    "sideQuests": [
                        {"id": "SQ1", "title": "Side", "description": "Side text.", "status": "in progress"}
                    ],
                },
                *extra_points,
            ]
        }

    @staticmethod
    def _sent_ids(batch_mock):
        sent = set()
        for call in batch_mock.call_args_list:
            sent.update(call.args[0].keys())
        return sent

    def test_unchanged_text_is_not_resent_and_keeps_wording(self):
        self._write_json(self.player_path, self._stored_player_quests())

        with patch("utils.quest_player_formatter.format_quest_batch") as batch:
            self.assertTrue(format_quests_for_player("TestModule", self._plot()))

        batch.assert_not_called()
        data = self._read_player_quests()
        self.assertEqual(data["quests"]["PP001"]["playerDescription"], "Friendly A.")
        self.assertEqual(data["quests"]["PP001"]["sideQuests"]["SQ1"]["playerDescription"], "Friendly side.")
        self.assertEqual(data["quests"]["PP001"]["sideQuests"]["SQ1"]["originalDescription"], "Side text.")

    def test_changed_and_new_main_and_side_quests_are_resent(self):
        self._write_json(self.player_path, self._stored_player_quests())
        new_points = (
            {
                "id": "PP002",
                "title": "Second quest",
                "description": "New quest.",
                "status": "in progress",
                "sideQuests": [
                    {"id": "SQ2", "title": "New side", "description": "New side text.", "status": "in progress"}
                ],
            },
        )
        reply = {"PP001": "Reworded A.", "PP002": "Reworded B.", "SQ2": "Reworded side."}

        with patch("utils.quest_player_formatter.format_quest_batch", return_value=reply) as batch:
            self.assertTrue(
                format_quests_for_player("TestModule", self._plot(pp001_text="New text.", extra_points=new_points))
            )

        self.assertEqual(self._sent_ids(batch), {"PP001", "PP002", "SQ2"})
        data = self._read_player_quests()
        self.assertEqual(data["quests"]["PP001"]["playerDescription"], "Reworded A.")
        self.assertEqual(data["quests"]["PP002"]["playerDescription"], "Reworded B.")
        self.assertEqual(data["quests"]["PP002"]["sideQuests"]["SQ2"]["playerDescription"], "Reworded side.")
        self.assertEqual(data["quests"]["PP002"]["sideQuests"]["SQ2"]["originalDescription"], "New side text.")
        self.assertEqual(data["quests"]["PP001"]["sideQuests"]["SQ1"]["playerDescription"], "Friendly side.")

    def test_status_only_change_updates_status_without_model_call(self):
        self._write_json(self.player_path, self._stored_player_quests())

        with patch("utils.quest_player_formatter.format_quest_batch") as batch:
            self.assertTrue(format_quests_for_player("TestModule", self._plot(pp001_status="completed")))

        batch.assert_not_called()
        data = self._read_player_quests()
        self.assertEqual(data["quests"]["PP001"]["status"], "completed")
        self.assertEqual(data["quests"]["PP001"]["playerDescription"], "Friendly A.")

    def test_fallback_entry_is_resent(self):
        stored = self._stored_player_quests()
        stored["quests"]["PP001"]["playerDescription"] = "Old text."
        self._write_json(self.player_path, stored)

        with patch(
            "utils.quest_player_formatter.format_quest_batch", return_value={"PP001": "Real rewrite."}
        ) as batch:
            self.assertTrue(format_quests_for_player("TestModule", self._plot()))

        self.assertEqual(self._sent_ids(batch), {"PP001"})
        self.assertEqual(self._read_player_quests()["quests"]["PP001"]["playerDescription"], "Real rewrite.")


if __name__ == "__main__":
    unittest.main()
