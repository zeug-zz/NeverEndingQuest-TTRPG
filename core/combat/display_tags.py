# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Display-only cleanup for combat mechanics markers.

The [ALREADY_APPLIED] marker tells the Narrator and validators that a mechanic
is committed. It stays in stored history and log lines. Only text that is shown
to a player passes through strip_already_applied_for_display().
"""

import re

_ALREADY_APPLIED = re.compile(r"\[ALREADY_APPLIED\][ \t]*")


def strip_already_applied_for_display(text: str) -> str:
    """Return the text with the marker and the spaces after it removed."""
    if "[ALREADY_APPLIED]" not in text:
        return text
    return _ALREADY_APPLIED.sub("", text)
