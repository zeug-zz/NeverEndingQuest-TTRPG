# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: Render the journal pages with the existing PDF renderer/cache.

No model calls, chapter rewrites, or session-diary writes belong in an export.
"""

import hashlib
import json
import os
import sqlite3
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH, init_memory_db
from utils.enhanced_logger import error


STORY_CACHE_DIR = "data/story_so_far_cache"
PDF_DOWNLOAD_NAME = "Story_So_Far.pdf"
PAGE_WIDTH = 612
PAGE_HEIGHT = 792
PAGE_MARGIN_X = 72
PAGE_MARGIN_TOP = 740
PAGE_MARGIN_BOTTOM = 72
LINE_HEIGHT = 14
PDF_FONT_SIZE = 12
PAGE_TEXT_WIDTH = PAGE_WIDTH - 2 * PAGE_MARGIN_X
CHARS_PER_LINE = 80
# Helvetica advance widths (1/1000 em) for codes 32-126 as WinAnsiEncoding maps them.
HELVETICA_WIDTHS = dict(zip(range(32, 127), (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)))
# TABLETOP MODE: Retire every PDF of the old model-written story.
PDF_LAYOUT_VERSION = 4
DEFAULT_PDF_TITLE = "Story So Far"


def build_journal_story_text(journal_path: str = "journal.json") -> Dict[str, Any]:
    """Read the running journal, without touching the DB or generating text."""
    # Local imports avoid adding dependencies to main.py's package import graph.
    from core.memory.journal_pages import journal_story_text, read_journal_pages

    pages = read_journal_pages(journal_path)
    return {
        "status": "success",
        "story_text": journal_story_text(pages),
        "title": DEFAULT_PDF_TITLE,
        "entry_count": len(pages),
        "generation_mode": "journal",
    }


def _pdf_font_text(text: str) -> str:
    """Keep cp1252 characters, then ASCII NFKD fallbacks, dropping the rest."""
    characters: List[str] = []
    for char in text:
        try:
            char.encode("cp1252")
            characters.append(char)
        except UnicodeEncodeError:
            fallback = unicodedata.normalize("NFKD", char).encode("ascii", "ignore")
            if fallback:
                characters.append(fallback.decode("ascii"))
    return "".join(characters)


def _pdf_bytes(text: str) -> bytes:
    """Encode text for /WinAnsiEncoding without inventing replacement marks."""
    return _pdf_font_text(text).encode("cp1252")


def _escape_pdf_text(data: bytes) -> bytes:
    """Escape a PDF literal string's delimiters and backslashes."""
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _pdf_text_width(text: str) -> float:
    """Width in points of text set in Helvetica at PDF_FONT_SIZE."""
    units = sum(HELVETICA_WIDTHS.get(ord(char), 1000) for char in text)
    return units * PDF_FONT_SIZE / 1000


def _fits_line(text: str) -> bool:
    """True when a line stays within the character ceiling and the right margin."""
    return len(text) <= CHARS_PER_LINE and _pdf_text_width(text) <= PAGE_TEXT_WIDTH


def _break_word(word: str) -> List[str]:
    """Split one word into pieces that each fit on a line."""
    pieces: List[str] = []
    piece = ""
    for char in word:
        if piece and not _fits_line(piece + char):
            pieces.append(piece)
            piece = ""
        piece += char
    pieces.append(piece)
    return pieces


def _pdf_wrap(paragraph: str) -> List[str]:
    """Greedy word wrap by Helvetica width; a word too wide for one line is broken."""
    lines: List[str] = []
    current = ""
    for word in paragraph.split():
        if not _fits_line(word):
            if current:
                lines.append(current)
                current = ""
            *pieces, current = _break_word(word)
            lines.extend(pieces)
            continue
        candidate = f"{current} {word}" if current else word
        if _fits_line(candidate):
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _build_pdf_pages(title: str, story_text: str) -> List[List[str]]:
    """Wrap title and story into pages, with one blank line between paragraphs."""
    title_lines = _pdf_wrap(_pdf_font_text(title).strip()) or [DEFAULT_PDF_TITLE]
    lines: List[str] = [*title_lines, ""]
    for paragraph in _pdf_font_text(story_text).split("\n"):
        clean = paragraph.strip()
        if clean:
            lines.extend(_pdf_wrap(clean))
        elif lines[-1]:
            lines.append("")
    while len(lines) > 1 and not lines[-1]:
        lines.pop()
    max_lines_per_page = max(1, int((PAGE_MARGIN_TOP - PAGE_MARGIN_BOTTOM) / LINE_HEIGHT))
    return [lines[start:start + max_lines_per_page] for start in range(0, len(lines), max_lines_per_page)]


def _build_pdf_bytes(story_text: str, title: str) -> bytes:
    """Build a simple multi-page PDF from the title and story text."""
    pages = _build_pdf_pages(title, story_text)
    objects: List[bytes] = []
    page_object_numbers: List[int] = []
    content_object_numbers: List[int] = []
    next_object = 4
    for _ in pages:
        page_object_numbers.append(next_object)
        content_object_numbers.append(next_object + 1)
        next_object += 2
    kids_refs = " ".join(f"{page_num} 0 R" for page_num in page_object_numbers)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{kids_refs}] /Count {len(page_object_numbers)} >>".encode("ascii")
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for page_index, lines in enumerate(pages):
        content: List[bytes] = [
            b"BT", f"/F1 {PDF_FONT_SIZE} Tf".encode("ascii"),
            f"{LINE_HEIGHT} TL".encode("ascii"),
            f"{PAGE_MARGIN_X} {PAGE_MARGIN_TOP} Td".encode("ascii"),
        ]
        for index, line in enumerate(lines):
            if index:
                content.append(b"T*")
            if line:
                content.append(b"(" + _escape_pdf_text(_pdf_bytes(line)) + b") Tj")
        content.append(b"ET")
        stream_data = b"\n".join(content)
        page_object = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_object_numbers[page_index]} 0 R >>"
        ).encode("ascii")
        content_object = (
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data + b"\nendstream"
        )
        objects.extend([page_object, content_object])
    pdf_parts: List[bytes] = [b"%PDF-1.4\n"]
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(sum(len(part) for part in pdf_parts))
        pdf_parts.extend([f"{index} 0 obj\n".encode("ascii"), obj, b"\nendobj\n"])
    xref_offset = sum(len(part) for part in pdf_parts)
    pdf_parts.append(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf_parts.append(b"0000000000 65535 f \n")
    for object_index in range(1, len(objects) + 1):
        pdf_parts.append(f"{offsets[object_index]:010d} 00000 n \n".encode("ascii"))
    pdf_parts.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return b"".join(pdf_parts)


def render_story_pdf(story_text: str, output_path: str, title: str = "") -> Dict[str, Any]:
    """Render story text with the existing PDF renderer."""
    try:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        pdf_bytes = _build_pdf_bytes(story_text or "", title)
        with open(output_path, "wb") as handle:
            handle.write(pdf_bytes)
        return {"status": "success", "output_path": output_path, "bytes": len(pdf_bytes)}
    except Exception as render_error:
        error(f"STORY_SO_FAR: PDF render failed: {render_error}",
              exception=render_error, category="memory_db")
        return {"status": "error", "message": str(render_error), "output_path": output_path}


def get_or_build_story_pdf(
    db_path: str = DEFAULT_MEMORY_DB_PATH, journal_path: str = "journal.json"
) -> Dict[str, Any]:
    """Reuse the existing DB cache, keyed by journal text and layout version."""
    conn: Optional[sqlite3.Connection] = None
    try:
        story = build_journal_story_text(journal_path)
        title = story["title"]
        fingerprint = hashlib.sha256(
            json.dumps([PDF_LAYOUT_VERSION, title, story["story_text"]]).encode("utf-8")
        ).hexdigest()
        if not init_memory_db(db_path):
            return {"status": "error", "message": "Memory DB initialization failed"}
        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT pdf_path FROM story_so_far_cache WHERE confirmed_fingerprint = ? LIMIT 1",
            (fingerprint,),
        ).fetchone()
        cache_hit = bool(row and row[0] and os.path.exists(row[0]))
        cache_path = row[0] if cache_hit else os.path.abspath(
            os.path.join(STORY_CACHE_DIR, f"story_so_far_{fingerprint}.pdf")
        )
        if not cache_hit:
            result = render_story_pdf(story["story_text"], cache_path, title)
            if result["status"] != "success":
                return result
            with conn:
                conn.execute(
                    "INSERT INTO story_so_far_cache "
                    "(confirmed_fingerprint, pdf_path, created_at, confirmed_count) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(confirmed_fingerprint) DO UPDATE SET "
                    "pdf_path = excluded.pdf_path, created_at = excluded.created_at, "
                    "confirmed_count = excluded.confirmed_count",
                    (fingerprint, cache_path, datetime.now(timezone.utc).isoformat(), story["entry_count"]),
                )
        return {
            "status": "success", "cache_hit": cache_hit, "pdf_path": cache_path,
            "download_name": PDF_DOWNLOAD_NAME, "fingerprint": fingerprint,
            "entry_count": story["entry_count"], "generation_mode": "journal",
        }
    except Exception as cache_error:
        error(f"STORY_SO_FAR: Cache/build failed: {cache_error}",
              exception=cache_error, category="memory_db")
        return {"status": "error", "message": str(cache_error)}
    finally:
        if conn is not None:
            conn.close()


__all__ = ["build_journal_story_text", "render_story_pdf", "get_or_build_story_pdf"]
