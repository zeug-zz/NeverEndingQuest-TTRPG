# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Pure grammar for explicit, destination-directed user travel cues."""

import re
from typing import Iterable


_LEADING_REQUEST = re.compile(
    r"^(?:(?:please|now)\s+)*(?:(?:lets|let\s+us)\s+|"
    r"(?:(?:can|could|shall|should|will|would|must)\s+)?"
    r"(?:(?:we|i|you|the\s+party|everyone)\s+)?"
    r"(?:(?:can|could|should|must|now)\s+)?)"
)

_MOVEMENT_PREDICATE = re.compile(
    r"^(?P<verb>"
    r"continue(?:s|d|ing)?|return(?:s|ed|ing)?|go(?:es|ing|ne)?|"
    r"travel(?:s|ed|ing)?|journey(?:s|ed|ing)?|head(?:s|ed|ing)?|"
    r"move(?:s|d|ing)?|walk(?:s|ed|ing)?|run(?:s|ning)?|"
    r"proceed(?:s|ed|ing)?|enter(?:s|ed|ing)?|leave(?:s|d|ing)?|"
    r"exit(?:s|ed|ing)?|follow(?:s|ed|ing)?|climb(?:s|ed|ing)?|"
    r"descend(?:s|ed|ing)?|"
    r"keep\s+(?:moving|walking|going|heading|traveling|travelling)|"
    r"make\s+(?:your|our)\s+way"
    r")\b"
)

_DESTINATION_CONNECTOR = re.compile(
    r"^(?:(?:on|back)\s+)?"
    r"(?:to|toward|towards|into|onto|through|across|along|past|beyond)\b"
)
_DIRECTIONAL_DESTINATIONS = frozenset(
    {
        "ahead",
        "back",
        "backward",
        "down",
        "east",
        "forward",
        "here",
        "home",
        "left",
        "north",
        "northeast",
        "northwest",
        "onward",
        "right",
        "south",
        "southeast",
        "southwest",
        "there",
        "up",
        "west",
    }
)
_DIRECT_OBJECT_MOVEMENT_VERBS = frozenset(
    {"climb", "descend", "enter", "exit", "follow", "leave"}
)
_NON_DESTINATION_VERB_STARTS = frozenset(
    {
        "ask",
        "check",
        "consider",
        "describe",
        "discuss",
        "examine",
        "find",
        "inspect",
        "know",
        "listen",
        "look",
        "observe",
        "request",
        "say",
        "see",
        "talk",
        "tell",
        "think",
        "watch",
        "wonder",
    }
)


def _normalize_text(value: str) -> str:
    normalized = str(value or "").lower().replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _starts_with_known_location(text: str, names: Iterable[str]) -> bool:
    destination = text
    for article in ("the ", "a ", "an ", "this ", "that ", "our ", "your "):
        if destination.startswith(article):
            destination = destination[len(article) :]
            break
    for name in names:
        normalized_name = _normalize_text(name)
        if not normalized_name or len(normalized_name) < 3:
            continue
        if destination == normalized_name or destination.startswith(
            normalized_name + " "
        ):
            return True
    return False


def classify_travel_intent(
    user_input: str, known_location_names: Iterable[str] = ()
) -> bool:
    """Recognize a leading movement command with a directional/place complement.

    This intentionally does not classify place or direction mentions inside
    questions, descriptions, or dialogue as movement. A recognized command is
    only a cue; canonical destination resolution and topology checks remain the
    responsibility of the travel-state guard.
    """
    normalized_input = _normalize_text(user_input)
    if not normalized_input:
        return False

    request_match = _LEADING_REQUEST.match(normalized_input)
    command = normalized_input[request_match.end() :] if request_match else normalized_input
    movement_match = _MOVEMENT_PREDICATE.match(command)
    if movement_match is None:
        return False

    verb = movement_match.group("verb").split()[0]
    complement = command[movement_match.end() :].strip()
    if not complement:
        return False

    first_word = complement.split()[0]
    if first_word in _DIRECTIONAL_DESTINATIONS:
        return True
    connector_match = _DESTINATION_CONNECTOR.match(complement)
    if connector_match:
        destination_phrase = complement[connector_match.end() :].strip()
        if not destination_phrase:
            return False
        destination_word = destination_phrase.split()[0]
        if destination_word in _NON_DESTINATION_VERB_STARTS:
            return False
        if destination_word.endswith("ing") and len(destination_word) > 5:
            return False
        return True
    if _starts_with_known_location(complement, known_location_names):
        return True
    return verb in _DIRECT_OBJECT_MOVEMENT_VERBS
