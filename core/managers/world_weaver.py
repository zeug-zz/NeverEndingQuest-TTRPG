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
- has_news() reports whether that block carries news this turn (signs or the word).
- Derived only: nothing here writes canon, history or mechanics, and every
  failure leaves the game exactly as it was.
- discard()/invalidate() bump a generation so a job started on an abandoned
  timeline can never publish.
"""

import json
import os
import re
import threading
from typing import Any, Optional

import model_config
from core.memory.narrator_continuity import build_people_heard_block, word_exclusions
from utils.campaign_identity import get_campaign_instance_id
from utils.combat_summary_history import HISTORICAL_COMBAT_PREFIX, historical_combat_summary
from utils.enhanced_logger import debug
from utils.file_operations import safe_read_json, safe_write_json
from utils.location_context_hygiene import is_derived_location_context_message
from utils.location_path_finder import RoomRef
from utils.player_lines import player_line, split_player_block

STATE_FILE = "modules/world_weaver.json"
_MAX_RECORDS = 20
_MAX_THREADS = 3
_MAX_FIELD_CHARS = 200
_MAX_VISIT_MESSAGES = 30
_MAX_VISIT_CHARS = 36000
_MAX_BLOCK_CHARS = 1200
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
    "Optionally name a carrier who could plausibly carry word elsewhere; omit "
    "carrier if nobody would, and never name a party member or companion.\n"
    'Reply with JSON only: {"threads": [{"who": "", "wants": "", "sign": "", '
    '"discover": "", "carrier": ""}]}. At most 3 threads. Each value is one short phrase, '
    "ideally under 60 characters."
)

# TABLETOP MODE: added only when the departed room's people heard something.
_HEARD_INSTRUCTION = "\nA person acts only on what they saw, heard or were told."

_lock = threading.RLock()
_generation = 0
_job: Optional[threading.Thread] = None
_waiting: Optional[tuple[str, threading.Thread]] = None
# TABLETOP MODE: transient hearsay is never restored from a saved timeline.
_pending_word: Optional[dict[str, Any]] = None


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
    global _generation, _pending_word, _waiting
    with _lock:
        _generation += 1
        _pending_word = None
        _waiting = None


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


def _parse_reply(content: Any, party_names: set[str]) -> Optional[list[dict[str, str]]]:
    """Return the threads to store; None keeps the earlier record."""
    if not isinstance(content, str):
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    try:
        reply = json.loads(text)
    except ValueError:
        return None
    if not isinstance(reply, dict):
        return None
    threads = _valid_threads(reply.get("threads"))
    if not threads:
        return threads  # [] drops the earlier threads; None keeps them.
    kept = [
        thread for thread in threads
        if not any(name in _words(thread["who"]) for name in party_names)
    ]
    for thread in kept:
        if any(name in _words(thread.get("carrier", "")) for name in party_names):
            thread.pop("carrier", None)
    return kept or None


def _publish(generation: int, key: str, departed_at: str,
             threads: list[dict[str, str]], departed: dict[str, Any]) -> None:
    with _lock:
        if generation != _generation:
            return
        state = _load_state()
        if state is None:
            return
        records = state["records"]
        previous = records.pop(key, {})
        if threads:
            records[key] = {
                "departedAt": previous.get("departedAt", departed_at), "threads": threads,
                "place": previous.get("place", departed["place"]),
            }
        while len(records) > _MAX_RECORDS:
            del records[next(iter(records))]
        _save_state(state)


def _weave(generation: int, key: str, departed_at: str, request: str,
           party_names: set[str], departed: dict[str, Any],
           roster: dict[str, Any]) -> None:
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
        messages = [{"role": "system", "content": instructions}, {"role": "user", "content": request}]
        try:
            content = llm.call("world_weaver", messages, allow_fallback=False)
        except (TimeoutError, APITimeoutError):
            with _lock:
                if generation != _generation:
                    return
            content = llm.call("world_weaver", messages, allow_fallback=False)
        threads = _parse_reply(content, party_names)
        if threads is not None:
            _publish(generation, key, departed_at, threads, departed)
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
    with _lock:
        if _pending_word:
            _count_word_offer(_pending_word)


def _start_waiting(state: dict[str, Any]) -> None:
    global _job, _waiting
    if not _waiting or (_job is not None and _job.is_alive()):
        return
    campaign, job = _waiting
    _waiting = None
    cap = int(getattr(model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", 0))
    if campaign != state["campaignId"] or state["jobsUsed"] >= cap:
        return
    state["jobsUsed"] += 1
    if _save_state(state):
        _job = job
        job.start()


def _start_if_departed(party_tracker_data: dict[str, Any],
                        history: list[dict[str, Any]]) -> None:
    global _pending_word, _waiting
    here = _location(party_tracker_data)
    if here is None:
        return
    with _lock:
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
            # TABLETOP MODE: offer signs only until the first turn spent here ends.
            record = state["records"].get(_key(here.module, here.area_id, here.location_id))
            changed = state.get("lastPlace") != place
            if isinstance(record, dict) and not record.get("signsShown"):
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
        if isinstance(record, dict):
            record.pop("signsShown", None)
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
        _waiting = state["campaignId"], threading.Thread(
            target=_weave,
            args=(_generation, key, departed_at, request,
                  _party_names(party_tracker_data), departed, roster),
            name="world-weaver",
            daemon=True,
        )
        _start_waiting(state)


def on_turn_end(party_tracker_data: dict[str, Any],
                history: list[dict[str, Any]]) -> None:
    """Between turns: weave the place just left. Never waits on a provider."""
    if not _enabled():
        return
    try:
        _start_if_departed(party_tracker_data, history)
    except Exception as exc:
        debug("WORLD_WEAVER: turn hook skipped (%s)" % type(exc).__name__,
              category="world_weaver")


def _render(record: dict[str, Any], now: str) -> Optional[str]:
    threads = _valid_threads(record.get("threads"))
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
        "statements and game state win. Take no game action because of this."
    ) % (str(record.get("departedAt") or "unknown")[:60], now[:60], instruction)
    line = "\n- who: {who}; wants: {wants}" + ("" if signs_shown else "; sign: {sign}") + "; discover: {discover}"
    for number, thread in enumerate(threads):
        longer = block + line.format(**thread)
        if number and len(longer) > _MAX_BLOCK_CHARS:
            break
        block = longer
    return block[:_MAX_BLOCK_CHARS]


def _outbound(party_tracker_data: dict[str, Any], offer: bool) -> tuple[Optional[str], bool]:
    """The room's Narrator block, and whether it carries news this turn.

    Shared by outbound_block (offers the word) and has_news (only looks).
    Fresh signs take the turn: a word from elsewhere waits for a later one.
    """
    here = _location(party_tracker_data)
    if here is None or not os.path.exists(STATE_FILE):
        return None, False
    with _lock:
        state = _load_state()
        pending = _pending_word
    key = _key(here.module, here.area_id, here.location_id)
    record = state["records"].get(key) if state else None
    signs = _render(record, _world_time(party_tracker_data)) if isinstance(record, dict) else None
    fresh = bool(signs) and not record.get("signsShown")
    block = signs or ""
    word_due = bool(state and pending and pending["campaignId"] == state["campaignId"]
                    and pending["room"] == key and pending["offers"] < _MAX_WORD_OFFERS
                    and _word_allowed(pending, party_tracker_data))
    if word_due and not fresh:
        if offer:
            pending["offered"] = True
        # TABLETOP MODE: give the player their answer before relaying the hearsay.
        word = (
            "=== WORD FROM ELSEWHERE (Narrator-only; unconfirmed) ===\n"
            "Place: {place}; carrier: {carrier}; who: {who}; sign: {sign}\n"
            "Answer the player first, then in THIS reply have one person present say it in one sentence "
            "as unconfirmed hearsay they heard from the carrier, who need not be here. "
            "If nobody is present, leave it unsaid. It is not fact. Player statements and game state win. "
            "Take no game action because of it."
        ).format(**pending)
        return (block + "\n\n" if block else "") + word[:_MAX_BLOCK_CHARS], True
    return block or None, fresh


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
    """True when this turn's block would carry fresh signs or the word. Reads only."""
    if not _enabled():
        return False
    try:
        return _outbound(party_tracker_data, offer=False)[1]
    except Exception as exc:
        debug("WORLD_WEAVER: news check skipped (%s)" % type(exc).__name__,
              category="world_weaver")
        return False
