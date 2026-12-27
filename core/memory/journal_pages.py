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
_JOURNAL_TIME = re.compile(
    r"(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)(?::(?P<second>[0-5]\d))?"
)
_LOCATION_CODE = re.compile(r"\s*\([A-Z]+\d+\)\s*$")
_ASCII_WORD = re.compile(r"\b[A-Za-z]{4,}\b", re.ASCII)
_OPENING_DATE_TIME = re.compile(r"(?:date|time):", re.IGNORECASE)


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

    stored_pages = [_validated_journal_entry(entry) for entry in entries]
    pages = []
    previous_year = None
    for index, entry in enumerate(stored_pages):
        if index + 1 < len(stored_pages) and _is_short_followed_by_fuller_page(
            entry, stored_pages[index + 1]
        ):
            continue
        page = _journal_page(entry, len(pages) + 1, previous_year)
        pages.append(page)
        parsed_date = _parse_journal_date(page["date"])
        previous_year = parsed_date[0] if parsed_date else None
    return pages


def _validated_journal_entry(entry: Any) -> dict[str, str]:
    if not isinstance(entry, dict):
        raise ValueError("Journal entry must be an object")
    page = {}
    for field in ("location", "date", "time", "summary"):
        value = entry.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"Journal {field} must be text")
        page[field] = value
    return page


def _journal_page(entry: dict[str, str], number: int, previous_year: str | None = None) -> dict[str, str]:
    page = dict(entry)
    page["summary"] = _display_summary(page["summary"])
    location = _strip_location_code(page["location"])
    parsed_date = _parse_journal_date(page["date"])
    if parsed_date:
        year, month, day = parsed_date
        date = f"{month} {day}"
        if previous_year is not None and year != previous_year:
            date = f"{date}, {year}"
    else:
        date = page["date"]

    part_of_day = ""
    time_seconds = _parse_journal_time(page["time"])
    if time_seconds is not None:
        hour = time_seconds // 3600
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


def _is_short_followed_by_fuller_page(first: dict[str, str], second: dict[str, str]) -> bool:
    first_has_code = bool(_LOCATION_CODE.search(first["location"]))
    second_has_code = bool(_LOCATION_CODE.search(second["location"]))
    if first_has_code or not second_has_code:
        return False
    if _strip_location_code(first["location"]) != _strip_location_code(second["location"]):
        return False
    if not first["date"] or first["date"] != second["date"]:
        return False

    first_time = _parse_journal_time(first["time"])
    second_time = _parse_journal_time(second["time"])
    if first_time is None or second_time is None or not 0 <= second_time - first_time <= 30 * 60:
        return False
    if 2 * len(second["summary"].split()) < 3 * len(first["summary"].split()):
        return False
    if PLAYER_LINES_HEADER in first["summary"].splitlines():
        return False

    first_words = {word.lower() for word in _ASCII_WORD.findall(first["summary"])}
    if not first_words:
        return False
    second_words = {word.lower() for word in _ASCII_WORD.findall(second["summary"])}
    shared_words = len(first_words & second_words)
    return 20 * shared_words >= 7 * len(first_words)


def _parse_journal_date(value: str) -> tuple[str, str, str] | None:
    match = _JOURNAL_DATE.fullmatch(value)
    if not match:
        return None
    return match.group("year"), match.group("month"), match.group("day")


def _parse_journal_time(value: str) -> int | None:
    match = _JOURNAL_TIME.fullmatch(value)
    if not match:
        return None
    hour = int(match.group("hour"))
    minute = int(match.group("minute"))
    second = int(match.group("second") or "0")
    return hour * 3600 + minute * 60 + second


def _strip_location_code(value: str) -> str:
    return _LOCATION_CODE.sub("", value).strip()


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
    cleaned = re.sub(r"(?m)^#+[^\S\r\n]+", "", cleaned)
    lines = cleaned.splitlines(keepends=True)
    first = 0
    while first < len(lines) and not lines[first].strip():
        first += 1
    if first == len(lines) or not _is_opening_date_time_line(lines[first]):
        return cleaned

    index = first
    while index < len(lines):
        if lines[index].strip() and not _is_opening_date_time_line(lines[index]):
            break
        index += 1
    return "".join(lines[index:])


def _is_opening_date_time_line(line: str) -> bool:
    content = line.rstrip("\r\n").lstrip("#* \t")
    return len(content) <= 120 and _OPENING_DATE_TIME.match(content) is not None


def journal_story_text(pages: list[dict[str, str]]) -> str:
    """Render exactly the same headings and bodies the Diary displays."""
    return "\n\n".join(f"{page['heading']}\n\n{page['summary']}" for page in pages) or EMPTY_JOURNAL_MESSAGE
