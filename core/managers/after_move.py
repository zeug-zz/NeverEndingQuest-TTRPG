# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""After-move job: summaries finish while input is open (TABLETOP MODE).

Architecture:
- start() runs the journal and compression work of a move on one daemon
  thread, so the player can read the arrival and type.
- join() is called by everything that reads or replaces the same state: the
  next player line, save, load, reset, character-creation history swaps and
  shutdown.
- A job that outlives the time limit is abandoned. Its JSON writes and
  subprocesses run under writing(), which refuses them from then on.
- defer() holds work that must be done before start()'s work: the cleanup of
  the place just left. The same job runs it first. join() on the deferring
  thread (or flush()) runs it there and then, in the old synchronous order;
  join() on another thread waits until the job has taken it.
- Status updates from the job thread are dropped (see status_manager), so an
  open input never returns to "processing".
- submit() runs a model call beside the job, at most four at once. Workers
  only read and call; whoever waits for the result does the writing.
"""

import atexit
import functools
import glob
import shutil
import subprocess
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from typing import Any, Callable, Iterator, List, Optional

LIMIT_SECONDS = 120.0
DEPARTURE_DIR = "modules/logs"
DEPARTURE_PREFIX = "departure_"
MAX_SIDE_BY_SIDE = 4


class Abandoned(BaseException):
    """Stops an abandoned job; BaseException so no fail-open handler eats it."""


class _Job:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.done = threading.Event()
        self.abandoned = threading.Event()


class _Deferred:
    def __init__(self, work: Callable[[], None]) -> None:
        self.work = work
        self.owner = threading.current_thread()
        self.running = False
        self.taken = threading.Event()


_local = threading.local()
_slots = threading.BoundedSemaphore(MAX_SIDE_BY_SIDE)
_deferred: Optional[_Deferred] = None
_job: Optional[_Job] = None
_reload_due = False


def in_job() -> bool:
    return getattr(_local, "job", None) is not None


@contextmanager
def writing() -> Iterator[None]:
    """Hold around a state write; raises Abandoned for an abandoned job."""
    job = getattr(_local, "job", None)
    if job is None:
        yield
        return
    with job.lock:
        if job.abandoned.is_set():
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
                if job.abandoned.is_set():
                    child.kill()
                    raise Abandoned()
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, command, out, err)


def submit(work: Callable[[], Any]) -> "Future[Any]":
    """Run a model call beside the caller, sharing the caller's job."""
    job = getattr(_local, "job", None)
    future: "Future[Any]" = Future()

    def run() -> None:
        _local.job = job  # status drop and write refusal apply here too
        with _slots:
            try:
                if job is not None and job.abandoned.is_set():
                    raise Abandoned()
                future.set_result(work())
            except BaseException as e:  # handed to the thread that waits
                future.set_exception(e)

    threading.Thread(target=run, name="after-move-call", daemon=True).start()
    return future


def _run_logged(work: Callable[[], None], what: str) -> None:
    try:
        work()
    except Exception as e:
        from utils.enhanced_logger import error

        error(
            f"FAILURE: {what} failed",
            exception=e,
            category="conversation_management",
        )


def defer(work: Callable[[], None]) -> None:
    """Hold work for the next job; any earlier held work runs first, here."""
    global _deferred
    flush()
    _deferred = _Deferred(work)


def deferred() -> bool:
    return _deferred is not None


def flush() -> None:
    """Run held work now, on the thread that deferred it."""
    global _deferred
    held = _deferred
    if held is None or held.running or held.owner is not threading.current_thread():
        return
    held.running = True
    try:
        _run_logged(held.work, "Cleanup of the place just left")
    finally:
        _deferred = None
        held.taken.set()


def running() -> bool:
    job = _job
    return bool(job and not job.done.is_set() and not job.abandoned.is_set())


def join(timeout: float = LIMIT_SECONDS) -> None:
    """Wait for the job; past the limit, stop it from writing any more."""
    held = _deferred
    if held is not None and not in_job():
        flush()
        if held.owner is not threading.current_thread():
            held.taken.wait(timeout)
    _wait(timeout)


def _wait(timeout: float) -> None:
    job = _job
    if job is None or job is getattr(_local, "job", None) or job.abandoned.is_set():
        return
    if job.done.wait(timeout):
        return
    job.abandoned.set()
    # Let a write already in progress finish, but keep shutdown inside its limit.
    if job.lock.acquire(timeout=1.0):
        job.lock.release()
    from utils.enhanced_logger import error

    error(
        "FAILURE: After-move summaries exceeded the time limit; history is "
        "left for a later turn",
        category="conversation_management",
    )


def start(
    work: Callable[[], None], early: Optional[Callable[[], None]] = None
) -> None:
    """Run work as the job; early only submits calls, so it goes first."""
    global _job, _reload_due, _deferred
    _wait(LIMIT_SECONDS)
    held = _deferred
    job = _Job()

    def run() -> None:
        _local.job = job
        try:
            if early is not None:
                _run_logged(early, "Starting summary calls early")
            if held is not None:
                _run_logged(held.work, "Cleanup of the place just left")
            _run_logged(work, "After-move summaries")
        except Abandoned:
            pass
        finally:
            job.done.set()

    _job = job
    _reload_due = True
    threading.Thread(target=run, name="after-move", daemon=True).start()
    if held is not None:
        # Cleared only now, so a waiter always sees the work or the job.
        _deferred = None
        held.taken.set()


def departure_snapshots() -> List[str]:
    """Folders of departure cleanups that have not finished."""
    return glob.glob(f"{DEPARTURE_DIR}/{DEPARTURE_PREFIX}*")


def discard_departures() -> None:
    """Drop unfinished cleanups of a game state that is being replaced."""
    for snapshot in departure_snapshots():
        shutil.rmtree(snapshot, ignore_errors=True)


def take_reload() -> bool:
    """Join, and report once that a job may have rewritten the history."""
    global _reload_due
    join()
    due, _reload_due = _reload_due, False
    return due


atexit.register(join)
