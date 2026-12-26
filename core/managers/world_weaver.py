# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""World weaver: places the party leaves can change (TABLETOP MODE).

Architecture:
- on_turn_end() sees a location change and starts at most one daemon thread
  that asks the model for up to three conditional threads about the departed
  visit. It never waits, queues, retries or runs on a timer.
- outbound_block() renders the current location's threads for the Narrator.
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
from core.memory.narrator_continuity import build_people_heard_block
from utils.campaign_identity import get_campaign_instance_id
from utils.enhanced_logger import debug
from utils.file_operations import safe_read_json, safe_write_json
from utils.location_context_hygiene import is_derived_location_context_message
from utils.location_path_finder import RoomRef

STATE_FILE = "modules/world_weaver.json"
_MAX_RECORDS = 20
_MAX_THREADS = 3
_MAX_FIELD_CHARS = 200
_MAX_VISIT_MESSAGES = 20
_MAX_VISIT_CHARS = 6000
_MAX_BLOCK_CHARS = 1200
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
    'Reply with JSON only: {"threads": [{"who": "", "wants": "", "sign": "", '
    '"discover": ""}]}. At most 3 threads. Each value is one short phrase, '
    "ideally under 60 characters."
)

# TABLETOP MODE: added only when the departed room's people heard something.
_HEARD_INSTRUCTION = "\nA person acts only on what they saw, heard or were told."

_lock = threading.RLock()
_generation = 0
_job: Optional[threading.Thread] = None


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
    global _generation
    with _lock:
        _generation += 1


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
        if content.startswith("Dungeon Master Note:"):
            content = content.partition("Player:")[2]
        return content.strip()
    try:
        parsed = json.loads(content)
    except ValueError:
        return content.strip()
    if not isinstance(parsed, dict):
        return content.strip()
    return str(parsed.get("narration") or "").strip()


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
        if message.get("role") not in ("user", "assistant"):
            continue
        if is_derived_location_context_message(message):
            continue
        if str(message.get("content") or "").startswith(_MARKERS):
            continue
        text = _message_text(message)
        if text:
            speaker = "Players" if message["role"] == "user" else "Narrator"
            lines.append("%s: %s" % (speaker, text))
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
    return kept or None


def _publish(generation: int, key: str, departed_at: str,
             threads: list[dict[str, str]]) -> None:
    with _lock:
        if generation != _generation:
            return
        state = _load_state()
        if state is None:
            return
        records = state["records"]
        records.pop(key, None)
        if threads:
            records[key] = {"departedAt": departed_at, "threads": threads}
        while len(records) > _MAX_RECORDS:
            del records[next(iter(records))]
        _save_state(state)


def _weave(generation: int, key: str, departed_at: str, request: str,
           party_names: set[str], departed: dict[str, str],
           roster: dict[str, Any]) -> None:
    """Worker body: one provider attempt; any failure changes nothing."""
    try:
        from utils.llm_router import llm

        instructions = _INSTRUCTIONS
        # TABLETOP MODE: memory is read here, off the game thread.
        heard = build_people_heard_block(roster, departed=departed)
        if heard:
            instructions += _HEARD_INSTRUCTION
            request += "\n\n" + heard
        content = llm.call(
            "world_weaver",
            [
                {"role": "system", "content": instructions},
                {"role": "user", "content": request},
            ],
            allow_fallback=False,
        )
        threads = _parse_reply(content, party_names)
        if threads is not None:
            _publish(generation, key, departed_at, threads)
    except Exception as exc:
        # Background boundary: players must see nothing, whatever failed.
        debug("WORLD_WEAVER: job skipped (%s)" % type(exc).__name__,
              category="world_weaver")


def _start_if_departed(party_tracker_data: dict[str, Any],
                       history: list[dict[str, Any]]) -> None:
    global _job
    here = _location(party_tracker_data)
    if here is None:
        return
    with _lock:
        state = _load_state()
        if state is None:
            return
        last = state.get("lastSeen")
        seen = {"module": here.module, "areaId": here.area_id,
                "locationId": here.location_id}
        if last == seen:
            # TABLETOP MODE: offer signs only until the first turn spent here ends.
            record = state["records"].get(_key(here.module, here.area_id, here.location_id))
            if isinstance(record, dict) and not record.get("signsShown"):
                record["signsShown"] = True
                _save_state(state)
            return
        state["lastSeen"] = seen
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
            earlier = _valid_threads(record.get("threads")) or []
        visit = _visit_text(history, departed_id)
        cap = int(getattr(model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", 0))
        busy = _job is not None and _job.is_alive()
        start = bool(visit) and not busy and state["jobsUsed"] < cap
        if start:
            state["jobsUsed"] += 1
        # The job is counted on disk before its call, or not made at all.
        if not _save_state(state) or not start:
            return
        request = "Time of departure: %s\nEarlier threads: %s\nThe visit:\n%s" % (
            departed_at, json.dumps(earlier), visit,
        )
        # TABLETOP MODE: the room just left, and a copy of who travels with the party.
        departed = {"module": str(last.get("module") or ""),
                    "area": str(last["areaId"]), "location": departed_id}
        roster = {role: list(party_tracker_data.get(role) or [])
                  for role in ("partyMembers", "partyNPCs")}
        _job = threading.Thread(
            target=_weave,
            args=(_generation, key, departed_at, request,
                  _party_names(party_tracker_data), departed, roster),
            name="world-weaver",
            daemon=True,
        )
        _job.start()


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


def outbound_block(party_tracker_data: dict[str, Any]) -> Optional[str]:
    """Return the Narrator block for the current location, if it has threads."""
    if not _enabled():
        return None
    try:
        here = _location(party_tracker_data)
        if here is None or not os.path.exists(STATE_FILE):
            return None
        with _lock:
            state = _load_state()
        key = _key(here.module, here.area_id, here.location_id)
        record = state["records"].get(key) if state else None
        if not isinstance(record, dict):
            return None
        return _render(record, _world_time(party_tracker_data))
    except Exception as exc:
        debug("WORLD_WEAVER: block skipped (%s)" % type(exc).__name__,
              category="world_weaver")
        return None
