# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Render the shared place facts for either live narrator DM note."""

import re
from typing import Any

from utils.encoding_utils import sanitize_text
from utils.location_path_finder import AuthoredExit


_CONCEALMENT = re.compile(r"\b(?:secret|hidden|concealed)\b", re.IGNORECASE)
_ROOM_PREFIX = re.compile(r"^Room\s+\d+\s*:\s*", re.IGNORECASE)


def _visible_text(text: str | None) -> str:
    return text if text and not _CONCEALMENT.search(text) else ""


def _exit_label(exit_fact: AuthoredExit) -> str:
    way = exit_fact["way"] or exit_fact["way_description"]
    if exit_fact["concealed"] or any(
        text and not _visible_text(text) for text in (way, exit_fact["way_description"])
    ):
        return ""
    name = exit_fact["destination_name"]
    if not name:
        return f"{way.rstrip('.')} (unexplored)" if way else "Unexplored way"
    if not _visible_text(name):
        return ""
    # transitionLocation.newLocation needs the bare authored ID, not a name
    # or the module-qualified packet ID. These references are for actions only.
    location_id = (exit_fact["destination_id"] or "").partition(":")[2]
    label = f"{name} [{location_id}]" if location_id else name
    return f"{label} via {way.rstrip('.')}" if way else label


def _landmark_label(landmark: dict[str, str]) -> str:
    name, description = landmark["name"], landmark["description"]
    if name and not _visible_text(name):
        return ""
    description = _visible_text(description).rstrip(".")
    return f"{name} ({description})" if name and description else name or description


def format_dm_note_place(place: dict[str, Any]) -> str:
    """Render local orientation, keeping unknown destinations unnamed."""
    name = _ROOM_PREFIX.sub("", place["name"]) or "Unknown"
    area = place["area_name"]
    lines = [f"Place: {name} in {area}." if area and area != name else f"Place: {name}."]
    landmarks = list(filter(None, map(_landmark_label, place["landmarks"])))
    if landmarks:
        lines.append(f"Landmarks: {'; '.join(landmarks)}.")
    exits = dict.fromkeys(filter(None, map(_exit_label, place["exits"])))
    lines.append(f"Exits: {'; '.join(exits) or 'None listed'}.")
    lines.append("Players and narrator may invent colour and detail; narration alone creates no route.")
    return sanitize_text("\n".join(lines))
