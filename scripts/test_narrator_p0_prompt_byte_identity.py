# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free byte-identity proof for final narrator prompt assembly."""

import copy
import io
import json
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Dict
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.core_chat_test_safety import arm_process_tripwires

_TRIPWIRES = arm_process_tripwires()

import debug_config
from core.ai import prompt_block_metrics


def _make_config_stub():
    config = types.ModuleType("config")
    config.OPENAI_API_KEY = ""
    config.OPENROUTER_API_KEY = ""
    config.DM_MAIN_MODEL = "fixture-main"
    config.DM_SUMMARIZATION_MODEL = "fixture-summary"
    config.DM_VALIDATION_MODEL = "fixture-validation"
    config.MULTIPLAYER_MODE = True

    def fallback_config_value(name):
        return "" if name.endswith("_API_KEY") else False

    config.__getattr__ = fallback_config_value
    return config


def _import_main_owner():
    config_stub = _make_config_stub()
    combat_stub = types.ModuleType("core.managers.combat_manager")
    combat_stub.run_combat_simulation = lambda *_args, **_kwargs: None
    action_stub = types.ModuleType("core.ai.action_handler")
    web_stub = types.ModuleType("web.web_interface")
    web_stub.__getattr__ = lambda _name: None

    stubs = {
        "config": config_stub,
        "core.managers.combat_manager": combat_stub,
        "core.ai.action_handler": action_stub,
        "web.web_interface": web_stub,
    }
    with mock.patch.dict(sys.modules, stubs):
        import utils.ai_client_factory as ai_client_factory

        with mock.patch.object(
            ai_client_factory, "create_chat_client", return_value=None
        ):
            import main

    return main


main = _import_main_owner()

import model_config
import utils.ai_client_factory as ai_client_factory
import utils.llm_router as llm_router
import utils.llm_runtime as llm_runtime


def _fixture(party_size: int):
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
            main.build_active_pc_user_message(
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


def _serialized_model_messages(messages) -> bytes:
    return json.dumps(
        messages, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


class _CapturedFile:
    def __init__(self, path: str, mode: str, files: Dict[str, str]) -> None:
        self.path = path
        self.mode = mode
        self.files = files
        initial = files.get(path, "") if "a" in mode else ""
        self.buffer = io.StringIO(initial)
        self.buffer.seek(0, io.SEEK_END)

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc_value, _traceback):
        if "w" in self.mode or "a" in self.mode:
            self.files[self.path] = self.buffer.getvalue()

    def read(self) -> str:
        return self.buffer.read()

    def write(self, value: str) -> int:
        return self.buffer.write(value)


class _FakeRouter:
    def __init__(self, receipt) -> None:
        self.receipt = receipt
        self.calls = []

    def call(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        kwargs["observer"](self.receipt, None)
        return '{"narration":"fixture response"}'


def _runtime_config_stub():
    config = _make_config_stub()
    config.ENABLE_INTELLIGENT_ROUTING = False
    config.DM_MINI_MODEL = "fixture-mini"
    config.DM_FULL_MODEL = "fixture-full"
    config.MAX_VALIDATION_RETRIES = 2
    config.USE_GPT5_MODELS = False
    config.GPT5_MINI_MODEL = "fixture-gpt-mini"
    config.GPT5_FULL_MODEL = "fixture-gpt-full"
    return config


def _action_predictor_stub():
    predictor = types.ModuleType("utils.action_predictor")
    predictor.predict_actions_required = lambda _user_input: {
        "requires_actions": False,
        "reason": "fixture",
    }
    predictor.extract_actual_actions = lambda _content: []
    predictor.log_prediction_accuracy = lambda *_args, **_kwargs: None
    return predictor


def _run_owner_request(
    party_size: int, enabled: bool, emitted_metrics, fail_metric_sink: bool = False
):
    history, party_tracker = _fixture(party_size)
    original_history = copy.deepcopy(history)
    original_party_tracker = copy.deepcopy(party_tracker)
    working_history = copy.deepcopy(history)
    working_history_before = copy.deepcopy(working_history)
    working_party_tracker = copy.deepcopy(party_tracker)
    working_party_tracker_before = copy.deepcopy(working_party_tracker)
    files: Dict[str, str] = {}
    canonical_prompt = (
        REPO_ROOT / "prompts" / "system_prompt_compressed.txt"
    ).read_text(encoding="utf-8")
    config_stub = _runtime_config_stub()
    action_predictor_stub = _action_predictor_stub()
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
    router = _FakeRouter(receipt)

    def fake_open(file_path, mode="r", **_kwargs):
        path = str(file_path)
        if path == "prompts/system_prompt_compressed.txt" and "r" in mode:
            return io.StringIO(canonical_prompt)
        if "w" in mode or "a" in mode:
            return _CapturedFile(path, mode, files)
        raise AssertionError("unexpected file read: %s" % path)

    original_category = debug_config.DEBUG_CATEGORIES.get(
        "narrator_prompt_metrics"
    )
    debug_config.DEBUG_CATEGORIES["narrator_prompt_metrics"] = enabled
    try:
        def emit_metric(payload):
            if fail_metric_sink:
                raise RuntimeError("fixture metrics sink failure")
            emitted_metrics.append(copy.deepcopy(payload))

        with (
            mock.patch.dict(
                sys.modules,
                {
                    "config": config_stub,
                    "utils.action_predictor": action_predictor_stub,
                },
            ),
            mock.patch.object(
                main, "load_json_file", return_value=working_party_tracker
            ),
            mock.patch.object(main, "status_processing_ai"),
            mock.patch.object(main.prompt_assembly, "_resolve_party_entity_ids", return_value=[]),
            mock.patch.object(main, "debug"),
            mock.patch.object(main, "warning"),
            mock.patch.object(
                main, "os", SimpleNamespace(makedirs=lambda *_args, **_kwargs: None)
            ),
            mock.patch.object(main, "open", side_effect=fake_open, create=True),
            mock.patch.object(main.prompt_assembly, "open", side_effect=fake_open, create=True),
            mock.patch.object(
                ai_client_factory, "get_fallback_notification", return_value=None
            ),
            mock.patch.object(llm_router, "llm", router),
            mock.patch.object(
                llm_runtime,
                "make_legacy_receipt_observer",
                return_value=lambda *_args, **_kwargs: None,
            ),
            mock.patch.object(model_config, "COMPRESSION_ENABLED", False, create=True),
            mock.patch("builtins.print"),
            mock.patch.object(
                prompt_block_metrics,
                "_emit_metrics",
                side_effect=emit_metric,
            ),
        ):
            request_result = main.get_ai_response(working_history)
    finally:
        if original_category is None:
            debug_config.DEBUG_CATEGORIES.pop("narrator_prompt_metrics", None)
        else:
            debug_config.DEBUG_CATEGORIES["narrator_prompt_metrics"] = original_category

    _TRIPWIRES.assert_untouched(unittest.TestCase())
    if len(router.calls) != 1:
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
    messages = router.calls[0]["messages"]
    persisted_payload = files.get("main_conversation_messages_to_api.json")
    if persisted_payload is None:
        raise AssertionError("narrator owner did not persist its final payload")
    return messages, original_history, emitted_metrics, persisted_payload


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
                (
                    disabled_messages,
                    original_history,
                    _,
                    disabled_payload_file,
                ) = _run_owner_request(party_size, False, disabled_logs)
                (
                    enabled_messages,
                    enabled_history,
                    _,
                    enabled_payload_file,
                ) = _run_owner_request(party_size, True, enabled_logs)

                self.assertEqual(disabled_logs, [])
                self.assertEqual(disabled_messages, enabled_messages)
                self.assertEqual(
                    _serialized_model_messages(disabled_messages),
                    _serialized_model_messages(enabled_messages),
                )
                self.assertEqual(
                    disabled_payload_file.encode("utf-8"),
                    enabled_payload_file.encode("utf-8"),
                )
                self.assertEqual(
                    json.loads(disabled_payload_file), disabled_messages
                )
                self.assertEqual(json.loads(enabled_payload_file), enabled_messages)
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
        messages, _, _, persisted_payload = _run_owner_request(
            1, True, emitted_metrics, fail_metric_sink=True
        )

        self.assertTrue(messages)
        self.assertEqual(json.loads(persisted_payload), messages)
        self.assertEqual(emitted_metrics, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
