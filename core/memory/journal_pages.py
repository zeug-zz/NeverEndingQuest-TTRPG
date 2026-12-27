# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: Read-only pages shared by the Diary and Story PDF.

The running game's journal is authoritative. Never fall back to an installed
campaign, memory DB, generated rewrite, or unsaved draft.
"""

from typing import Any

from utils.file_operations import safe_read_json


EMPTY_JOURNAL_MESSAGE = "The journal is empty."


def read_journal_pages(journal_path: str = "journal.json") -> list[dict[str, str]]:
    """Return chapters in file order, preserving the journal's text verbatim."""
    from pathlib import Path

    if not Path(journal_path).exists():
        return []
    # safe_json_load sanitizes punctuation; the players' own text must stay exact.
    payload = safe_read_json(journal_path)
    entries: Any = payload.get("entries", []) if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("Journal entries must be a list")
    return [_journal_page(entry, number) for number, entry in enumerate(entries, 1)]


def _journal_page(entry: Any, number: int) -> dict[str, str]:
    if not isinstance(entry, dict):
        raise ValueError("Journal entry must be an object")
    page = {}
    for field in ("location", "date", "time", "summary"):
        value = entry.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"Journal {field} must be text")
        page[field] = value
    stamp = ", ".join(page[field] for field in ("location", "date") if page[field])
    if page["time"]:
        stamp = f"{stamp} at {page['time']}" if stamp else page["time"]
    page["heading"] = f"Chapter {number}: {stamp}" if stamp else f"Chapter {number}"
    return page


def journal_story_text(pages: list[dict[str, str]]) -> str:
    """Render exactly the same headings and bodies the Diary displays."""
    return "\n\n".join(f"{page['heading']}\n\n{page['summary']}" for page in pages) or EMPTY_JOURNAL_MESSAGE
