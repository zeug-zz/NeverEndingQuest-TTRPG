# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: After-move workers compute; pause/barrier callers publish."""

import atexit
import functools
import glob
import shutil
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager
from typing import Any, Callable, Iterator, List, Optional

LIMIT_SECONDS = 120.0
DEPARTURE_DIR = "modules/logs"
DEPARTURE_PREFIX = "departure_"
MAX_SIDE_BY_SIDE = 4

Apply = Callable[[], None]
Compute = Callable[[], Optional[Apply]]
DepartureCompute = Callable[[], tuple[Apply, Apply]]
TransitionKey = tuple[str, int]
RoomKey = tuple[str, str, str]  # TABLETOP MODE: module, area, location


class Abandoned(BaseException):
    """Stops an abandoned job; BaseException so no fail-open handler eats it."""


class _Job:
    def __init__(
        self, key: Optional[TransitionKey], room: Optional[RoomKey], journal_key: Optional[str]
    ) -> None:
        self.lock = threading.RLock()
        self.done = threading.Event()
        self.abandoned = threading.Event()
        self.deadline = time.monotonic() + LIMIT_SECONDS
        self.key = key
        self.room = room
        self.journal_key = journal_key
        self.apply: Optional[Apply] = None


class _Deferred:
    def __init__(self, work: Apply, prepare: Callable[[], DepartureCompute], room: RoomKey) -> None:
        self.work = work
        self.prepare = prepare
        self.room = room
        self.owner = threading.current_thread()
        self.running = False
        self.taken = threading.Event()


_local = threading.local()
_slots = threading.BoundedSemaphore(MAX_SIDE_BY_SIDE)
_deferred: Optional[_Deferred] = None
_jobs: deque[_Job] = deque()
_applying_room: Optional[RoomKey] = None
_state_lock = threading.Lock()
_apply_lock = threading.RLock()
_game_owner: Optional[threading.Thread] = None
_game_paused = threading.Event()
_game_paused.set()
_reload_due = False


def in_job() -> bool:
    return getattr(_local, "job", None) is not None


def owns_game() -> bool:
    """Whether this thread is running the game loop."""
    return _game_owner is threading.current_thread()


@contextmanager
def writing() -> Iterator[None]:
    """Guard scratch/cache writes against work that has already expired."""
    job = getattr(_local, "job", None)
    if job is None:
        yield
        return
    with job.lock:
        if job.abandoned.is_set() or time.monotonic() >= job.deadline:
            raise Abandoned()
        yield


def guarded(write: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(write)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with writing():
            return write(*args, **kwargs)

    return wrapper


def run_process(command: List[str]) -> None:
    """In a job: run(check=True), killed when the job is abandoned."""
    job = _local.job
    # The lock is held so join() returns only after the child is gone.
    with writing(), subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as child:
        while True:
            try:
                out, err = child.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if job.abandoned.is_set() or time.monotonic() >= job.deadline:
                    child.kill()
                    raise Abandoned()
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, command, out, err)


@contextmanager
def model_slot() -> Iterator[None]:
    """Share the existing side-by-side model budget across queued moves."""
    job = getattr(_local, "job", None)
    slots = _slots
    if job is None:
        with slots:
            yield
        return
    while not job.abandoned.is_set():
        remaining = job.deadline - time.monotonic()
        if remaining <= 0:
            break
        if slots.acquire(timeout=min(0.2, remaining)):
            try:
                if job.abandoned.is_set():
                    raise Abandoned()
                yield
                return
            finally:
                slots.release()
    raise Abandoned()


def submit(work: Callable[[], Any]) -> "Future[Any]":
    """Run a model call beside the caller, sharing the caller's job."""
    job = getattr(_local, "job", None)
    future: "Future[Any]" = Future()

    def run() -> None:
        _local.job = job  # status drop and write refusal apply here too
        try:
            with model_slot():
                future.set_result(work())
        except BaseException as e:  # handed to the thread that waits
            future.set_exception(e)

    threading.Thread(target=run, name="after-move-call", daemon=True).start()
    return future


def _log_failure(what: str, exc: Exception) -> None:
    from utils.enhanced_logger import error

    error(
        f"FAILURE: {what} failed",
        exception=exc,
        category="conversation_management",
    )


def _run_logged(work: Apply, what: str) -> bool:
    try:
        work()
    except Exception as exc:
        _log_failure(what, exc)
        return False
    return True


def defer(work: Apply, *, prepare: Callable[[], DepartureCompute], room: RoomKey) -> None:
    """Hold direct cleanup and a factory that snapshots its worker input."""
    global _deferred
    flush()
    with _state_lock:
        _deferred = _Deferred(work, prepare, room)


def deferred() -> bool:
    with _state_lock:
        return _deferred is not None


def flush() -> None:
    """Run held work now, on the thread that deferred it."""
    global _deferred
    with _state_lock:
        held = _deferred
        if held is None or held.running or held.owner is not threading.current_thread():
            return
        held.running = True
    try:
        _run_logged(held.work, "Cleanup of the place just left")
    finally:
        with _state_lock:
            _deferred = None
            held.taken.set()


def running() -> bool:
    with _state_lock:
        return any(not job.done.is_set() and not job.abandoned.is_set() for job in _jobs)


def has_work() -> bool:
    """Whether a barrier may publish work that changes the current history."""
    with _state_lock:
        return _deferred is not None or any(job.journal_key is None for job in _jobs)


def pending(key: TransitionKey) -> bool:
    with _state_lock:
        return any(job.key == key and not job.abandoned.is_set() for job in _jobs)


def pending_room(room: RoomKey) -> bool:
    """TABLETOP MODE: whether a departure must settle before entering this room."""
    with _state_lock:
        return (
            _applying_room == room
            or (_deferred is not None and _deferred.room == room)
            or any(job.room == room and not job.abandoned.is_set() for job in _jobs)
        )


def keyed_transitions(history: list[dict]) -> Iterator[tuple[int, TransitionKey]]:
    """Give repeated, text-identical moves distinct occurrence ordinals."""
    ordinals: dict[str, int] = {}
    for index, message in enumerate(history):
        content = message.get("content", "")
        if message.get("role") != "user" or not isinstance(content, str):
            continue
        if "Location transition:" not in content:
            continue
        ordinal = ordinals[content] = ordinals.get(content, 0) + 1
        yield index, (content, ordinal)


def pending_rekeys(before: list[dict], after: list[dict]) -> Optional[dict[TransitionKey, TransitionKey]]:
    """Rebase pending ordinals, or decline an edit that would remove a pending marker."""
    with _state_lock:
        pending_keys = {job.key for job in _jobs if job.key is not None and not job.abandoned.is_set()}
    if not pending_keys:
        return {}
    new_keys = {id(after[index]): key for index, key in keyed_transitions(after)}
    rekeys = {}
    for index, key in keyed_transitions(before):
        if key not in pending_keys:
            continue
        new_key = new_keys.get(id(before[index]))
        if new_key is None:
            return None
        rekeys[key] = new_key
    return rekeys


def rekey_pending(rekeys: dict[TransitionKey, TransitionKey]) -> None:
    """Commit the ordinal changes after the matching history is saved."""
    if rekeys:
        with _state_lock:
            for job in _jobs:
                key = job.key
                if key is not None and key in rekeys:
                    job.key = rekeys[key]


def _message_key(message: dict) -> tuple:
    role, content = message.get("role"), message.get("content")
    if role == "user" and isinstance(content, str) and content.startswith("Dungeon Master Note:"):
        _, separator, text = content.partition("Player:")
        if separator:
            content = text
    return role, content


def splice_history(current: list[dict], before: list[dict], after: list[dict]) -> list[dict]:
    """Replace only the matching changed block nearest its original position."""
    prefix = 0
    limit = min(len(before), len(after))
    while prefix < limit and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while suffix < limit - prefix and before[-suffix - 1] == after[-suffix - 1]:
        suffix += 1
    block = [_message_key(msg) for msg in before[prefix:len(before) - suffix]]
    if not block:
        return current
    keys = [_message_key(msg) for msg in current]
    match = None
    for start in range(len(current) - len(block) + 1):
        if keys[start] != block[0] or keys[start:start + len(block)] != block:
            continue
        if match is None or abs(start - prefix) < abs(match - prefix):
            match = start
            if match == prefix:
                break
    if match is None:
        return current
    return [*current[:match], *after[prefix:len(after) - suffix], *current[match + len(block):]]


def _abandon(job: _Job) -> None:
    if job.abandoned.is_set():
        return
    job.abandoned.set()
    from utils.enhanced_logger import error

    error(
        "FAILURE: After-move summaries exceeded the time limit; history is "
        "left for a later turn",
        category="conversation_management",
    )


def _can_apply() -> bool:
    return _game_paused.is_set() or owns_game()


def _apply_finished(through: Optional[_Job] = None) -> None:
    """Drain the ready prefix; caller holds the application lock."""
    global _reload_due, _applying_room
    while True:
        with _state_lock:
            if not _jobs or (through is not None and through not in _jobs):
                return
            job = _jobs[0]
            if not job.done.is_set() and not job.abandoned.is_set():
                if time.monotonic() < job.deadline:
                    return
                _abandon(job)
            _jobs.popleft()
            apply = job.apply if not job.abandoned.is_set() else None
            _applying_room = job.room if apply is not None else None
        try:
            if apply is not None:
                # Even a partially failed application could have changed disk state.
                if job.journal_key is None:
                    _reload_due = True
                _run_logged(apply, "Applying after-move results")
        finally:
            with _state_lock:
                _applying_room = None
        if job is through:
            return


def apply_ready() -> None:
    """Publish completed jobs in FIFO order without waiting on workers."""
    if not _apply_lock.acquire(blocking=False):
        return
    try:
        if _can_apply():
            _apply_finished()
    finally:
        _apply_lock.release()


def _join_prefix(room: Optional[RoomKey]) -> tuple[_Job, ...]:
    """Select the FIFO prefix under the state lock; newer rooms do not block entry."""
    jobs = tuple(_jobs)
    if room is None:
        return jobs
    for index in range(len(jobs) - 1, -1, -1):
        if jobs[index].room == room and not jobs[index].abandoned.is_set():
            return jobs[:index + 1]
    return ()


def join(timeout: float = LIMIT_SECONDS, *, room: Optional[RoomKey] = None) -> None:
    """Flush then publish all work, or only through the named room's last job."""
    if in_job():
        return
    deadline = time.monotonic() + timeout
    with _state_lock:
        held = _deferred
    if held is not None and (room is None or held.room == room):
        flush()
        if held.owner is not threading.current_thread():
            held.taken.wait(max(0.0, deadline - time.monotonic()))

    # A web barrier may apply while input is open, never in the middle of a
    # game turn that could overwrite the same history or area from memory.
    while True:
        with _state_lock:
            jobs = _join_prefix(room)
        _wait_for_compute(jobs, deadline)
        remaining = max(0.0, deadline - time.monotonic())
        if not _apply_lock.acquire(timeout=remaining):
            raise TimeoutError("after-move apply is still in progress")
        try:
            if _can_apply():
                if room is None:
                    _apply_finished()
                elif jobs:
                    _apply_finished(through=jobs[-1])
            with _state_lock:
                # With no safe pause, expired jobs still need no publication.
                while _jobs and _jobs[0].abandoned.is_set():
                    _jobs.popleft()
                if not _join_prefix(room):
                    return
            if _can_apply():
                # A move was queued while this barrier waited; drain it too.
                continue
        finally:
            _apply_lock.release()
        if not _game_paused.wait(max(0.0, deadline - time.monotonic())):
            with _state_lock:
                # As with an unfinished calculation, a barrier whose budget
                # expires before safe publication leaves the snapshots for replay.
                for job in _join_prefix(room):
                    _abandon(job)
                while _jobs and _jobs[0].abandoned.is_set():
                    _jobs.popleft()
            return


def _wait_for_compute(jobs: tuple[_Job, ...], deadline: float) -> None:
    for job in jobs:
        remaining = min(deadline, job.deadline) - time.monotonic()
        if job.abandoned.is_set() or job.done.wait(max(0.0, remaining)):
            continue
        _abandon(job)
        # Let a killable child (or a scratch write already in progress) exit.
        if job.lock.acquire(timeout=max(0.0, min(1.0, deadline + 1.0 - time.monotonic()))):
            job.lock.release()


def start(
    work: Compute, early: Optional[Apply] = None, *,
    key: Optional[TransitionKey] = None, journal_key: Optional[str] = None,
) -> bool:
    """Queue compute; TABLETOP MODE: non-history jobs leave held departures alone."""
    global _deferred
    with _state_lock:
        if key is not None and any(job.key == key for job in _jobs):
            return False
        held = _deferred if journal_key is None else None
    prepare = held.prepare if held is not None else None
    try:
        departure = prepare() if prepare is not None else None
    except Exception as exc:
        _log_failure("Snapshotting the place just left", exc)
        with _state_lock:
            if held is not None:
                _deferred = None
                held.taken.set()
        return False
    job = _Job(key, held.room if held is not None else None, journal_key)

    def run() -> None:
        _local.job = job
        try:
            if early is not None:
                early()
            departure_result = departure() if departure is not None else None
            result = work()
            if result is not None and not callable(result):
                raise TypeError("After-move compute must return an apply callback")

            def apply() -> None:
                if departure_result is not None:
                    departure_result[0]()
                if result is not None:
                    result()
                if departure_result is not None:
                    departure_result[1]()

            if departure_result is not None or result is not None:
                job.apply = apply
        except Abandoned:
            _abandon(job)
        except Exception as exc:
            job.abandoned.set()
            _log_failure("Computing after-move results", exc)
        finally:
            if time.monotonic() >= job.deadline and not job.abandoned.is_set():
                _abandon(job)
            job.done.set()

    with _state_lock:
        if journal_key is not None and any(
            queued.journal_key == journal_key and not queued.abandoned.is_set() for queued in _jobs
        ):
            return False
        _jobs.append(job)
        try:
            threading.Thread(target=run, name="after-move", daemon=True).start()
        except RuntimeError:
            _jobs.pop()
            raise
        if held is not None:
            # A waiter always sees the held cleanup or the registered job.
            _deferred = None
            held.taken.set()
    return True


def departure_snapshots() -> List[str]:
    """Folders of departure cleanups that have not finished."""
    return glob.glob(f"{DEPARTURE_DIR}/{DEPARTURE_PREFIX}*")


def discard_departures() -> None:
    """Drop unfinished cleanups of a game state that is being replaced."""
    for snapshot in departure_snapshots():
        shutil.rmtree(snapshot, ignore_errors=True)


def take_reload() -> bool:
    """Publish ready work and report it once to the in-memory history owner."""
    global _reload_due
    if not _apply_lock.acquire(blocking=False):
        return False
    try:
        apply_ready()
        due, _reload_due = _reload_due, False
        return due
    finally:
        _apply_lock.release()


def gameplay(loop: Apply) -> Apply:
    """Declare the single owner of campaign mutations between input pauses."""
    @functools.wraps(loop)
    def run() -> None:
        global _game_owner
        with _apply_lock:
            _game_owner = threading.current_thread()
            _game_paused.clear()
        try:
            loop()
        finally:
            with _apply_lock:
                _game_owner = None
                _game_paused.set()
    return run


@contextmanager
def input_pause() -> Iterator[None]:
    """Allow an external join barrier to publish while the game accepts input."""
    if _game_owner is not threading.current_thread():
        yield
        return
    with _apply_lock:
        _game_paused.set()
    try:
        yield
    finally:
        with _apply_lock:
            _game_paused.clear()


atexit.register(join)
