# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free campaign chronicle request contract."""

import json
import unittest
from unittest import mock

from scripts.core_chat_test_safety import arm_process_tripwires

_TRIPWIRES = arm_process_tripwires()

from core.managers import campaign_manager


class CampaignChronicleRequests(unittest.TestCase):
    def test_campaign_chronicle_requests_grounded_play_for_one_and_four_pcs(self) -> None:
        manager = campaign_manager.CampaignManager.__new__(campaign_manager.CampaignManager)
        plot_points = [{"description": "An unplayed coronation", "status": "pending"}]
        export = {"relationships": {}, "artifacts": {}, "hubs": {}, "worldState": {}, "unlockedModules": []}

        for names in (("Aster",), ("Aster", "Bran", "Cora", "Dain")):
            with self.subTest(pcs=len(names)):
                lines = [f'{name}: "I will keep the gate, shift {i}."' for i, name in enumerate(names, 1)]
                history = [
                    {"role": "system", "content": "Unplayed backstory"},
                    *({"role": "user", "content": line} for line in lines),
                    {"role": "assistant", "content": "Linn handed over the gate key and left at dawn."},
                ]
                tale = "\n".join(message["content"] for message in history[1:])
                tracker = {"activeQuests": ["Tracker-only detail"]}
                with (
                    mock.patch.object(manager, "_load_module_plot_data", return_value={"plotPoints": plot_points}),
                    mock.patch.object(campaign_manager.llm, "call", side_effect=[tale, json.dumps(export)]) as call,
                ):
                    result = manager._generate_module_summary("Greyreach", tracker, history, skip_archiving=True)

                summary_call, export_call = (entry.kwargs for entry in call.call_args_list)
                system, evidence = (message["content"] for message in summary_call["messages"])
                self.assertLessEqual(len(system.splitlines()), 16)
                for instruction in (
                    "no more than 600 words",
                    "players' own words and deeds first",
                    "names and exact wording as given",
                    "promised, owed, begun, and left open",
                    "whom they met and how they parted",
                    "what changed in the world",
                    "Do not turn unplayed plot points into events",
                    "Do not invent any detail about a player character",
                ):
                    self.assertIn(instruction, system)
                self.assertIn(json.dumps(plot_points, indent=2), evidence)
                self.assertIn(json.dumps(history[1:], indent=2), evidence)
                self.assertNotIn("Unplayed backstory", evidence)
                self.assertNotIn("Tracker-only detail", evidence)

                export_system, export_source = (message["content"] for message in export_call["messages"])
                self.assertIn("only facts explicitly stated in the chronicle", export_system)
                self.assertIn("Do not infer or recommend", export_system)
                self.assertIn("explicitly unlocked", export_system)
                self.assertEqual(export_source, tale)
                self.assertEqual(result["summary"], tale)
                self.assertEqual(result["exportedData"], export)


if __name__ == "__main__":
    unittest.main()
