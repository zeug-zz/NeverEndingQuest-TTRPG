# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks of the place-left cleanup behind the arrival text."""

import json
import os
import runpy
import shutil
import socket
import sys
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.test_prompt_assembly_goldens import _make_config_stub, _temporary_fixture_directory, main
import core.managers

location_manager = main.location_manager
RoomRef = location_manager.RoomRef
after_move = main.after_move
sys.modules[after_move.__name__] = after_move
core.managers.after_move = after_move

import utils.llm_router

WAIT = 10
MODULE = "Departure_Fixture"
AREA = Path("modules") / MODULE / "areas" / "CTR001.json"
HISTORY = Path("modules/conversation_history/conversation_history.json")
TRACKER = Path("party_tracker.json")


class DepartureRosterTests(unittest.TestCase):
    def test_deferred_apply_filters_against_other_rooms_in_live_area(self) -> None:
        for size in (1, 4):
            with self.subTest(size=size), _sandbox(size):
                resident = {"name": "Ranger Marcus"}
                neighbor = ["Quartermaster Brann", {"name": "Dock Worker Finn"}, "Apprentice Jeb", resident]
                baseline = _read(AREA)
                baseline["locations"][0]["npcs"] = [resident]
                baseline["locations"][1]["npcs"] = neighbor
                _write(AREA, baseline)
                updated = _read(AREA)
                updated["locations"][0]["npcs"] = [
                    resident, "Tom", {"name": "Brann"}, "Finn", "Jeb", "New Stranger",
                ]

                # An action records Tom in the destination after the rewrite was computed.
                current = _read(AREA)
                current["locations"][1]["npcs"].append({"name": "Messenger Tom"})
                _write(AREA, current)
                tracker = _read(TRACKER)
                tracker["worldConditions"]["currentLocationId"] = "A02"
                _write(TRACKER, tracker)

                location_manager._apply_departure_area(str(AREA), MODULE, "CTR001", baseline, updated)
                expected = current["locations"]
                expected[0]["npcs"] = [resident, "New Stranger"]
                self.assertEqual(_read(AREA)["locations"], expected)

    def test_deferred_apply_filters_against_the_live_travelers(self) -> None:
        for size in (1, 4):
            for store_ok in (True, False):
                with self.subTest(size=size, store_ok=store_ok), _sandbox(size):
                    baseline = _read(AREA)
                    existing = ["Sylara", {"name": "Merchant Vera"}]
                    baseline["locations"][0]["npcs"] = existing + ["Guard"]
                    _write(AREA, baseline)
                    updated = _read(AREA)
                    updated["locations"][0]["npcs"] = existing + [
                        "Scout Kira", {"name": "Thane"}, "Merchant Kael", "Vera",
                    ]
                    updated["locations"][0]["adventureSummary"] = "The party passed through."
                    tracker = _read(TRACKER)
                    tracker["worldConditions"]["currentLocationId"] = "A02"
                    tracker["partyNPCs"] = ["Kira", "Vera"]
                    _write(TRACKER, tracker)
                    _write(Path("data/runtime/scene_followers.json"), {"followers": [
                        {"source_npc_name": "Thane", "display_name": "Prisoner", "disposition": "captive"},
                        {"display_name": "Sylara", "disposition": "following"},
                    ]} if store_ok else {"followers": None})
                    location_manager._apply_departure_area(str(AREA), MODULE, "CTR001", baseline, updated)
                    expected = existing + (["Merchant Kael"] if store_ok else [])
                    self.assertEqual(_read(AREA)["locations"], [
                        dict(baseline["locations"][0], npcs=expected, adventureSummary="The party passed through."),
                        baseline["locations"][1],
                    ])


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _room(room_id: str, name: str) -> dict:
    room = json.loads(
        (ROOT / "modules/Capture_Arena/areas/CTR001_BU.json").read_text(encoding="utf-8")
    )["locations"][0]
    return dict(room, locationId=room_id, name=name, monsters=[{"name": name + " Rat"}])


@contextmanager
def _sandbox(party_size: int = 1):
    original_cwd = Path.cwd()
    with _temporary_fixture_directory() as fixture_dir:
        os.chdir(fixture_dir)
        try:
            os.makedirs("schemas")
            os.makedirs("modules/logs")
            shutil.copy(ROOT / "schemas/loca_schema.json", "schemas/loca_schema.json")
            _write(AREA, {"areaName": "Grounds", "locations": [
                _room("A01", "Old Hall"), _room("A02", "Quiet Gallery")]})
            _write(TRACKER, {
                "module": MODULE,
                "partyMembers": ["pc%d" % i for i in range(party_size)],
                "partyNPCs": [],
                "worldConditions": {
                    "year": 1492, "month": "Ches", "day": 12, "time": "09:30:00",
                    "season": "Spring", "moonPhase": "Full", "majorEventsUnderway": [],
                    "currentLocation": "Old Hall", "currentLocationId": "A01",
                    "currentArea": "Grounds", "currentAreaId": "CTR001",
                    "lastCompletedEncounter": "A01-E1",
                },
            })
            _write(HISTORY, [
                {"role": "system", "content": "system"},
                {"role": "assistant", "content": "Dust covers the old hall."},
                {"role": "user", "content": "We kill the rat."},
                {"role": "assistant", "content": "It dies."},
            ])
            with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network")), \
                    mock.patch.dict(sys.modules, {"config": _make_config_stub()}), \
                    mock.patch.object(location_manager, "get_storage_at_location", return_value=[]), \
                    mock.patch.object(location_manager, "game_event"), \
                    mock.patch("builtins.print"):
                yield
        finally:
            after_move.join(WAIT)
            os.chdir(original_cwd)


class _Model:
    """Stubbed model: empties the monster list, then summarizes the room."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.prompts: list[str] = []

    def __call__(self, **kwargs):
        if self.fail:
            raise RuntimeError("fixture model failure")
        messages = kwargs["messages"]
        self.prompts.append(json.dumps(messages))
        if kwargs["task"] == "updates":
            return "[]"
        if kwargs.get("json_contract"):
            room = json.loads(messages[0]["content"].split("Current Location JSON:")[1]
                              .split("IMPORTANT: Use encounterId")[0])
            return json.dumps(dict(room, adventureSummary="The party passed through."))
        return "The party passed through."


def _adventure_summary(command: list) -> None:
    """The adv_summary child, run in this process so its model is stubbed."""
    with mock.patch.object(sys, "argv", command[1:]):
        try:
            runpy.run_path(command[1], run_name="__main__")
        except SystemExit as e:
            if e.code:
                raise location_manager.subprocess.CalledProcessError(1, command) from e


@contextmanager
def _model(model: _Model):
    with mock.patch.object(utils.llm_router.llm, "call", new=model), \
            mock.patch.object(location_manager.reconcile_location_state.llm, "call", new=model), \
            mock.patch.object(location_manager.after_move, "run_process", new=_adventure_summary), \
            mock.patch.object(location_manager.subprocess, "run",
                              new=lambda command, **_: _adventure_summary(command)):
        yield


def _move(origin: str, destination: str, defer: bool) -> None:
    here = RoomRef(MODULE, "CTR001", origin)
    there = RoomRef(MODULE, "CTR001", destination)
    if location_manager.handle_location_transition(here, there, defer_departure=defer) is None:
        raise AssertionError("move refused")


def _arrive() -> None:
    """What the rest of the turn changes before the job runs."""
    _write(HISTORY, _read(HISTORY) + [
        {"role": "user", "content": "Location transition: Old Hall (A01) to Quiet Gallery (A02)"},
        {"role": "assistant", "content": "You arrive."},
    ])
    tracker = _read(TRACKER)
    tracker["worldConditions"].update(time="23:59:00", lastCompletedEncounter="A02-E9")
    _write(TRACKER, tracker)


def _snapshots() -> list:
    return list(Path("modules/logs").glob("departure_*"))


class DepartureTests(unittest.TestCase):
    def test_area_files_and_prompts_equal_the_synchronous_path(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                sync, later = _Model(), _Model()
                with _sandbox(party_size), _model(sync):
                    _move("A01", "A02", defer=False)
                    _arrive()
                    expected = _read(AREA)
                with _sandbox(party_size), _model(later):
                    _move("A01", "A02", defer=True)
                    self.assertEqual(later.prompts, [])
                    self.assertEqual(_read(TRACKER)["worldConditions"]["currentLocationId"], "A02")
                    _arrive()
                    after_move.start(lambda: None)
                    after_move.join(WAIT)
                    self.assertEqual(_read(AREA), expected)
                    self.assertEqual(_snapshots(), [])
                self.assertEqual(len(later.prompts), 3)
                self.assertEqual(later.prompts, sync.prompts)
                self.assertEqual(expected["locations"][0]["monsters"], [])
                self.assertEqual(expected["locations"][0]["adventureSummary"],
                                 "The party passed through.")

    def test_what_was_last_heard_there_survives_the_departure_rewrite(self):
        history = [
            {"role": "user", "content": "Location transition: Yard (A00) to Old Hall (A01)"},
            {"role": "assistant", "content": json.dumps({"narration": "A chair lies broken."})},
            {"role": "user", "content": "We go on."},
        ]
        heard = location_manager.last_heard_narration(history)
        self.assertEqual(heard, "A chair lies broken.")
        self.assertEqual(location_manager.last_heard_narration(history[:1]), "")
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _sandbox(party_size), _model(_Model()):
                location_manager.handle_location_transition(
                    RoomRef(MODULE, "CTR001", "A01"), RoomRef(MODULE, "CTR001", "A02"),
                    last_heard=heard)
                after_move.join(WAIT)
                self.assertEqual(_read(AREA)["locations"][0]["playersLastHeardHere"], heard)

    def test_a_quick_return_cleans_up_in_order(self):
        sync, later = _Model(), _Model()
        with _sandbox(), _model(sync):
            _move("A01", "A02", defer=False)
            _move("A02", "A01", defer=False)
            expected = _read(AREA)
        with _sandbox(), _model(later):
            _move("A01", "A02", defer=True)
            _move("A02", "A01", defer=True)
            after_move.start(lambda: None)
            after_move.join(WAIT)
            self.assertEqual(_read(AREA), expected)
        self.assertEqual(later.prompts, sync.prompts)

    def test_join_on_the_game_thread_runs_the_cleanup_first(self):
        with _sandbox(), _model(_Model()):
            _move("A01", "A02", defer=True)
            after_move.join(WAIT)
            self.assertFalse(after_move.deferred())
            self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])

    def test_save_from_another_thread_waits_for_the_job(self):
        model, release = _Model(), threading.Event()
        with _sandbox(), _model(model):
            _move("A01", "A02", defer=True)
            seen = []

            def save() -> None:
                after_move.join(WAIT)
                seen.append(_read(AREA)["locations"][0]["monsters"])

            saver = threading.Thread(target=save, daemon=True)
            saver.start()
            saver.join(0.2)
            self.assertTrue(saver.is_alive(), "did not wait for the held cleanup")
            def work():
                if not release.wait(WAIT):
                    raise TimeoutError("fixture did not release job")

            after_move.start(work)
            saver.join(0.2)
            self.assertTrue(saver.is_alive(), "did not wait for the job")
            release.set()
            saver.join(WAIT)
            self.assertEqual(seen, [[]])

    def test_a_failed_cleanup_keeps_its_snapshot_and_publishes_nothing(self):
        with _sandbox(), _model(_Model(fail=True)):
            before = _read(AREA)
            _move("A01", "A02", defer=True)
            ran = []
            with mock.patch.object(location_manager, "error") as logged:
                after_move.start(lambda: ran.append(True))
                after_move.join(WAIT)
            self.assertEqual(ran, [])
            self.assertIn("Reconciliation failed", str(logged.call_args_list))
            self.assertEqual(_read(AREA), before)
            self.assertEqual(len(_snapshots()), 1)

    def test_an_abandoned_job_kills_its_child(self):
        started = threading.Event()
        children = []
        popen = after_move.subprocess.Popen

        def spawn(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            started.set()
            return children[-1]

        with mock.patch.object(after_move.subprocess, "Popen", new=spawn):
            after_move.start(lambda: after_move.run_process(
                [sys.executable, "-c", "import time; time.sleep(30)"]))
            job = after_move._jobs[-1]
            self.assertTrue(started.wait(WAIT))
            after_move.join(0.1)
            self.assertIsNotNone(children[0].poll())
            self.assertTrue(job.done.wait(WAIT))


def _abandoned_move() -> None:
    """A move whose job is abandoned before the cleanup can write."""
    _move("A01", "A02", defer=True)
    with mock.patch.object(location_manager.reconcile_location_state, "run",
                           side_effect=after_move.Abandoned()):
        after_move.start(lambda: None)
        after_move.join(WAIT)


class LeftoverTests(unittest.TestCase):
    def test_replay_drops_ordinary_failure_but_keeps_a_timeout(self):
        for failure, remaining in ((RuntimeError("fixture failure"), 0), (TimeoutError("fixture timeout"), 1)):
            with self.subTest(failure=type(failure)), _sandbox(), _model(_Model()):
                _abandoned_move()
                self.assertEqual(len(_snapshots()), 1)
                before = _read(AREA)
                with mock.patch.object(location_manager, "_finish_departure", side_effect=failure):
                    location_manager.finish_leftover_departures()
                self.assertEqual(_read(AREA), before)
                self.assertEqual(len(_snapshots()), remaining)

    def test_an_abandoned_cleanup_is_finished_at_the_next_start(self):
        sync = _Model()
        with _sandbox(), _model(sync):
            _move("A01", "A02", defer=False)
            _arrive()
            expected = _read(AREA)
        later = _Model()
        with _sandbox(), _model(later):
            _abandoned_move()
            _arrive()
            self.assertEqual(len(_snapshots()), 1)
            location_manager.finish_leftover_departures()
            self.assertEqual(_read(AREA), expected)
            self.assertEqual(_snapshots(), [])
        self.assertEqual(later.prompts, sync.prompts)

    def test_unusable_leftovers_never_stop_startup(self):
        with _sandbox(), _model(_Model()):
            for name, text in (("departure_broken", "{"), ("departure_list", "[]"),
                               ("departure_bare", None)):
                folder = Path("modules/logs") / name
                folder.mkdir()
                if text is not None:
                    (folder / "finish_args.json").write_text(text, encoding="utf-8")
            location_manager.finish_leftover_departures()
            self.assertEqual(_snapshots(), [])

    def test_restore_and_reset_drop_leftovers(self):
        import updates.save_game_manager as saves
        import utils.reset_campaign as reset

        def restore() -> None:
            _write(Path("save/save_metadata.json"), {})
            saves.SaveGameManager()._execute_restore_core("save", {})

        def wipe() -> None:
            with mock.patch.object(reset, "create_backup", return_value="b"), \
                    mock.patch.object(reset, "discover_modules", return_value=[]), \
                    mock.patch.object(reset, "reset_global_state"), \
                    mock.patch.object(reset, "clear_all_files"):
                reset.perform_reset_logic()

        for replace in (restore, wipe):
            with self.subTest(replace=replace.__name__), _sandbox(), _model(_Model()):
                _abandoned_move()
                self.assertEqual(len(_snapshots()), 1)
                replace()
                self.assertEqual(_snapshots(), [])


class ReplyOrderTests(unittest.TestCase):
    def test_arrival_text_first_and_other_actions_after_the_cleanup(self):
        reply = {"narration": "You arrive.", "actions": [
            {"action": "transitionLocation", "parameters": {"newLocation": "A02"}},
            {"action": "updateTime", "parameters": {"timeEstimate": 10}},
        ]}
        for extra, ran_before_text in ((None, False), ("moveBackgroundNPC", True)):
            with self.subTest(extra=extra), _sandbox(4):
                events = []

                def act(action, *_args, **_kwargs):
                    name = action["action"]
                    events.append(name)
                    if name == "transitionLocation":
                        after_move.defer(
                            lambda: events.append("cleanup"),
                            prepare=lambda: (lambda: (lambda: events.append("cleanup"), lambda: None)),
                            room=(MODULE, "CTR001", "A01"),
                        )
                    return {"status": "continue"}

                def show(*args, **_kwargs):
                    if "You arrive." in str(args):
                        events.append("text")

                actions = reply["actions"] + ([{"action": extra, "parameters": {}}] if extra else [])
                with mock.patch.object(main.action_handler, "process_action", new=act, create=True), \
                        mock.patch.object(main, "is_creation_mode_active", return_value=False), \
                        mock.patch.object(main, "save_conversation_history"), \
                        mock.patch.object(main, "location_graph", None), \
                        mock.patch("builtins.print", new=show):
                    main.process_ai_response(
                        json.dumps(dict(reply, actions=actions)), _read(TRACKER), {}, [])
                self.assertEqual("cleanup" in events, ran_before_text, events)
                if ran_before_text:
                    self.assertLess(events.index("cleanup"), events.index(extra))
                else:
                    self.assertIn("text", events)
                    self.assertTrue(after_move.deferred())
                after_move.join(WAIT)


if __name__ == "__main__":
    unittest.main()
