# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Canonical fixture seeding for redacted N4 canaries."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping
from typing import Any

from .ledger import ControlError
from .types import HostControlServices

# TABLETOP MODE: Canary markers are generated and persisted only through the
# canonical party-tracker mutator; only an opaque handle leaves this module.
_LOGGER = logging.getLogger(__name__)

def seed_canonical_canaries(
    services: HostControlServices,
    party_shape: str,
    run_id: str,
) -> tuple[str, tuple[str, ...]]:
    """Persist random markers through the canonical party-tracker mutator."""
    expected_count = {"1pc": 1, "4pc": 4}.get(party_shape)
    if expected_count is None:
        raise ControlError("bad_request")
    party = services.get_party_tracker()
    if not isinstance(party, Mapping):
        raise ControlError("internal")
    members = party.get("partyMembers")
    if (
        not isinstance(members, list)
        or len(members) != expected_count
        or any(not isinstance(name, str) or not name for name in members)
        or len(set(members)) != len(members)
    ):
        raise ControlError("operation_refused")
    expected_members = tuple(members)

    markers = tuple(secrets.token_urlsafe(32) for _ in range(expected_count))
    handle = secrets.token_urlsafe(24)

    def add_fixture_markers(tracker: dict[str, Any]) -> None:
        current_members = tracker.get("partyMembers")
        if (
            not isinstance(current_members, list)
            or len(current_members) != expected_count
            or any(not isinstance(name, str) or not name for name in current_members)
            or len(set(current_members)) != len(current_members)
            or tuple(current_members) != expected_members
        ):
            raise ControlError("operation_refused")
        existing = tracker.get("n4_host_canaries", {})
        if not isinstance(existing, dict) or party_shape in existing:
            raise ControlError("conflict")
        updated = dict(existing)
        updated[party_shape] = {
            "run_id": run_id,
            "markers": list(markers),
        }
        tracker["n4_host_canaries"] = updated

    try:
        persisted = services.update_party_tracker(add_fixture_markers)
    except ControlError:
        raise
    except Exception:
        _LOGGER.error("N4 canonical canary seeding failed")
        raise ControlError("operation_refused") from None
    if not isinstance(persisted, Mapping):
        raise ControlError("operation_refused")
    return handle, markers
