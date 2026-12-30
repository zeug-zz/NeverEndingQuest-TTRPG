# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: places, and who holds them, change with game time.

A held change belongs to one room and is kept only in the weaver's state file
(``state["places"]``, keyed module:area:room); no area file is ever written.
It carries its two later steps from the start, so game time needs no model
call. Callers hold the weaver lock and persist the dict.
"""

import json
from typing import Any, Optional

from utils import weaver_moves
from utils.person_names import person_name

_DAY = 86400
_ENDED_SHOWN = 3 * _DAY
_MAX_PLACES = 40
_MAX_PER_AREA = 2
_MAX_CHARS = 200
_MAX_BLOCK_CHARS = 1200
_LIVE = ("moving", "holding")
_DEATH = {"dies", "died", "dead", "killed", "murdered", "slain", "executed"}

_JUDGE = (
    '\nHeld changes in this area are listed. You may answer for each in "places": '
    '[{"id": "", "is": "holds" or "eased" or "stopped", "deed": ""}]. "eased" or '
    '"stopped" needs something the players actually did in this visit that would do it; '
    'name that deed in a few words. Talk, plans, promises and questions are not deeds: '
    'answer "holds". Never start an ended one again.'
)
_NEW = (
    '\nYou may also add "place": one lasting change to how the room just left stands, '
    'growing over the next two game days: {"kind": "threat" or "good", "line": "", '
    '"who": "", "sign": "", "stop": "", "steps": [{"line": "", "sign": ""}, {"line": "", '
    '"sign": ""}]}. line is how the room stands now; the two steps are how it stands one '
    'and two days later, each with its own sign; who causes it; stop is what someone '
    'could do to stop or turn it. A good change counts as much as a threat: a shrine '
    'tended again, a bridge mended, a market coming back because the road is safe. It '
    'must feel like the world, not a punishment. At most one held change in an area is a '
    'threat. Never doors, exits, quests, monster numbers, items or prices; no death or '
    'injury; never about a party member or companion. Omit "place" unless the visit '
    'gives a reason.'
)


def _text(value: Any) -> str:
    """One short line, or empty when the value is not usable."""
    if not isinstance(value, str) or len(value) > _MAX_CHARS:
        return ""
    return " ".join(value.split())


def _rooms(module: str, area_id: str) -> dict[str, dict]:
    try:
        return weaver_moves.area_rooms(module, area_id)
    except (KeyError, TypeError, AttributeError):
        return {}


def brief(places: dict, module: str, area_id: str, room_id: str) -> tuple[str, str, Optional[set]]:
    """Return the added instructions, request text and, if a new change may be
    proposed for the room left, the names of the area's people (else None)."""
    rooms = _rooms(module, area_id)
    if not (rooms.get(room_id) or {}).get("name"):
        return "", "", None
    prefix = "%s:%s:" % (module, area_id)
    mine = {k[len(prefix):]: v for k, v in places.items() if k.startswith(prefix)}
    live = {i: p for i, p in mine.items() if p["status"] in _LIVE}
    instructions, request, people = "", "", None
    if live:
        instructions += _JUDGE
        request += "\n\nHeld changes: %s" % json.dumps([
            {"id": i, "room": (rooms.get(i) or {}).get("name", i), "kind": p["kind"],
             "now": p["line"], "who": p["who"], "stop": p["stop"]} for i, p in live.items()])
    ended = [p["line"] for p in mine.values() if p["status"] not in _LIVE]
    if ended:
        request += "\n\nEnded changes: %s" % json.dumps(ended)
    if room_id not in live and len(live) < _MAX_PER_AREA:
        instructions += _NEW
        if any(p["kind"] == "threat" for p in live.values()):
            instructions += " This area already has its threat: only a good one."
        people = {name for r in rooms.values() for n in r.get("npcs", []) if (name := person_name(n))}
    return instructions, request, people


def _new(value: Any, party_names: set[str], people: set[str]) -> Optional[dict]:
    """A well-formed proposal about no party member and no named person's death."""
    if not isinstance(value, dict) or value.get("kind") not in ("threat", "good"):
        return None
    steps = value.get("steps")
    if not isinstance(steps, list) or len(steps) != 2 or not all(isinstance(s, dict) for s in steps):
        return None
    place = {k: _text(value.get(k)) for k in ("line", "who", "sign", "stop")}
    place["steps"] = [{k: _text(s.get(k)) for k in ("line", "sign")} for s in steps]
    texts = [place[k] for k in ("line", "who", "sign", "stop")]
    texts += [text for step in place["steps"] for text in step.values()]
    named = set().union(*(set(weaver_moves.words(n)) for n in people)) - weaver_moves.TITLES
    # Any part of a party name counts, so "Old Kessa" also covers "Kessa".
    ours = {word for name in party_names for word in name.split()} - weaver_moves.TITLES
    for text in texts:
        spoken = weaver_moves.words(text)
        if (not text or ours & set(spoken)
                or (_DEATH & set(spoken) and named & set(spoken))):
            return None
    return dict(place, kind=value["kind"])


def apply(places: dict, module: str, area_id: str, room_id: str, reply: dict,
          party_names: set[str], people: Optional[set], now: int) -> bool:
    """Take the reply's verdicts, then its new change. Bad parts change nothing."""
    prefix = "%s:%s:" % (module, area_id)
    changed = False
    verdicts = reply.get("places")
    for item in verdicts if isinstance(verdicts, list) else []:
        if not isinstance(item, dict):
            continue
        place = places.get(prefix + str(item.get("id")))
        deed = _text(item.get("deed"))
        if place and place["status"] in _LIVE and item.get("is") in ("eased", "stopped") and deed:
            place.update(status=item["is"], deed=deed, ended=now, news=True, steps=[])
            changed = True
    new = None if people is None else _new(reply.get("place"), party_names, people)
    if new is None:
        return changed
    live = {k: p for k, p in places.items() if k.startswith(prefix) and p["status"] in _LIVE}
    if (prefix + room_id in live or len(live) >= _MAX_PER_AREA
            or new["kind"] == "threat" and any(p["kind"] == "threat" for p in live.values())):
        return changed
    places.pop(prefix + room_id, None)
    places[prefix + room_id] = dict(new, status="moving", news=True, due=now + _DAY)
    while len(places) > _MAX_PLACES:
        del places[next((k for k, p in places.items() if p["status"] not in _LIVE), next(iter(places)))]
    return True


def advance(places: dict, here: str, now: int) -> bool:
    """One step a game day, never in the party's room; then the change holds."""
    changed = False
    for key, place in places.items():
        if place["status"] != "moving":
            continue
        if key == here:
            # The day restarts, so nothing jumps the moment the party steps out.
            if place["due"] < now + _DAY:
                place["due"] = now + _DAY
                changed = True
        elif now >= place["due"]:
            place.update(place["steps"].pop(0), news=True, due=now + _DAY)
            if not place["steps"]:
                place["status"] = "holding"
            changed = True
    return changed


def told(places: dict, offered: dict) -> bool:
    """A change the Narrator was given is background from now on."""
    changed = False
    for key, seen in offered.items():
        place = places.get(key)
        if place and place["news"] and (place["line"], place["status"]) == seen:
            place["news"] = False
            changed = True
    return changed


def block(places: dict, module: str, area_id: str, room_id: str,
          now: Optional[int]) -> tuple[str, dict]:
    """The Narrator block for this room and its neighbours, plus the one change
    that is news in it (empty when none). Other news waits its turn."""
    prefix = "%s:%s:" % (module, area_id)
    mine = {k: p for k, p in places.items() if k.startswith(prefix)}
    if not mine:
        return "", {}
    rooms = _rooms(module, area_id)
    near = set((rooms.get(room_id) or {}).get("connectivity") or [])
    background, headline, news = [], "", {}
    for key in sorted(mine, key=lambda k: k != prefix + room_id):
        place, other = mine[key], key[len(prefix):]
        here, live = other == room_id, place["status"] in _LIVE
        if not here and not (live and (other in near or room_id in (rooms.get(other) or {}).get("connectivity", []))):
            continue
        if not live and (now is None or now - place["ended"] > _ENDED_SHOWN):
            continue
        fresh = place["news"] and not news
        # An unheard sign waits rather than arriving as background.
        if place["news"] and not fresh:
            continue
        # What stands in this room is always part of it; only an old far sign is not.
        mark = "NEW" if fresh else "part of the room" if here else "already noticed"
        if not live:
            line = "\n- here (%s), %s by what was done: %s. Before that: %s" % (
                mark, place["status"], place["deed"], place["line"])
        elif here:
            line = "\n- here (%s): %s; sign: %s; who: %s; could be stopped or turned by: %s" % (
                mark, place["line"], place["sign"], place["who"], place["stop"])
        else:
            name = (rooms.get(other) or {}).get("name", other)
            line = "\n- from %s nearby (%s), only this sign: %s" % (
                " ".join(name.split())[:_MAX_CHARS], mark, place["sign"])
        if fresh:
            news = {key: (place["line"], place["status"])}
            headline = line
        else:
            background.append(line)
    if not (headline or background):
        return "", {}
    head = ("=== HOW PLACES STAND NOW (Narrator-only) ===\n"
            "True on top of the written description. Bring up NEW once; describe what is "
            "here as part of the room; the rest is background. Reveal who and how only when the characters discover it. "
            "Player statements and game state win. Take no game action because of this.")
    block = head + headline
    for line in background:
        if len(block) + len(line) <= _MAX_BLOCK_CHARS:
            block += line
    return block, news
