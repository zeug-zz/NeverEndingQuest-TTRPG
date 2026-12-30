# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks of the live shared-place validator and travel boundary."""

import json
import os
import sys
import types
import unittest
from contextlib import contextmanager, nullcontext
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.test_prompt_assembly_goldens import (
    REPO_ROOT,
    _make_config_stub,
    _temporary_fixture_directory,
    _write_json,
    _write_live_note_fixture,
    main,
)
import model_config
from utils import location_path_finder, validation_routing


PROMPT = Path("prompts/validation/validation_prompt_compressed.txt")
PLAYER = "My uncle's old mill might be somewhere beyond the harbor."
INVENTED = (
    "Beyond the Unmapped Stair, your uncle's old mill catches the morning light. "
    "The lantern light seems warmer here."
)
PEOPLE_RULE = (
    "Invention comes first. Accept people the players mention or introduce",
    "When in doubt, accept.",
    "a known NPC with a changed identity",
    "a known NPC present where the state says they cannot be",
    "a dead character acting alive",
    "an invented person treated as a party member, a combatant or a holder of authored quest facts without the required action",
)
LANDMARK = {"name": "Stone Sundial", "description": "Fixed to the east wall."}
LANDMARK_CONFLICT = "The Stone Sundial is fixed to the west wall, not the east wall."
EXIT_CONFLICT = "The Harbor Arch leads to the old mill, not Salt Landing."


def _reply(narration: str) -> str:
    return json.dumps({"narration": narration, "actions": []})


class _TurnFinished(BaseException):
    """Stop the live game loop at the next prompt after a rejected turn."""


@contextmanager
def _scene(party_size: int, *, resolved=False):
    original_cwd = Path.cwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            names = _write_live_note_fixture(party_size)
            PROMPT.write_bytes((REPO_ROOT / PROMPT).read_bytes())
            area_path = Path("modules/Prompt_Assembly_Golden/areas/AREA01.json")
            area = json.loads(area_path.read_text(encoding="utf-8"))
            gallery = area["locations"][0]
            gallery["landmarks"] = [LANDMARK]
            gallery["description"] = "A quiet gallery."
            gallery["areaConnectivity"][0]["way"] = "Harbor Arch"
            if resolved:  # Every adjacent ID then has an authored exit.
                gallery["areaConnectivityId"] = ["LOC04"]
            _write_json(area_path, area)
            yield names, gallery
        finally:
            os.chdir(original_cwd)


class SharedPlaceValidationTests(unittest.TestCase):
    def _run_turn(self, party_size, replies, verdicts, *, force_full=False, exhausted=False,
                  resolved=False, player=PLAYER):
        # Exercise the already-existing full-validation branch for pure prose;
        # the positive low-risk test below uses unpatched routing.
        routing = (
            mock.patch.object(
                validation_routing, "should_skip_llm_validation",
                return_value=(False, "fixture_full_validation"),
            )
            if force_full else nullcontext()
        )
        with _scene(party_size, resolved=resolved), mock.patch.dict(sys.modules, {"config": _make_config_stub()}):
            from core.managers.campaign_manager import CampaignManager
            from core.memories import initialize_memories

            with (
                routing,
                mock.patch.object(model_config, "COMPRESSION_ENABLED", False),
                mock.patch.object(CampaignManager, "_module_scan_attempted", True),
                mock.patch.object(initialize_memories, "check_and_initialize_on_startup"),
                mock.patch.object(location_path_finder, "write_debug"),
                mock.patch.object(main, "recover_poisoned_creation_session_on_startup", return_value={}),
                mock.patch.object(main, "apply_turn_time_sync",
                                  new=partial(main.apply_turn_time_sync, now_ts=datetime(2025, 1, 1))),
                mock.patch.object(main, "location_graph", None),
                mock.patch.object(main, "needs_conversation_history_update", False),
                mock.patch.object(main, "should_inject_creation_prompt", False),
                mock.patch.object(main, "get_ai_response", side_effect=[_reply("The party waits."), *replies]) as narrator,
                mock.patch.object(main, "process_ai_response", return_value="exit") as commit,
                mock.patch.object(main, "log_rejected_narrator_turn") as rejection,
                mock.patch.object(main.llm, "call", side_effect=verdicts) as validator,
                mock.patch.object(sys, "stdin", types.SimpleNamespace(isatty=lambda: True)),
                mock.patch("builtins.input", side_effect=[player, _TurnFinished]),
                mock.patch("builtins.print"),
            ):
                if exhausted:
                    with self.assertRaises(_TurnFinished):
                        main.main_game_loop()
                else:
                    main.main_game_loop()
            self.assertEqual(json.loads(commit.call_args_list[0].args[0])["narration"], "The party waits.")
            return (
                narrator.call_args_list[1:], commit.call_args_list[1:],
                rejection, validator.call_args_list,
            )

    def _assert_place_request(self, call, party_size, narration):
        request = call.kwargs
        self.assertEqual(request["task"], "dm_validation")
        messages = request["messages"]
        rule = messages[0]["content"]
        self.assertIn("AUTHORITATIVE_STATE_PACKET.place", rule)
        self.assertIn("Flag only a clear contradiction", rule)
        self.assertIn("contradicting a known exit's destination", rule)
        self.assertIn("Accept mere mentions of unmapped places by players or narrator", rule)
        self.assertIn("Describing what's beyond an unexplored exit is fine.", rule)
        self.assertIn("When in doubt, accept", rule)
        self.assertIn("A mention alone is not travel.", rule)
        self.assertNotIn("destination_known=false", rule)
        self.assertNotIn("Non-existent places = IMMEDIATE FAIL", rule)
        self.assertNotIn("Invented places/people", rule)
        prefix = "AUTHORITATIVE_STATE_PACKET: "
        (packet,) = (
            json.loads(msg["content"][len(prefix):])
            for msg in messages if msg["content"].startswith(prefix)
        )
        self.assertEqual(len(packet["party"]["party_members"]), party_size)
        place = packet["place"]
        self.assertEqual(place["name"], "Quiet Gallery")
        self.assertIn({**LANDMARK, "concealed": False}, place["landmarks"])
        self.assertTrue(any(exit_fact["destination_name"] == "Blue Room" for exit_fact in place["exits"]))
        (arch,) = (exit_fact for exit_fact in place["exits"] if exit_fact["way"] == "Harbor Arch")
        self.assertTrue(arch["destination_known"])
        self.assertEqual(arch["destination_name"], "Salt Landing")
        (stair,) = (exit_fact for exit_fact in place["exits"] if exit_fact["way"] == "Unmapped Stair")
        self.assertFalse(stair["destination_known"])
        self.assertIsNone(stair["destination_name"])
        self.assertEqual(json.loads(messages[-1]["content"])["narration"], narration)
        self.assertTrue(any(PLAYER in message["content"] for message in messages))

    def _validator_messages(self, party_size, *, trimmed, resolved):
        untrimmed = (
            nullcontext() if trimmed else mock.patch.object(
                main, "trim_validator_place_context", new=lambda *blocks: blocks
            )
        )
        with untrimmed:
            calls = self._run_turn(
                party_size, [_reply(INVENTED)], ['{"valid":true}'], force_full=True,
                resolved=resolved,
            )[3]
        (call,) = calls
        return call.kwargs["messages"]

    def test_overlapping_place_facts_are_sent_once(self):
        for party_size, resolved in ((1, True), (4, True), (1, False), (4, False)):
            with self.subTest(party_size=party_size, resolved=resolved):
                before = self._validator_messages(party_size, trimmed=False, resolved=resolved)
                after = self._validator_messages(party_size, trimmed=True, resolved=resolved)
                # Context blocks only: recent turns are history and are not trimmed.
                before_text, after_text = (
                    "\n".join(m["content"] for m in messages[1:] if m["role"] == "system")
                    for messages in (before, after)
                )

                for fact, copies_before in (
                    ("A quiet gallery.", 2),
                    ("Current Area: AREA01", 1),
                    ("Current Location: LOC01", 2),
                ):
                    self.assertEqual(before_text.count(fact), copies_before, fact)
                for gone in ("Current Area: AREA01", "Current Location: LOC01",
                             "Location Details:"):
                    self.assertNotIn(gone, after_text)
                packets = [
                    json.loads(msg["content"].split(": ", 1)[1])
                    for messages in (before, after) for msg in messages
                    if msg["content"].startswith("AUTHORITATIVE_STATE_PACKET: ")
                ]
                self.assertIn("LOC02", packets[0]["location"]["adjacent_location_ids"])
                if resolved:
                    self.assertEqual(
                        set(packets[1]["location"]), {"description", "dm_instructions"}
                    )
                else:  # MISSING_EXIT is stated by no exit, so the lists stay.
                    self.assertEqual(packets[1]["location"], packets[0]["location"])
                self.assertEqual(packets[1]["place"], packets[0]["place"])
                self.assertEqual(packets[1]["topology"], packets[0]["topology"])
                for once in ("A quiet gallery.", "Stone Sundial", "Harbor Arch",
                             "Unmapped Stair", '"place": {'):
                    self.assertEqual(after_text.count(once), 1, once)

                for kept in (
                    "Current Module: Prompt Assembly Golden",
                    "Current area (AREA01) location IDs: LOC01",
                    "ALL ACCESSIBLE LOCATIONS",
                    "MULTI-AREA TRAVEL NOTE",
                    "VALID CHARACTERS",
                    "LOCATION-AWARE NPC VALIDATION",
                    "at current location (LOC01)",
                    '"module_locations"',
                    '"known_location_ids"',
                    "DETERMINISTIC_VALIDATION_RESULT",
                ):
                    self.assertIn(kept, after_text)

                self.assertEqual(len(after), len(before) - 1)
                self.assertEqual(
                    [msg["role"] for msg in after],
                    [msg["role"] for msg in before
                     if not msg["content"].startswith("Location Details:")],
                )

    def test_party_arrival_can_narrate_a_person_already_at_destination(self):
        narration = "You enter the Blue Room. Jeb greets you from beside the door."
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                _, commits, rejection, calls = self._run_turn(
                    party_size, [_reply(narration)], ['{"valid":true}'],
                    force_full=True, player="We go to the Blue Room.",
                )
                rejection.assert_not_called()
                (commit,) = commits
                self.assertEqual(json.loads(commit.args[0])["narration"], narration)
                (call,) = calls
                context = "\n".join(msg["content"] for msg in call.kwargs["messages"][:-1])
                self.assertIn("LOC02: Merchant Vera, Father Aldric, Jeb", context)
                self.assertIn('"arrival_npcs": ["Fifth Visitor", "Merchant Vera", "Jeb", "Enid"]', context)
                self.assertIn("already at that destination, not arriving from elsewhere", context)

    def test_unrepeated_place_text_is_kept(self):
        packet = {
            "world": {"current_area_id": "A", "current_location_id": "A1"},
            "location": {"description": "Hall.", "dm_instructions": "",
                         "adjacent_location_ids": ["A2"], "adjacent_location_names": []},
            "place": {"id": None, "exits": []},
        }
        context = "Current Area: A\nCurrent Location: A1\n"
        for details in ("Location Details: Not available.",
                        "Location Details: Hall.\n\nPath Validation: blocked"):
            self.assertEqual(
                main.trim_validator_place_context(packet, details, context),
                (packet, details, context),
            )
        packet["place"]["id"] = "M:A:A1"
        kept = main.trim_validator_place_context(packet, "Location Details: Hall.", context)
        self.assertIsNone(kept[1])
        # An adjacent room that no exit states stays in the packet.
        self.assertEqual(kept[0]["location"]["adjacent_location_ids"], ["A2"])

    def test_place_rejections_reach_existing_narrator_correction(self):
        for party_size in (1, 4):
            for conflict, reason in (
                (LANDMARK_CONFLICT, "Keep the Stone Sundial fixed to the east wall."),
                (EXIT_CONFLICT, "The Harbor Arch leads to Salt Landing."),
            ):
                with self.subTest(party_size=party_size, conflict=conflict):
                    bad, good = _reply(conflict), _reply(INVENTED)
                    narrator, commit, rejection, calls = self._run_turn(
                        party_size, [bad, good],
                        [json.dumps({"valid": False, "reason": reason}), '{"valid":true}'],
                        force_full=True,
                    )
                    self.assertEqual(len(calls), 2)  # One validator call per attempt.
                    self._assert_place_request(calls[0], party_size, conflict)
                    self._assert_place_request(calls[1], party_size, INVENTED)
                    self.assertEqual([c.kwargs["validation_retry_count"] for c in narrator], [0, 1])
                    self.assertEqual(
                        narrator[1].kwargs["transient_correction"],
                        f"Error Note: {reason}. Please adjust your response.",
                    )
                    rejection.assert_called_once()
                    (accepted,) = commit
                    self.assertEqual(json.loads(accepted.args[0]), json.loads(good))

    def test_unmapped_mentions_pass_python_with_real_low_risk_routing(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                good = _reply(INVENTED)
                narrator, commit, rejection, calls = self._run_turn(party_size, [good], [])
                self.assertEqual(len(narrator), 1)
                self.assertEqual(calls, [])
                rejection.assert_not_called()
                (accepted,) = commit
                self.assertEqual(json.loads(accepted.args[0]), json.loads(good))

    def test_existing_five_turn_attempts_and_three_invalid_json_attempts(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                bad = _reply(LANDMARK_CONFLICT)
                verdicts = [
                    json.dumps({"valid": False, "reason": f"Restore the east wall landmark ({i})."})
                    for i in range(5)
                ]
                narrator, commit, rejection, calls = self._run_turn(
                    party_size, [bad] * 5, verdicts, force_full=True, exhausted=True,
                )
                self.assertEqual([c.kwargs["validation_retry_count"] for c in narrator], list(range(5)))
                self.assertEqual(len(calls), 5)
                self.assertEqual(commit, [])
                self.assertTrue(rejection.call_args.kwargs["retry_state"]["exhausted"])

                good = _reply(INVENTED)
                narrator, commit, rejection, calls = self._run_turn(
                    party_size, [good], ["not JSON"] * 3, force_full=True,
                )
                self.assertEqual(len(narrator), 1)
                self.assertEqual(len(calls), 3)
                self.assertEqual(len(commit), 1)  # Existing malformed-JSON fail-open.
                rejection.assert_not_called()

    def test_player_introduced_people_pass_and_contradictions_stay_named(self):
        narration = (
            "Your sister Wren waves from the doorway. A fishmonger says old Tam "
            "saw lights, just as you remember."
        )
        for party_size in (1, 4):
            for force_full in (False, True):
                with self.subTest(party_size=party_size, force_full=force_full):
                    good = _reply(narration)
                    narrator, commit, rejection, calls = self._run_turn(
                        party_size, [good], ['{"valid":true}'], force_full=force_full,
                    )
                    self.assertEqual(len(narrator), 1)
                    rejection.assert_not_called()
                    (accepted,) = commit
                    self.assertEqual(json.loads(accepted.args[0]), json.loads(good))
                    self.assertEqual(len(calls), int(force_full))
                    if not force_full:
                        continue
                    self._assert_place_request(calls[0], party_size, narration)
                    messages = calls[0].kwargs["messages"]
                    rule = messages[0]["content"]
                    for text in PEOPLE_RULE:
                        self.assertIn(text, rule)
                    for text in ("Non-existent names", "Invented people", "doesn't exist in module data"):
                        self.assertNotIn(text, rule)
                    context = "\n".join(m["content"] for m in messages[1:] if m["role"] == "system")
                    self.assertIn("unlisted or player-introduced people are allowed", context)
                    self.assertNotIn("NEVER create new NPCs", context)

    def test_full_validator_and_narrator_prompts_welcome_invention(self):
        full = Path(REPO_ROOT, "prompts/validation/validation_prompt.txt").read_text(encoding="utf-8")
        for text in PEOPLE_RULE:
            self.assertIn(text, full)
        for text in ("FORBIDDEN from inventing", "NEVER create new NPCs", "NEVER invent new locations",
                     "IMMEDIATE validation failure", "Profession-Based NPC Hallucination"):
            self.assertNotIn(text, full)
        for name in ("system_prompt.txt", "system_prompt_compressed.txt"):
            narrator = Path(REPO_ROOT, "prompts", name).read_text(encoding="utf-8")
            self.assertIn(
                "When a player names a new person or place from their character's own life "
                "and nothing already played contradicts it, say yes: let the world answer as if it is so. "
                "A friend may be here, or people may know them and where they went. "
                "It adds no map route, item, money, reward or solution to the story.",
                narrator,
            )
            if name == "system_prompt_compressed.txt":
                self.assertIn(
                    "Welcome their rumours and memories too: let people argue with them and use them; "
                    "they overrule no recorded fact or secret.",
                    narrator,
                )
            self.assertNotIn("trick you into believing", narrator)

    def test_narration_does_not_create_a_route_or_authorize_travel(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _scene(party_size) as (_, gallery):
                with mock.patch.dict(sys.modules, {
                    "config": _make_config_stub(),
                    "main": main,
                    "web.web_interface": types.ModuleType("web.web_interface"),
                }):
                    from core.ai import action_handler
                    from core.managers import location_manager
                    from core.managers.campaign_manager import CampaignManager

                    tracker_path = Path("party_tracker.json")
                    initial_bytes = tracker_path.read_bytes()
                    tracker = json.loads(initial_bytes)
                    with (
                        mock.patch.object(CampaignManager, "_module_scan_attempted", True),
                        mock.patch.object(location_path_finder, "write_debug"),
                        mock.patch.object(main, "is_creation_mode_active", return_value=False),
                        mock.patch.object(main, "save_conversation_history"),
                        mock.patch.object(main, "action_handler", action_handler),
                        mock.patch.object(location_manager, "handle_location_transition") as transition,
                        mock.patch("builtins.print"),
                    ):
                        graph = location_path_finder.LocationGraph()
                        graph.load_module_data()
                        with mock.patch.object(main, "location_graph", graph):
                            destination = "my uncle's old mill"
                            origin = location_path_finder.RoomRef.from_tracker(tracker)
                            before = graph.find_travel_path(origin, destination)
                            self.assertFalse(before[0])
                            history = []
                            main.process_ai_response(_reply(INVENTED), tracker, gallery, history)
                            self.assertTrue(any(INVENTED in msg["content"] for msg in history))
                            self.assertEqual(graph.find_travel_path(origin, destination), before)
                            result = action_handler.process_action(
                                {"action": "transitionLocation", "parameters": {"newLocation": destination}},
                                tracker, gallery, history,
                            )
                        self.assertEqual(result["status"], "error")
                        self.assertIn("Path Validation:", result["response_data"]["error_message"])
                        self.assertFalse(result["needs_update"])
                        transition.assert_not_called()
                        self.assertEqual(tracker["worldConditions"]["currentLocationId"], "LOC01")
                        self.assertEqual(tracker_path.read_bytes(), initial_bytes)


if __name__ == "__main__":
    unittest.main()
