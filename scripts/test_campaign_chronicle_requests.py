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
        completed = {"title": "Guard the gate", "status": "completed", "plotImpact": "Linn gave up the key."}
        underway = {"title": "Night watch", "status": "in progress", "plotImpact": "The party took shifts."}
        unplayed = {"title": "Unplayed coronation", "status": "not started", "plotImpact": "Unplayed impact"}
        plot_points = [
            {**completed, "description": "Authored gate ambush", "nextPoints": ["PP099"], "sideQuests": [unplayed]},
            {**unplayed, "sideQuests": [{**underway, "description": "Authored night ambush"}]},
        ]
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
                for points in (plot_points, [unplayed]):
                    with (
                        self.subTest(has_played_plot=points is plot_points),
                        mock.patch.object(manager, "_load_module_plot_data", return_value={"plotPoints": points}),
                        mock.patch.object(campaign_manager.llm, "call", side_effect=[tale, json.dumps(export)]) as call,
                    ):
                        result = manager._generate_module_summary("Greyreach", tracker, history, skip_archiving=True)
                        self._assert_chronicle(call, result, history, tale, export, completed, underway, points is plot_points)

    def _assert_chronicle(self, call, result, history, tale, export, completed, underway, has_played_plot) -> None:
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
        conversation = f"CONVERSATION CONTEXT:\nComplete Conversation History: {json.dumps(history[1:], indent=2)}"
        plot_prefix = "STRUCTURED PLOT DATA:\n"
        if has_played_plot:
            plot_block, actual_conversation = evidence.split("\n\n", 1)
            self.assertTrue(plot_block.startswith(plot_prefix))
            self.assertEqual(json.loads(plot_block[len(plot_prefix):]), {
                "plotPoints": [completed], "sideQuests": [underway],
            })
            self.assertEqual(actual_conversation, conversation)
        else:
            self.assertEqual(evidence, conversation)

        export_system, export_source = (message["content"] for message in export_call["messages"])
        self.assertIn("only facts explicitly stated in the chronicle", export_system)
        self.assertIn("Do not infer or recommend", export_system)
        self.assertIn("explicitly unlocked", export_system)
        self.assertEqual(export_source, tale)
        self.assertEqual(result["summary"], tale)
        self.assertEqual(result["exportedData"], export)


if __name__ == "__main__":
    unittest.main()
