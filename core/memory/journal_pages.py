# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: Read-only pages shared by the Diary and Story PDF.

The running game's journal is authoritative. Never fall back to an installed
campaign, memory DB, generated rewrite, or unsaved draft. Summary cleanup is
display-only; the stored journal is never rewritten.
"""

import re
from typing import Any

from utils.file_operations import safe_read_json
from utils.player_lines import PLAYER_LINES_HEADER


EMPTY_JOURNAL_MESSAGE = "The journal is empty."
_JOURNAL_DATE = re.compile(r"(?P<year>\d+)\s+(?P<month>.+)\s+(?P<day>\d{1,2})")
_JOURNAL_TIME = re.compile(r"(?P<hour>[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?")
_LOCATION_CODE = re.compile(r"\s*\([A-Z]+\d+\)\s*$")


def read_journal_pages(journal_path: str = "journal.json") -> list[dict[str, str]]:
    """Return chapters in file order with display-cleaned summaries."""
    from pathlib import Path

    if not Path(journal_path).exists():
        return []
    # Display cleanup must not rewrite the players' typed block or the journal.
    payload = safe_read_json(journal_path)
    entries: Any = payload.get("entries", []) if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("Journal entries must be a list")
    pages = []
    previous_year = None
    for number, entry in enumerate(entries, 1):
        page = _journal_page(entry, number, previous_year)
        pages.append(page)
        parsed_date = _parse_journal_date(page["date"])
        previous_year = parsed_date[0] if parsed_date else None
    return pages


def _journal_page(entry: Any, number: int, previous_year: str | None = None) -> dict[str, str]:
    if not isinstance(entry, dict):
        raise ValueError("Journal entry must be an object")
    page = {}
    for field in ("location", "date", "time", "summary"):
        value = entry.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"Journal {field} must be text")
        page[field] = value

    page["summary"] = _display_summary(page["summary"])
    location = _LOCATION_CODE.sub("", page["location"]).strip()
    parsed_date = _parse_journal_date(page["date"])
    if parsed_date:
        year, month, day = parsed_date
        date = f"{month} {day}"
        if previous_year is not None and year != previous_year:
            date = f"{date}, {year}"
    else:
        date = page["date"]

    time_match = _JOURNAL_TIME.fullmatch(page["time"])
    part_of_day = ""
    if time_match:
        hour = int(time_match.group("hour"))
        if 5 <= hour <= 11:
            part_of_day = "morning"
        elif 12 <= hour <= 16:
            part_of_day = "afternoon"
        elif 17 <= hour <= 20:
            part_of_day = "evening"
        else:
            part_of_day = "night"

    stamp = ", ".join(value for value in (location, date, part_of_day) if value)
    page["heading"] = f"Chapter {number}: {stamp}" if stamp else f"Chapter {number}"
    return page


def _parse_journal_date(value: str) -> tuple[str, str, str] | None:
    match = _JOURNAL_DATE.fullmatch(value)
    if not match:
        return None
    return match.group("year"), match.group("month"), match.group("day")


def _display_summary(summary: str) -> str:
    lines = summary.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.rstrip("\r\n") == PLAYER_LINES_HEADER:
            prose = "".join(lines[:index])
            player_block = "".join(lines[index:])
            return _clean_summary_prose(prose) + player_block
    return _clean_summary_prose(summary)


def _clean_summary_prose(prose: str) -> str:
    lines = prose.splitlines(keepends=True)
    for index, line in enumerate(lines):
        content = line.rstrip("\r\n")
        if not content.strip():
            continue
        title = content.lstrip("#* ")
        if len(title) <= 120 and title.lower().startswith("journal entry"):
            del lines[index]
            while index < len(lines) and not lines[index].strip():
                del lines[index]
        break

    cleaned = "".join(lines).replace("**", "")
    return re.sub(r"(?m)^#+[^\S\r\n]+", "", cleaned)


def journal_story_text(pages: list[dict[str, str]]) -> str:
    """Render exactly the same headings and bodies the Diary displays."""
    return "\n\n".join(f"{page['heading']}\n\n{page['summary']}" for page in pages) or EMPTY_JOURNAL_MESSAGE
