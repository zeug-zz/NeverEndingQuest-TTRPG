# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Narration text helpers for deterministic word checks.

Characters can say anything; only the Narrator's own sentences state what
happened.
"""

import re
from typing import List


_QUOTED_SPEECH = re.compile(
    "\"[^\"\\n]*\""
    "|\u201c[^\u201d\\n]*\u201d"
    # Single quotes: the closing mark follows punctuation, so apostrophes stay.
    "|(?<![A-Za-z])['\u2018](?=[A-Za-z])[^\\n]*?[.,!?-]['\u2019](?![A-Za-z])"
)


def narrator_sentences(narration: str) -> List[str]:
    """Return the sentences of a narration with quoted speech removed."""

    def _replacement(match: "re.Match[str]") -> str:
        ends_sentence = match.group(0)[-2] in ".!?"
        following = match.string[match.end():].lstrip()
        return ". " if ends_sentence and following[:1].isupper() else " "

    text = _QUOTED_SPEECH.sub(_replacement, str(narration or ""))
    text = text.replace("\u2019", "'")
    # Honorific full stops do not end a sentence.
    text = re.sub(r"\b(Mr|Mrs|Ms|Dr|St)\.", r"\1", text)
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()]
