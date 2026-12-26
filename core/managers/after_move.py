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
- Status updates from the job thread are dropped (see status_manager), so an
  open input never returns to "processing".
"""

import atexit
import functools
import threading
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional

LIMIT_SECONDS = 120.0


class Abandoned(BaseException):
    """Stops an abandoned job; BaseException so no fail-open handler eats it."""


class _Job:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.done = threading.Event()
        self.abandoned = threading.Event()


_local = threading.local()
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


def running() -> bool:
    job = _job
    return bool(job and not job.done.is_set() and not job.abandoned.is_set())


def join(timeout: float = LIMIT_SECONDS) -> None:
    """Wait for the job; past the limit, stop it from writing any more."""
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


def start(work: Callable[[], None]) -> None:
    global _job, _reload_due
    join()
    job = _Job()

    def run() -> None:
        _local.job = job
        try:
            work()
        except Abandoned:
            pass
        except Exception as e:
            from utils.enhanced_logger import error

            error(
                "FAILURE: After-move summaries failed",
                exception=e,
                category="conversation_management",
            )
        finally:
            job.done.set()

    _job = job
    _reload_due = True
    threading.Thread(target=run, name="after-move", daemon=True).start()


def take_reload() -> bool:
    """Join, and report once that a job may have rewritten the history."""
    global _reload_due
    join()
    due, _reload_due = _reload_due, False
    return due


atexit.register(join)
