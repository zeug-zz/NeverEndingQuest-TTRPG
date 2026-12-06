# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Print the current N1-classified host-only client probe operations as JSON."""

from __future__ import annotations

import json
import sys
from typing import Any

from scripts.test_player_route_inventory import (
    _assert_inventory_classified,
    discover_host_surfaces,
)
from web.extensions.player.capabilities import (
    HOST_ONLY,
    HOST_SURFACE_CLASSIFICATION,
    PLAYER_HTTP_ALLOWLIST,
    PLAYER_SOCKET_EVENT_ALLOWLIST,
    PLAYER_SOCKET_LIFECYCLE_EVENTS,
)


MAX_HOST_ONLY_OPERATIONS = 256


def build_host_only_operations() -> list[dict[str, str]]:
    """Derive probe names from the same N1 classifier used by its test."""
    inventory = discover_host_surfaces()
    if inventory.discovery_errors:
        raise ValueError("host inventory discovery was incomplete")
    _assert_inventory_classified(inventory)

    player_routes = {route for _method, route in PLAYER_HTTP_ALLOWLIST}
    player_events = PLAYER_SOCKET_EVENT_ALLOWLIST | PLAYER_SOCKET_LIFECYCLE_EVENTS
    operations = [
        {"kind": "http", "name": route}
        for route in inventory.http_routes
        if HOST_SURFACE_CLASSIFICATION.get(f"http:{route}") == HOST_ONLY
        and route not in player_routes
    ]
    operations.extend(
        {"kind": "socket-event", "name": event}
        for event in inventory.inbound_events
        if HOST_SURFACE_CLASSIFICATION.get(f"inbound:{event}") == HOST_ONLY
        and event not in player_events
    )
    operations.sort(key=lambda operation: (operation["kind"], operation["name"]))
    if not operations or len(operations) > MAX_HOST_ONLY_OPERATIONS:
        raise ValueError("host inventory is empty or exceeds its bound")
    for operation in operations:
        name = operation["name"]
        if not name.isascii() or not name or len(name) > 2048:
            raise ValueError("host inventory contains an invalid name")
    return operations


def main() -> int:
    try:
        operations: list[dict[str, Any]] = build_host_only_operations()
        sys.stdout.write(json.dumps(operations, ensure_ascii=True) + "\n")
    except (AssertionError, OSError, ValueError):
        sys.stderr.write("host-only-inventory-unavailable\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
