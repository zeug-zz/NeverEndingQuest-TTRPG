# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Fixed provider-bound prompt goldens for narrator and combat assembly."""

import builtins
import copy
import hashlib
import importlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from datetime import datetime as DateTime
from functools import partial
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.core_chat_test_safety import arm_process_tripwires
from utils.character_identity import normalize_character_name

_TRIPWIRES = arm_process_tripwires()
PAST_RECORD_BYTES = 156

import debug_config


def _temporary_fixture_directory():
    scratch_root = REPO_ROOT / "tmp"
    scratch_root.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(dir=scratch_root)


def _make_config_stub():
    config = types.ModuleType("config")
    config.OPENAI_API_KEY = ""
    config.OPENROUTER_API_KEY = ""
    config.DM_MAIN_MODEL = "fixture-main"
    config.DM_SUMMARIZATION_MODEL = "fixture-summary"
    config.DM_VALIDATION_MODEL = "fixture-validation"
    config.DM_MINI_MODEL = "fixture-mini"
    config.DM_FULL_MODEL = "fixture-full"
    config.MAX_VALIDATION_RETRIES = 2
    config.MULTIPLAYER_MODE = True
    config.USE_GPT5_MODELS = False
    config.GPT5_MINI_MODEL = "fixture-gpt-mini"
    config.GPT5_FULL_MODEL = "fixture-gpt-full"
    config.GPT5_USE_HIGH_REASONING_ON_RETRY = False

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

    # The tripwires disable the logger's file sink, but logger construction
    # still checks for its parent directory. Do not depend on a local logs dir.
    with _temporary_fixture_directory() as log_dir, mock.patch.multiple(
        debug_config,
        ERROR_LOG_FILE=str(Path(log_dir) / "errors.log"),
        DEBUG_LOG_FILE=str(Path(log_dir) / "debug.log"),
    ):
        importlib.import_module("utils.enhanced_logger")

    with mock.patch.dict(sys.modules, stubs):
        import utils.ai_client_factory as client_factory

        with mock.patch.object(client_factory, "create_chat_client", return_value=None):
            import main

    return main


main = _import_main_owner()

import model_config
import utils.ai_client_factory as ai_client_factory
import utils.llm_router as llm_router
import utils.llm_runtime as llm_runtime
from core.combat.turn_commit import (
    COMBAT_ALLY_DIRECTIVE_HISTORY_KEY,
    COMBAT_TURN_COMMIT_MANIFEST_KEY,
    build_accepted_input_record,
    conversation_history_for_prompt,
)
from core.combat.turn import CombatRetryInputs, run_combat_provider_retry_stage


def _import_combat_owner():
    config_stub = _make_config_stub()
    with mock.patch.dict(sys.modules, {"config": config_stub}):
        with mock.patch.object(
            ai_client_factory, "create_chat_client", return_value=None
        ):
            import core.combat.combat_manager as combat_manager

    return combat_manager


class _FakeRouter:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls = []

    def call(self, *args, **kwargs):
        if args:
            call = {"task": args[0], "messages": args[1], **kwargs}
        else:
            call = kwargs
        captured = copy.deepcopy(call)
        self.calls.append(captured)
        observer = call.get("observer")
        if observer is not None:
            observer(
                types.SimpleNamespace(
                    kind="response",
                    requested_model="fixture-model",
                    resolved_model="fixture-model",
                    cost_usd=None,
                    cost_provenance="unpriced",
                    cost_complete=False,
                    prompt_tokens=0,
                    cached_tokens=0,
                    attempt_number=1,
                ),
                None,
            )
        return self.response


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _character_fixture(name: str) -> Dict[str, Any]:
    return {
        "name": name,
        "character_type": "player",
        "level": 1,
        "race": "Human",
        "class": "Ranger",
        "alignment": "Neutral Good",
        "background": "Guide",
        "armorClass": 14,
        "speed": 30,
        "status": "active",
        "condition": "none",
        "condition_affected": [],
        "abilities": {
            "strength": 12,
            "dexterity": 14,
            "constitution": 12,
            "intelligence": 10,
            "wisdom": 14,
            "charisma": 10,
        },
        "savingThrows": ["Strength", "Dexterity"],
        "skills": {},
        "proficiencyBonus": 2,
        "senses": {},
        "languages": ["Common"],
        "proficiencies": {},
        "damageVulnerabilities": [],
        "damageResistances": [],
        "damageImmunities": [],
        "conditionImmunities": [],
        "classFeatures": [],
        "racialTraits": [],
        "backgroundFeature": None,
        "equipment": [
            {"item_name": "Field lantern", "item_type": "gear", "quantity": 1}
        ],
        "ammunition": [],
        "attacksAndSpellcasting": [],
        "currency": {"gold": 3, "silver": 0, "copper": 0},
        "experience_points": 0,
        "personality_traits": "Observant",
        "ideals": "Steady travel",
        "bonds": "The party",
        "flaws": "Overcautious",
    }


def _write_narrator_fixture(party_size: int, location_transition: bool):
    names = (
        ["Acheron"]
        if party_size == 1
        else ["Acheron", "Merisiel", "Kira", "Vitreol"]
    )
    system_prompt = "FIXTURE SYSTEM PROMPT: @DUNGEON_MASTER."
    current_location_id = "LOC02" if location_transition else "LOC01"
    tracker = {
        "module": "Prompt Assembly Golden",
        "active_character": names[-1],
        "partyMembers": names,
        "partyNPCs": [],
        "worldConditions": {
            "currentArea": "Fixture Harbor",
            "currentAreaId": "AREA01",
            "currentLocationId": current_location_id,
        },
    }
    plot = {
        "plotTitle": "Fixture Adventure",
        "mainObjective": "Keep the party together",
        "plotPoints": [
            {
                "id": "P0",
                "title": "Closed chapter",
                "description": "COMPLETED_PRIVATE_DETAILS",
                "status": "completed",
            },
            {
                "id": "P1",
                "title": "Active pressure",
                "description": "ACTIVE_PRESSURE",
                "plotImpact": "A signal is growing closer.",
                "status": "in progress",
                "nextPoints": ["P2"],
            },
            {
                "id": "P2",
                "title": "Upcoming lead",
                "description": "UPCOMING_LEAD",
                "status": "not started",
            },
        ],
    }
    area = {
        "areaId": "AREA01",
        "areaName": "Fixture Harbor",
        "areaType": "settlement",
        "areaDescription": "A quiet, deterministic test harbor.",
        "dangerLevel": "low",
        "recommendedLevel": 1,
        "locations": [
            {
                "locationId": "LOC01",
                "name": "Quiet Gallery",
                "type": "hall",
                "connectivity": ["Blue Room"],
                "areaConnectivity": [],
                "areaConnectivityId": [],
                "npcs": [],
                "traps": [],
                "monsters": [],
                "treasures": [],
                "lootTable": [],
                "adventureSummary": "Excluded from the current location packet.",
            },
            {
                "locationId": "LOC02",
                "name": "Blue Room",
                "type": "chamber",
                "connectivity": ["Quiet Gallery"],
                "areaConnectivity": [],
                "areaConnectivityId": [],
                "npcs": [],
                "traps": [],
                "monsters": [],
                "treasures": [],
                "lootTable": [],
            },
        ],
    }
    Path("prompts").mkdir(parents=True, exist_ok=True)
    Path("prompts/system_prompt_compressed.txt").write_text(
        system_prompt, encoding="utf-8"
    )
    Path("modules/Prompt_Assembly_Golden/areas").mkdir(
        parents=True, exist_ok=True
    )
    Path("modules/conversation_history").mkdir(parents=True, exist_ok=True)
    _write_json(Path("party_tracker.json"), tracker)
    _write_json(Path("modules/Prompt_Assembly_Golden/module_plot.json"), plot)
    _write_json(
        Path("modules/Prompt_Assembly_Golden/module_context.json"),
        {"module": "Prompt Assembly Golden", "fixture": True},
    )
    _write_json(Path("modules/Prompt_Assembly_Golden/areas/AREA01.json"), area)
    _write_json(
        Path("modules/campaign.json"),
        {"availableModules": [], "hubs": {}},
    )
    summary_rows = [
        (
            "Older_Module_summary_001.json",
            "Older Module",
            "2025-01-02",
            "CHRONICLE_OLDER",
        ),
        (
            "Newer_Module_summary_002.json",
            "Newer Module",
            "2025-04-03",
            "CHRONICLE_NEWER",
        ),
        (
            "Prompt_Assembly_Golden_summary_003.json",
            "Prompt Assembly Golden",
            "2025-05-04",
            "CURRENT_MODULE_CHRONICLE",
        ),
    ]
    for filename, module_name, completion_date, summary in summary_rows:
        _write_json(
            Path("modules/campaign_summaries") / filename,
            {
                "moduleName": module_name,
                "sequenceNumber": 1,
                "completionDate": completion_date,
                "summary": summary,
            },
        )
    for name in names:
        _write_json(
            Path("characters") / (normalize_character_name(name) + ".json"),
            _character_fixture(name),
        )

    history = [
        {"role": "system", "content": system_prompt},
        {"role": "system", "content": system_prompt},
        {
            "role": "system",
            "content": (
                "You are a world-class 5th edition Dungeon Master. "
                "LEGACY_MAIN_PROMPT_VARIANT"
            ),
        },
        {
            "role": "assistant",
            "content": (
                "=== LOCATION SUMMARY ===\n\n"
                "Quiet Gallery (LOC01): HISTORICAL_LOCATION_SUMMARY"
            ),
        },
        {"role": "assistant", "content": "A prior fixture dialogue line."},
    ]
    if location_transition:
        history.append(
            {
                "role": "user",
                "content": "Location transition: LOC01 to LOC02",
            }
        )
    for index, name in enumerate(names):
        if index:
            history.append(
                {"role": "assistant", "content": "The party keeps moving."}
            )
        history.append(
            main.build_active_pc_user_message(
                "%s asks about the cafe\u00e9. FIXTURE_USER_INPUT" % name,
                {"active_character": name},
            )
        )
    return tracker, plot, history, system_prompt, current_location_id


def _fixture_campaign_manager():
    class FixtureCampaignManager:
        def __init__(self):
            self.party_tracker_data = json.loads(
                Path("party_tracker.json").read_text(encoding="utf-8")
            )
            self.campaign_data = json.loads(
                Path("modules/campaign.json").read_text(encoding="utf-8")
            )

    return FixtureCampaignManager


_LIVE_PLAYER_LINE = "I pause and look around."


class _LiveNoteCaptured(BaseException):
    """Stop the game loop before it can process a response or accept a second turn."""


def _write_live_note_fixture(party_size: int, *, farther_rooms: bool = False) -> list[str]:
    tracker, _, _, system_prompt, _ = _write_narrator_fixture(party_size, False)
    tracker["worldConditions"].update(
        currentLocation="Quiet Gallery", year=1492, month=3, day=12,
        time="09:30:00", season="Spring",
    )
    _write_json(Path("party_tracker.json"), tracker)
    _write_json(Path(main.json_file), [
        {"role": "system", "content": system_prompt},
        {"role": "assistant", "content": "The party is in Quiet Gallery."},
    ])
    Path("modules/logs").mkdir()

    module = Path("modules/Prompt_Assembly_Golden")
    paths = main.ModulePathManager(module.name)
    _write_json(Path(paths.get_module_file_path()), {"name": tracker["module"]})
    (Path("prompts") / "validation").mkdir()
    Path("prompts/validation/validation_prompt_compressed.txt").write_text(
        "FIXTURE VALIDATION PROMPT", encoding="utf-8"
    )
    _write_json(Path("modules/world_registry.json"), {"modules": {module.name: {}}})
    _write_json(Path("modules/campaign.json"), {
        "availableModules": [module.name],
        "hubs": {"Lantern House": {"hubType": "inn", "ownership": "party"}},
    })

    area_path = module / "areas/AREA01.json"
    backup_path = area_path.with_name("AREA01_BU.json")
    area = json.loads(area_path.read_text(encoding="utf-8"))
    gallery, blue_room = area["locations"]
    gallery.update(
        connectivity=["LOC02", "LOC03"],
        areaConnectivity=[{"name": "Salt Landing"}, {"name": "Unmapped Stair"}],
        areaConnectivityId=["LOC04", "MISSING_EXIT"],
        doors=[{
            "name": "Copper Door", "description": "The door into Blue Room.",
            "type": "metal", "locked": False, "lockDC": 12, "breakDC": 16,
            "keyname": "", "trapped": False, "trap": "",
        }],
    )
    blue_room["connectivity"] = ["LOC01"]
    chart_room = dict(blue_room, locationId="LOC03", name="Chart Room")
    area["locations"].append(chart_room)
    if farther_rooms:
        chart_room["connectivity"] = ["LOC01", "LOC05", "LOC06"]
        area["locations"].extend([
            dict(chart_room, locationId="LOC05", name="Watch House", connectivity=["LOC03"],
                 encounters=[{"encounterId": "VISIT01"}], npcs=["Offstage Sentry"]),
            dict(chart_room, locationId="LOC06", name="Unvisited Loft", connectivity=["LOC03"],
                 encounters=[{"description": "Authored encounter only"}]),
        ])
    blue_room.update(
        npcs=[
            {"name": "Merchant Vera"}, {"name": "Father Aldric"}, {"name": "Jeb"},
            {"name": "Masked Agent", "hidden": True}, {"name": "Enid"}, {"name": "Nella"}, {"name": "Fifth Visitor"},
        ],
        investigation_hooks=[{"clue": "Only on discovery does Father Aldric step out."}],
        monsters=[{"name": "Rust Monster"}],
    )
    # Keep the legacy connectivity encoding in both fixture files.
    _write_json(area_path, area)
    _write_json(backup_path, area)
    _write_json(module / "areas/AREA02.json", {
        "areaId": "AREA02", "areaName": "Salt Quay",
        "locations": [dict(chart_room, locationId="LOC04", name="Salt Landing",
                           connectivity=[], npcs=[{"name": "Ferryman"}])],
    })
    for name in tracker["partyMembers"]:
        _write_json(
            Path("characters") / (normalize_character_name(name) + ".json"),
            dict(_character_fixture(name), hitPoints=10, maxHitPoints=12),
        )
    return tracker["partyMembers"]


def _run_live_note_case(party_size: int, test: unittest.TestCase, *, on_road: bool = False) -> str:
    original_cwd = Path.cwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            names = _write_live_note_fixture(party_size, farther_rooms=True)
            captured = []
            fixed_time_sync = partial(main.apply_turn_time_sync, now_ts=DateTime(2025, 1, 1))

            def get_response(history, **kwargs):
                if not kwargs:  # Startup narration, before the CLI accepts input.
                    return '{"narration":"The party waits.","actions":[]}'
                test.assertEqual(kwargs["validation_retry_count"], 0)
                captured.append(history[-1].copy())
                raise _LiveNoteCaptured

            with mock.patch.dict(sys.modules, {"config": _make_config_stub()}):
                from core.managers.campaign_manager import CampaignManager
                from core.memories import initialize_memories

                with (
                    mock.patch.object(CampaignManager, "_module_scan_attempted", True),
                    mock.patch.object(initialize_memories, "check_and_initialize_on_startup"),
                    mock.patch.dict(
                        main.LocationGraph.load_module_data.__globals__,
                        {"write_debug": lambda *_args: None},
                    ),
                    mock.patch.object(main, "recover_poisoned_creation_session_on_startup", return_value={}),
                    mock.patch.object(main, "apply_turn_time_sync", new=fixed_time_sync),
                    mock.patch.object(main, "process_ai_response", new=lambda *_args: None),
                    mock.patch.object(main, "get_ai_response", side_effect=get_response) as response,
                    mock.patch.object(main, "location_graph", None),
                    mock.patch.object(main, "needs_conversation_history_update", False),
                    mock.patch.object(main, "should_inject_creation_prompt", False),
                    mock.patch.object(sys, "stdin", types.SimpleNamespace(isatty=lambda: True)),
                    mock.patch("builtins.input", side_effect=[_LIVE_PLAYER_LINE]) as player_input,
                    mock.patch("builtins.print"),
                    test.assertRaises(_LiveNoteCaptured),
                ):
                    main.main_game_loop()

            player_input.assert_called_once()
            test.assertEqual(response.call_count, 1 if on_road else 2)
            (message,) = captured
            test.assertEqual(message["role"], "user")
            test.assertEqual(message["active_pc"], names[-1])
            note, separator, player_line = message["content"].rpartition(" Player: ")
            test.assertEqual((separator, player_line), (" Player: ", _LIVE_PLAYER_LINE))
            return note
        finally:
            os.chdir(original_cwd)


def _run_narrator_case(
    party_size: int, kind: str, setup=None, *, use_production_prompt: bool = False,
) -> Dict[str, Any]:
    original_cwd = os.getcwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            location_transition = kind == "location_transition"
            tracker, plot, history, system_prompt, location_id = (
                _write_narrator_fixture(party_size, location_transition)
            )
            if use_production_prompt:
                system_prompt = (REPO_ROOT / "prompts/system_prompt_compressed.txt").read_text(
                    encoding="utf-8",
                )
            if setup is not None:
                setup(tracker)
            plot_file = json.loads(
                Path(
                    "modules/Prompt_Assembly_Golden/module_plot.json"
                ).read_text(encoding="utf-8")
            )
            campaign_module = types.ModuleType(
                "core.managers.campaign_manager"
            )
            campaign_module.CampaignManager = _fixture_campaign_manager()
            memory_module = types.ModuleType("core.memory.memory_retrieval")
            milestone_calls = []

            def build_campaign_milestones(entity_ids):
                milestone_calls.append(copy.deepcopy(entity_ids))
                return "=== CAMPAIGN MILESTONES ===\nMILESTONE_FIXTURE_EVENT"

            memory_module.build_campaign_milestones = build_campaign_milestones
            managers_package = importlib.import_module("core.managers")
            memory_package = importlib.import_module("core.memory")
            config_stub = _make_config_stub()
            router = _FakeRouter('{"narration":"fixture response"}')
            resolved_ids_calls = []
            resolved_entity_ids = ["fixture-party-entity"]
            prompt_path_suffix = "prompts/system_prompt_compressed.txt"
            real_open = builtins.open

            def fixture_open(file_path, mode="r", *args, **kwargs):
                if (
                    "r" in mode
                    and str(file_path).replace("\\", "/").endswith(prompt_path_suffix)
                ):
                    return io.StringIO(system_prompt)
                return real_open(file_path, mode, *args, **kwargs)

            config_stubs = {
                "config": config_stub,
                "core.managers.campaign_manager": campaign_module,
                "core.memory.memory_retrieval": memory_module,
            }
            original_metrics_setting = debug_config.DEBUG_CATEGORIES.get(
                "narrator_prompt_metrics"
            )

            def resolve_party_entities(_party_tracker):
                resolved_ids_calls.append(True)
                return list(resolved_entity_ids)

            try:
                debug_config.DEBUG_CATEGORIES["narrator_prompt_metrics"] = False
                with (
                    mock.patch.dict(sys.modules, config_stubs),
                    mock.patch.object(
                        managers_package,
                        "campaign_manager",
                        campaign_module,
                        create=True,
                    ),
                    mock.patch.object(
                        memory_package,
                        "memory_retrieval",
                        memory_module,
                        create=True,
                    ),
                    mock.patch.object(
                        llm_router, "llm", router
                    ),
                    mock.patch.object(
                        main.prompt_assembly,
                        "_resolve_party_entity_ids",
                        side_effect=resolve_party_entities,
                    ),
                    mock.patch.object(
                        ai_client_factory,
                        "get_fallback_notification",
                        return_value=None,
                    ),
                    mock.patch.object(
                        llm_runtime,
                        "make_legacy_receipt_observer",
                        return_value=lambda *_args, **_kwargs: None,
                    ),
                    mock.patch.object(
                        model_config,
                        "COMPRESSION_ENABLED",
                        False,
                        create=True,
                    ),
                    mock.patch.object(
                        main,
                        "datetime",
                        types.SimpleNamespace(
                            now=lambda: DateTime(2025, 1, 1, 0, 0, 0)
                        ),
                    ),
                    mock.patch("builtins.open", side_effect=fixture_open),
                    mock.patch("builtins.print"),
                    mock.patch.object(main, "status_processing_ai"),
                    mock.patch.object(main, "debug"),
                    mock.patch.object(main, "warning"),
                ):
                    rebuilt_history = main.update_conversation_history(
                        copy.deepcopy(history),
                        copy.deepcopy(tracker),
                        plot_file,
                        {"module": "Prompt Assembly Golden"},
                    )
                    character_history = main.update_character_data(
                        rebuilt_history, tracker
                    )
                    ordered_history = main.order_conversation_messages(
                        character_history, system_prompt
                    )
                    ordered_history.append(
                        {"role": "system", "content": system_prompt}
                    )

                    initial_messages = None
                    if kind == "retry":
                        main.get_ai_response(copy.deepcopy(ordered_history))
                        initial_messages = router.calls[-1]["messages"]
                        main.get_ai_response(
                            copy.deepcopy(ordered_history),
                            validation_retry_count=1,
                            transient_correction="RETRY_CORRECTION_FIXTURE",
                        )
                    else:
                        main.get_ai_response(copy.deepcopy(ordered_history))
                    messages = router.calls[-1]["messages"]
            finally:
                if original_metrics_setting is None:
                    debug_config.DEBUG_CATEGORIES.pop(
                        "narrator_prompt_metrics", None
                    )
                else:
                    debug_config.DEBUG_CATEGORIES[
                        "narrator_prompt_metrics"
                    ] = original_metrics_setting

            _TRIPWIRES.assert_untouched(unittest.TestCase())
            return {
                "messages": messages,
                "initial_messages": initial_messages,
                "rebuilt_history": rebuilt_history,
                "ordered_history": ordered_history,
                "system_prompt": system_prompt,
                "location_id": location_id,
                "location_transition": location_transition,
                "router_call_count": len(router.calls),
                "milestone_calls": milestone_calls,
                "resolved_ids_calls": resolved_ids_calls,
                "resolved_entity_ids": resolved_entity_ids,
            }
        finally:
            os.chdir(original_cwd)


def _run_combat_case(party_size: int) -> Dict[str, Any]:
    names = (
        ["Acheron"]
        if party_size == 1
        else ["Acheron", "Merisiel", "Kira", "Vitreol"]
    )
    history = [
        {
            "role": "system",
            "content": "COMBAT_INSTRUCTIONS_FIXTURE",
            "_debug_private": "not-provider-visible",
        },
        {
            "role": "system",
            "content": "ENCOUNTER_ID: FIXTURE_ENCOUNTER",
        },
        {
            "role": "system",
            "content": "AUTHORITATIVE_PARTY_STATE: " + ", ".join(names),
        },
        {
            "role": "system",
            "content": "MONSTER_TEMPLATE: Fixture Sentinel",
        },
        {
            "role": "system",
            "content": "CURRENT_COMBAT_LOCATION: Fixture Harbor",
        },
        {"role": "assistant", "content": "The sentinel waits."},
    ]
    for index, name in enumerate(names):
        accepted_input = build_accepted_input_record(
            "%s takes a guarded step." % name,
            turn_id="00000000-0000-0000-0000-%012d" % (index + 1),
        )
        accepted_input[COMBAT_TURN_COMMIT_MANIFEST_KEY] = {
            "fixture_private_manifest": True
        }
        accepted_input["active_pc"] = name
        history.append(accepted_input)
    hidden_directive = {
        "role": "user",
        "content": "PRIVATE_ALLY_DIRECTIVE_FIXTURE",
        COMBAT_ALLY_DIRECTIVE_HISTORY_KEY: {
            "target": "fixture-ally",
            "directive": "stay hidden",
        },
    }
    history.append(hidden_directive)
    history.append({"role": "assistant", "content": "The turn is ready."})
    current_input = "%s acts in the combat fixture." % names[-1]
    history.append(
        {
            "role": "user",
            "content": current_input,
            "turn_id": "10000000-0000-0000-0000-000000000001",
            COMBAT_TURN_COMMIT_MANIFEST_KEY: {"fixture_private_manifest": True},
            "active_pc": names[-1],
        }
    )
    router = _FakeRouter(
        '{"narration":"fixture combat response","actions":[]}'
    )
    config_stub = _make_config_stub()
    fixture_cwd = _temporary_fixture_directory()
    original_cwd = os.getcwd()
    try:
        os.chdir(fixture_cwd.name)
        combat_manager = _import_combat_owner()
        with (
            mock.patch.dict(sys.modules, {"config": config_stub}),
            mock.patch.object(llm_router, "llm", router),
            mock.patch.object(
                llm_runtime,
                "make_legacy_receipt_observer",
                return_value=lambda *_args, **_kwargs: None,
            ),
        ):
            owner_dependencies = combat_manager._build_combat_retry_dependencies()
            dependencies = replace(
                owner_dependencies,
                get_temperature=lambda *_args, **_kwargs: 0.1,
                trace_stage=lambda *_args, **_kwargs: None,
                emit=lambda *_args, **_kwargs: None,
                debug=lambda *_args, **_kwargs: None,
                warning=lambda *_args, **_kwargs: None,
                error=lambda *_args, **_kwargs: None,
                check_multiple_update_encounter=lambda _actions: False,
                validate_combatant_integrity=lambda *_args, **_kwargs: True,
                validate_combat_response=lambda *_args, **_kwargs: True,
                update_status=lambda *_args, **_kwargs: None,
                debug_dumps_enabled=lambda: False,
            )
            result = run_combat_provider_retry_stage(
                CombatRetryInputs(
                    conversation_history=history,
                    initial_conversation_length=len(history),
                    encounter_data={"id": "FIXTURE_ENCOUNTER"},
                    party_tracker_data={"partyMembers": names},
                    multi_pc_manager=None,
                    user_input_text=current_input,
                    max_retries=1,
                ),
                dependencies,
            )
    finally:
        os.chdir(original_cwd)
        fixture_cwd.cleanup()

    _TRIPWIRES.assert_untouched(unittest.TestCase())
    if len(router.calls) != 1:
        raise AssertionError("combat normal turn did not make one fake router call")
    return {
        "messages": router.calls[0]["messages"],
        "task": router.calls[0]["task"],
        "projected_history": conversation_history_for_prompt(history),
        "hidden_directive": hidden_directive["content"],
        "result": result,
    }


def _golden_for(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    compact_payload = json.dumps(
        messages, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return {
        "messages": [
            [
                message.get("role"),
                sorted(message.keys()),
                len(message.get("content", "").encode("utf-8")),
                hashlib.sha256(
                    message.get("content", "").encode("utf-8")
                ).hexdigest(),
            ]
            for message in messages
        ],
        "messages_sha256": hashlib.sha256(compact_payload).hexdigest(),
    }


class PromptAssemblyGoldenTests(unittest.TestCase):
    """Pin exact messages at each deterministic provider boundary."""

    def tearDown(self):
        _TRIPWIRES.assert_untouched(self)

    def test_road_stop_is_only_told_in_the_narrator_reply(self):
        lead, stop = "Blue sky opens over the crossing.", "Rain clears at the ford."
        for go_on in (False, True):
            with self.subTest(go_on=go_on), _temporary_fixture_directory() as fixture:
                old_dir = Path.cwd()
                try:
                    os.chdir(fixture)
                    _write_live_note_fixture(1)
                    tracker = main.load_json_file("party_tracker.json")
                    road = {"from": tracker["module"], "to": "Next", "stop": stop, "shown": False}
                    actions = ([{"action": "updatePartyTracker", "parameters": {"module": "Next"}}]
                               if go_on else [])
                    history = []
                    with (
                        mock.patch.object(main, "is_creation_mode_active", return_value=False),
                        mock.patch.object(main, "action_handler") as handler,
                        mock.patch.object(main.world_weaver, "finish_road_turn", return_value=stop) as finish,
                        mock.patch.object(main, "save_conversation_history", return_value=True) as save,
                        mock.patch.object(sys, "stdout", new_callable=io.StringIO) as output,
                    ):
                        handler.process_action.return_value = {
                            "status": "continue", "response_data": {"road_clock": True},
                        }
                        main.process_ai_response(
                            json.dumps({"narration": lead, "actions": actions}), tracker, {}, history,
                            road=road, ordinary_player_input="Go on." if go_on else "Look up.",
                        )
                    printed = output.getvalue()
                    self.assertNotIn(stop, printed)
                    self.assertEqual(printed.count(lead), 1)
                    save.assert_called()
                    persisted = save.call_args.args[0][-1]
                    self.assertEqual(json.loads(persisted["content"])["narration"], lead)
                    finish.assert_called_once_with(tracker, road)
                finally:
                    os.chdir(old_dir)

    def test_validator_receives_the_same_road_note(self):
        with _temporary_fixture_directory() as fixture:
            old_dir = Path.cwd()
            try:
                os.chdir(fixture)
                _write_live_note_fixture(1)
                tracker = main.load_json_file("party_tracker.json")
                area_path = Path("modules/Prompt_Assembly_Golden/areas/AREA01.json")
                area = json.loads(area_path.read_text(encoding="utf-8"))
                for room in area["locations"]:
                    room.setdefault("description", "A fixture room, not the road.")
                _write_json(area_path, area)
                for shown in (False, True):
                    note = main.world_weaver.road_note({
                        "from": tracker["module"], "to": "Next", "stop": "Rain clears at the ford.", "shown": shown,
                        "arrival": "The Mill", "sight": "A wheel is turning",
                    }, tracker)
                    with (
                        self.subTest(shown=shown),
                        mock.patch("utils.validation_routing.should_skip_llm_validation", return_value=(False, "test")),
                        mock.patch.object(main.llm, "call", return_value='{"valid":true}') as call,
                        mock.patch.object(sys, "stdout", new_callable=io.StringIO),
                    ):
                        valid, reason = main.validate_ai_response(
                            json.dumps({"narration": "You follow the stream.", "actions": []}),
                            "I follow the stream.", "Validate this turn.", [], tracker, road_note=note,
                        )
                        self.assertTrue(valid, reason)
                        self.assertEqual(call.call_count, 1)
                        self.assertIn({"role": "system", "content": note}, call.call_args.kwargs["messages"])
            finally:
                os.chdir(old_dir)

    def test_companion_guidance_reaches_solo_and_group_narrators(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                messages = _run_narrator_case(
                    party_size, "ordinary", use_production_prompt=True,
                )["messages"]
                (prompt,) = (m["content"] for m in messages
                             if m["role"] == "system" and "@PARTY_HANDLING={" in m["content"])
                rules = prompt.split("@PARTY_HANDLING={\n", 1)[1].split("\n}", 1)[0]
                self.assertIn("speak or act on their own", rules)
                self.assertIn("act, speak, are spoken to, or matter to this moment", rules)
                self.assertIn("usually no more than one per reply", rules)
                self.assertIn("Mention a captive's bonds only when they change", rules)

    def test_live_dm_note_goldens(self):
        fixture = REPO_ROOT / "scripts/fixtures/prompt_assembly_goldens.json"
        expected = json.loads(fixture.read_text(encoding="utf-8"))["live_dm_notes"]
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                note = _run_live_note_case(party_size, self)
                self.assertIn("Place: Quiet Gallery in Fixture Harbor.", note)
                self.assertIn("Doors: Copper Door.", note)
                self.assertIn(
                    "Exits: Blue Room [LOC02] (there: Fifth Visitor, Merchant Vera, Jeb, Enid); "
                    "Chart Room [LOC03]; Salt Landing [LOC04] (there: Ferryman); "
                    "Unmapped Stair (unexplored).",
                    note,
                )
                self.assertIn("Established hubs: Lantern House (inn, party).", note)
                self.assertIn("Farther visited places: Watch House [LOC05].", note)
                self.assertIn("go there in one move and account for the whole route", note)
                self.assertIn("in the same reply, or say what prevents it", note)
                self.assertNotIn("MISSING_EXIT", note)
                for name in ("Father Aldric", "Masked Agent", "Nella", "Rust Monster",
                             "Unvisited Loft", "Offstage Sentry"):
                    self.assertNotIn(name, note)
                self.assertIn("only on arrival; the party does not know them before then", note)
                self.assertEqual(
                    note.encode("utf-8"),
                    "\n".join(expected[f"{party_size}pc"]).encode("utf-8"),
                )

    def test_eight_router_bound_goldens(self):
        actual = {}
        narrator_cases = {}
        for party_size in (1, 4):
            for kind in ("ordinary", "retry", "location_transition"):
                case_name = "narrator_%dpc_%s" % (party_size, kind)
                with self.subTest(case=case_name):
                    scenario = _run_narrator_case(party_size, kind)
                    narrator_cases[case_name] = scenario
                    actual[case_name] = _golden_for(scenario["messages"])

        combat_cases = {}
        for party_size in (1, 4):
            case_name = "combat_main_%dpc_normal" % party_size
            with self.subTest(case=case_name):
                scenario = _run_combat_case(party_size)
                combat_cases[case_name] = scenario
                actual[case_name] = _golden_for(scenario["messages"])

        fixture_path = (
            REPO_ROOT / "scripts" / "fixtures" / "prompt_assembly_goldens.json"
        )
        expected = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertEqual(expected["schema_version"], 1)
        self.assertEqual(expected["baseline_sha"], "353b7e19")
        self.assertEqual(
            expected["message_fields"],
            ["role", "keys", "content_utf8_bytes", "content_sha256"],
        )
        self.assertEqual(set(expected["cases"]), set(actual))

        for case_name, actual_golden in actual.items():
            with self.subTest(golden=case_name):
                self.assertEqual(expected["cases"][case_name], actual_golden)

        for case_name, scenario in narrator_cases.items():
            messages = scenario["messages"]
            rebuilt = scenario["rebuilt_history"]
            ordered = scenario["ordered_history"]
            system_prompt = scenario["system_prompt"]
            outgoing_text = "\n".join(
                message.get("content", "")
                for message in messages
                if isinstance(message.get("content", ""), str)
            )
            history_text = "\n".join(
                message.get("content", "")
                for message in rebuilt
                if isinstance(message.get("content", ""), str)
            )
            ordered_text = "\n".join(
                message.get("content", "")
                for message in ordered
                if isinstance(message.get("content", ""), str)
            )
            canonical_in_order = [
                message
                for message in ordered
                if message.get("role") == "system"
                and message.get("content", "").startswith(system_prompt)
            ]
            canonical_outbound = [
                message
                for message in messages
                if message.get("role") == "system"
                and message.get("content", "").startswith(system_prompt)
            ]
            self.assertEqual(len(canonical_in_order), 2, case_name)
            self.assertEqual(len(canonical_outbound), 1, case_name)
            self.assertIn("LEGACY_MAIN_PROMPT_VARIANT", ordered_text, case_name)
            self.assertNotIn("LEGACY_MAIN_PROMPT_VARIANT", outgoing_text, case_name)
            self.assertIn("=== ADVENTURE PLOT STATUS ===", history_text, case_name)
            self.assertNotIn("=== ADVENTURE PLOT STATUS ===", outgoing_text, case_name)
            self.assertIn("=== ADVENTURE PLOT STATUS (NARRATOR COMPACT) ===", outgoing_text, case_name)
            self.assertIn("[COMPLETED]: 1 prior plot beat(s) recorded.", outgoing_text, case_name)
            self.assertIn("ACTIVE_PRESSURE", outgoing_text, case_name)
            self.assertIn("UPCOMING_LEAD", outgoing_text, case_name)
            self.assertNotIn("COMPLETED_PRIVATE_DETAILS", outgoing_text, case_name)
            self.assertIn("=== COMPLETE MODULE WORLD ATLAS ===", history_text, case_name)
            self.assertEqual(
                history_text.count("=== COMPLETE MODULE WORLD ATLAS ==="),
                1,
                case_name,
            )
            self.assertNotIn("=== COMPLETE MODULE WORLD ATLAS ===", outgoing_text, case_name)
            self.assertIn("HISTORICAL_LOCATION_SUMMARY", history_text, case_name)
            past_records = [
                message
                for message in messages
                if message.get("content", "").startswith("=== PAST RECORD")
            ]
            self.assertEqual(len(past_records), 1, case_name)
            self.assertEqual(past_records[0]["role"], "system", case_name)
            self.assertIn("HISTORICAL_LOCATION_SUMMARY", past_records[0]["content"], case_name)
            self.assertEqual(outgoing_text.count("HISTORICAL_LOCATION_SUMMARY"), 1, case_name)
            self.assertIn("CHRONICLE_OLDER", outgoing_text, case_name)
            self.assertIn("CHRONICLE_NEWER", outgoing_text, case_name)
            self.assertEqual(outgoing_text.count("CHRONICLE_OLDER"), 1, case_name)
            self.assertEqual(outgoing_text.count("CHRONICLE_NEWER"), 1, case_name)
            self.assertNotIn("CURRENT_MODULE_CHRONICLE", outgoing_text, case_name)
            self.assertLess(
                outgoing_text.index("CHRONICLE_OLDER"),
                outgoing_text.index("CHRONICLE_NEWER"),
                case_name,
            )
            self.assertTrue(
                any("active_pc" in message for message in ordered), case_name
            )
            self.assertTrue(
                all("active_pc" not in message for message in messages), case_name
            )
            self.assertIn("cafe\u00e9", outgoing_text, case_name)
            self.assertEqual(scenario["resolved_ids_calls"], [True], case_name)
            self.assertEqual(
                scenario["milestone_calls"],
                [scenario["resolved_entity_ids"]],
                case_name,
            )

            if "retry" in case_name:
                initial_messages = scenario["initial_messages"]
                initial_text = "\n".join(
                    message.get("content", "") for message in initial_messages
                )
                self.assertIn("MILESTONE_FIXTURE_EVENT", initial_text, case_name)
                self.assertNotIn("MILESTONE_FIXTURE_EVENT", outgoing_text, case_name)
                self.assertEqual(
                    messages[-1],
                    {
                        "role": "user",
                        "content": "RETRY_CORRECTION_FIXTURE",
                    },
                    case_name,
                )
                self.assertEqual(scenario["router_call_count"], 2, case_name)
            else:
                self.assertIn("MILESTONE_FIXTURE_EVENT", outgoing_text, case_name)
                self.assertEqual(scenario["router_call_count"], 1, case_name)

            if scenario["location_transition"]:
                self.assertIn(
                    "Location transition: LOC01 to LOC02", outgoing_text, case_name
                )
                current_location_messages = [
                    message
                    for message in messages
                    if message.get("role") == "system"
                    and message.get("content", "").startswith("Current Location:")
                ]
                self.assertEqual(len(current_location_messages), 1, case_name)
                self.assertIn("LOC02", current_location_messages[0]["content"], case_name)
                self.assertIn("Blue Room", current_location_messages[0]["content"], case_name)

        for case_name, scenario in combat_cases.items():
            messages = scenario["messages"]
            self.assertEqual(scenario["task"], "combat_main", case_name)
            self.assertTrue(scenario["result"].valid_response, case_name)
            self.assertEqual(messages, scenario["projected_history"], case_name)
            self.assertNotIn(scenario["hidden_directive"], [
                message.get("content") for message in messages
            ], case_name)
            self.assertTrue(
                all(
                    "turn_id" not in message
                    and COMBAT_TURN_COMMIT_MANIFEST_KEY not in message
                    and COMBAT_ALLY_DIRECTIVE_HISTORY_KEY not in message
                    and "active_pc" not in message
                    and "_debug_private" not in message
                    for message in messages
                ),
                case_name,
            )


class PromptAssemblyMetricsTests(unittest.TestCase):
    """Check named partitions at the same eight fake-router boundaries."""

    def test_named_bytes_and_goldens_with_metrics_enabled(self):
        from core.ai import prompt_block_metrics

        fixture = json.loads(
            (REPO_ROOT / "scripts" / "fixtures" / "prompt_assembly_goldens.json")
            .read_text(encoding="utf-8")
        )
        for key, golden in fixture["cases"].items():
            with self.subTest(case=key):
                party_size = 1 if "_1pc_" in key else 4
                combat = key.startswith("combat_main_")
                kind = key.split("_", 2)[-1]

                def run():
                    if combat:
                        return _run_combat_case(party_size)["messages"]
                    return _run_narrator_case(party_size, kind)["messages"]

                with (
                    mock.patch.object(prompt_block_metrics, "_metrics_enabled", return_value=False),
                    mock.patch.object(prompt_block_metrics, "_emit_metrics") as disabled,
                ):
                    without_metrics = run()
                disabled.assert_not_called()
                with (
                    mock.patch.object(prompt_block_metrics, "_metrics_enabled", return_value=True),
                    mock.patch.object(prompt_block_metrics, "_emit_metrics") as enabled,
                ):
                    messages = run()

                self.assertEqual(messages, without_metrics)
                self.assertEqual(_golden_for(messages), golden)
                byte_events = [
                    call.args[0] for call in enabled.call_args_list
                    if call.args[0]["event"] == "narrator_prompt_bytes"
                ]
                self.assertEqual(len(byte_events), 2 if kind == "retry" else 1)
                event = byte_events[-1]
                total = sum(row[2] for row in golden["messages"])
                self.assertEqual(event["total_content_utf8_bytes"], total)
                if combat:
                    expected = [("combat_prompt", total)]
                else:
                    expected = [("canonical_system_prompt", 39)]
                    if kind != "retry":
                        expected.append(("milestones", 53))
                    expected.extend([
                        ("world_state", 87),
                        ("campaign_chronicles", 156),
                        ("plot_status", 592),
                        ("current_location", 359 if kind == "location_transition" else 356),
                        ("character_sheets", 638 if party_size == 1 else 2548),
                        ("derived_location_history", PAST_RECORD_BYTES),
                        ("story_moment_instruction", 1622),
                        ("retained_turns", (30 if party_size == 1 else 244)
                         + (35 if kind == "location_transition" else 0)),
                        ("dm_note_and_player_input", 49),
                    ])
                    if kind == "retry":
                        expected.append(("retry_correction", 24))
                    expected.append(("full_world_atlas", 0))

                blocks = event["named_blocks"]
                self.assertEqual(
                    [(block["name"], block["content_utf8_bytes"]) for block in blocks],
                    expected,
                )
                self.assertEqual(sum(block["content_utf8_bytes"] for block in blocks), total)

    def test_raising_metrics_sink_does_not_change_router_messages(self):
        from core.ai import prompt_block_metrics

        for run in (_run_narrator_case, _run_combat_case):
            with self.subTest(boundary=run.__name__):
                args = (1, "retry") if run is _run_narrator_case else (1,)
                baseline = run(*args)["messages"]
                with (
                    mock.patch.object(prompt_block_metrics, "_metrics_enabled", return_value=True),
                    mock.patch.object(
                        prompt_block_metrics, "_emit_metrics",
                        side_effect=RuntimeError("fixture sink failed"),
                    ) as sink,
                ):
                    self.assertEqual(run(*args)["messages"], baseline)
                sink.assert_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
