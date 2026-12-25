# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Typed player lines never reach a provider.

``player_lines`` is a private key on stored combat history messages. Each test
drives one path that can send that history through the real router, with a fake
SDK client at ``create_chat_client`` and a live-socket tripwire. Every captured
request must carry only ``role`` and ``content``. One PC and four PCs.
"""

import contextlib
import copy
import dataclasses
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

import utils.ai_client_factory as factory  # noqa: E402
from utils.llm_router import llm  # noqa: E402
from utils.player_lines import keep_typed_lines  # noqa: E402

PARTY_SIZES = (1, 4)
PARTY = ["Aldra", "Brom", "Cassia", "Dorn"]
ENCOUNTER = {"encounterId": "PL_FIXTURE", "combat_round": 3, "creatures": []}
COMPRESSION_REPLY = '{"round": 1, "actions": []}'
NARRATION_REPLY = '{"narration":"The party holds the door.","actions":[]}'
STANDARD_KEYS = {"role", "content"}


class _FakeSdk:
    """The provider seam: records every SDK request and answers with one reply."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.requests: list = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return {"choices": [{"message": {"content": self.reply}}]}


@contextlib.contextmanager
def _provider(reply: str = NARRATION_REPLY):
    """Route real llm.call traffic to a fake SDK; any live socket fails loudly."""
    sdk = _FakeSdk(reply)
    with contextlib.ExitStack() as stack:
        stack.enter_context(
            mock.patch.object(factory, "_get_actual_provider", return_value=("openrouter", True))
        )
        stack.enter_context(mock.patch.object(factory, "create_chat_client", return_value=sdk))
        stack.enter_context(
            mock.patch.object(socket, "create_connection", side_effect=AssertionError("live network"))
        )
        yield sdk


def _router_call(task, messages, **kwargs):
    return llm.call(task, messages, **kwargs)


def _noop(*args, **kwargs):
    return None


def _logged_turn(speaker: str, round_no: int) -> dict:
    """A logged turn as turn.py stores it: the log replaces the typed words, the key keeps them."""
    return {
        "role": "user",
        "content": f"--- ROUND INFO ---\ncombat_round: {round_no}\n{speaker} swings at the bandit: hit.",
        "player_lines": [f"{speaker}: I hold the door for {speaker}."],
    }


def _prompt_turn(speaker: str, round_no: int) -> dict:
    """A combat turn prompt carrying the typed words, with no private key."""
    return {
        "role": "user",
        "content": (
            f"--- ROUND INFO ---\ncombat_round: {round_no}\n"
            f"--- PLAYER ACTION ---\n [{speaker}]: I hold the door for {speaker}.\n\n Respond with JSON."
        ),
    }


def _fight(party: list, rounds: int = 3, logged_rounds: tuple = (1,)) -> list:
    """Logged rounds carry the key; the other rounds are prompt turns."""
    history = [{"role": "system", "content": "DM system prompt"}]
    for round_no in range(1, rounds + 1):
        for speaker in party:
            turn = _logged_turn if round_no in logged_rounds else _prompt_turn
            history.append(turn(speaker, round_no))
        history.append({"role": "assistant", "content": json.dumps(
            {"combat_round": round_no, "narration": f"Round {round_no} passes.", "actions": []}
        )})
    return history


def _typed_expected(party: list) -> list:
    return [f"{speaker}: I hold the door for {speaker}." for speaker in party]


def _save_load(history: list) -> list:
    """Persist and reload the combat history file, as the game does between turns."""
    return json.loads(json.dumps(history))


def _retry_dependencies():
    from core.combat.turn import CombatRetryDependencies

    def receipt_observer_factory(**kwargs):
        return lambda receipt, response: None

    def is_valid_json(value):
        try:
            json.loads(value)
        except (TypeError, ValueError):
            return False
        return True

    return CombatRetryDependencies(
        client=None,
        use_gpt5_models=False,
        gpt5_mini_model="fixture-mini",
        gpt5_high_reasoning_on_retry=True,
        combat_main_model="fixture-main",
        get_completion_params=lambda role, model, **kwargs: {"model": model, **kwargs},
        get_temperature=lambda encounter, validation_attempt: 0.2,
        perf_counter=lambda: 10.0,
        trace_stage=_noop,
        trace_provider_call=_noop,
        export_open=lambda path, mode="r", **kwargs: io.StringIO(),
        makedirs=_noop,
        emit=_noop,
        debug=_noop,
        warning=_noop,
        error=_noop,
        usage_tracking_available=False,
        track_usage=_noop,
        is_valid_json=is_valid_json,
        check_multiple_update_encounter=lambda actions: False,
        make_multiple_update_feedback=lambda parsed: "",
        validate_combatant_integrity=lambda *args, **kwargs: True,
        validate_combat_response=lambda *args, **kwargs: True,
        update_status=lambda message, processing: None,
        llm_call=_router_call,
        receipt_observer_factory=receipt_observer_factory,
    )


def _startup_dependencies():
    return SimpleNamespace(
        debug_dumps_enabled=lambda: False,
        export_open=lambda path, mode="r", **kwargs: io.StringIO(),
        emit=_noop,
        perf_counter=lambda: 10.0,
        llm_call=_router_call,
        receipt_observer_factory=lambda **kwargs: (lambda receipt, response: None),
        usage_tracking_available=False,
        log_api_call=_noop,
    )


class TestPlayerLinesStayOffTheWire(unittest.TestCase):
    """Every captured outgoing request is role and content only."""

    def setUp(self) -> None:
        # Writes are fenced to the repository tmp/ tree by the core-chat tripwire.
        previous = os.getcwd()
        scratch = os.path.join(REPO_ROOT, "tmp")
        sandbox = tempfile.TemporaryDirectory(prefix="neq_player_lines_wire_", dir=scratch)
        self.addCleanup(sandbox.cleanup)
        os.chdir(sandbox.name)
        self.addCleanup(os.chdir, previous)
        os.makedirs(os.path.join("modules", "logs"))

    def assertKeyHeld(self, history: list) -> None:
        """Non-vacuous guard: the history really carries the private key."""
        self.assertTrue(any("player_lines" in message for message in history))

    def assertWireClean(self, sdk: _FakeSdk, where: str) -> None:
        self.assertTrue(sdk.requests, f"{where}: no provider request was captured")
        for request in sdk.requests:
            for message in request["messages"]:
                self.assertEqual(set(message), STANDARD_KEYS, f"{where}: {message!r}")
            self.assertNotIn("player_lines", json.dumps(request["messages"]), where)

    def test_projection_drops_the_key_for_every_party_size(self) -> None:
        from core.combat.turn_commit import conversation_history_for_prompt

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                history = _save_load(_fight(PARTY[:size]))
                self.assertKeyHeld(history)
                projected = conversation_history_for_prompt(history)
                for message in projected:
                    self.assertEqual(set(message), STANDARD_KEYS)

    def test_round_compression_request_and_kept_lines(self) -> None:
        from core.combat import combat_manager

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                history = _fight(PARTY[:size])
                with _provider(COMPRESSION_REPLY) as sdk:
                    compressed = combat_manager.compress_old_combat_rounds(
                        history, 3, keep_recent_rounds=1
                    )
                self.assertWireClean(sdk, "round compression")
                self.assertIn(
                    f"{PARTY[0]} swings at the bandit", json.dumps(sdk.requests),
                    "the summary request must still read the logged turns",
                )
                # The stage keeps typed lines on the summary before persisting (turn.py).
                keep_typed_lines(history, compressed)
                summary = next(m for m in compressed if m.get("content", "").startswith("COMBAT ROUND 1 SUMMARY"))
                self.assertEqual(summary["player_lines"], _typed_expected(PARTY[:size]))

    def test_normal_turn_and_retry_after_compression_and_save_load(self) -> None:
        from core.combat import combat_manager
        from core.combat.turn import CombatRetryInputs, run_combat_provider_retry_stage

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                party = PARTY[:size]
                history = _fight(party)
                with _provider(COMPRESSION_REPLY):
                    compressed = combat_manager.compress_old_combat_rounds(history, 3, keep_recent_rounds=1)
                keep_typed_lines(history, compressed)
                stored = _save_load(compressed)
                self.assertKeyHeld(stored)
                inputs = CombatRetryInputs(
                    conversation_history=stored,
                    initial_conversation_length=len(stored),
                    encounter_data=ENCOUNTER,
                    party_tracker_data={"partyMembers": party, "partyNPCs": []},
                    multi_pc_manager=None,
                    user_input_text="I hold the door.",
                )
                with _provider(NARRATION_REPLY) as sdk:
                    result = run_combat_provider_retry_stage(inputs, _retry_dependencies())
                self.assertTrue(result.valid_response)
                self.assertWireClean(sdk, "normal turn / retry")

    def test_validation_after_compression_and_save_load(self) -> None:
        from core.combat.validation import validate_combat_response
        from scripts.test_combat_validation_stage import _dependencies as validation_dependencies

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                party = PARTY[:size]
                # Seven rounds keep the validator's recent-context block in play at 1 PC too,
                # and the last round is logged so its key sits inside that recent window.
                history = _fight(party, rounds=7, logged_rounds=(1, 7))
                with _provider(COMPRESSION_REPLY):
                    from core.combat import combat_manager

                    compressed = combat_manager.compress_old_combat_rounds(history, 7, keep_recent_rounds=1)
                keep_typed_lines(history, compressed)
                stored = _save_load(compressed)
                self.assertKeyHeld(stored)
                dependencies, _calls = validation_dependencies()
                dependencies = dataclasses.replace(dependencies, llm_call=_router_call)
                response = (
                    '{"narration":"Brom swings at the bandit.","actions":[{"action":"updateEncounter",'
                    '"parameters":{"encounterId":"PL_FIXTURE","creatures":[]}}]}'
                )
                with _provider('{"valid":true,"feedback":{}}') as sdk:
                    validate_combat_response(
                        response, ENCOUNTER, "I hold the door.",
                        conversation_history=stored,
                        multi_pc_manager=None,
                        dependencies=dependencies,
                    )
                self.assertWireClean(sdk, "validation")

    def test_reengage_after_combat_resume_and_save_load(self) -> None:
        from core.combat.bootstrap import _startup_provider_call

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                stored = _save_load(_fight(PARTY[:size]))
                self.assertKeyHeld(stored)
                with _provider(NARRATION_REPLY) as sdk:
                    _startup_provider_call(
                        stored,
                        dependencies=_startup_dependencies(),
                        model="fixture-main",
                        context="re-engage",
                        legacy_branch="gpt4.1",
                        temperature_used=0.2,
                    )
                self.assertWireClean(sdk, "re-engage after resume")

    def test_saved_combat_file_resumes_with_key_off_the_wire(self) -> None:
        """Save the real combat history file, load it back, and resume from it."""
        from core.combat.bootstrap import _startup_provider_call, select_combat_history
        from utils.encoding_utils import safe_json_load
        from utils.file_operations import safe_write_json

        path = os.path.join("modules", "conversation_history", "combat_conversation_history.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        loader = SimpleNamespace(
            exists=os.path.exists,
            getsize=os.path.getsize,
            load_json=safe_json_load,
            emit=_noop,
        )
        for size in PARTY_SIZES:
            with self.subTest(party=size):
                history = _fight(PARTY[:size])
                history[0] = {"role": "system", "content": "Current Combat Encounter: PL_FIXTURE"}
                self.assertKeyHeld(history)
                safe_write_json(path, history)
                with open(path, encoding="utf-8") as handle:
                    self.assertIn("player_lines", handle.read(), "the key must be on disk")
                selected = select_combat_history(
                    encounter_id="PL_FIXTURE", history_file=path, dependencies=loader
                )
                self.assertTrue(selected.is_resuming)
                self.assertKeyHeld(selected.history)
                with _provider(NARRATION_REPLY) as sdk:
                    _startup_provider_call(
                        selected.history,
                        dependencies=_startup_dependencies(),
                        model="fixture-main",
                        context="resume from saved file",
                        legacy_branch="gpt4.1",
                        temperature_used=0.2,
                    )
                self.assertWireClean(sdk, "resume from saved file")

    def test_combat_summary_request(self) -> None:
        from core.combat.combat_manager import summarize_dialogue

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                party = PARTY[:size]
                stored = _save_load(_fight(party))
                self.assertKeyHeld(stored)
                tracker = {
                    "partyMembers": party,
                    "partyNPCs": [],
                    "worldConditions": {"currentLocation": "Town Square", "currentLocationId": "AE02"},
                }
                with _provider("The party holds the door.") as sdk:
                    summarize_dialogue(stored, {"name": "Town Square"}, tracker)
                self.assertWireClean(sdk, "combat summary")

    def test_initiative_tracker_request(self) -> None:
        from core.combat.initiative_tracker_ai import generate_live_initiative_tracker

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                party = PARTY[:size]
                stored = _save_load(_fight(party))
                self.assertKeyHeld(stored)
                creatures = [{"name": name, "type": "player", "initiative": 10, "status": "alive"}
                             for name in party]
                creatures.append({"name": "Bandit", "initiative": 12, "status": "alive"})
                encounter = {"encounterId": "PL_FIXTURE", "combat_round": 3, "creatures": creatures}
                with _provider("Bandit acts first.") as sdk:
                    generate_live_initiative_tracker(encounter, stored, 3)
                self.assertWireClean(sdk, "initiative tracker")

    def test_journal_summary_request(self) -> None:
        from core.ai.cumulative_summary import generate_enhanced_summary_from_messages

        for size in PARTY_SIZES:
            with self.subTest(party=size):
                stored = _save_load(_fight(PARTY[:size]))
                self.assertKeyHeld(stored)
                with _provider("The party holds the door.") as sdk:
                    generate_enhanced_summary_from_messages("Town Square", stored)
                self.assertWireClean(sdk, "journal summary")


if __name__ == "__main__":
    unittest.main()
