# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free byte-identity proof for final narrator prompt assembly."""

import ast
import builtins
import copy
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.core_chat_test_safety import arm_process_tripwires

_TRIPWIRES = arm_process_tripwires()

import debug_config
from core.ai import prompt_block_metrics


def _functions(relative_path: str) -> Dict[str, ast.FunctionDef]:
    tree = ast.parse((REPO_ROOT / relative_path).read_text(encoding="utf-8"))
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return parent + "." + node.attr if parent else node.attr
    return ""


def _contains_call(node: ast.AST, expected_name: str) -> bool:
    return any(
        isinstance(candidate, ast.Call)
        and _call_name(candidate.func) == expected_name
        for candidate in ast.walk(node)
    )


def _assigned_names(node: ast.AST) -> set[str]:
    if not isinstance(node, (ast.Assign, ast.AnnAssign)):
        return set()
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    return {
        candidate.id
        for target in targets
        for candidate in ast.walk(target)
        if isinstance(candidate, ast.Name)
    }


def _execute_nodes(nodes, namespace: Dict[str, Any]) -> None:
    module = ast.Module(body=copy.deepcopy(list(nodes)), type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<narrator-prompt-owner>", "exec"), namespace)


def _production_helpers() -> Dict[str, Any]:
    """Compile the real pure prompt helpers without importing the app runtime."""
    main_functions = _functions("main.py")
    conversation_functions = _functions("core/ai/conversation_utils.py")
    names = (
        "_is_historical_location_context_message",
        "_is_full_module_world_atlas_message",
        "_compact_plot_status_for_narrator",
        "_sanitize_narrator_payload",
        "dedupe_main_system_prompt_messages",
    )
    namespace: Dict[str, Any] = {
        "Any": Any,
        "Dict": Dict,
        "debug": lambda *_args, **_kwargs: None,
        "is_derived_location_context_message": lambda _message: False,
        "derived_context_matches_scene": lambda *_args: False,
    }
    selected = [main_functions[name] for name in names]
    selected.append(conversation_functions["build_active_pc_user_message"])
    _execute_nodes(selected, namespace)
    return namespace


def _fixture(party_size: int, helpers: Dict[str, Any]):
    party_names = (
        ["Acheron"]
        if party_size == 1
        else ["Acheron", "Merisiel", "Kira", "Vitreol"]
    )
    system_prompt = (
        REPO_ROOT / "prompts" / "system_prompt_compressed.txt"
    ).read_text(encoding="utf-8").strip()
    history = [
        {"role": "system", "content": system_prompt},
        {
            "role": "system",
            "content": "Current Location:\nEXACT_PRIVATE_LOCATION_BLOCK",
        },
        {
            "role": "system",
            "content": (
                "=== ADVENTURE PLOT STATUS ===\n"
                "ADVENTURE: Fixture\nMAIN GOAL: Keep the party together\n"
                "[ACTIVE]: EXACT_PRIVATE_PLOT_BLOCK"
            ),
        },
        {
            "role": "system",
            "content": "=== COMPLETE MODULE WORLD ATLAS ===\nEXACT_PRIVATE_ATLAS_BLOCK",
        },
    ]
    for index, name in enumerate(party_names):
        if index:
            history.append(
                {"role": "assistant", "content": "The scene continues."}
            )
        history.append(
            helpers["build_active_pc_user_message"](
                "%s asks about the cafe\u00e9. EXACT_PRIVATE_USER_BLOCK" % name,
                {"active_character": name},
            )
        )

    party_tracker = {
        "module": "Narrator_Prompt_Fixture",
        "active_character": party_names[-1],
        "partyMembers": [{"name": name} for name in party_names],
        "worldConditions": {"currentLocationId": "FIXTURE_LOCATION"},
    }
    return history, party_tracker


def _assembly_nodes(function: ast.FunctionDef):
    body = function.body
    sanitize_index = next(
        index
        for index, node in enumerate(body)
        if _contains_call(node, "_sanitize_narrator_payload")
    )
    location_index = max(
        index
        for index, node in enumerate(body[:sanitize_index])
        if "current_location_id" in _assigned_names(node)
    )
    module_index = max(
        index
        for index, node in enumerate(body[:location_index])
        if "current_module_name" in _assigned_names(node)
    )
    export_index = next(
        index
        for index, node in enumerate(body)
        if any(
            isinstance(candidate, ast.Constant)
            and candidate.value == "main_conversation_messages_to_api.json"
            for candidate in ast.walk(node)
        )
    )
    return body[module_index:export_index]


def _serialized_model_messages(messages) -> bytes:
    return json.dumps(
        messages, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def _run_owner_request(
    party_size: int, enabled: bool, emitted_metrics, fail_metric_sink: bool = False
):
    helpers = _production_helpers()
    history, party_tracker = _fixture(party_size, helpers)
    original_history = copy.deepcopy(history)
    original_party_tracker = copy.deepcopy(party_tracker)
    working_history = copy.deepcopy(history)
    working_history_before = copy.deepcopy(working_history)
    working_party_tracker = copy.deepcopy(party_tracker)
    working_party_tracker_before = copy.deepcopy(working_party_tracker)
    function = _functions("main.py")["get_ai_response"]
    namespace = dict(helpers)
    namespace.update(
        {
            "open": builtins.open,
            "party_tracker_data": working_party_tracker,
            "messages_to_send": working_history,
            "validation_retry_count": 0,
            "transient_correction": None,
            "_resolve_party_entity_ids": lambda _tracker: [],
            "debug": lambda *_args, **_kwargs: None,
            "warning": lambda *_args, **_kwargs: None,
            "observed_receipts": [],
            "legacy_observer": lambda *_args, **_kwargs: None,
            "call_options": {},
            "model_tier": "complex",
        }
    )

    original_category = debug_config.DEBUG_CATEGORIES.get(
        "narrator_prompt_metrics"
    )
    debug_config.DEBUG_CATEGORIES["narrator_prompt_metrics"] = enabled
    try:
        def emit_metric(payload):
            if fail_metric_sink:
                raise RuntimeError("fixture metrics sink failure")
            emitted_metrics.append(copy.deepcopy(payload))

        with mock.patch.object(
            prompt_block_metrics,
            "_emit_metrics",
            side_effect=emit_metric,
        ):
            _execute_nodes(_assembly_nodes(function), namespace)

            metric_setup = next(
                node
                for node in function.body
                if isinstance(node, ast.Try)
                and _contains_call(node, "log_narrator_prompt_bytes")
            )
            _execute_nodes([metric_setup], namespace)

            observer_function = next(
                node
                for node in ast.walk(function)
                if isinstance(node, ast.FunctionDef)
                and node.name == "observe_main_attempt"
            )
            _execute_nodes([observer_function], namespace)

            receipt = SimpleNamespace(
                kind="response",
                requested_model="fixture-model",
                resolved_model="fixture-model",
                cost_usd=None,
                cost_provenance="unpriced",
                cost_complete=False,
                prompt_tokens=37,
                cached_tokens=11,
                attempt_number=1,
            )
            captured = []

            def fake_router_call(**kwargs):
                captured.append(copy.deepcopy(kwargs["messages"]))
                kwargs["observer"](receipt, None)
                return '{"narration":"fixture response"}'

            namespace["llm"] = SimpleNamespace(call=fake_router_call)
            call_expression = next(
                candidate
                for candidate in ast.walk(function)
                if isinstance(candidate, ast.Call)
                and _call_name(candidate.func) == "llm.call"
            )
            expression = ast.Expression(body=copy.deepcopy(call_expression))
            request_result = eval(
                compile(
                    ast.fix_missing_locations(expression),
                    "<narrator-provider-boundary>",
                    "eval",
                ),
                namespace,
            )
    finally:
        if original_category is None:
            debug_config.DEBUG_CATEGORIES.pop("narrator_prompt_metrics", None)
        else:
            debug_config.DEBUG_CATEGORIES["narrator_prompt_metrics"] = original_category

    _TRIPWIRES.assert_untouched(unittest.TestCase())
    if len(captured) != 1:
        raise AssertionError("narrator owner did not make exactly one fake request")
    if request_result != '{"narration":"fixture response"}':
        raise AssertionError("unexpected fake router result")
    if (
        history != original_history
        or party_tracker != original_party_tracker
        or working_history != working_history_before
        or working_party_tracker != working_party_tracker_before
    ):
        raise AssertionError("prompt diagnostics mutated fixture state")
    return captured[0], original_history, emitted_metrics


class NarratorPromptByteIdentityTests(unittest.TestCase):
    """Exercise the current final-payload assembly with a fake router boundary."""

    def tearDown(self):
        _TRIPWIRES.assert_untouched(self)

    def test_default_category_is_disabled(self):
        self.assertIs(
            debug_config.DEBUG_CATEGORIES.get("narrator_prompt_metrics"), False
        )

    def test_logging_on_and_off_preserves_1pc_and_4pc_model_bound_bytes(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                disabled_logs = []
                enabled_logs = []
                disabled_messages, original_history, _ = _run_owner_request(
                    party_size, False, disabled_logs
                )
                enabled_messages, enabled_history, _ = _run_owner_request(
                    party_size, True, enabled_logs
                )

                self.assertEqual(disabled_logs, [])
                self.assertEqual(disabled_messages, enabled_messages)
                self.assertEqual(
                    _serialized_model_messages(disabled_messages),
                    _serialized_model_messages(enabled_messages),
                )
                self.assertEqual(original_history, enabled_history)
                self.assertEqual(
                    sum(message.get("role") == "user" for message in enabled_messages),
                    party_size,
                )
                self.assertTrue(
                    all("active_pc" not in message for message in enabled_messages)
                )
                self.assertFalse(
                    any(
                        "EXACT_PRIVATE_ATLAS_BLOCK" in message.get("content", "")
                        for message in enabled_messages
                    )
                )

                byte_events = [
                    event
                    for event in enabled_logs
                    if event.get("event") == "narrator_prompt_bytes"
                ]
                usage_events = [
                    event
                    for event in enabled_logs
                    if event.get("event") == "narrator_prompt_usage"
                ]
                self.assertEqual(len(byte_events), 1)
                self.assertEqual(len(usage_events), 1)
                byte_event = byte_events[0]
                self.assertEqual(len(byte_event["blocks"]), len(enabled_messages))
                expected_total = sum(
                    len(message["content"].encode("utf-8"))
                    for message in enabled_messages
                )
                self.assertEqual(
                    byte_event["total_content_utf8_bytes"], expected_total
                )
                self.assertEqual(usage_events[0]["prompt_tokens"], 37)
                self.assertEqual(usage_events[0]["cached_tokens"], 11)
                self.assertEqual(
                    usage_events[0]["total_content_utf8_bytes"], expected_total
                )
                serialized_logs = json.dumps(enabled_logs, sort_keys=True)
                for private_marker in (
                    "EXACT_PRIVATE_LOCATION_BLOCK",
                    "EXACT_PRIVATE_PLOT_BLOCK",
                    "EXACT_PRIVATE_USER_BLOCK",
                    "EXACT_PRIVATE_ATLAS_BLOCK",
                ):
                    self.assertNotIn(private_marker, serialized_logs)

    def test_metrics_sink_failure_does_not_block_model_request(self):
        emitted_metrics = []
        messages, _, _ = _run_owner_request(
            1, True, emitted_metrics, fail_metric_sink=True
        )

        self.assertTrue(messages)
        self.assertEqual(emitted_metrics, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
