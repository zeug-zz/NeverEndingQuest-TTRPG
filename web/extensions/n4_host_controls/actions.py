# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Bounded host action admission through the existing runtime input queue."""

from __future__ import annotations

import logging
import queue
from typing import Any

from .ledger import ControlError
from .types import HostControlServices

# TABLETOP MODE: Host actions enter only the existing runtime queue.
_LOGGER = logging.getLogger(__name__)

def submit_host_action(
    services: HostControlServices,
    ledger: Any,
    action: str,
    fingerprint: str,
) -> dict[str, Any]:
    """Enqueue one host action and return only the D16 receipt projection."""
    try:
        active_name, revision = services.read_active_pc_state()
        if (
            not isinstance(active_name, str)
            or not active_name
            or not isinstance(revision, int)
            or isinstance(revision, bool)
            or revision < 0
        ):
            raise ControlError("internal")
        processing = services.busy_probe()
        pending = services.runtime_queue.qsize()
        if (
            not isinstance(processing, bool)
            or not isinstance(pending, int)
            or isinstance(pending, bool)
            or pending < 0
        ):
            raise ControlError("internal")
        if processing or pending > 0:
            return {
                "accepted": True,
                "applied": False,
                "duplicate": False,
                "busy": True,
                "revision_after": revision,
                "mutation_count_after": ledger.mutation_count,
            }
        try:
            services.runtime_queue.put_nowait(action)
        except queue.Full:
            return {
                "accepted": True,
                "applied": False,
                "duplicate": False,
                "busy": True,
                "revision_after": revision,
                "mutation_count_after": ledger.mutation_count,
            }
        mutation_count = ledger.record_mutation(fingerprint, revision)
        return {
            "accepted": True,
            "applied": True,
            "duplicate": False,
            "busy": False,
            "revision_after": revision,
            "mutation_count_after": mutation_count,
        }
    except ControlError:
        raise
    except Exception:
        _LOGGER.error("N4 host input queue admission failed")
        raise ControlError("internal") from None
