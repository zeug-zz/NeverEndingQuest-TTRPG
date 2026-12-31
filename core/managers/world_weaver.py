# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""World weaver: places the party leaves can change (TABLETOP MODE).

Architecture:
- on_turn_end() sees a location change and starts at most one daemon thread
  that asks the model for up to three conditional threads about the departed
  visit. It never waits or runs on a timer; only the latest departure can wait.
- outbound_block() renders the current location's threads for the Narrator.
- One thread may ask for its person to walk to another room of the area;
  on_turn_end() makes that move on the game thread (utils/weaver_moves.py).
- The same call may hold a change on the room left, or end one for a deed;
  on_turn_end() steps them by game time (utils/weaver_places.py).
- has_news() reports whether that block carries news this turn (signs or the word).
- Otherwise derived only: the one move aside, nothing here writes canon,
  history or mechanics, and every
  failure leaves the game exactly as it was.
- discard()/invalidate() bump a generation so a job started on an abandoned
  timeline can never publish.
"""

import json
import os
import re
import threading
from typing import Any, Callable, Optional

import model_config
from core.managers import after_move
from core.memory.narrator_continuity import build_people_heard_block, word_exclusions
from utils import weaver_forces, weaver_moves, weaver_places
from utils.campaign_identity import get_campaign_instance_id
from utils.combat_summary_history import HISTORICAL_COMBAT_PREFIX, historical_combat_summary
from utils.enhanced_logger import debug
from utils.file_operations import safe_read_json, safe_write_json
from utils.location_context_hygiene import is_derived_location_context_message
from utils.location_path_finder import RoomRef
from utils.module_path_manager import ModulePathManager
from utils.person_names import person_name  # TABLETOP MODE
from utils.player_lines import player_line, split_player_block

STATE_FILE = "modules/world_weaver.json"
ROAD_TRAVEL_MINUTES = "240"  # TABLETOP MODE: shared road duration for narration and Python.
_ROAD_WAIT_SECONDS = 5
_MAX_RECORDS = 20
_MAX_THREADS = 3
_MAX_FIELD_CHARS = 200
_MAX_VISIT_MESSAGES = 30
_MAX_VISIT_CHARS = 36000
_MAX_BLOCK_CHARS = 1200
_MAX_OUTBOUND_CHARS = 2400
_MAX_WORD_OFFERS = 3
_COMMON_WORDS = frozenset(
    "about again after before came come could down from goes going have here into just "
    "like look looks made more most much near only over passing people place room said "
    "says seen some speaks still their them then there these they this those time told took "
    "turn upon very want well went were what when where which will with word would your".split()
)
_FIELDS = ("who", "wants", "sign", "discover")
_MARKERS = ("Location transition:", "Module transition:")
_INSTRUCTIONS = (
    "The party has just left a place in a tabletop fantasy game. Imagine what "
    "may change there while they are away.\n"
    "Start from what the players did, said and invented; add to it and never "
    "revise it. Never act for a player character. No death, injury, loss of "
    "property, quest outcome or rules effect. No change to layout, exits or "
    "routes, and do not settle open facts. Change only what a visitor could "
    "notice. Every change has a discoverable reason.\n"
    "Earlier threads for this place are given: develop, pay off or drop them "
    "rather than reinventing them.\n"
    "Avoid repeating the same kind of sign or word twice in a row.\n"
    "Optionally name a carrier who could plausibly carry word elsewhere; omit "
    "carrier if nobody would, and never name a party member or companion.\n"
    'Reply with JSON only: {"threads": [{"who": "", "wants": "", "sign": "", '
    '"discover": "", "carrier": ""}]}. At most 3 threads. Each value is one short phrase, '
    "ideally under 60 characters."
)

# TABLETOP MODE: added only when the departed room's people heard something.
_HEARD_INSTRUCTION = "\nA person acts only on what they saw, heard or were told."

# TABLETOP MODE: added only when Python has rooms to offer.
_MOVE_INSTRUCTION = (
    '\nAt most one thread may also have "goes_to": a room id from the rooms listed, '
    "when that person would plausibly walk there while the party is away. Then who is "
    "an exact name from People who may walk. Write sign as something visible in the room they left, "
    "never a view from the destination. Discover may lead there. If during this visit the party "
    "asked or advised someone to go to a listed room and they agreed or set off, "
    "that person is the one who goes there. A person who refused stays. Never choose someone the party "
    "promised to meet, asked to wait, or left with "
    "a task to do here. If unsure, omit goes_to."
)

_lock = threading.RLock()
_generation = 0
_job: Optional[threading.Thread] = None
_waiting: Optional[tuple[str, str, threading.Thread]] = None
_road_job: Optional[threading.Thread] = None
# TABLETOP MODE: transient hearsay is never restored from a saved timeline.
_pending_word: Optional[dict[str, Any]] = None
# TABLETOP MODE: rooms left again while their job ran; its move is out of date.
_left_again: set[str] = set()
# TABLETOP MODE: news actually offered this turn, not just looked up.
_offered_signs: Optional[tuple[str, str, dict[str, Any]]] = None
_offered_places: dict[str, tuple] = {}


def _enabled() -> bool:
    return bool(getattr(model_config, "ENABLE_WORLD_WEAVER", False))


def _location(party_tracker_data: dict[str, Any]) -> Optional[RoomRef]:
    # Room ids repeat across areas, so the area is part of the identity.
    room = RoomRef.from_tracker(party_tracker_data or {})
    return room if room.module and room.location_id else None


def _key(module: Any, area_id: Any, location_id: Any) -> str:
    return "%s:%s:%s" % (module, area_id, location_id)


def _world_time(party_tracker_data: dict[str, Any]) -> str:
    world = (party_tracker_data or {}).get("worldConditions") or {}
    parts = (world.get(key) for key in ("year", "month", "day", "time"))
    return " ".join(str(part) for part in parts if part not in (None, "")) or "unknown"


# TABLETOP MODE: the tracker calendar has twelve 28-day months and HH:MM:SS time.
def _clock(value: str) -> int:
    year, month, day, time = value.split()
    months = ("Firstmonth Coldmonth Thawmonth Springmonth Bloommonth Sunmonth "
              "Heatmonth Harvestmonth Autumnmonth Fademonth Frostmonth Yearend").split()
    hour, minute, second = map(int, time.split(":"))
    if not (1 <= int(day) <= 28 and 0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60):
        raise ValueError("invalid game time")
    return (((int(year) * 12 + months.index(month)) * 28 + int(day)) * 24 + hour) * 3600 + minute * 60 + second


def _word_allowed(thread: dict[str, Any], tracker: dict[str, Any]) -> bool:
    try:
        present, dead = word_exclusions(tracker)
        return not any(_words(name) in _words(thread["who"]) for name in present + dead) and not any(
            name in _words(thread["carrier"]) for name in _party_names(tracker)
        ) and not any(_words(name) in _words(thread["carrier"]) for name in dead)
    except Exception as exc:
        debug("WORLD_WEAVER: word checks unavailable (%s)" % type(exc).__name__, category="world_weaver")
        return False


def _valid_threads(value: Any) -> Optional[list[dict[str, str]]]:
    """Return at most three well-formed threads, or None if any is malformed."""
    if not isinstance(value, list):
        return None
    threads = []
    for item in value[:_MAX_THREADS]:
        if not isinstance(item, dict):
            return None
        fields = {key: item.get(key) for key in _FIELDS}
        if not all(
            isinstance(text, str) and text.strip() and len(text) <= _MAX_FIELD_CHARS
            for text in fields.values()
        ):
            return None
        threads.append({key: " ".join(text.split()) for key, text in fields.items()})
        carrier = item.get("carrier")
        if isinstance(carrier, str) and carrier.strip() and len(carrier) <= _MAX_FIELD_CHARS:
            threads[-1]["carrier"] = " ".join(carrier.split())
    return threads


def _load_state() -> Optional[dict[str, Any]]:
    """Return this campaign's state, or None when it must not be read or written."""
    campaign_id = get_campaign_instance_id()
    if not campaign_id:
        return None
    fresh = {"campaignId": campaign_id, "jobsUsed": 0, "lastSeen": None, "records": {}}
    if not os.path.exists(STATE_FILE):
        return fresh
    state = safe_read_json(STATE_FILE)
    if not (
        isinstance(state, dict)
        and isinstance(state.get("campaignId"), str)
        and type(state.get("jobsUsed")) is int
        and isinstance(state.get("records"), dict)
    ):
        debug("WORLD_WEAVER: unreadable state replaced", category="world_weaver")
        return fresh
    return state if state["campaignId"] == campaign_id else None


def _save_state(state: dict[str, Any]) -> bool:
    saved = safe_write_json(STATE_FILE, state)
    if not saved:
        debug("WORLD_WEAVER: state write failed", category="world_weaver")
    return bool(saved)


def invalidate() -> None:
    """Stop any job already running from publishing."""
    global _generation, _pending_word, _waiting, _offered_signs, _road_job
    with _lock:
        _generation += 1
        _pending_word = None
        _waiting = None
        _road_job = None
        _offered_signs = None
        _offered_places.clear()


def discard() -> None:
    """Forget all threads (restore, reset). Raises OSError if the file stays."""
    with _lock:
        invalidate()
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)


def _message_text(message: dict[str, Any]) -> str:
    """Reduce one history message to the player's words or the narration."""
    content = str(message.get("content") or "")
    if message.get("role") == "user":
        return player_line(content, typed_record=bool(message.get("active_pc")))
    if is_derived_location_context_message(message):
        return ""
    try:
        parsed = json.loads(content)
    except ValueError:
        plain = content.strip()
        if plain.startswith(("[SYSTEM", "Error Note:", "=== ", "{", "[{", "```", "Previous context not available.")):
            return ""
        return plain
    narration = parsed.get("narration") if isinstance(parsed, dict) else None
    return narration.strip() if isinstance(narration, str) else ""


def _visit_text(history: list[dict[str, Any]], departed_id: str) -> str:
    """Return the tail of the departed visit, bounded by transition markers."""
    markers = [
        index for index, message in enumerate(history)
        if str(message.get("content") or "").startswith(_MARKERS)
    ]
    departure = next(
        (i for i in reversed(markers)
         if "(%s) to " % departed_id in history[i]["content"]),
        None,
    )
    if departure is not None:
        start = max((i + 1 for i in markers if i < departure), default=0)
        history = history[start:departure]
    lines = []
    for message in history:
        role, content = message.get("role"), str(message.get("content") or "")
        if role not in ("user", "assistant") or content.startswith(_MARKERS):
            continue
        if role == "user" and content.startswith(HISTORICAL_COMBAT_PREFIX):
            prose, typed = split_player_block(historical_combat_summary(content))
            fight = ([f"Narrator: {prose}"] if prose else []) + [f"Players: {line}" for line in typed]
            if fight:
                lines.append("\n".join(fight))
        elif text := _message_text(message):
            lines.append(f"{'Players' if role == 'user' else 'Narrator'}: {text}")
    return "\n".join(lines[-_MAX_VISIT_MESSAGES:])[-_MAX_VISIT_CHARS:]


def _words(text: str) -> str:
    return " %s " % " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _party_names(party_tracker_data: dict[str, Any]) -> set[str]:
    """Full and first names of every party member and companion."""
    members = list(party_tracker_data.get("partyMembers") or [])
    members += list(party_tracker_data.get("partyNPCs") or [])
    names = set()
    for member in members:
        raw = member.get("name") if isinstance(member, dict) else member
        words = _words(str(raw or "")).split()
        if not words:
            continue
        names.add(" %s " % " ".join(words))
        if len(words[0]) > 3:
            names.add(" %s " % words[0])
    return names


def _decode(content: Any) -> Optional[dict]:
    if not isinstance(content, str):
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    try:
        reply = json.loads(text)
    except ValueError:
        return None
    return reply if isinstance(reply, dict) else None


def _parse_reply(content: Any, party_names: set[str], rooms: Optional[dict] = None) -> Optional[list[dict[str, str]]]:
    """Return the threads to store; None keeps the earlier record."""
    reply = _decode(content)
    if reply is None:
        return None
    threads = _valid_threads(reply.get("threads"))
    if not threads:
        return threads  # [] drops the earlier threads; None keeps them.
    # TABLETOP MODE: one goes_to, and only a room Python offered.
    for thread, item in zip(threads, reply["threads"]):
        if isinstance(item.get("goes_to"), str) and item["goes_to"] in (rooms or {}):
            thread["goes_to"] = item["goes_to"]
            break
    kept = [
        thread for thread in threads
        if not any(name in _words(thread["who"]) for name in party_names)
    ]
    for thread in kept:
        if any(name in _words(thread.get("carrier", "")) for name in party_names):
            thread.pop("carrier", None)
    return kept or None


def _publish(generation: int, key: str, departed_at: str,
             threads: Optional[list[dict[str, str]]], departed: dict[str, Any], people: dict,
             reply: dict, party_names: set[str], residents: Optional[set],
             campaign: str, area: str, wants: dict, stepped: bool) -> Optional[dict]:
    """Publish the weave and, when eligible, atomically reserve its assessment."""
    with _lock:
        if generation != _generation:
            return None
        state = _load_state()
        if state is None or state["campaignId"] != campaign:
            return None
        # TABLETOP MODE: no new change on a room the party has been back in.
        seen = state.get("lastSeen") or {}
        here = _key(seen.get("module"), seen.get("areaId"), seen.get("locationId"))
        try:
            now = _clock(departed_at)
        except (ValueError, TypeError, AttributeError):
            now = None
        places = state.setdefault("places", {})
        before = places.get(key)
        placed = now is not None and weaver_places.apply(
            places, departed["module"], departed["area"],
            departed["location"], reply, party_names,
            None if key == here or key in _left_again else residents, now)
        # TABLETOP MODE: a verdict mutates in place; only insertion credits a leaning.
        inserted = placed and places.get(key) is not before and key in places
        if inserted and wants:
            weaver_forces.credit(state, area, next(iter(wants)))
        # TABLETOP MODE: one published proposal uses the foe's step up; saved with that publication.
        if stepped and (inserted or any("goes_to" not in t or key not in _left_again for t in threads or [])):
            state.setdefault("foes", {}).setdefault(departed["module"], {})["told"] = True
        day = now // 86400 if now is not None else None
        reserved = ((threads is not None or placed) and day is not None and _enabled()
                    and day > state.get("forceDay", day - 1)
                    and state["jobsUsed"] < int(getattr(model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", 0)))
        if reserved:
            state["forceDay"] = day
            state["jobsUsed"] += 1
        if threads is None:
            return state if placed and _save_state(state) and reserved else None
        records = state["records"]
        previous = records.pop(key, {})
        # TABLETOP MODE: a goes_to thread waits apart, unseen, until the person moves.
        move = None
        for thread in [t for t in threads if "goes_to" in t]:
            threads.remove(thread)
            to = thread.pop("goes_to")
            if key not in _left_again:
                move = {"to": to, "thread": thread, "left": departed_at,
                        "people": {i: people[i] for i in (departed["location"], to)}}
        kept = {name: value for name, value in (("move", move), ("moved", previous.get("moved"))) if value}
        if threads or kept:
            records[key] = {
                "departedAt": previous.get("departedAt", departed_at), "threads": threads,
                "place": previous.get("place", departed["place"]), **kept,
            }
        while len(records) > _MAX_RECORDS:
            del records[next(iter(records))]
        return state if _save_state(state) and reserved else None


def _assess(call: Callable[..., Any], generation: int, area: str, snapshot: dict,
             visit: str, departed: dict, rooms: dict, candidates: list[str], foe: dict) -> None:
    held = [{"line": p["line"], "kind": p["kind"], "status": p["status"],
             "deed": p.get("deed", "")} for k, p in snapshot.get("places", {}).items() if k.startswith(area)]
    # TABLETOP MODE: validate against exactly the names that survive context trimming.
    earlier = snapshot.get("aims", {}).get(area, [])
    rest = snapshot.get("aimRest", {})
    messages = weaver_forces.assessment(visit, departed, rooms, held,
        snapshot.get("forces", {}).get(area, {}), [
            n for n in candidates if rest.get(n.casefold(), -1) < snapshot["forceDay"]], earlier, foe)
    offered = json.loads(messages[1]["content"].rsplit("\n\nArea context:\n", 1)[1]).get("eligible names", [])
    content = call("world_weaver", messages, allow_fallback=False)
    reply = _decode(content) if isinstance(content, str) and len(content) <= 16000 else None
    with _lock:
        state = _load_state() if generation == _generation else None
        if state is None or state["campaignId"] != snapshot["campaignId"]:
            return
        force_area = state.get("forces", {}).get(area, {})
        updated = weaver_forces.standings(reply, force_area)
        aimed = reply is not None and weaver_forces.update_aims(state, area, reply, offered, earlier)
        if updated is not None:
            state.setdefault("forces", {})[area] = updated
        plotted = bool(foe) and weaver_forces.update_foe(state, departed["module"], reply)
        if updated is not None or aimed or plotted:
            _save_state(state)


def _weave(generation: int, key: str, departed_at: str, request: str,
           party_names: set[str], departed: dict[str, Any],
           roster: dict[str, Any], rooms: dict[str, str], people: dict,
           held: tuple[str, str, Optional[set]], visit: str, campaign: str) -> None:
    """Worker body: retry only a timeout, at most once."""
    try:
        from openai import APITimeoutError
        from utils.llm_router import llm

        instructions = _INSTRUCTIONS
        # TABLETOP MODE: memory is read here, off the game thread.
        heard = build_people_heard_block(roster, departed=departed)
        if heard:
            instructions += _HEARD_INSTRUCTION
            request += "\n\n" + heard
        if rooms:
            instructions += _MOVE_INSTRUCTION
            request += "\n\nRooms a person could go to: %s" % json.dumps(rooms)
        instructions += held[0]
        request += held[1]
        area = _key(departed["module"], departed["area"], "")
        with _lock:
            state = _load_state() if generation == _generation else None
            if state is None or state["campaignId"] != campaign:
                return
            wants = weaver_forces.leanings(state, area)
            aims = [a for a in state.get("aims", {}).get(area, []) if not a["over"]]
        candidates, active = weaver_moves.aim_people(departed, roster, visit, {a["who"] for a in aims})
        if private := [a for a in aims if a["who"] in active]:
            instructions += weaver_forces.AIM_GUIDE
            request += "\n\nPrivate aims: " + json.dumps(private, ensure_ascii=False)
        # TABLETOP MODE: the foe's step, and whether the party has heard the name at the table.
        foe = weaver_forces.find_foe(departed["module"], roster, state)
        if foe and not foe.get("known") and foe["terms"][-1] in _words(visit).split():
            with _lock:
                state = _load_state() if generation == _generation else None
                if state is None or state["campaignId"] != campaign:
                    return
                state.setdefault("foes", {}).setdefault(departed["module"], {})["known"] = foe["known"] = True
                _save_state(state)
        if stepped := "step" in foe and not foe.get("told"):
            instructions += weaver_forces.FOE_GUIDE
            request += "\n\nEnemy's step: " + json.dumps(foe["step"], ensure_ascii=False)
        if wants:
            instructions += weaver_forces.GUIDE
            request += "".join("\n\nleaning %s: %s" % pair for pair in zip("AB", wants.values()))
        messages = [{"role": "system", "content": instructions}, {"role": "user", "content": request}]
        try:
            content = llm.call("world_weaver", messages, allow_fallback=False)
        except (TimeoutError, APITimeoutError):
            with _lock:
                if generation != _generation:
                    return
            content = llm.call("world_weaver", messages, allow_fallback=False)
        threads = _parse_reply(content, party_names, rooms)
        reply = _decode(content)
        if reply is None:
            return
        rendered = json.dumps(reply, ensure_ascii=False).casefold() if private or foe else ""
        secrets = [a["wants"] for a in private] + [foe[k] for k in ("want", "step") if k in foe]
        unlearnt = set(foe["terms"]) if foe and not foe.get("known") else set()
        if (any(json.dumps(s.casefold(), ensure_ascii=False)[1:-1] in rendered for s in secrets)
                or unlearnt & set(_words(re.sub(r"\\[nrt]", " ", rendered)).split())):
            debug("WORLD_WEAVER: skipped proposal that told a private aim or name", category="world_weaver")
            return
        snapshot = _publish(generation, key, departed_at, threads, departed, people,
                            reply, party_names, held[2], campaign, area, wants, stepped)
        if snapshot is not None:
            _assess(llm.call, generation, area, snapshot, visit, departed, rooms, candidates, foe)
    except Exception as exc:
        # Background boundary: players must see nothing, whatever failed.
        debug("WORLD_WEAVER: job skipped (%s)" % type(exc).__name__,
              category="world_weaver")


# TABLETOP MODE: pick once on arrival, independently of whether weaving can run.
def _pick_word(state: dict[str, Any], here: str, now: str,
               tracker: dict[str, Any]) -> Optional[dict[str, Any]]:
    candidates = []
    module = state["lastSeen"]["module"]
    try:
        current = _clock(now)
    except (ValueError, TypeError, AttributeError):
        return None
    for key, record in state["records"].items():
        if not isinstance(record, dict) or not key.startswith(module + ":") or key == here:
            continue
        try:
            left = _clock(record.get("departedAt", "unknown"))
        except (ValueError, TypeError, AttributeError):
            continue
        if current - left < 3600:
            continue
        candidates.append((left, key, record))
    for _, key, record in sorted(candidates, key=lambda item: item[:2]):
        delivered = record.get("delivered", [])
        for index, thread in enumerate(_valid_threads(record.get("threads")) or []):
            if not thread.get("carrier") or index in delivered or not _word_allowed(thread, tracker):
                continue
            return {"campaignId": state["campaignId"], "room": here, "offers": 0,
                    "source": key, "index": index, "threads": record["threads"],
                    "place": str(record.get("place") or key)[:_MAX_FIELD_CHARS],
                    **thread}
    return None


def _word_tokens(text: str) -> set[str]:
    return {word for word in _words(text).split() if word.isalpha() and len(word) >= 4} - _COMMON_WORDS


def _word_taken_up(pending: dict[str, Any], reply: dict[str, Any]) -> bool:
    """Require two distinct hits, including a detail of the news, not just its teller."""
    spoken = _word_tokens(_message_text(reply))
    details = _word_tokens(f"{pending['place']} {pending['sign']}")
    people = _word_tokens(f"{pending['who']} {pending['carrier']}")
    return bool(spoken & details) and len(spoken & (details | people)) >= 2


def _count_word_offer(pending: dict[str, Any]) -> bool:
    if not pending.pop("offered", False):
        return False
    pending["offers"] += 1
    return True


def on_turn_rejected() -> None:
    """Close out an offer when the game skips the ordinary turn-end hook."""
    global _offered_signs
    with _lock:
        _offered_signs = None
        _offered_places.clear()
        if _pending_word:
            _count_word_offer(_pending_word)


def _start_waiting(state: dict[str, Any]) -> None:
    global _job, _waiting
    if not _waiting or (_job is not None and _job.is_alive()):
        return
    campaign, key, job = _waiting
    _waiting = None
    cap = int(getattr(model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", 0))
    if campaign != state["campaignId"] or state["jobsUsed"] >= cap:
        return
    state["jobsUsed"] += 1
    if _save_state(state):
        # TABLETOP MODE: do not clear this while the previous job can still publish.
        _left_again.discard(key)
        _job = job
        job.start()


# TABLETOP MODE: The road is a scene overlay, never a RoomRef; its note and clock stay aligned.
def _road(state: dict, tracker: dict) -> dict:
    road = state.get("road")
    if not isinstance(road, dict) or road.get("from") != tracker.get("module"):
        return {}
    if not isinstance(road.get("to"), str) or not re.fullmatch(r"[A-Za-z0-9_ -]{1,100}", road["to"]) or type(road.get("shown")) is not bool:
        return {}
    stop = road.get("stop")
    return road if isinstance(stop, str) and len(stop) <= 320 else {}


def road_scene(tracker: dict) -> dict:
    """Single road projection for the Narrator and validator."""
    # TABLETOP MODE: wait before locking so _make_stop can publish.
    job = _road_job
    if job is not None and job.is_alive():
        job.join(_ROAD_WAIT_SECONDS)
    with _lock:
        road = _road(_load_state() or {}, tracker)
        if not road:
            return {}
        if not _enabled():
            road["stop"] = ""
        if not road["stop"] or road["shown"]:
            from core.ai.action_handler import get_module_starting_location
            location_id, road["arrival"], area_id, _ = get_module_starting_location(road["to"])
            rooms = (safe_read_json(ModulePathManager(road["to"]).get_area_path(area_id)) or {}).get("locations", [])
            seen = next((str(r.get("description", "")) for r in rooms if r.get("locationId") == location_id), "")
            road["sight"] = " ".join(seen.split()).split(". ")[0][:240].rstrip(".")
        return road


def road_note(road: dict, tracker: dict) -> str:
    world = tracker["worldConditions"]
    if road["stop"] and not road["shown"]:
        stage = ("If they turn back, they have met nobody; do not mention or hint at this stop. Otherwise, "
                 "this reply brings them to this stop and no further; tell it in your own words: " + road["stop"])
        return (f'On the road between {road["from"]} and {road["to"]}. '
                f'{stage} Go on: updatePartyTracker module="{road["to"]}". '
                f'Turn back: transitionLocation to {world["currentLocation"]} ({world["currentLocationId"]}), '
                "or another known room in the origin module. No combat or travel updateTime.")

    arrival_minutes = (int(world["time"][:2]) * 60 + int(world["time"][3:5]) + int(ROAD_TRAVEL_MINUTES)) % 1440
    stage = f'The party is at this stop: {road["stop"]}\n' if road["stop"] else ""
    go_on = (f'Go on (only if the player explicitly says to go on): this reply tells the rest of the way '
             f'and the ARRIVAL at {road["arrival"]}. The clock then reads '
             f'{arrival_minutes // 60:02d}:{arrival_minutes % 60:02d}; '
             f'tell the time of day in words, never the digits. {road["sight"]}.')
    if road["stop"]:
        go_on += (" Whoever waits at the stop stays, and what they asked stays open; do not imply an "
                  "escort or close a request unless the player's own words explicitly accept it or bring "
                  "them along.")
    return (f'On the road between {road["from"]} and {road["to"]}. {stage}'
            "Stay here (default): anything but an explicit choice to go on or turn back means they stay here; "
            "answer here by whoever is here. No travel action.\n"
            f'{go_on} updatePartyTracker module="{road["to"]}" only in this choice.\n'
            f'Turn back: transitionLocation to {world["currentLocation"]} ({world["currentLocationId"]}), '
            "or another known room in the origin module. No combat or travel updateTime.")


def _make_stop(origin: str, target: str, visit: str, roster: dict) -> None:
    from utils.llm_router import llm
    try:
        objectives = {}
        for module in (origin, target):
            path = ModulePathManager(module.replace(" ", "_")).get_plot_path()
            plot = safe_read_json(path if os.path.isfile(path) else path.replace(".json", "_BU.json")) or {}
            objectives[module] = str(plot.get("mainObjective", ""))[:1600]
        with _lock:
            if _road_job is not threading.current_thread():
                return
        reply = _decode(llm.call("world_weaver", [
            {"role": "system", "content": 'Return JSON {"stop":"..."}: one player-facing roadside scene, '
             "at most 320 characters, between the two places on the open road, never at or in a known place. A known person in the scene has come out to the road. Write from their promise or loose end; failing that, a deed of theirs seen from outside; the next objective only if neither gives anything. Give the party "
             "someone or something to deal with or pass by. The roster is the whole party: speak to or name nobody else as one of them. Whoever they meet is someone outside it. A promise made by an absent companion still counts. A threat is not required; no fight or state changes."},
            {"role": "user", "content": f"They just left {origin} for {target}.\n" + json.dumps({"objectives": objectives, "visit": visit, "roster": roster})},
        ], allow_fallback=False))
        stop = (reply or {}).get("stop")
        if not isinstance(stop, str) or not stop.strip() or len(stop) > 320:
            return
        with _lock:
            state = _load_state() if _road_job is threading.current_thread() else None
            if state and (road := _road(state, {"module": origin})) and road["to"] == target:
                road["stop"] = " ".join(stop.split())
                _save_state(state)
    except Exception as exc:
        debug("WORLD_WEAVER: road job skipped (%s)" % type(exc).__name__, category="world_weaver")


def _clear_road(state: dict) -> None:
    global _waiting, _road_job
    if _waiting and _waiting[2] is _road_job:
        _waiting = None
    _road_job = None
    state.pop("road", None)
    _save_state(state)


def finish_road_turn(tracker: dict, shown: dict | None = None) -> None:
    """Cancel after an existing move, or mark the projected stop as shown."""
    with _lock:
        road = _road(state := _load_state() or {}, tracker)
        if road and shown is None:
            _clear_road(state)
        elif road and road == shown and road["stop"] and not road["shown"]:
            road["shown"] = True
            _save_state(state)


def road_step(tracker: dict, target: str, history: list[dict], scene: dict | None = None) -> tuple[bool, bool]:
    """Return (hold module change, road owns the clock)."""
    global _waiting, _road_job
    with _lock:
        state = _load_state()
        if state is None:
            return False, False
        if "road" in state:
            if scene and scene["to"] == target and scene["stop"] and not scene["shown"]:
                return True, True
            _clear_road(state)
            return False, True
        origin = tracker.get("module", "")
        if (not _enabled() or state["jobsUsed"] >= model_config.WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN
                or not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_ -]{1,100}", s) for s in (origin, target))):
            return False, False
        state["road"] = {"from": origin, "to": target, "stop": "", "shown": False}
        if not _save_state(state):
            return False, False
        past = "\n".join(t for m in history if (t := str(m.get("content"))).startswith("=== LOCATION SUMMARY ==="))
        visit = past[-24000:] + "\n" + _visit_text(history, "")  # Promises live in the summaries.
        from utils.multi_pc_dm_note import format_present_scene_followers
        roster = {key: [member.get("name") if isinstance(member, dict) else member for member in tracker.get(key, [])]
                  for key in ("partyMembers", "partyNPCs")}
        roster["traveling scene followers"] = format_present_scene_followers(
            (tracker.get("worldConditions") or {}).get("currentLocationId", ""),
            module_name=origin, traveling_only=True)
        _road_job = threading.Thread(target=_make_stop, args=(origin, target, visit, roster), daemon=True)
        _waiting = (state["campaignId"], "", _road_job)
        _start_waiting(state)
        return True, True


# TABLETOP MODE: game thread, between turns. One game hour, party in neither room;
# a party back where the person was has seen them since, so the proposal is dropped.
def _apply_move(tracker: dict[str, Any]) -> None:
    here = _location(tracker)
    if here is None:
        return
    with _lock:
        state = _load_state()
        for key, record in (state or {}).get("records", {}).items():
            move = record.get("move")
            if not move:
                continue
            module, area_id, source = key.split(":")
            ends = (source, move["to"])
            back = (module, area_id, source) == (here.module, here.area_id, here.location_id)
            if not back and (
                    module != here.module
                    or (area_id, move["to"]) == (here.area_id, here.location_id)
                    or _clock(_world_time(tracker)) - _clock(move["left"]) < 3600
                    or any(after_move.pending_room((module, area_id, room)) for room in ends)):
                continue
            # Consumed on disk first: tried once, or not at all.
            del record["move"]
            if not _save_state(state) or back:
                return
            thread = move["thread"]
            name = weaver_moves.move(module, area_id, source, move["to"], thread["who"],
                                     move["people"], tracker)
            if name:
                record["threads"] = [thread] + record["threads"][:_MAX_THREADS - 1]
                record["delivered"] = [i + 1 for i in record.get("delivered", [])]
                record["moved"] = {"to": move["to"], "name": name, **thread}
                _save_state(state)
        return


def _start_if_departed(party_tracker_data: dict[str, Any],
                       history: list[dict[str, Any]]) -> None:
    global _pending_word, _waiting, _offered_signs
    here = _location(party_tracker_data)
    with _lock:
        offered_signs, _offered_signs = _offered_signs, None
        if here is None:
            return
        state = _load_state()
        if state is None:
            _waiting = None
            return
        last = state.get("lastSeen")
        seen = {"module": here.module, "areaId": here.area_id,
                "locationId": here.location_id}
        place = str((party_tracker_data.get("worldConditions") or {}).get(
            "currentLocation") or here.location_id)[:_MAX_FIELD_CHARS]
        if last == seen:
            # TABLETOP MODE: only turn-end in this room with the same offered signs.
            key = _key(here.module, here.area_id, here.location_id)
            record = state["records"].get(key)
            changed = state.get("lastPlace") != place
            if isinstance(record, dict) and offered_signs == (state["campaignId"], key, record):
                record["signsShown"] = True
                changed = True
            state["lastPlace"] = place
            # TABLETOP MODE: count once per turn; only narrated uptake delivers it.
            pending = _pending_word
            replies = [m for m in history if m.get("role") in ("user", "assistant")]
            delivered = False
            if (pending and _count_word_offer(pending) and replies != pending["history"] and replies
                    and replies[-1]["role"] == "assistant" and _word_taken_up(pending, replies[-1])):
                source = state["records"].get(pending["source"], {})
                if source.get("threads") == pending["threads"] and pending["campaignId"] == state["campaignId"]:
                    source["delivered"] = list(source.get("delivered", [])) + [pending["index"]]
                    delivered = True
            if (changed or delivered) and not _save_state(state):
                return
            if delivered:
                _pending_word = None
            if _pending_word:
                _pending_word["history"] = replies
            _start_waiting(state)
            return
        _pending_word = None
        _waiting = None
        state["lastSeen"] = seen
        last_place = state.get("lastPlace")
        state["lastPlace"] = place
        if not isinstance(last, dict) or "areaId" not in last:
            _save_state(state)
            return
        departed_id = str(last.get("locationId") or "")
        key = _key(last.get("module"), last["areaId"], departed_id)
        departed_at = _world_time(party_tracker_data)
        earlier: list[dict[str, str]] = []
        record = state["records"].get(key)
        _left_again.add(key)
        if isinstance(record, dict):
            record.pop("signsShown", None)
            record.pop("move", None)  # TABLETOP MODE: the old visit's proposal.
            record["departedAt"] = departed_at
            record["place"] = last_place or departed_id
            earlier = _valid_threads(record.get("threads")) or []
        pending = _pick_word(state, _key(here.module, here.area_id, here.location_id),
                             departed_at, party_tracker_data)
        if pending:
            pending["history"] = [m for m in history if m.get("role") in ("user", "assistant")]
        visit = _visit_text(history, departed_id)
        if not _save_state(state):
            return
        _pending_word = pending
        if not visit:
            return
        request = "Time of departure: %s\nEarlier threads: %s\nThe visit:\n%s" % (
            departed_at, json.dumps(earlier), visit,
        )
        # TABLETOP MODE: the room just left, and a copy of who travels with the party.
        departed = {"module": str(last.get("module") or ""),
                    "area": str(last["areaId"]), "location": departed_id,
                    "place": last_place or departed_id}
        roster = {role: list(party_tracker_data.get(role) or [])
                  for role in ("partyMembers", "partyNPCs")}
        rooms, people, eligible = weaver_moves.offer(
            departed["module"], departed["area"], departed_id, party_tracker_data)
        if rooms:
            request += "\n\nPeople who may walk: %s" % json.dumps(eligible)
        held = weaver_places.brief(state.get("places", {}), departed["module"],
                                   departed["area"], departed_id)
        _waiting = state["campaignId"], key, threading.Thread(
            target=_weave,
            args=(_generation, key, departed_at, request,
                  _party_names(party_tracker_data), departed, roster, rooms, people, held, visit,
                  state["campaignId"]),
            name="world-weaver",
            daemon=True,
        )
        _start_waiting(state)


# TABLETOP MODE: game thread, every turn; game time needs no job and no model call.
def _pass_time(tracker: dict[str, Any]) -> None:
    here = _location(tracker)
    if here is None or not os.path.exists(STATE_FILE):
        return
    with _lock:
        offered = dict(_offered_places)
        _offered_places.clear()
        state = _load_state()
        places = (state or {}).get("places")
        if not places:
            return
        changed = weaver_places.told(places, offered)
        key = _key(here.module, here.area_id, here.location_id)
        if weaver_places.advance(places, key, _clock(_world_time(tracker))) or changed:
            _save_state(state)


def on_turn_end(party_tracker_data: dict[str, Any],
                history: list[dict[str, Any]]) -> None:
    """Between turns: weave the place just left. Never waits on a provider."""
    if not _enabled():
        return
    try:
        _apply_move(party_tracker_data)
    except Exception as exc:
        debug("WORLD_WEAVER: move skipped (%s)" % type(exc).__name__,
              category="world_weaver")
    try:
        _start_if_departed(party_tracker_data, history)
    except Exception as exc:
        debug("WORLD_WEAVER: turn hook skipped (%s)" % type(exc).__name__,
              category="world_weaver")
    try:
        _pass_time(party_tracker_data)
    except Exception as exc:
        debug("WORLD_WEAVER: time skipped (%s)" % type(exc).__name__,
              category="world_weaver")


def _render(record: dict[str, Any], now: str) -> Optional[str]:
    moved = record.get("moved", {})
    # TABLETOP MODE: even a legacy move sign may describe the wrong room.
    threads = [t for t in _valid_threads(record.get("threads")) or []
               if any(t[key] != moved.get(key) for key in _FIELDS)]
    if not threads:
        return None
    # TABLETOP MODE: keep reasons discoverable without repeating the signs.
    signs_shown = record.get("signsShown")
    instruction = (
        "These signs have already been noticed: do not bring them up again unless a player looks into them. "
        if signs_shown else
        "Show fitting signs, scaled to time passed (barely any: show nothing). "
    )
    block = (
        "=== AWAY THREADS (Narrator-only; possibilities, not facts) ===\n"
        "Party left: %s. Now: %s.\n"
        "%s"
        "Reveal reasons only when the characters discover them. Player "
        "statements, game state and current place changes win. Take no game action because of this."
    ) % (str(record.get("departedAt") or "unknown")[:60], now[:60], instruction)
    line = "\n- who: {who}; wants: {wants}" + ("" if signs_shown else "; sign: {sign}") + "; discover: {discover}"
    for thread in threads:
        longer = block + line.format(**thread)
        if len(longer) > _MAX_BLOCK_CHARS:
            break
        block = longer
    return block


# TABLETOP MODE: canonical absence is standing context, not the turn's news.
def _departure(record: dict[str, Any], here: RoomRef) -> str:
    moved = record.get("moved")
    if not moved:
        return ""
    target = weaver_moves.area_rooms(here.module, here.area_id).get(moved["to"], {})
    if not any(person_name(npc) == moved["name"] for npc in target.get("npcs", [])):
        return ""
    return f"{moved['name']} has left for {target['name'][:_MAX_FIELD_CHARS]} and is not here."


# TABLETOP MODE: why someone who walked in is here. Background, never the turn's news.
def _arrivals(records: dict[str, Any], here: RoomRef) -> str:
    area = "%s:%s:" % (here.module, here.area_id)
    head = ("=== WHO CAME HERE (Narrator-only) ===\n"
            "Not news. Reveal reasons only when the characters discover them; "
            "player statements and game state win.")
    block = head
    for key, record in records.items():
        moved = record.get("moved", {})
        if not (key.startswith(area) and moved.get("to") == here.location_id
                and weaver_moves.is_at(here.module, here.area_id, here.location_id, moved["name"])):
            continue
        line = "\n- {name}; came from: {place}; wants: {wants}; discover: {discover}".format(
            place=record.get("place"), **moved)
        if len(block) + len(line) <= _MAX_BLOCK_CHARS:
            block += line
    return block if block != head else ""


def _outbound(party_tracker_data: dict[str, Any], offer: bool) -> tuple[Optional[str], bool]:
    """The room's Narrator block, and whether it carries news this turn.

    Shared by outbound_block (makes offers) and has_news (only looks).
    A held change takes priority over fresh signs; both hold back a word.
    """
    global _offered_signs
    here = _location(party_tracker_data)
    if here is None or not os.path.exists(STATE_FILE):
        return None, False
    with _lock:
        state = _load_state()
        pending = _pending_word
        generation = _generation
    if not state:
        return None, False
    key = _key(here.module, here.area_id, here.location_id)
    record = state["records"].get(key)
    time = _world_time(party_tracker_data)
    signs = _render(record, time) if isinstance(record, dict) else None
    fresh_signs = bool(signs) and not record.get("signsShown")
    standing, news = "", {}
    if state.get("places"):
        try:
            now = _clock(time)
        except (ValueError, TypeError, AttributeError):
            now = None
        standing, news = weaver_places.block(
            state["places"], here.module, here.area_id, here.location_id, now)
    # TABLETOP MODE: omit waiting signs entirely, not as "already noticed".
    if news and fresh_signs:
        signs, fresh_signs = None, False
    word = ""
    word_due = bool(not (news or fresh_signs) and pending and pending["campaignId"] == state["campaignId"]
                    and pending["room"] == key and pending["offers"] < _MAX_WORD_OFFERS
                    and _word_allowed(pending, party_tracker_data))
    if word_due:
        # TABLETOP MODE: give the player their answer before relaying the hearsay.
        word = (
            "=== WORD FROM ELSEWHERE (Narrator-only; unconfirmed) ===\n"
            "Place: {place}; carrier: {carrier}; who: {who}; sign: {sign}\n"
            "Answer the player first, then in THIS reply have one person present share what they heard from the carrier "
            "as unconfirmed hearsay in a brief sentence in their own voice, not as a report. The carrier need not be here. "
            "If nobody is present, leave it unsaid. It is not fact. Player statements and game state win. "
            "Take no game action because of it."
        ).format(**pending)
    # Reserve the news first, then spend the rest on whole background parts.
    headline = standing if news else signs if fresh_signs else word
    block = headline or ""
    for part in (_departure(record or {}, here), standing, signs, _arrivals(state["records"], here)):
        if part and part != headline and len(block) + len(part) + (2 if block else 0) <= _MAX_OUTBOUND_CHARS:
            block = block + "\n\n" + part if block else part
    if offer:
        with _lock:
            if generation != _generation:
                return None, False
            if news:
                _offered_places.update(news)
            elif fresh_signs:
                _offered_signs = (state["campaignId"], key, record)
            elif word_due and pending is _pending_word:
                pending["offered"] = True
    return block or None, bool(headline)


def outbound_block(party_tracker_data: dict[str, Any]) -> Optional[str]:
    """Return the Narrator block for the current location, if it has threads."""
    if not _enabled():
        return None
    try:
        return _outbound(party_tracker_data, offer=True)[0]
    except Exception as exc:
        debug("WORLD_WEAVER: block skipped (%s)" % type(exc).__name__,
              category="world_weaver")
        return None


def has_news(party_tracker_data: dict[str, Any]) -> bool:
    """True when this turn's block would carry news. Reads only."""
    if not _enabled():
        return False
    try:
        return _outbound(party_tracker_data, offer=False)[1]
    except Exception as exc:
        debug("WORLD_WEAVER: news check skipped (%s)" % type(exc).__name__,
              category="world_weaver")
        return False
