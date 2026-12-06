# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Narrow injected host dependencies for the N4 controls."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

# TABLETOP MODE: Keep the R2 dependency seam limited to host-owned state APIs,
# the existing action queue, and the current host process.

class RuntimeInputQueue(Protocol):
    """The existing host runtime input queue surface used by R2."""

    def qsize(self) -> int:
        """Return the approximate queued input count."""

    def put_nowait(self, item: str) -> None:
        """Queue one host action without blocking the request thread."""


PartyTrackerMutator = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class HostControlServices:
    """Dependencies already owned by the host application."""

    runtime_root: Path
    get_party_tracker: Callable[[], Mapping[str, Any]]
    read_active_pc_state: Callable[[], tuple[str, int]]
    get_party_character_states: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    get_character_state: Callable[[str], Mapping[str, Any] | None]
    update_party_tracker: Callable[[PartyTrackerMutator], Mapping[str, Any] | None]
    runtime_queue: RuntimeInputQueue
    busy_probe: Callable[[], bool]
    signal_process: Callable[[int, int], Any] | None = None

    def signal(self, pid: int, signal_number: int) -> Any:
        """Signal through the host OS API, or an injected test spy."""
        if self.signal_process is not None:
            return self.signal_process(pid, signal_number)
        return os.kill(pid, signal_number)
