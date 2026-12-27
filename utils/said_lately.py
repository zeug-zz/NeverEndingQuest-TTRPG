# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Tell the narrator which word groups it has repeated in recent replies."""

import json
import re
from collections import Counter

from utils.enhanced_logger import error

REPLY_WINDOW = 5
MIN_REPLIES = 2
_FUNCTION_WORDS = frozenset(
    "a about after again all also an and any are as at back be been before being but by can could "
    "did do does down even for from had has have he her here him his how i if in into is it its "
    "just may might more most must my no nor not now of off on once one only onto or other our out "
    "over own same she should so some still such than that the their them then there these they "
    "this those through to too until up upon very was we were what when where which while who whom "
    "why will with would yet you your".split())


def _narration(content: str) -> str:
    text = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        reply = json.loads(text)
    except ValueError:
        return content
    return str(reply.get("narration", "")) if isinstance(reply, dict) else content


def _content(text: str) -> set[str]:
    """Return the non-function words, without a possessive or plural ending."""
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {w.removesuffix("'s").removesuffix("s") for w in words if w not in _FUNCTION_WORDS}


def _groups(text: str) -> dict[tuple[str, ...], None]:
    """Return one reply's candidate groups, in order of first appearance."""
    found = {}
    for segment in re.split(r"[^A-Za-z0-9' \t-]+|-{2,}| - ", text):
        words = segment.lower().replace("-", " ").split()
        for size in (2, 3, 4):
            for group in zip(*(words[start:] for start in range(size))):
                inner = sum(word not in _FUNCTION_WORDS for word in group)
                if inner >= 2 and not {group[0], group[-1]} & _FUNCTION_WORDS:
                    found[group] = None
    return found


def _names(text: str) -> list[str]:
    """Return words capitalised other than at the start of a sentence or quote."""
    start = r"(^|[.!?\"'\n*:\u201c\u2018])[ \t]*$"
    return [m.group() for m in re.finditer(r"\b[A-Z][A-Za-z']*", text)
            if not re.search(start, text[:m.start()])]


def said_lately_line(history: list, player_line: str) -> str:
    """Return the turn-note line for repeated wording, or "" (also on failure)."""
    try:
        replies = [
            _narration(m["content"]).replace("\u2019", "'") for m in history
            if m.get("role") == "assistant" and isinstance(m.get("content"), str)
            and not m["content"].startswith("===")
        ][-REPLY_WINDOW:]
        counts = Counter(group for reply in replies for group in _groups(reply))
        # A fight line carries an inventory block the player did not type.
        typed = player_line.split("\n[Inventory Context:")[0]
        taken = _content(" ".join([typed, *(n for r in replies for n in _names(r))]))
        picked = []
        for group in sorted(counts, key=lambda g: (-counts[g], -len(g))):
            words = _content(" ".join(group))
            if counts[group] >= MIN_REPLIES and len(picked) < 5 and not taken & words:
                taken |= words
                picked.append(" ".join(group))
    except Exception as exc:  # A wording hint must never break a turn.
        error("Could not build the said-lately line", exception=exc, category="dm_note")
        return ""
    lead = "Said lately, leave out unless it changes or someone asks: "
    return f"{lead}{'; '.join(picked)}." if picked else ""
