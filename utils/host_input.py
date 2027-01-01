# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: The shared web input slot and its explicit source boundary."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from queue import Queue
from typing import ContextManager, Protocol, runtime_checkable


@dataclass(frozen=True)
class PlayerLine:
    """A line admitted by the player boundary, not a trusted host response."""

    text: str
    character_name: str


class HostInputQueue(Queue[str | PlayerLine]):
    """Preserve trusted FIFO input; only a gameplay reader can admit a player."""

    def __init__(self) -> None:
        super().__init__()
        self._gameplay_wait = False
        self._player_turn = False
        self._publishing_player = False
        self._host_intents = 0

    def _player_busy(self) -> bool:
        return (
            not self._gameplay_wait or self._host_intents > 0
            or self._qsize() > 0 or self._publishing_player
        )

    def _player_at_head(self) -> bool:
        # Player admission is only into an empty queue, with at most one player line.
        return bool(self.queue) and isinstance(self.queue[0], PlayerLine)

    def player_busy(self) -> bool:
        """Check availability without waiting for a host operation."""
        if not self.mutex.acquire(blocking=False):
            return True
        try:
            return self._player_busy()
        finally:
            self.mutex.release()

    def offer_player(self, line: PlayerLine, echo: Callable[[], None]) -> bool:
        """Commit a player line before echo, but do not deliver until echo ends."""
        if not self.mutex.acquire(blocking=False):
            return False
        try:
            if self._player_busy():
                return False
            self._put(line)
            self._player_turn = True
            self._publishing_player = True
            self.unfinished_tasks += 1
        finally:
            self.mutex.release()
        try:
            echo()
        finally:
            with self.not_empty:
                self._publishing_player = False
                self.not_empty.notify()
        return True

    @contextmanager
    def host_intent(self, *, wait_for_player: bool = False) -> Iterator[None]:
        """Fence admission before a trusted sender's effects and through enqueue."""
        with self.not_full:
            self._host_intents += 1
        try:
            if wait_for_player:
                with self.not_full:
                    if not self.not_full.wait_for(lambda: not self._player_turn, timeout=300):
                        raise TimeoutError("Timed out waiting for the current player turn")
            yield
        finally:
            with self.not_full:
                self._host_intents -= 1

    def begin_gameplay_read(self, *, allow_player: bool = True) -> None:
        """Complete the previous turn and open an ordinary gameplay read."""
        with self.not_full:
            self._player_turn = self._player_at_head()
            self._gameplay_wait = allow_player
            self.not_full.notify_all()

    def finish(self) -> None:
        """Cancel undelivered gameplay on loop exit; retain trusted FIFO input."""
        with self.not_full:
            self._gameplay_wait = self._player_turn = False
            if self._player_at_head():
                self._get()
                self.unfinished_tasks -= 1
                if not self.unfinished_tasks:
                    self.all_tasks_done.notify_all()
            # Cancellation does not roll back a committed receipt or echo.
            self.not_full.notify_all()
            self.not_empty.notify_all()

    def _readable(self, allow_player: bool) -> bool:
        if not self._player_at_head():
            return bool(self.queue)
        return not self._publishing_player if allow_player else len(self.queue) > 1

    def read(self, *, allow_player: bool) -> str | PlayerLine:
        """Wait for a real line, preserving the echo-before-delivery order."""
        with self.not_empty:
            if not allow_player:
                self._gameplay_wait = False
            self.not_empty.wait_for(lambda: self._readable(allow_player))
            if not allow_player and self._player_at_head():
                line = self.queue[1]
                del self.queue[1]
            else:
                line = self._get()
            self.not_full.notify()
            return line

    def _get(self) -> str | PlayerLine:
        self._gameplay_wait = False
        return super()._get()


@runtime_checkable
class _GameplayStream(Protocol):
    def gameplay_read(self) -> ContextManager[None]: ...


def gameplay_prompt() -> ContextManager[None]:
    """Mark an ordinary game prompt explicitly; keep normal CLI input."""
    stream = sys.stdin
    return stream.gameplay_read() if isinstance(stream, _GameplayStream) else nullcontext()


def last_player_line() -> PlayerLine | None:
    """Return the typed handoff for the last read, never parsed from input text."""
    line = getattr(sys.stdin, "player_line", None)
    return line if isinstance(line, PlayerLine) else None
