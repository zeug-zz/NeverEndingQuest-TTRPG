# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free regressions for Python rounds, verdicts and deferred summaries."""

import ast
import copy
import json
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.combat.enemy_turn import check_enemy_reply, repair_reply_round
from core.combat.turn import (
    RoundTransitionDependencies,
    queue_combat_round_compression,
    stage_combat_turn_snapshot,
)
from core.managers import after_move
from scripts.test_combat_validation_stage import _dependencies, _provider_result
from core.combat.validation import _verdict_calls_reply_valid, validate_combat_response
from scripts.test_llm_router import ProviderTripwire


def _manager(size, *, opening=False, phase="ENEMY_PHASE", pending=False):
    names = ["Hero%s" % n for n in range(size)]
    return SimpleNamespace(
        combat_phase=phase, pc_phase_complete=not pending and not opening,
        get_available_pcs=lambda: names if pending else [],
        get_forbidden_actors=lambda: [],
        get_remaining_enemies_for_round=lambda: ["Bandit"],
        pc_states={name: SimpleNamespace(current_hp=20) for name in names},
    )


def _encounter(size, opening=False):
    return {
        "combat_round": 1, "openingEnemyBatchPending": opening,
        "creatures": [{"name": "Hero%s" % n, "type": "player",
                       "currentHitPoints": 20} for n in range(size)],
    }


class CombatRoundLatencyTests(unittest.TestCase):
    def setUp(self):
        self.tripwire = ProviderTripwire()
        self.tripwire.__enter__()
        self.addCleanup(lambda: self.tripwire.__exit__(None, None, None))

    def tearDown(self):
        after_move.join(2)
        after_move.take_reload()
        self.tripwire.assert_untouched(self)

    def test_enemy_round_corrected_for_every_wrong_shape_and_phase(self):
        for size in (1, 4):
            for opening, pending, expected in ((False, False, 2), (True, False, 1),
                                                (False, True, 1)):
                for wrong in (None, 0, 1, 2, 999, "2", True):
                    with self.subTest(size=size, opening=opening, pending=pending, wrong=wrong):
                        reply = {"combat_round": wrong, "actions": [], "plan": []}
                        manager = _manager(size, opening=opening, pending=pending)
                        encounter = _encounter(size, opening)
                        original = copy.deepcopy(encounter)
                        with patch("core.combat.enemy_turn._name_key", side_effect=str):
                            refusal, _ = check_enemy_reply(reply, encounter, {}, manager)
                        self.assertIsNone(refusal)
                        self.assertEqual(reply["combat_round"], expected)
                        self.assertIs(type(reply["combat_round"]), int)
                        self.assertEqual(encounter, original)
                        self.assertEqual(reply["actions"], [])

    def test_pc_round_is_held_but_unknown_turns_left_alone(self):
        for size in (1, 4):
            reply = {"combat_round": 99}
            repair_reply_round(reply, _encounter(size), _manager(size, phase="PC_PHASE"), "move")
            self.assertEqual(reply["combat_round"], 1)
            for manager in (None, _manager(size)):
                reply = {"combat_round": 99}
                repair_reply_round(reply, _encounter(size), manager, "uncertain turn")
                self.assertEqual(reply["combat_round"], 99)

    def _validate(self, size, verdict):
        deps, calls = _dependencies(completions=[_provider_result(json.dumps(verdict))])
        reply = json.dumps({"combat_round": 99, "narration": "Bandit attacks Hero0.",
                            "actions": []})
        with patch("core.combat.validation.down_facts", return_value=[]):
            result = validate_combat_response(
                reply, _encounter(size), "Enemies turn.", multi_pc_manager=_manager(size),
                dependencies=deps)
        self.assertEqual(len(calls["provider"]), 1)
        messages = calls["provider"][0]["messages"]
        self.assertTrue(any("Python fact: this reply's combat_round is 2." in m["content"]
                            for m in messages))
        candidate = next(m for m in reversed(messages) if m["role"] == "assistant")
        self.assertEqual(json.loads(candidate["content"])["combat_round"], 2)
        return result

    def test_explicit_concluding_self_statements_override_false(self):
        for size in (1, 4):
            for verdict in (
                {"valid": False, "feedback": {
                    "negative": "Round concern. Wait, the response is actually VALID.",
                    "recommendation": "The response is actually mechanically sound."}},
                {"valid": False, "reason": "Wait, the response is actually VALID."},
                {"valid": False, "feedback": {"recommendation": "This reply is valid."}},
            ):
                with self.subTest(size=size, verdict=verdict):
                    self.assertIs(self._validate(size, verdict), True)

    def test_live_self_correction_allows_following_confirmation_but_not_problems(self):
        recommendation = (
            "The response is actually mechanically sound regarding the Multi-PC Golden "
            "Rule (it processed the full batch). However, the plan contains a minor "
            "discrepancy: it lists 'Bandit HP 11->9' then 'Bandit HP 9->5', but the final "
            "action consolidates this to '11->5'. This is acceptable. The only remaining "
            "issue is that the AI narrated the end of the batch by saying 'stopping "
            "because next actor is Chronos', but Chronos is a PC. This is the correct "
            "stop point. Wait, the response is actually VALID. I will re-verify the "
            "damage pools. d4[0]=2, d6[0]=4. Total 6. Correct. d6[1]=3, +1=4. Correct. "
            "d8[0]=5, crit=10, +1=11. Correct. All math and routing are correct."
        )
        texts = (
            (recommendation, True),
            ("The response is actually valid. All math is correct.", True),
            ("Wait, this response is valid. All math is correct.", True),
            ("If X, the response is valid.", False),
            ("Wait, the response is actually valid. However, Kira's damage is wrong.", False),
            ("Damage is missing the +4 bonus.", False),
        )
        problems = ("violation", "invalid", "incorrect", "wrong", "error", "must",
                    "fix", "mismatch", "however", "but", "not")
        texts += tuple(("Wait, the response is actually valid. " + word + ".", False)
                       for word in problems)
        for size in (1, 4):
            for field in ("reason", "negative", "recommendation"):
                for text, expected in texts:
                    with self.subTest(size=size, field=field, text=text):
                        verdict = ({"valid": False, "reason": text} if field == "reason"
                                   else {"valid": False, "feedback": {field: text}})
                        self.assertIs(_verdict_calls_reply_valid(verdict), expected)
                        result = self._validate(size, verdict)
                        self.assertIs(result is True, expected)

    def test_real_math_contradictions_and_non_self_statements_still_reject(self):
        for size in (1, 4):
            for reason in (
                "Damage is missing the +4 bonus.",
                "If the response is valid, accept it. Damage is missing +4.",
                'The candidate says "the response is actually VALID."',
                "The response is valid except for missing +4 damage.",
                "The response is valid. However, damage is missing +4.",
                "The response is not valid.",
            ):
                with self.subTest(size=size, reason=reason):
                    result = self._validate(size, {"valid": False, "feedback": {
                        "positive": "The response is valid.", "negative": reason,
                        "recommendation": "Apply the missing +4 damage bonus."}})
                    self.assertIsInstance(result, str)
                    self.assertIn(reason, result)

    def test_both_round_advancing_branches_queue_compression(self):
        tree = ast.parse(Path("core/combat/combat_manager.py").read_text(encoding="utf-8"))
        owner = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                     and node.name == "_run_combat_simulation_internal")
        calls = [node for node in ast.walk(owner) if isinstance(node, ast.Call)
                 and getattr(node.func, "id", None) == "queue_combat_round_compression"]
        # The deterministic enemy batch and the normal model turn.
        self.assertEqual(len(calls), 2)

    def test_compression_waits_off_path_and_publishes_only_at_barrier(self):
        for size in (1, 4):
            with self.subTest(size=size):
                started, release = threading.Event(), threading.Event()
                history = [
                    {"role": "system", "content": "Party of %s" % size},
                    {"role": "user", "content": "Round 1 begins"},
                    {"role": "assistant", "content": "old fight"},
                    {"role": "user", "content": "Round 2 begins"},
                ]
                saved, bound = [], []
                owner = threading.get_ident()

                def compress(snapshot, current_round, **_kwargs):
                    started.set()
                    if not release.wait(2):
                        raise RuntimeError("test release was not signalled")
                    self.assertEqual(current_round, 3)
                    return [snapshot[0], {"role": "assistant", "content": "summary"},
                            snapshot[-1]]

                deps = RoundTransitionDependencies(
                    apply_opening_batch_marker=lambda *_a: False, sync_available=False,
                    save_json=lambda path, data: saved.append(
                        (path, copy.deepcopy(data), threading.get_ident())),
                    compress_old_rounds=compress, log_debug=lambda *_a, **_k: None,
                    log_info=lambda *_a, **_k: None, log_warning=lambda *_a, **_k: None,
                    bind_history=bound.append,
                )

                @after_move.gameplay
                def run():
                    result = stage_combat_turn_snapshot(
                        {"combat_round": 2}, history, phase_before="ENEMY_PHASE",
                        phase_after="PC_PHASE", enemy_batch_completed=True,
                        opening_batch_pending_before=False, dependencies=deps)
                    self.assertEqual(result.encounter_data["combat_round"], 3)
                    self.assertFalse(started.is_set())  # staging never calls a model
                    queue_combat_round_compression(
                        history, 3, conversation_history_file="combat.json", dependencies=deps)
                    self.assertTrue(started.wait(2))
                    self.assertEqual(saved, [])
                    late = {"role": "assistant", "content": "latest turn", "turn_id": "receipt"}
                    history.append(late)
                    try:
                        with after_move.input_pause():
                            # Input is open even though compression is still blocked.
                            self.assertFalse(release.is_set())
                            self.assertNotIn("summary", [m["content"] for m in history])
                    finally:
                        release.set()
                    after_move.join(2)  # next request, save/load or shutdown barrier
                    self.assertIn("summary", [m["content"] for m in history])
                    self.assertEqual(history[-1], late)

                try:
                    run()
                finally:
                    release.set()
                    after_move.join(2)
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0][2], owner)
                self.assertIs(bound[0], history)


if __name__ == "__main__":
    unittest.main()
