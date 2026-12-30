# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free contracts for task-specific OpenRouter Auto cost tiers."""

from __future__ import annotations

import contextlib
import copy
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.test_llm_router import ProviderTripwire, SequenceProviderClient


_NARRATOR_MODELS = ("meta/muse-ember-1.1", "deepseek/deepseek-v4.1-flash")
_VALIDATION_MODELS = ("meta/muse-ember-1.1", "google/gemma-4-31b-it")


def _medium_jev_plugin(models: Tuple[str, ...]) -> Dict[str, Any]:
    return {"id": "jev-router", "cost_tier": "medium", "allowed_models": list(models)}


def _response(content: str) -> Dict[str, Any]:
    return {"choices": [{"message": {"content": content}}]}


class TestAutoRouterCostTier(unittest.TestCase):
    """Use fake clients to verify Auto-only tier policy and request merging."""

    @contextlib.contextmanager
    def _configured_router(
        self,
        providers: Sequence[Tuple[str, bool]],
        clients: Sequence[Any],
        *,
        cost_tiers: Dict[str, Any] | None = None,
        profile_plugins: List[Dict[str, Any]] | None = None,
    ) -> Iterator[Tuple[Any, Any, Any]]:
        import model_config as config
        import utils.ai_client_factory as factory
        from utils.llm_router import llm

        profiles = copy.deepcopy(config.MODEL_PROFILES)
        for tier in ("complex", "simple"):
            profiles["production-auto"][tier]["model"] = "openrouter/auto"
            profiles["production-auto"][tier]["params"] = {}
        if profile_plugins is not None:
            profiles["production-auto"]["complex"]["params"]["plugins"] = copy.deepcopy(
                profile_plugins
            )
            profiles["production-auto"]["simple"]["params"]["plugins"] = copy.deepcopy(
                profile_plugins
            )
        overrides = copy.deepcopy(config.TASK_OVERRIDES)
        tiers = copy.deepcopy(
            config.AUTO_ROUTER_TASK_COST_TIERS if cost_tiers is None else cost_tiers
        )

        with contextlib.ExitStack() as stack:
            stack.enter_context(ProviderTripwire())
            stack.enter_context(mock.patch.object(config, "ACTIVE_PROFILE", "production-auto"))
            stack.enter_context(mock.patch.object(config, "MODEL_PROFILES", profiles))
            stack.enter_context(mock.patch.object(config, "TASK_OVERRIDES", overrides))
            stack.enter_context(mock.patch.object(config, "AUTO_ROUTER_TASK_COST_TIERS", tiers))
            get_provider = stack.enter_context(
                mock.patch.object(factory, "_get_actual_provider", side_effect=list(providers))
            )
            create_client = stack.enter_context(
                mock.patch.object(factory, "create_chat_client", side_effect=list(clients))
            )
            yield llm, get_provider, create_client

    @staticmethod
    def _plugins(client: SequenceProviderClient) -> List[Dict[str, Any]]:
        return client.calls[0].get("extra_body", {}).get("plugins", [])

    def test_narrator_and_validator_tasks_send_medium_jev_with_expected_models(self) -> None:
        for task, models in (
            ("dm_main", _NARRATOR_MODELS),
            ("travel_narration", _NARRATOR_MODELS),
            ("dm_validation", _VALIDATION_MODELS),
        ):
            with self.subTest(task=task):
                self.assertEqual(self._sent_plugins(task), [_medium_jev_plugin(models)])

    def test_other_non_validator_auto_request_keeps_implicit_default(self) -> None:
        client = SequenceProviderClient([_response("narration")])
        with self._configured_router([("openrouter", True)], [client]) as (llm, _provider, _create):
            self.assertEqual(llm.call("builders", []), "narration")

        self.assertEqual(self._plugins(client), [])

    def test_dm_main_auto_uses_medium_for_both_json_contract_modes(self) -> None:
        for json_contract in (False, True):
            with self.subTest(json_contract=json_contract):
                client = SequenceProviderClient([_response("narration")])
                with self._configured_router(
                    [("openrouter", True)], [client]
                ) as (llm, _provider, _create):
                    self.assertEqual(
                        llm.call("dm_main", [], json_contract=json_contract),
                        "narration",
                    )

                self.assertEqual(
                    client.calls[0]["model"], "openrouter/auto"
                )
                self.assertEqual(
                    self._plugins(client),
                    [_medium_jev_plugin(_NARRATOR_MODELS)],
                )

    def test_dm_main_direct_primary_has_no_auto_router_plugin(self) -> None:
        client = SequenceProviderClient([_response("direct narration")])
        with self._configured_router([("openai", False)], [client]) as (llm, _provider, _create):
            self.assertEqual(llm.call("dm_main", [], json_contract=True), "direct narration")

        self.assertNotIn("plugins", client.calls[0].get("extra_body", {}))

    def test_dm_main_fallback_has_no_auto_router_plugin(self) -> None:
        primary = SequenceProviderClient([RuntimeError("503 service unavailable")])
        fallback = SequenceProviderClient([_response("direct fallback")])
        with self._configured_router(
            [("openrouter", True), ("openai", False)], [primary, fallback]
        ) as (llm, _provider, _create):
            self.assertEqual(llm.call("dm_main", [], json_contract=True), "direct fallback")

        self.assertEqual(self._plugins(primary), [_medium_jev_plugin(_NARRATOR_MODELS)])
        self.assertNotIn("plugins", fallback.calls[0].get("extra_body", {}))

    def test_validator_fallback_to_direct_openai_has_no_plugin(self) -> None:
        primary = SequenceProviderClient([RuntimeError("503 service unavailable")])
        fallback = SequenceProviderClient([_response("direct fallback")])
        with self._configured_router(
            [("openrouter", True), ("openai", False)], [primary, fallback]
        ) as (llm, _provider, _create):
            self.assertEqual(llm.call("dm_validation", []), "direct fallback")

        self.assertEqual(self._plugins(primary), [_medium_jev_plugin(_VALIDATION_MODELS)])
        self.assertNotIn("plugins", fallback.calls[0].get("extra_body", {}))

    def test_invalid_configured_tier_fails_before_client_or_provider_resolution(self) -> None:
        with self._configured_router(
            [("openrouter", True)],
            [SequenceProviderClient([_response("unused")])],
            cost_tiers={"dm_validation": "ultra"},
        ) as (llm, get_provider, create_client):
            with self.assertRaisesRegex(ValueError, "invalid Auto Router cost tier"):
                llm.call("dm_validation", [])

        get_provider.assert_not_called()
        create_client.assert_not_called()

    def test_profile_and_request_plugins_merge_with_one_generated_entry(self) -> None:
        client = SequenceProviderClient([_response("validator response")])
        profile_plugins = [{"id": "profile-plugin"}]
        request_plugins = [{"id": "request-plugin"}]
        with self._configured_router(
            [("openrouter", True)], [client], profile_plugins=profile_plugins
        ) as (llm, _provider, _create):
            llm.call("dm_validation", [], plugins=request_plugins)

        plugins = self._plugins(client)
        self.assertEqual(
            plugins,
            profile_plugins
            + request_plugins
            + [_medium_jev_plugin(_VALIDATION_MODELS)],
        )

    def test_caller_auto_router_plugin_is_preserved_without_generated_duplicate(self) -> None:
        client = SequenceProviderClient([_response("validator response")])
        caller_plugin = {"id": "auto-router", "cost_tier": "high"}
        with self._configured_router([("openrouter", True)], [client]) as (llm, _provider, _create):
            llm.call("dm_validation", [], plugins=[{"id": "request-plugin"}, caller_plugin])

        self.assertEqual(self._plugins(client), [{"id": "request-plugin"}, caller_plugin])

    def _sent_plugins(self, task: str, direct: bool = False) -> Any:
        client = SequenceProviderClient([_response("reply")])
        provider = ("openai", False) if direct else ("openrouter", True)
        with self._configured_router([provider], [client]) as (llm, _provider, _create):
            llm.call(task, [])
        return client.calls[0].get("extra_body", {}).get("plugins")

    def test_listed_tasks_send_their_models_and_keep_cost_tier(self) -> None:
        import model_config

        for task, models in model_config.AUTO_ROUTER_TASK_ALLOWED_MODELS.items():
            with self.subTest(task=task):
                expected = {"id": "jev-router", "allowed_models": list(models)}
                if task in model_config.AUTO_ROUTER_TASK_COST_TIERS:
                    expected["cost_tier"] = model_config.AUTO_ROUTER_TASK_COST_TIERS[task]
                self.assertEqual(self._sent_plugins(task), [expected])

    def test_callers_router_plugin_is_the_only_one_on_a_listed_task(self) -> None:
        for plugin in (
            {"id": "auto-router", "cost_tier": "high"},
            {"id": "jev-router", "cost_tier": "low"},
        ):
            client = SequenceProviderClient([_response("ok")])
            with self._configured_router([("openrouter", True)], [client]) as (llm, _p, _c):
                llm.call("combat_validation", [], plugins=[dict(plugin)])
            self.assertEqual(self._plugins(client), [plugin])

    def test_listed_task_refuses_a_tier_jev_router_rejects(self) -> None:
        import model_config

        client = SequenceProviderClient([_response("ok")])
        tiers = dict(model_config.AUTO_ROUTER_TASK_COST_TIERS, combat_validation="xhigh")
        with self._configured_router(
            [("openrouter", True)], [client], cost_tiers=tiers
        ) as (llm, _p, _c):
            with self.assertRaises(ValueError):
                llm.call("combat_validation", [])
        self.assertEqual(client.calls, [])

    def test_every_list_has_two_makers(self) -> None:
        import model_config

        table = model_config.AUTO_ROUTER_TASK_ALLOWED_MODELS
        self.assertIn("world_weaver", table)
        for task, models in table.items():
            self.assertGreaterEqual(len({m.split("/")[0] for m in models}), 2, task)

    def test_chronicle_and_npc_builder_use_the_steered_models(self) -> None:
        for task in ("summaries", "npc_builder"):
            with self.subTest(task=task):
                self.assertEqual(self._sent_plugins(task), [{
                    "id": "jev-router",
                    "allowed_models": ["meta/muse-ember-1.1", "openai/gpt-6-luna"],
                }])

    def test_unlisted_task_and_direct_route_send_no_model_list(self) -> None:
        self.assertIsNone(self._sent_plugins("builders"))
        for task in ("combat_main", "combat_validation", "travel_narration"):
            self.assertIsNone(self._sent_plugins(task, direct=True))

    def test_configured_tier_inventory(self) -> None:
        import model_config

        expected = {
            "dm_validation",
            "combat_validation",
            "validation",
            "character_validator",
            "safety_review",
            "toolkit_adaptation_semantic_auditor",
        }
        # v2-world-weaver: the one background task, pinned to the low tier.
        tiers = dict(model_config.AUTO_ROUTER_TASK_COST_TIERS)
        self.assertEqual(tiers.pop("world_weaver"), "low")
        self.assertEqual(set(tiers), expected | {"dm_main", "travel_narration"})
        self.assertEqual(set(tiers.values()), {"medium"})


if __name__ == "__main__":
    unittest.main()
