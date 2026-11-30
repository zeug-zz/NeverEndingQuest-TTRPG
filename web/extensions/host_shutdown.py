# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Bounded SIGTERM/SIGHUP shutdown requests for the managed web host."""

from __future__ import annotations

import os
import signal
import threading
from collections.abc import Callable
from typing import Any

# TABLETOP MODE: Keep this shorter than the managed N3 host stop deadline.
HOST_SIGNAL_SHUTDOWN_DEADLINE_SECONDS = 6.0
INTENTIONAL_SHUTDOWN_EXIT_CODE = 91
FORCED_SHUTDOWN_EXIT_CODE = 92


class GracefulShutdownRequested(BaseException):
    """Unwind the server loop into its existing ``finally`` cleanup path."""


class HostSignalShutdown:
    """Install main-thread signal handlers and bound their cleanup window."""

    def __init__(
        self,
        *,
        deadline_seconds: float = HOST_SIGNAL_SHUTDOWN_DEADLINE_SECONDS,
        force_exit: Callable[[int], Any] = os._exit,
    ) -> None:
        if (
            isinstance(deadline_seconds, bool)
            or not isinstance(deadline_seconds, (int, float))
            or deadline_seconds <= 0
        ):
            raise ValueError("shutdown_deadline_invalid")
        if not callable(force_exit):
            raise TypeError("shutdown_force_exit_invalid")
        self._deadline_seconds = float(deadline_seconds)
        self._force_exit = force_exit
        self._requested = threading.Event()
        self._finished = threading.Event()
        self._previous_handlers: dict[int, object] = {}
        self._watchdog: threading.Thread | None = None
        self._installed = False

    @property
    def requested(self) -> bool:
        """Whether SIGTERM or SIGHUP requested graceful shutdown."""
        return self._requested.is_set() and not self._finished.is_set()

    def install(self) -> bool:
        """Install SIGTERM/SIGHUP handlers only from the process main thread."""
        if threading.current_thread() is not threading.main_thread():
            return False
        if self._installed:
            return True

        selected_signals = [signal.SIGTERM]
        if hasattr(signal, "SIGHUP"):
            selected_signals.append(signal.SIGHUP)
        for selected_signal in selected_signals:
            self._previous_handlers[selected_signal] = signal.signal(
                selected_signal, self._handle_signal
            )

        self._watchdog = threading.Thread(
            target=self._watch_shutdown_deadline,
            name="neq-host-shutdown-watchdog",
            daemon=True,
        )
        self._watchdog.start()
        self._installed = True
        return True

    def _handle_signal(self, _signum: int, _frame: object) -> None:
        if self._finished.is_set():
            return
        if self._requested.is_set():
            self._force_exit(FORCED_SHUTDOWN_EXIT_CODE)
            return
        # TABLETOP MODE: The first signal only interrupts the main-thread
        # server loop; cleanup remains in the established finally path.
        self._requested.set()
        raise GracefulShutdownRequested()

    def _watch_shutdown_deadline(self) -> None:
        if not self._requested.wait():
            return
        if not self._finished.wait(self._deadline_seconds):
            self._force_exit(FORCED_SHUTDOWN_EXIT_CODE)

    def complete(self) -> None:
        """Mark cleanup complete and restore the process's prior handlers."""
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("shutdown_completion_requires_main_thread")
        self._finished.set()
        self._requested.set()
        for selected_signal, previous_handler in self._previous_handlers.items():
            signal.signal(selected_signal, previous_handler)
        self._previous_handlers.clear()
        self._installed = False


def install_host_signal_shutdown(
    *,
    deadline_seconds: float = HOST_SIGNAL_SHUTDOWN_DEADLINE_SECONDS,
    force_exit: Callable[[int], Any] = os._exit,
) -> HostSignalShutdown | None:
    """Create and install host shutdown handlers on the main thread only."""
    if threading.current_thread() is not threading.main_thread():
        return None
    shutdown = HostSignalShutdown(
        deadline_seconds=deadline_seconds,
        force_exit=force_exit,
    )
    if not shutdown.install():
        return None
    return shutdown
