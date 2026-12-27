# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free checks of the housekeeping calls: overlap and waits."""

import copy
import hashlib
import json
import threading
import time
import unittest
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from unittest import mock

from scripts.test_departure_after_move import (
    AREA, HISTORY, TRACKER, WAIT, _arrive, _move, _read, _sandbox, _write,
    _adventure_summary, after_move, location_manager, main,
)

import utils.llm_router
from utils.compression.conversation_compressor_parallel import ParallelConversationCompressor

JOURNAL = Path("journal.json")
DIARY_PAGE = "You write one page of the players' diary"  # TABLETOP MODE: the journal's one call


@contextmanager
def _model(model):
    """Stub every router the game's modules hold; imports here may differ."""
    owners = [
        utils.llm_router.llm,
        main.prefetch_transition_summaries.__globals__["llm"],
        location_manager.reconcile_location_state.llm,
        ParallelConversationCompressor.compress_section.__globals__["compress_with_ai"]
        .__globals__["llm"],
    ]
    with mock.patch.object(owners[0], "call", new=model), \
            mock.patch.object(owners[1], "call", new=model), \
            mock.patch.object(owners[2], "call", new=model), \
            mock.patch.object(owners[3], "call", new=model):
        yield


class _Stub:
    """The reply depends only on the request; records how many calls overlap."""

    def __init__(self, delay: float = 0.0, fail: str = "") -> None:
        self.delay = delay
        self.fail = fail
        self.tasks: list = []
        self.systems: list = []
        self.active = 0
        self.peak = 0
        self.lock = threading.Lock()
        self.gate = None

    def __call__(self, *args, **kwargs):
        task = kwargs.get("task", args[0] if args else None)
        messages = kwargs["messages"]
        with self.lock:
            self.tasks.append(task)
            self.systems.append(str(messages[0]["content"]))
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.gate is not None:
                self.gate.wait(WAIT)
            time.sleep(self.delay)
            system = str(messages[0]["content"])
            if self.fail and system.startswith(self.fail):
                raise RuntimeError("fixture model failure")
            if task == "updates":
                return "[]"
            if kwargs.get("json_contract"):
                room = json.loads(system.split("Current Location JSON:")[1]
                                  .split("IMPORTANT: Use encounterId")[0])
                return json.dumps(dict(room, adventureSummary="Passed."))
            return "Reply " + hashlib.md5(json.dumps(messages).encode()).hexdigest()
        finally:
            with self.lock:
                self.active -= 1


@contextmanager
def _game(stub: _Stub, party_size: int):
    with _sandbox(party_size), _model(stub), \
            mock.patch.object(location_manager.after_move, "run_process", new=_adventure_summary), \
            mock.patch.object(location_manager.subprocess, "run",
                              new=lambda command, **_: _adventure_summary(command)):
        yield


def _job_inputs():
    history = _read(HISTORY)
    return copy.deepcopy(history), _read(TRACKER)


def _start_job() -> None:
    history, tracker = _job_inputs()
    ready: dict = {}
    index, key = main._unprocessed_location_transition(history)
    after_move.start(
        partial(main._summarize_transitions, history, tracker, index, ready),
        early=partial(main._prefetch_summaries, history, tracker, ready, index),
        key=key,
    )


def _files() -> tuple:
    journal = _read(JOURNAL) if JOURNAL.exists() else None
    return _read(HISTORY), journal, _read(AREA)


class SideBySideTests(unittest.TestCase):
    def _compare(self, party_size: int, fail: str = "") -> _Stub:
        serial, later = _Stub(fail=fail), _Stub(delay=0.2, fail=fail)
        with _game(serial, party_size):
            _move("A01", "A02", defer=False)
            _arrive()
            history, tracker = _job_inputs()
            index, _ = main._unprocessed_location_transition(history)
            main._summarize_transitions(history, tracker, index, {})()
            expected = _files()
        with _game(later, party_size):
            _move("A01", "A02", defer=True)
            _arrive()
            _start_job()
            after_move.join(WAIT)
            self.assertEqual(_files(), expected)
        self.assertGreater(later.peak, 1)
        self.assertLessEqual(later.peak, after_move.MAX_SIDE_BY_SIDE)
        return later

    def test_move_writes_the_same_files_for_one_and_four_pcs(self):
        for party_size in (1, 4):
            with self.subTest(party_size=party_size):
                self._compare(party_size)

    def test_one_failed_call_applies_nothing(self):
        with _game(_Stub(fail="You write the Narrator's memory of one visit to"), 1):
            _move("A01", "A02", defer=True)
            _arrive()
            before = _files()
            _start_job()
            after_move.join(WAIT)
            self.assertEqual(_files(), before)

    def test_one_failed_diary_page_applies_nothing(self):
        # A missing journal summary fails the job, as a failed chronicle did before.
        with _game(_Stub(fail=DIARY_PAGE), 1):
            _move("A01", "A02", defer=True)
            _arrive()
            before = _files()
            _start_job()
            after_move.join(WAIT)
            self.assertEqual(_files(), before)

    def test_a_save_or_load_barrier_waits_for_the_whole_job(self):
        stub = _Stub()
        stub.gate = threading.Event()
        with _game(stub, 4):
            _move("A01", "A02", defer=True)
            _arrive()
            _start_job()
            waiter = threading.Thread(target=after_move.join, args=(WAIT,), daemon=True)
            waiter.start()
            waiter.join(0.3)
            self.assertTrue(waiter.is_alive())
            stub.gate.set()
            waiter.join(WAIT)
            self.assertFalse(waiter.is_alive())
            self.assertIn("LOCATION SUMMARY", json.dumps(_read(HISTORY)))
            self.assertTrue(JOURNAL.exists())

    def test_an_abandoned_job_writes_nothing_from_late_replies(self):
        stub = _Stub()
        stub.gate = threading.Event()
        with _game(stub, 1):
            _arrive()
            before = _read(HISTORY)
            _start_job()
            job = after_move._jobs[-1]
            after_move.join(0.2)
            stub.gate.set()
            self.assertTrue(job.done.wait(WAIT))
            self.assertEqual(_read(HISTORY), before)
            self.assertFalse(JOURNAL.exists())

    def test_missing_summaries_at_start_run_four_at_a_time_in_the_same_order(self):
        history = [{"role": "system", "content": "system"}]
        for number in range(1, 7):
            history += [
                {"role": "user", "content": "Location transition: R%d (A0%d) to R%d (A0%d)"
                 % (number - 1, number - 1, number, number)},
                {"role": "user", "content": "We look at room %d." % number},
                {"role": "assistant", "content": "Room %d." % number},
            ]
        history.append({"role": "user", "content": "Location transition: R6 (A06) to R7 (A07)"})
        results = []
        for delay, side_by_side in ((0.0, 1), (0.2, 4)):
            stub = _Stub(delay=delay)
            slots = threading.BoundedSemaphore(side_by_side)
            with _game(stub, 4), mock.patch.object(after_move, "_slots", slots):
                results.append(main.check_and_compact_missing_summaries(
                    copy.deepcopy(history), _read(TRACKER)))
            # History: one chronicle per visit. Journal: one diary page per visit.
            chronicles = [s for s in stub.systems if s.startswith("You write the Narrator's memory of one visit to")]
            pages = [s for s in stub.systems if s.startswith(DIARY_PAGE)]
            self.assertEqual(len(chronicles), 6)
            self.assertEqual(len(pages), 6)
            self.assertEqual(len(stub.tasks), 12)
            self.assertEqual(stub.peak, side_by_side)
        self.assertEqual(results[0], results[1])


class CompressorTests(unittest.TestCase):
    def test_a_line_never_calls_and_the_job_fills_the_cache(self):
        history = [
            {"role": "system", "content": "system"},
            {"role": "assistant",
             "content": "=== LOCATION SUMMARY ===\n\nHall (A01):\nThey searched the hall."},
        ]
        reply = json.dumps({"blocks": [{"text": "@C={}\n@L={1:Hall}\n\nEVT[\n1) @L1 rest.\n]"}]})
        call = mock.Mock(return_value=reply)
        with _sandbox(), _model(call):
            _write(HISTORY, history)
            line = ParallelConversationCompressor()
            line.cache_only = True
            self.assertEqual(line.process_conversation_history(str(HISTORY)), history)
            self.assertEqual(call.call_count, 0)
            copy_file = Path("conversation_copy.json")
            _write(copy_file, history)
            after_move.start(lambda: main._warm_narrative_cache(history, str(copy_file)))
            after_move.join(WAIT)
            self.assertEqual(call.call_count, 1)
            line = ParallelConversationCompressor()
            line.cache_only = True
            sent = line.process_conversation_history(str(HISTORY))
            self.assertEqual(call.call_count, 1)
            self.assertIn("@L={1:Hall}", sent[1]["content"])

    def test_a_line_leaves_the_cache_file_to_the_after_move_job(self):
        history = [
            {"role": "system", "content": "system"},
            {"role": "assistant",
             "content": "=== LOCATION SUMMARY ===\n\nHall (A01):\nThey searched the hall."},
        ]
        with _sandbox(), _model(mock.Mock(return_value="{}")):
            _write(HISTORY, history)
            line = ParallelConversationCompressor()
            line.cache_only = True
            with mock.patch.object(line, "save_cache") as save:
                line.process_conversation_history(str(HISTORY))
            save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
