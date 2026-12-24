# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Send each place fact to the validator once, through the authoritative packet.

Only text that the packet demonstrably already carries is removed. Anything
that differs, or that the packet lacks, is returned unchanged.
"""

from typing import Any, Dict, Optional, Tuple


def _same_text(left: str, right: str) -> bool:
    return " ".join(left.split()) == " ".join(right.split())


def _exits_cover_adjacency(packet: Dict[str, Any]) -> bool:
    """Report whether place.exits states every legacy adjacent ID and name."""
    exits = (packet.get("place") or {}).get("exits") or []
    room_ids = {str(row.get("destination_id") or "").rsplit(":", 1)[-1] for row in exits}
    names = {row.get("destination_name") for row in exits}
    location = packet.get("location") or {}
    return (
        set(location.get("adjacent_location_ids") or []) <= room_ids
        and set(location.get("adjacent_location_names") or []) <= names
    )


def trim_validator_place_context(
    packet: Dict[str, Any],
    location_details: str,
    module_context: str,
) -> Tuple[Dict[str, Any], Optional[str], str]:
    """Return the packet, location block and module context without repeats.

    The location block is None when the packet holds all of its text. The
    caller's packet is not modified.
    """
    location = packet.get("location") or {}
    packet_text = (
        f"Location Details: {location.get('description', '')} "
        f"{location.get('dm_instructions', '')}"
    )
    has_text = bool(location.get("description") or location.get("dm_instructions"))
    kept_details = (
        None if has_text and _same_text(location_details, packet_text) else location_details
    )

    # Without a resolved place the packet cannot stand in for the other copies.
    if not (packet.get("place") or {}).get("id"):
        return packet, kept_details, module_context

    world = packet.get("world") or {}
    area_line = f"Current Area: {world.get('current_area_id')}\n"
    location_line = f"Current Location: {world.get('current_location_id')}\n"
    module_context = module_context.replace(area_line + location_line, "", 1)
    npc_header = "LOCATION-AWARE NPC VALIDATION:\n"
    module_context = module_context.replace(npc_header + location_line, npc_header, 1)

    if _exits_cover_adjacency(packet):
        trimmed_location = {
            key: value
            for key, value in location.items()
            if key not in ("adjacent_location_ids", "adjacent_location_names")
        }
        packet = {**packet, "location": trimmed_location}

    return packet, kept_details, module_context
