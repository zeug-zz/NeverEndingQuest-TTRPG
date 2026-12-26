# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Plain roll request lines for replies whose narration does not ask."""

import re
from typing import Any, Dict, List

from utils.save_roll_contract import validate_request_roll_parameters

_ABILITIES = {
    "str": "Strength",
    "dex": "Dexterity",
    "con": "Constitution",
    "int": "Intelligence",
    "wis": "Wisdom",
    "cha": "Charisma",
}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.casefold())) + " "


def _term(params: Dict[str, Any]) -> str:
    """Return the skill or full ability name the roll uses."""
    if params["rollType"] == "skill_check":
        words = str(params["skill"]).replace("_", " ").split()
        return " ".join(
            word.lower() if word.lower() == "of" else word.capitalize()
            for word in words
        )
    ability = str(params["ability"]).strip()
    return _ABILITIES.get(ability.casefold()[:3], ability.capitalize())


def _asks(narration: str, params: Dict[str, Any], only_request: bool) -> bool:
    """True only when one sentence plainly asks this character for this roll.

    The sentence needs "roll <skill or ability>", or "roll"/"make"/"give me" with
    the skill or ability and "check"/"save"; "save" for saving throws; and the
    character's first name. With a single request "you" may stand in for it.
    """
    term = _words(_term(params))
    first_name = _words(str(params["characterName"]).split()[0])
    is_save = params["rollType"] == "saving_throw"
    for sentence in _SENTENCE_END.split(narration):
        words = _words(sentence)
        kind = " save " in words or " saving throw " in words
        verb = any(v in words for v in (" roll ", " make ", " give me "))
        direct = any(f" roll{a}{term}" in words for a in ("", " a", " an"))
        asked = direct or (verb and (kind or " check " in words))
        addressed = first_name in words or (only_request and " you " in words)
        if asked and term in words and addressed and (kind or not is_save):
            return True
    return False


def _line(params: Dict[str, Any]) -> str:
    term = _term(params)
    suffix = "saving throw" if params["rollType"] == "saving_throw" else "check"
    article = "an" if term[0] in "AEIOU" else "a"
    advantage = params.get("advantage")
    extra = f" with {advantage}" if advantage in ("advantage", "disadvantage") else ""
    return (
        f"{params['characterName'].strip()}, roll {article} {term} {suffix}"
        f"{extra} (DC {params['dc']})."
    )


def missing_roll_lines(actions: List[Any], narration: str) -> List[str]:
    """Return one line per valid requestRoll the narration does not ask for."""
    requests = [
        action.get("parameters")
        for action in actions
        if isinstance(action, dict) and action.get("action") == "requestRoll"
    ]
    valid = [p for p in requests if validate_request_roll_parameters(p)[0]]
    lines = [_line(p) for p in valid if not _asks(narration, p, len(valid) == 1)]
    return list(dict.fromkeys(lines))
