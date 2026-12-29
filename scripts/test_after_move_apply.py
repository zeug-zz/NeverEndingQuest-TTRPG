# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free coverage for publishing computed travel results."""

import copy
import json
import subprocess
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from types import ModuleType
from unittest import mock

import config_template

_previous_config = sys.modules.get("config")
sys.modules["config"] = config_template
try:
    from scripts.test_after_move import WAIT, _Model, _history, _scene, after_move, main
    from scripts.test_departure_after_move import (
        AREA, HISTORY, TRACKER, _arrive, _move, _read, _room, _snapshots, _write, location_manager,
    )
    from scripts.test_housekeeping_side_by_side import _game, _Stub
finally:
    if _previous_config is None:
        sys.modules.pop("config", None)
    else:
        sys.modules["config"] = _previous_config


def setUpModule():
    stub = mock.patch.dict(sys.modules, {"config": config_template})
    stub.start()
    unittest.addModuleCleanup(stub.stop)

JOURNAL = Path("journal.json")
LINE = {"role": "user", "content": "Dungeon Master Note: extra context. Player: I whisper, exactly.",
        "active_pc": "pc0", "metadata": {"kept": [1, " two "]}}
REPLY = {"role": "assistant", "content": "The gallery answers with an echo."}


@contextmanager
def _hold_departure(*, fail: bool = False):
    """Gate the first worker after both area calculations touched only its copy."""
    entered, release = threading.Event(), threading.Event()
    original = location_manager._finish_departure

    def finish(*args, **kwargs):
        original(*args, **kwargs)
        room = args[1] if args else kwargs["room"]
        if room["locationId"] != "A01":
            return
        entered.set()
        if not release.wait(WAIT):
            raise TimeoutError("fixture did not release departure")
        if fail:
            raise RuntimeError("fixture failed after updating its area copy")

    with mock.patch.object(location_manager, "_finish_departure", side_effect=finish):
        try:
            yield entered, release
        finally:
            release.set()
            after_move.join(WAIT)


def _depart() -> None:
    _move("A01", "A02", defer=True)
    _arrive()
    main._queue_after_move(_read(HISTORY), _read(TRACKER))


def _append(*messages: dict) -> None:
    if not main.save_conversation_history([*_read(HISTORY), *messages], compress=False):
        raise OSError("fixture history was not written")


def _files() -> tuple:
    return tuple(path.read_bytes() if path.exists() else None for path in (HISTORY, JOURNAL, AREA))


class PublishQueueTests(unittest.TestCase):
    def test_later_compute_finishes_first_but_applies_in_order_once(self):
        entered, release, later_ready = (threading.Event() for _ in range(3))
        applied = []
        owner = threading.get_ident()

        def first():
            entered.set()
            if not release.wait(WAIT):
                raise TimeoutError("first job not released")
            return lambda: applied.append((1, threading.get_ident()))

        def second():
            later_ready.set()
            return lambda: applied.append((2, threading.get_ident()))

        after_move.start(first, key=("A to B", 1))
        try:
            self.assertTrue(entered.wait(WAIT))
            after_move.start(second, key=("B to C", 1))
            self.assertTrue(later_ready.wait(WAIT))
            self.assertFalse(after_move.take_reload())
            self.assertEqual(applied, [])
        finally:
            release.set()
            after_move.join(WAIT)
        self.assertEqual(applied, [(1, owner), (2, owner)])
        self.assertTrue(after_move.take_reload())
        self.assertFalse(after_move.take_reload())
        self.assertEqual(applied, [(1, owner), (2, owner)])

    def test_expired_head_does_not_apply_or_block_next_job(self):
        entered, release = threading.Event(), threading.Event()
        applied = []

        def slow():
            entered.set()
            if not release.wait(WAIT):
                raise TimeoutError("fixture did not release expired head")
            return lambda: applied.append("expired")

        after_move.start(slow, key=("A to B", 1))
        head = after_move._jobs[-1]
        try:
            self.assertTrue(entered.wait(WAIT))
            after_move.start(lambda: lambda: applied.append("next"), key=("B to C", 1))
            self.assertTrue(after_move._jobs[-1].done.wait(WAIT))
            head.deadline = 0
            self.assertTrue(after_move.take_reload())
            self.assertEqual(applied, ["next"])
        finally:
            release.set()
            self.assertTrue(head.done.wait(WAIT))
        self.assertFalse(after_move.take_reload())
        self.assertEqual(applied, ["next"])

    def test_splice_handles_truncated_notes_and_uses_the_nearest_match(self):
        old_note = {"role": "user", "content": "Dungeon Master Note: a long note. Player: Search."}
        short_note = {"role": "user", "content": "Dungeon Master Note: date. Player: Search."}
        original = [old_note, REPLY]
        summary = {"role": "assistant", "content": "Summary."}
        current = [short_note, REPLY, LINE]
        self.assertEqual(after_move.splice_history(current, original, [summary]), [summary, LINE])
        missing = [short_note, LINE]
        self.assertIs(after_move.splice_history(missing, original, [summary]), missing)
        repeated = [short_note, REPLY, LINE, short_note, REPLY]
        before = [LINE, LINE, LINE, *original]
        self.assertEqual(after_move.splice_history(repeated, before, [LINE, LINE, LINE, summary]),
                         [short_note, REPLY, LINE, summary])
        self.assertEqual(current, [short_note, REPLY, LINE])

    def test_external_barrier_cannot_apply_during_an_active_turn(self):
        active, open_input, barrier_done = (threading.Event() for _ in range(3))
        applied = []

        @after_move.gameplay
        def play():
            after_move.start(lambda: lambda: applied.append("published"))
            if not after_move._jobs[-1].done.wait(WAIT):
                raise TimeoutError("fixture result is not ready")
            active.set()
            if not open_input.wait(WAIT):
                raise TimeoutError("fixture did not end turn")
            with after_move.input_pause():
                if not barrier_done.wait(WAIT):
                    raise TimeoutError("fixture barrier did not publish")

        def barrier():
            after_move.join(WAIT)
            barrier_done.set()

        game = threading.Thread(target=play, daemon=True)
        external = threading.Thread(target=barrier, daemon=True)
        game.start()
        try:
            self.assertTrue(active.wait(WAIT))
            external.start()
            external.join(0.1)
            self.assertTrue(external.is_alive())
            self.assertEqual(applied, [])
        finally:
            open_input.set()
            game.join(WAIT)
            if external.ident is not None:
                external.join(WAIT)
        self.assertTrue(barrier_done.is_set())
        self.assertEqual(applied, ["published"])
        self.assertTrue(after_move.take_reload())

    def test_pending_ordinal_tracks_removal_of_an_older_identical_transition(self):
        marker = "Location transition: A to B"
        old = {"role": "user", "content": marker}
        recent = old.copy()
        release = threading.Event()

        def compute():
            if not release.wait(WAIT):
                raise TimeoutError("fixture did not release newer job")

        after_move.start(compute, key=(marker, 2))
        try:
            self.assertIsNone(after_move.pending_rekeys([old, recent], [old]))
            rekeys = after_move.pending_rekeys([old, recent], [recent])
            self.assertEqual(rekeys, {(marker, 2): (marker, 1)})
            after_move.rekey_pending(rekeys)
            self.assertTrue(after_move.pending((marker, 1)))
            self.assertFalse(after_move.pending((marker, 2)))
        finally:
            release.set()
            after_move.join(WAIT)


class TravelPublicationTests(unittest.TestCase):
    def test_rest_checkpoint_leaves_departure_for_the_move_job(self):
        from core.ai import cumulative_summary

        for party_size in (1, 4):
            with self.subTest(pcs=party_size), _game(_Stub(), party_size), mock.patch.object(
                cumulative_summary, "generate_enhanced_summary_from_messages", return_value="Rest page"
            ):
                _move("A01", "A02", defer=True)
                history = [{"role": "user", "content": "[fixture turn]"},
                           {"role": "assistant", "content": "[fixture reply]"}]
                try:
                    self.assertEqual(cumulative_summary.maybe_create_long_rest_journal_checkpoint(
                        history, _read(TRACKER)
                    ), "queued")
                    self.assertTrue(after_move.deferred())
                    _arrive()
                    main._queue_after_move(_read(HISTORY), _read(TRACKER))
                    self.assertFalse(after_move.deferred())
                finally:
                    after_move.join(WAIT)
                self.assertTrue(after_move.take_reload())
                self.assertEqual(
                    [entry["checkpoint"]["kind"] for entry in _read(JOURNAL)["entries"]],
                    ["long_rest", "transition"],
                )
                self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
                self.assertEqual(_snapshots(), [])

    def test_summarized_latest_transition_does_not_queue_older_visits(self):
        with _scene(1) as history:
            history[2:2] = [
                {"role": "assistant", "content": "Nobody summarized this earlier visit."},
                {"role": "user", "content": "Location transition: Camp (A00) to Old Hall (A01)"},
            ]
            history.insert(-2, {"role": "assistant", "content": "=== LOCATION SUMMARY ===\nOld Hall."})
            with mock.patch.object(after_move, "start") as start, \
                    mock.patch.object(main, "IncrementalLocationCompressor") as compressor:
                compressor.return_value.should_compress.return_value = False
                main._queue_after_move(history, _read(TRACKER))
            start.assert_not_called()
            compressor.return_value.should_compress.assert_called_once_with(history)
            self.assertEqual(_read(HISTORY), history)

    def test_journal_and_history_use_separate_message_inputs(self):
        owner = main.prefetch_transition_summaries.__globals__
        visit = mock.Mock(wraps=owner["generate_location_summary"])
        page = mock.Mock(wraps=owner["_write_diary_page"])
        note = {"role": "user", "content": "Error Note: Player: The wall had a concealed latch."}
        typed = {"role": "user", "content": "Dungeon Master Note: Hidden facts. Player: I look for hinges."}
        with _game(_Stub(), 1), mock.patch.dict(
            owner, {"generate_location_summary": visit, "_write_diary_page": page}
        ):
            history = _read(HISTORY)
            history[2:2] = [{"role": "system", "content": "Scene context."}, note, typed]
            _write(HISTORY, history)
            _arrive()
            main._queue_after_move(_read(HISTORY), _read(TRACKER))
            after_move.join(WAIT)
            # History is chronicled; the journal reads its own diary-page input.
            inputs = [call.args[1] for call in visit.call_args_list + page.call_args_list]
            self.assertEqual(len(inputs), 2)
            self.assertEqual(sum(note in messages for messages in inputs), 1)
            summary = _read(JOURNAL)["entries"][0]["summary"]
            self.assertNotIn("The wall had a concealed latch.", summary)
            self.assertIn("I look for hinges.", summary)
            after_move.take_reload()

    def test_typed_during_compute_is_byte_equivalent_to_typed_after_apply(self):
        for party_size in (1, 4):
            scenarios = []
            for during in (True, False):
                with self.subTest(party_size=party_size, during=during), _game(_Stub(), party_size), \
                        _hold_departure() as (entered, release):
                    _depart()
                    self.assertTrue(entered.wait(WAIT))
                    before = _files()
                    self.assertFalse(after_move.take_reload())
                    self.assertEqual(_files(), before)
                    self.assertEqual(len(_snapshots()), 1)
                    if during:
                        _append(LINE, REPLY)
                        self.assertEqual(_read(HISTORY)[-2:], [LINE, REPLY])
                    release.set()
                    self.assertTrue(after_move._jobs[-1].done.wait(WAIT))
                    self.assertTrue(after_move.take_reload())
                    if not during:
                        _append(LINE, REPLY)
                    self.assertEqual(_read(HISTORY)[-2:], [LINE, REPLY])
                    self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
                    self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
                    self.assertEqual(_snapshots(), [])
                    scenarios.append(_files())
                    self.assertFalse(after_move.take_reload())
                    self.assertEqual(_files(), scenarios[-1])
            self.assertEqual(*scenarios)

    def test_second_move_has_its_own_job_and_duplicate_prompts_do_not_queue(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _game(_Stub(), party_size), \
                    _hold_departure() as (entered, release):
                area = _read(AREA)
                area["locations"].append(_room("A03", "Bridge"))
                _write(AREA, area)
                _depart()
                self.assertTrue(entered.wait(WAIT))
                first = after_move._jobs[-1]
                _append(LINE, REPLY)
                main._queue_after_move(_read(HISTORY), _read(TRACKER))
                self.assertEqual(list(after_move._jobs), [first])
                _move("A02", "A03", defer=True)
                second_marker = {"role": "user", "content": "Location transition: Quiet Gallery (A02) to Bridge (A03)"}
                _append(second_marker, {"role": "assistant", "content": "You cross the bridge."})
                main._queue_after_move(_read(HISTORY), _read(TRACKER))
                second = after_move._jobs[-1]
                self.assertIsNot(second, first)
                self.assertTrue(second.done.wait(WAIT))
                self.assertFalse(after_move.take_reload())
                self.assertFalse(JOURNAL.exists())
                release.set()
                after_move.join(WAIT)
                self.assertEqual([entry["location"] for entry in _read(JOURNAL)["entries"]],
                                 ["Old Hall", "Quiet Gallery"])
                self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
                self.assertEqual(_read(AREA)["locations"][1]["monsters"], [])
                self.assertEqual(sum("=== LOCATION SUMMARY ===" in msg["content"] for msg in _read(HISTORY)), 2)
                self.assertEqual(_snapshots(), [])
                after_move.take_reload()

    def test_combat_end_preserves_new_messages_and_world_state(self):
        from core.combat.commands import _handle_end_combat_command
        from utils.combat_summary_history import build_historical_combat_summary_message

        def model(**kwargs):
            if kwargs.get("json_contract"):
                room = json.loads(kwargs["messages"][0]["content"].split("Current Location JSON:")[1]
                                  .split("IMPORTANT: Use encounterId")[0])
                return json.dumps(dict(room, monsters=[{
                    "name": "Old Hall Rat", "quantity": {"min": 1, "max": 1},
                }]))
            return _Stub()(**kwargs)

        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _game(model, party_size), \
                    _hold_departure() as (entered, release):
                _depart()
                self.assertTrue(entered.wait(WAIT))
                tracker = _read(TRACKER)
                tracker["worldConditions"]["activeCombatEncounter"] = "A02-Fight"
                _write(TRACKER, tracker)
                area = _read(AREA)
                area["areaName"] = "Fight changed a top-level field"
                area["locations"][1]["monsters"] = []
                area["locations"][1]["description"] = "The fight broke the wall."
                _write(AREA, area)
                combat_history = [copy.deepcopy(LINE)]
                io = mock.Mock(
                    summarize_dialogue=lambda *_: "Combat Summary: The gallery rat died.",
                    save_json=lambda path, data: _write(Path(path), data),
                )
                summary, _ = _handle_end_combat_command(
                    "A02-Fight", {}, tracker, combat_history, area["locations"][1], "pc.json", io,
                )
                combat_record = {"role": "user", "content": build_historical_combat_summary_message(summary)}
                _append(LINE, combat_record, REPLY)
                self.assertTrue(after_move.running())
                self.assertEqual(_read(TRACKER)["worldConditions"]["activeCombatEncounter"], "")
                release.set()
                after_move.join(WAIT)
                result = _read(AREA)
                self.assertEqual(result["locations"][0]["monsters"], [])
                self.assertEqual(result["locations"][1], area["locations"][1])
                self.assertEqual(result["areaName"], area["areaName"])
                self.assertEqual(_read(HISTORY)[-3:], [LINE, combat_record, REPLY])
                after_move.take_reload()

    def test_room_changed_since_baseline_or_occupied_is_not_rewritten(self):
        for reason in ("changed", "occupied"):
            with self.subTest(reason), _game(_Stub(), 1), _hold_departure() as (entered, release):
                _depart()
                self.assertTrue(entered.wait(WAIT))
                if reason == "changed":
                    area = _read(AREA)
                    area["locations"][0].update(monsters=[], description="Changed after departure.")
                    _write(AREA, area)
                else:
                    tracker = _read(TRACKER)
                    tracker["worldConditions"].update(currentLocation="Old Hall", currentLocationId="A01")
                    _write(TRACKER, tracker)
                before = AREA.read_bytes()
                release.set()
                after_move.join(WAIT)
                self.assertEqual(AREA.read_bytes(), before)
                self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
                after_move.take_reload()

    def test_failure_after_private_area_write_keeps_snapshot_and_applies_nothing(self):
        with _game(_Stub(), 4), _hold_departure(fail=True) as (entered, release):
            _depart()
            self.assertTrue(entered.wait(WAIT))
            before = _files()
            _append(LINE, REPLY)
            release.set()
            after_move.join(WAIT)
            self.assertFalse(after_move.take_reload())
            self.assertEqual(_files()[1:], before[1:])
            self.assertEqual(_read(HISTORY)[-2:], [LINE, REPLY])
            self.assertEqual(len(_snapshots()), 1)

    def test_a_stale_visit_edit_is_skipped_then_recomputed(self):
        with _game(_Stub(), 1), _hold_departure() as (entered, release):
            _depart()
            self.assertTrue(entered.wait(WAIT))
            changed = _read(HISTORY)
            changed[1]["content"] = "Dust and ash cover the old hall, not just dust."
            _write(HISTORY, changed)
            release.set()
            after_move.join(WAIT)
            self.assertEqual(_read(HISTORY), changed)
            self.assertFalse(JOURNAL.exists())
            self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
            self.assertEqual(_snapshots(), [])
            after_move.take_reload()
            main._queue_after_move(changed, _read(TRACKER))
            after_move.join(WAIT)
            self.assertTrue(any("=== LOCATION SUMMARY ===" in msg["content"] for msg in _read(HISTORY)))
            self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
            after_move.take_reload()

    def test_chunk_trigger_counts_once_and_keeps_chronicle_and_new_location(self):
        import model_config
        from core.ai import chunked_compression_integration as integration

        owner = main.prefetch_transition_summaries.__globals__
        visit = mock.Mock(wraps=owner["generate_location_summary"])
        page = mock.Mock(wraps=owner["_write_diary_page"])
        journal = mock.Mock(wraps=owner["generate_enhanced_adventure_summary"])
        with _game(_Stub(), 4), _hold_departure() as (entered, release), \
                mock.patch.dict(owner, {"generate_location_summary": visit, "_write_diary_page": page, "generate_enhanced_adventure_summary": journal}), \
                mock.patch.object(model_config, "COMPRESSION_ENABLED", False), \
                mock.patch.object(integration, "CREATE_BACKUPS", True), \
                mock.patch.object(integration, "_compression_blocked", False):
            history = _read(HISTORY)
            previous = []
            for number in range(integration.COMPRESSION_TRIGGER - 1):
                previous.extend([
                    {"role": "assistant", "content": f"=== LOCATION SUMMARY ===\n\nRoom {number}: quiet."},
                    {"role": "user", "content": f"Location transition: Room {number} to next room"},
                ])
            _write(HISTORY, [history[0], *previous, *history[1:]])
            _depart()
            self.assertTrue(entered.wait(WAIT))
            _append(LINE, REPLY)
            before_apply = _read(HISTORY)
            backup = Path(f"conversation_history_backup_{HISTORY.stat().st_mtime}.json")
            self.assertFalse(backup.exists())
            release.set()
            after_move.join(WAIT)
            # One base call for each independent summary, not another pair
            # after the chunk triggers: a history chronicle and a journal page.
            self.assertEqual(visit.call_count, 1)
            self.assertEqual(page.call_count, 1)
            journal.assert_called_once()
            self.assertEqual(_read(backup), before_apply)
            history = _read(HISTORY)
            self.assertTrue(any("[AI-Generated Chronicle Summary]" in msg["content"] for msg in history))
            self.assertTrue(any("=== LOCATION SUMMARY ===" in msg["content"] and "Old Hall:" in msg["content"]
                                for msg in history))
            self.assertEqual(history[-2:], [LINE, REPLY])
            self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
            self.assertFalse(list(Path(".").glob("conversation_history_chunked_*.json")))
            self.assertFalse(list(Path("tmp").glob("after_move_*")))
            after_move.take_reload()


@contextmanager
def _return_scene(party_size, *held_rooms):
    web = ModuleType("web.web_interface")
    web.socketio = None
    gates = {room: (threading.Event(), threading.Event()) for room in held_rooms}
    finish = location_manager._finish_departure

    def gated_finish(*args, **kwargs):
        finish(*args, **kwargs)
        room = args[1]["locationId"]
        if room in gates and after_move.in_job():
            entered, release = gates.pop(room)
            entered.set()
            if not release.wait(WAIT):
                raise TimeoutError(f"fixture did not release {room}")

    original_gates = dict(gates)
    with _game(_Stub(), party_size), mock.patch.dict(sys.modules, {
        "web.web_interface": web, "main": main, "core.managers.location_manager": location_manager,
    }), mock.patch.object(import_module("core.managers"), "location_manager", location_manager, create=True), \
            mock.patch.object(main, "location_graph", None), \
            mock.patch.object(import_module("utils.location_path_finder"), "write_debug"), \
            mock.patch.object(location_manager, "_finish_departure", side_effect=gated_finish):
        handler = import_module("core.ai.action_handler")
        area = _read(AREA)
        area["locations"].append(_room("A03", "Bridge"))
        for room, neighbors in zip(area["locations"], (["A02"], ["A01", "A03"], ["A02"])):
            room.update(connectivity=neighbors, areaConnectivity=[], areaConnectivityId=[], doors=[])
        _write(AREA, area)
        try:
            # Prompt-fixture imports can leave two instances of the RoomRef class.
            with mock.patch.object(handler, "RoomRef", location_manager.RoomRef):
                yield handler, original_gates
        finally:
            for _, release in original_gates.values():
                release.set()
            after_move.join(WAIT)
            after_move.take_reload()


class ReturnTravelTests(unittest.TestCase):
    def _travel(self, handler, live, destination, *, queue=True):
        result = handler.process_action(
            {"action": "transitionLocation", "parameters": {"newLocation": destination}},
            _read(TRACKER), {}, live,
        )
        self.assertNotEqual(result["status"], "error", result)
        self.assertEqual(_read(TRACKER)["worldConditions"]["currentLocationId"], destination)
        live.append({"role": "assistant", "content": f"You arrive at {destination}."})
        if queue:
            main._queue_after_move(live, _read(TRACKER))

    def _return(self, handler, live, destination, release, *, release_on_failure=None):
        waiting = threading.Event()
        join = after_move.join

        def observe(*args, **kwargs):
            waiting.set()
            return join(*args, **kwargs)

        origin = _read(TRACKER)["worldConditions"]["currentLocationId"]
        with ThreadPoolExecutor(max_workers=1) as pool, mock.patch.object(after_move, "join", side_effect=observe):
            result = pool.submit(self._travel, handler, live, destination)
            try:
                self.assertTrue(waiting.wait(1), "returned without joining the pending departure")
                self.assertFalse(result.done())
                self.assertEqual(_read(TRACKER)["worldConditions"]["currentLocationId"], origin)
            finally:
                release.set()
            try:
                result.result(2)
            finally:
                if not result.done() and release_on_failure is not None:
                    release_on_failure.set()

    def test_return_applies_a_departure_that_is_still_deferred(self):
        with _return_scene(1) as (handler, _):
            live = _read(HISTORY)
            self._travel(handler, live, "A02", queue=False)
            self.assertTrue(after_move.deferred())
            self.assertTrue(_read(AREA)["locations"][0]["monsters"])
            move = location_manager.handle_location_transition

            def observe(*args, **kwargs):
                self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
                self.assertEqual(_read(TRACKER)["worldConditions"]["currentLocationId"], "A02")
                return move(*args, **kwargs)

            with mock.patch.object(location_manager, "handle_location_transition", side_effect=observe):
                self._travel(handler, live, "A01")

    def test_quick_return_applies_room_and_history_before_arrival(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _return_scene(party_size, "A01") as (handler, gates):
                live = _read(HISTORY)  # The fixture records killing the rat in A01.
                self._travel(handler, live, "A02")
                entered, release = gates["A01"]
                self.assertTrue(entered.wait(WAIT))
                self.assertTrue(_read(AREA)["locations"][0]["monsters"])
                live.extend([LINE, REPLY])  # Not saved yet: the barrier must preserve these.
                self._return(handler, live, "A01", release)
                self.assertEqual(_read(AREA)["locations"][0]["monsters"], [])
                self.assertEqual(_read(AREA)["locations"][1]["playersLastHeardHere"], REPLY["content"])
                self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
                self.assertIn(LINE, _read(HISTORY))
                newest_line = LINE | {"content": "Player: We look where the rat fell."}
                _append(newest_line)
                after_move.join(WAIT)
                contents = _read(HISTORY)
                marker = next(i for i, msg in enumerate(contents) if "Old Hall (A01) to" in msg["content"])
                self.assertIn("=== LOCATION SUMMARY ===", contents[marker - 1]["content"])
                self.assertEqual(contents[-1], newest_line)
                self.assertIn(LINE["content"].split("Player: ", 1)[1], _read(JOURNAL)["entries"][1]["summary"])

    def test_forward_move_does_not_join_a_held_job(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _return_scene(party_size, "A01") as (handler, gates):
                live = _read(HISTORY)
                self._travel(handler, live, "A02")
                entered, release = gates["A01"]
                self.assertTrue(entered.wait(WAIT))
                with ThreadPoolExecutor(max_workers=1) as pool:
                    result = pool.submit(self._travel, handler, live, "A03")
                    try:
                        result.result(2)
                        self.assertTrue(after_move.running())
                        self.assertFalse(JOURNAL.exists())
                    finally:
                        release.set()

    def test_alternating_returns_do_not_wait_for_newer_unrelated_work(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _return_scene(party_size, "A01", "A02") as (handler, gates):
                live = _read(HISTORY)
                self._travel(handler, live, "A02")
                for destination, following_line in (("A01", LINE), ("A02", LINE | {"content": "Player: Back again."})):
                    entered, release = gates[destination]
                    self.assertTrue(entered.wait(WAIT))
                    unrelated = threading.Event()

                    def other_job(gate=unrelated):
                        if not gate.wait(WAIT):
                            raise TimeoutError("fixture did not release unrelated job")

                    after_move.start(other_job)
                    unrelated_job = after_move._jobs[-1]
                    live.extend([following_line, REPLY])
                    try:
                        self._return(handler, live, destination, release, release_on_failure=unrelated)
                        self.assertFalse(unrelated_job.done.is_set(), "a return waited for a newer unrelated job")
                    finally:
                        unrelated.set()
                after_move.join(WAIT)
                self.assertEqual(_read(TRACKER)["worldConditions"]["currentLocationId"], "A02")
                self.assertEqual([room["monsters"] for room in _read(AREA)["locations"][:2]], [[], []])
                self.assertEqual(len(_read(JOURNAL)["entries"]), 3)
                self.assertEqual(_snapshots(), [])


class SaveLoadAndExitTests(unittest.TestCase):
    def test_python_shutdown_join_publishes_a_pending_job(self):
        program = """
import atexit
import threading
from core.managers import after_move

entered = threading.Event()
release = threading.Event()

def compute():
    entered.set()
    if not release.wait(5):
        raise TimeoutError("not released during shutdown")
    return lambda: print("applied during shutdown")

after_move.start(compute)
assert entered.wait(5)
# Later atexit callbacks run first, so this job cannot finish before shutdown.
atexit.register(release.set)
"""
        result = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True,
                                check=True, timeout=WAIT)
        self.assertEqual(result.stdout.strip(), "applied during shutdown")

    def test_module_change_applies_departure_and_keeps_in_memory_turn_messages(self):
        from core.managers.campaign_manager import CampaignManager

        web = ModuleType("web.web_interface")
        web.socketio = None
        with _scene(1), mock.patch.dict(sys.modules, {"web.web_interface": web, "main": main}), \
                mock.patch.object(CampaignManager, "get_accumulated_summaries_context", return_value="Campaign context."):
            handler = import_module("core.ai.action_handler")
            model = _Model(block_call=1)
            action = {"action": "updatePartyTracker", "parameters": {
                "module": "Other_Module", "currentLocationId": "B01", "currentAreaId": "OTHER01",
            }}
            with mock.patch.object(main.llm, "call", new=model):
                main._queue_after_move(_history(), _read(TRACKER))
                live = [*_history(), LINE]
                try:
                    self.assertTrue(model.blocked.wait(WAIT))
                    result = self._release_while_calling(
                        model, lambda: handler.process_action(action, _read(TRACKER), {}, live)
                    )
                    self.assertEqual(result["response_data"]["pending_archive"]["to_module"], "Other_Module")
                finally:
                    model.release.set()
                    after_move.join(WAIT)
                self.assertEqual(_read(TRACKER)["module"], "Other_Module")
                self.assertTrue(any("=== LOCATION SUMMARY ===" in msg["content"] for msg in live))
                self.assertEqual(live[-3], LINE)
                self.assertTrue(live[-2]["content"].startswith("Module transition:"))
                self.assertIn("Campaign context.", live[-1]["content"])

    def test_save_copies_applied_job_and_load_replaces_it_only_after_join(self):
        from updates.save_game_manager import SaveGameManager

        for party_size in (1, 4):
            with self.subTest(party_size=party_size), _scene(party_size):
                mgr = SaveGameManager()
                move_history = _history()
                saved_before = move_history[:-4]
                _write(HISTORY, saved_before)
                success, reason = mgr.create_save_game("before travel")
                self.assertTrue(success, reason)
                folder = Path(mgr.last_save_path).name
                _write(HISTORY, move_history)
                model = _Model(block_call=1)
                with mock.patch.object(main.llm, "call", new=model):
                    main._queue_after_move(_history(), _read(TRACKER))
                    try:
                        self.assertTrue(model.blocked.wait(WAIT))
                        _append(LINE, REPLY)
                        # Use a fresh timestamp folder to avoid fixtures saving in
                        # the same second; otherwise use the real save machinery.
                        new_save = str(Path(mgr.get_save_directory()) / "save_during_move")
                        with mock.patch.object(mgr, "_create_save_directory", return_value=new_save):
                            Path(new_save).mkdir(parents=True)
                            result = self._release_while_calling(
                                model, lambda: mgr.create_save_game("travel with input")
                            )
                        self.assertTrue(result[0], result[1])
                        self.assertEqual(_read(Path(new_save) / HISTORY)[-2:], [LINE, REPLY])
                        self.assertEqual(len(_read(Path(new_save) / JOURNAL)["entries"]), 1)
                    finally:
                        model.release.set()
                        after_move.join(WAIT)
                    after_move.take_reload()
                _write(HISTORY, move_history)
                model = _Model(block_call=1)
                with mock.patch.object(main.llm, "call", new=model), \
                        mock.patch.object(mgr, "_save_current_game_first", return_value=None):
                    main._queue_after_move(_history(), _read(TRACKER))
                    try:
                        self.assertTrue(model.blocked.wait(WAIT))
                        result = self._release_while_calling(model, lambda: mgr.restore_save_game(folder))
                        self.assertTrue(result[0], result[1])
                    finally:
                        model.release.set()
                        after_move.join(WAIT)
                    self.assertEqual(_history(), saved_before)
                    after_move.take_reload()

    def _release_while_calling(self, model, action):
        started = threading.Event()
        calls = []
        original = after_move.join

        def join(*args, **kwargs):
            started.set()
            return original(*args, **kwargs)

        def invoke():
            calls.append(action())

        caller = threading.Thread(target=invoke, daemon=True)
        with mock.patch.object(after_move, "join", side_effect=join):
            caller.start()
            try:
                self.assertTrue(started.wait(WAIT))
                caller.join(0.1)
                self.assertTrue(caller.is_alive())
                self.assertEqual(calls, [])
            finally:
                model.release.set()
                caller.join(WAIT)
        self.assertFalse(caller.is_alive())
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_quit_runs_the_apply_barrier_before_exiting(self):
        with _scene(1):
            model = _Model(block_call=1)
            seen = []
            original = after_move.join

            def quit_input(_prompt):
                self.assertTrue(model.blocked.wait(WAIT))
                return "/quit"

            def join(*args, **kwargs):
                if after_move.running():
                    seen.append((True, JOURNAL.exists()))
                    model.release.set()
                return original(*args, **kwargs)

            with mock.patch.object(main.llm, "call", new=model), \
                    mock.patch("builtins.input", side_effect=quit_input), \
                    mock.patch.object(after_move, "join", side_effect=join):
                try:
                    with self.assertRaises(SystemExit) as exit_call:
                        main.main_game_loop()
                finally:
                    model.release.set()
                    original(WAIT)
            self.assertEqual(exit_call.exception.code, 0)
            self.assertEqual(seen, [(True, False)])
            self.assertEqual(len(_read(JOURNAL)["entries"]), 1)
            self.assertTrue(any("=== LOCATION SUMMARY ===" in msg["content"] for msg in _history()))
            after_move.take_reload()


if __name__ == "__main__":
    unittest.main()
