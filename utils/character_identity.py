# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Lightweight canonical character identity normalization."""

import re


def normalize_character_name(character_name: str) -> str:
    """Convert a character name to its canonical filename identity."""
    # TABLETOP MODE: Keep identity normalization independent of update/provider modules.
    name = character_name.strip().lower()
    name = name.replace(" ", "_")
    name = name.replace("'", "_")
    name = re.sub(r"[^a-z0-9_]", "_", name)
    name = re.sub(r"_+", "_", name)
    return name.strip("_")
