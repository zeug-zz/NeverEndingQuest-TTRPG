# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Run-scoped, serialized request-ID admission and bounded rate tracking."""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

# TABLETOP MODE: The R2 ledger owns bounded replay/rate state and its one-shot
# in-memory acknowledgement-cut lifecycle.

class ControlError(Exception):
    """An authenticated R2 request failed with a closed contract code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class LedgerResult:
    """A cached response and whether this request replayed an earlier result."""

    value: dict[str, Any]
    replayed: bool


@dataclass(frozen=True)
class _LedgerEntry:
    fingerprint: str
    value: dict[str, Any]


class RunLedger:
    """Serialize run-scoped writes and retain only bounded redacted receipts."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.lock = threading.RLock()
        self._clock = clock
        self._entries: dict[str, _LedgerEntry] = {}
        self._rate_events: dict[str, deque[float]] = {}
        self._run_counts: dict[str, int] = {}
        self.seeded_shapes: set[str] = set()
        self.cut_armed = False
        self.cut_requested = False
        self.restart_requested = False
        self.mutation_count = 0
        self.event_cursor = 0
        self.receipts: deque[dict[str, Any]] = deque(maxlen=64)

    @staticmethod
    def fingerprint(method: str, path: str, payload: object) -> str:
        """Hash canonical request bytes so raw action text is not retained."""
        encoded = json.dumps(
            {"method": method, "path": path, "payload": payload},
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()

    def execute(
        self,
        request_id: str,
        fingerprint: str,
        operation: Callable[[], dict[str, Any]],
        *,
        rate_key: str,
        rate_limit: int,
        run_limit: int,
        window_seconds: float = 60.0,
    ) -> LedgerResult:
        """Run one operation atomically, or return its cached receipt."""
        with self.lock:
            existing = self._entries.get(request_id)
            if existing is not None:
                if existing.fingerprint != fingerprint:
                    raise ControlError("replay")
                return LedgerResult(copy.deepcopy(existing.value), True)

            if len(self._entries) >= 2048:
                raise ControlError("busy")
            self._admit_rate(rate_key, rate_limit, window_seconds)
            current_count = self._run_counts.get(rate_key, 0)
            if current_count >= run_limit:
                raise ControlError("busy")

            value = operation()
            if not isinstance(value, dict):
                raise ControlError("internal")
            self._entries[request_id] = _LedgerEntry(
                fingerprint=fingerprint,
                value=copy.deepcopy(value),
            )
            self._run_counts[rate_key] = current_count + 1
            return LedgerResult(copy.deepcopy(value), False)

    def admit_read(
        self,
        rate_key: str,
        *,
        rate_limit: int,
        window_seconds: float = 60.0,
    ) -> None:
        """Rate-limit an idempotent read without changing game state."""
        with self.lock:
            self._admit_rate(rate_key, rate_limit, window_seconds)

    def record_mutation(self, fingerprint: str, revision: int) -> int:
        """Record a redacted in-process host-input receipt."""
        with self.lock:
            self.mutation_count += 1
            self.event_cursor += 1
            receipt_hash = hashlib.sha256(
                f"{self.event_cursor}:{fingerprint}:{revision}".encode("ascii")
            ).hexdigest()
            self.receipts.append(
                {
                    "receipt_sha256": receipt_hash,
                    "event_cursor": self.event_cursor,
                    "revision": revision,
                }
            )
            return self.mutation_count

    def snapshot_receipts(self) -> list[dict[str, Any]]:
        """Return the bounded receipt projection in event order."""
        with self.lock:
            return copy.deepcopy(list(self.receipts))

    def _admit_rate(self, rate_key: str, limit: int, window_seconds: float) -> None:
        now = self._clock()
        events = self._rate_events.setdefault(rate_key, deque())
        cutoff = now - window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        if len(events) >= limit:
            raise ControlError("busy")
        events.append(now)
