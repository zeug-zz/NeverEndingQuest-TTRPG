# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Render the shared place facts for either live narrator DM note."""

import re
from typing import Any

from utils.encoding_utils import sanitize_text
from utils.location_path_finder import AuthoredExit


_ROOM_PREFIX = re.compile(r"^Room\s+\d+\s*:\s*", re.IGNORECASE)


def _exit_label(exit_fact: AuthoredExit) -> str:
    way = exit_fact["way"] or exit_fact["way_description"]
    name = exit_fact["travel_area_name"] or exit_fact["destination_name"]
    if not name:
        if exit_fact["is_door"]:
            return way.rstrip(".") if way else "Unnamed door"
        return f"{way.rstrip('.')} (unexplored)" if way else "Unexplored way"
    travel_id = exit_fact["travel_id"]
    label = f"{name} [{travel_id}]" if travel_id else name
    if exit_fact["arrival_npcs"]:
        label += f" (there: {', '.join(exit_fact['arrival_npcs'])})"
    return f"{label} via {way.rstrip('.')}" if way else label


def _landmark_label(landmark: dict[str, Any]) -> str:
    name, description = landmark["name"], landmark["description"].rstrip(".")
    return f"{name} ({description})" if name and description else name or description


def format_dm_note_place(place: dict[str, Any]) -> str:
    """Render local orientation, keeping unknown destinations unnamed."""
    name = _ROOM_PREFIX.sub("", place["name"]) or "Unknown"
    area = place["area_name"]
    lines = [f"Place: {name} in {area}." if area and area != name else f"Place: {name}."]
    landmarks, exits, doors, concealed = [], [], [], []
    for landmark in place["landmarks"]:
        (concealed if landmark["concealed"] else landmarks).append(_landmark_label(landmark))
    for exit_fact in place["exits"]:
        visible = doors if exit_fact["is_door"] else exits
        (concealed if exit_fact["concealed"] else visible).append(_exit_label(exit_fact))
    if landmarks:
        lines.append(f"Landmarks: {'; '.join(landmarks)}.")
    if doors:
        lines.append(f"Doors: {'; '.join(doors)}.")
    lines.append(f"Exits: {'; '.join(exits) or 'None listed'}.")
    if farther := place.get("farther_visited"):
        labels = [f"{_ROOM_PREFIX.sub('', room['name'])} [{room['id']}]" for room in farther]
        lines.append(f"Farther visited places: {'; '.join(labels)}.")
    if concealed:
        lines.append(f"Concealed (Narrator only, reveal when found): {'; '.join(concealed)}.")
    if any(exit_fact["arrival_npcs"] for exit_fact in place["exits"]):
        lines.append("Use 'there' names only on arrival; the party does not know them before then.")
    lines.append("If the player wants to go to a farther known place and the way is clear, "
                 "go there in one move and account for the whole route's time. "
                 "Do what they asked to do on arrival in the same reply, or say what prevents it. "
                 "Players and narrator may invent colour and detail; narration alone creates no route.")
    return sanitize_text("\n".join(lines))
