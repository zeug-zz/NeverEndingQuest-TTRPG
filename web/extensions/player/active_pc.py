# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Read-only validation for the allowlisted player selection event."""

from __future__ import annotations

def is_current_party_member(character_name: str) -> bool:
    """Check the canonical roster without normalizing or writing a name."""
    from utils.pc_manager import get_party_tracker

    members = get_party_tracker().get("partyMembers")
    return isinstance(members, list) and character_name in members
