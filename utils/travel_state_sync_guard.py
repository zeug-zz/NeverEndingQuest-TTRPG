# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Travel State Sync Guard - Deterministic travel narration/state validation
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

Ensures clear travel-intent narration does not drift from persisted location state.
"""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from utils.travel_intent_cues import classify_travel_intent


_ARRIVAL_PATTERNS = [
    r"\barriv(?:e|es|ed|ing)\b",
    r"\breach(?:es|ed|ing)?\b",
    r"\bemerge(?:s|d|ing)?\b",
    r"\benter(?:s|ed|ing)?\b",
    r"\bstep(?:s|ped|ping)?\s+(?:into|through|up|down)\b",
    r"\bknock(?:s|ed|ing)?\s+(?:on|at)\b",
]


_PROGRESS_PATTERNS = [
    r"\btoward(?:s)?\b",
    r"\bon\s+(?:the\s+)?way\s+to\b",
    r"\bmaking\s+(?:your|our)\s+way\s+to\b",
    r"\bheading\s+to\b",
    r"\btravel(?:s|ed|ing)?\s+to\b",
]


_SCENE_PRESENCE_PATTERNS = [
    r"\byou\s+(?:are|stand|remain|wait)(?:\s+now)?\s+(?:in|inside|within|at)\b",
    r"\bthe\s+party\s+(?:is|stands|remains)\s+(?:in|inside|within|at)\b",
    r"\bcurrently\s+(?:in|at)\b",
]


_DEPARTURE_PATTERNS = [
    r"\bfrom\b",
    r"\bleave(?:s|s|d|ing)?\b",
    r"\bexit(?:s|ed|ing)?\b",
]


_BLOCKER_OR_ABORT_PATTERNS = [
    r"\bblocked\b",
    r"\bcannot\b",
    r"\bcan't\b",
    r"\bunable\b",
    r"\bimpassable\b",
    r"\bno\s+(?:path|way|route)\b",
    r"\bdead\s+end\b",
    r"\bsealed\b",
    r"\bloops?\b",
    r"\bback\s+where\s+(?:you|we)\s+started\b",
    r"\bremain(?:s|ed)?\s+(?:at|here)\b",
    r"\bstill\s+(?:at|here)\b",
]


_CLARIFICATION_PATTERNS = [
    r"\bwhich\s+(?:path|way|route|direction)\b",
    r"\bwhere\s+(?:do|would)\s+(?:you|we)\b",
    r"\bchoose\s+(?:a|the)?\s*(?:path|route|direction|destination)\b",
    r"\bclarify\b",
    r"\bdo\s+you\s+want\s+to\b",
]


def _normalize_text(value: str) -> str:
    """Normalize freeform text to lowercase alphanumeric tokens."""
    lowered = value.lower().strip()
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    lowered = re.sub(r"\s+", " ", lowered)
    return lowered.strip()


def _contains_any_pattern(text: str, patterns: List[str]) -> bool:
    """Return True when any regex pattern matches text."""
    return any(re.search(pattern, text) for pattern in patterns)


def _has_transition_location_action(response_json: Dict[str, Any]) -> bool:
    """Return True if response actions include transitionLocation."""
    actions = response_json.get("actions", [])
    if not isinstance(actions, list):
        return False

    for action in actions:
        if isinstance(action, dict) and action.get("action") == "transitionLocation":
            return True
    return False


def _extract_location_mentions(normalized_narration: str, known_location_names: List[str]) -> Set[str]:
    """Return normalized known location names explicitly mentioned in narration."""
    mentions: Set[str] = set()
    padded_narration = f" {normalized_narration} "
    for location_name in known_location_names:
        normalized_name = _normalize_text(location_name)
        if not normalized_name or len(normalized_name) < 3:
            continue
        if f" {normalized_name} " in padded_narration:
            mentions.add(normalized_name)
    return mentions


def _build_location_catalog(known_locations: Optional[List[Dict[str, Any]]], known_location_names: Optional[List[str]]) -> Dict[str, Dict[str, str]]:
    """Build normalized location catalog keyed by normalized location name."""
    catalog: Dict[str, Dict[str, str]] = {}
    ambiguous_aliases: Set[str] = set()

    def _register_alias(alias_raw: str, entry: Dict[str, str]) -> None:
        normalized_alias = _normalize_text(alias_raw)
        if not normalized_alias:
            return

        existing_entry = catalog.get(normalized_alias)
        if existing_entry is None:
            catalog[normalized_alias] = dict(entry)
            return

        existing_id = str(existing_entry.get("id", "") or "").strip()
        new_id = str(entry.get("id", "") or "").strip()
        if existing_id and new_id and existing_id != new_id:
            ambiguous_aliases.add(normalized_alias)
            return

        if not existing_id and new_id:
            catalog[normalized_alias] = dict(entry)

    def _alias_candidates(raw_name: str, source_room_title: str = "") -> List[str]:
        aliases = [raw_name]
        room_prefix_stripped = re.sub(r"^room\s+\d+\s*:\s*", "", raw_name, flags=re.IGNORECASE).strip()
        if room_prefix_stripped:
            aliases.append(room_prefix_stripped)

        if source_room_title:
            aliases.append(source_room_title)

        for alias in list(aliases):
            title_stripped = re.sub(r"^(brother|sister|father|mother)\s+", "", alias, flags=re.IGNORECASE).strip()
            if title_stripped:
                aliases.append(title_stripped)

        aliases_with_article_variants: List[str] = []
        for alias in aliases:
            aliases_with_article_variants.append(alias)
            alias_normalized = _normalize_text(alias)
            if alias_normalized.startswith("the "):
                aliases_with_article_variants.append(alias[4:].strip())

        normalized_unique = []
        seen_normalized: Set[str] = set()
        for alias in aliases_with_article_variants:
            normalized_alias = _normalize_text(alias)
            if not normalized_alias or normalized_alias in seen_normalized:
                continue
            seen_normalized.add(normalized_alias)
            normalized_unique.append(alias)
        return normalized_unique

    if isinstance(known_locations, list):
        for location in known_locations:
            if not isinstance(location, dict):
                continue
            raw_name = str(location.get("name", "") or "").strip()
            if not raw_name:
                continue

            location_id = str(location.get("id", "") or "").strip()
            area_id = str(location.get("area_id", "") or "").strip()
            area_name = str(location.get("area_name", "") or "").strip()
            source_room_title = str(location.get("source_room_title", "") or "").strip()

            location_entry = {
                "name": raw_name,
                "id": location_id,
                "area_id": area_id,
                "area_name": area_name,
            }

            for alias in _alias_candidates(raw_name, source_room_title):
                _register_alias(alias, location_entry)

    for location_name in known_location_names or []:
        raw_name = str(location_name or "").strip()
        if not raw_name:
            continue

        location_entry = {
            "name": raw_name,
            "id": "",
            "area_id": "",
            "area_name": "",
        }
        for alias in _alias_candidates(raw_name):
            _register_alias(alias, location_entry)

    for ambiguous_alias in ambiguous_aliases:
        if ambiguous_alias in catalog:
            del catalog[ambiguous_alias]

    return catalog


def _get_explicit_transition_destination(response_json: Dict[str, Any]) -> str:
    """Return the first explicit transition destination token, if present."""
    actions = response_json.get("actions", [])
    if not isinstance(actions, list):
        return ""

    for action in actions:
        if not isinstance(action, dict) or action.get("action") != "transitionLocation":
            continue
        parameters = action.get("parameters", {})
        if not isinstance(parameters, dict):
            continue
        return str(parameters.get("newLocation", "") or "").strip()

    return ""


def _resolve_location_entry_from_token(
    destination_token: str,
    known_locations: Optional[List[Dict[str, Any]]],
    location_catalog: Dict[str, Dict[str, str]],
) -> Dict[str, str]:
    """Resolve explicit destination token by canonical id first, then alias/name."""
    token = str(destination_token or "").strip()
    if not token:
        return {}

    for location in known_locations or []:
        if not isinstance(location, dict):
            continue
        if str(location.get("id", "") or "").strip() == token:
            return {
                "name": str(location.get("name", "") or "").strip(),
                "id": token,
                "area_id": str(location.get("area_id", "") or "").strip(),
                "area_name": str(location.get("area_name", "") or "").strip(),
            }

    normalized_token = _normalize_text(token)
    if not normalized_token:
        return {}

    resolved_entry = location_catalog.get(normalized_token)
    if not isinstance(resolved_entry, dict):
        return {}

    return {
        "name": str(resolved_entry.get("name", "") or "").strip(),
        "id": str(resolved_entry.get("id", "") or "").strip(),
        "area_id": str(resolved_entry.get("area_id", "") or "").strip(),
        "area_name": str(resolved_entry.get("area_name", "") or "").strip(),
    }


def _collect_current_location_aliases(
    location_catalog: Dict[str, Dict[str, str]],
    current_location_id: str,
    current_location_name: str,
) -> Set[str]:
    """Return all normalized aliases that map to the current canonical location."""
    current_aliases: Set[str] = set()
    normalized_current_name = _normalize_text(current_location_name)

    for alias, entry in location_catalog.items():
        if not isinstance(entry, dict):
            continue

        entry_id = str(entry.get("id", "") or "").strip()
        entry_name = _normalize_text(str(entry.get("name", "") or ""))
        if current_location_id and entry_id == current_location_id:
            current_aliases.add(alias)
            continue
        if normalized_current_name and entry_name == normalized_current_name:
            current_aliases.add(alias)

    if normalized_current_name:
        current_aliases.add(normalized_current_name)

    return current_aliases


def _is_topology_safe_destination(
    destination_id: str,
    current_location_id: str,
    adjacent_location_ids: Optional[List[str]],
    reachable_location_ids: Optional[List[str]],
    known_locations: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    """Return True when destination is resolvable and topology-safe."""
    if not destination_id:
        return False

    if current_location_id and destination_id == current_location_id:
        return False

    adjacent_ids = set(adjacent_location_ids or [])
    if adjacent_ids and destination_id in adjacent_ids:
        return True

    reachable_ids = set(reachable_location_ids or [])
    if reachable_ids and destination_id in reachable_ids:
        return True

    if known_locations and _is_module_graph_reachable(
        destination_id=destination_id,
        current_location_id=current_location_id,
        known_locations=known_locations,
    ):
        return True

    return False


def _is_module_graph_reachable(
    destination_id: str,
    current_location_id: str,
    known_locations: List[Dict[str, Any]],
) -> bool:
    """Return True when destination is reachable via authored module topology graph."""
    if not destination_id or not current_location_id or not known_locations:
        return False

    adjacency: Dict[str, List[str]] = {}
    for loc in known_locations:
        if not isinstance(loc, dict):
            continue
        loc_id = str(loc.get("id", "") or "").strip()
        if not loc_id:
            continue
        neighbors = loc.get("connectivity", [])
        if isinstance(neighbors, list):
            adjacency[loc_id] = [str(n or "").strip() for n in neighbors if str(n or "").strip()]
        else:
            adjacency[loc_id] = []

    if current_location_id not in adjacency or destination_id not in adjacency:
        return False

    visited: Set[str] = {current_location_id}
    queue: List[str] = [current_location_id]
    while queue:
        current = queue.pop(0)
        if current == destination_id:
            return True
        for neighbor in adjacency.get(current, []):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)

    return False


def prioritize_pre_encounter_location_actions(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Move location-anchor actions ahead of createEncounter without reordering unrelated actions."""
    if not isinstance(actions, list) or not actions:
        return actions

    has_create_encounter = any(
        isinstance(action, dict) and action.get("action") == "createEncounter"
        for action in actions
    )
    if not has_create_encounter:
        return actions

    def _is_location_anchor(action: Dict[str, Any]) -> bool:
        if not isinstance(action, dict):
            return False
        action_type = action.get("action")
        if action_type == "transitionLocation":
            return True
        if action_type != "updatePartyTracker":
            return False
        parameters = action.get("parameters", {})
        return isinstance(parameters, dict) and bool(parameters.get("currentLocationId"))

    location_anchors = [action for action in actions if _is_location_anchor(action)]
    if not location_anchors:
        return actions

    remaining_actions = [action for action in actions if not _is_location_anchor(action)]
    reordered_actions: List[Dict[str, Any]] = []
    inserted_anchors = False

    for action in remaining_actions:
        if not inserted_anchors and isinstance(action, dict) and action.get("action") == "createEncounter":
            reordered_actions.extend(location_anchors)
            inserted_anchors = True
        reordered_actions.append(action)

    if not inserted_anchors:
        return actions

    return reordered_actions


def evaluate_travel_state_sync_decision(
    response_json: Dict[str, Any],
    is_travel_intent: bool,
    current_location_name: str,
    current_location_id: str = "",
    user_utterance: str = "",
    known_location_names: Optional[List[str]] = None,
    known_locations: Optional[List[Dict[str, Any]]] = None,
    adjacent_location_ids: Optional[List[str]] = None,
    reachable_location_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Evaluate travel state sync and return reconcile-first decision details."""
    if not is_travel_intent:
        return {
            "valid": True,
            "reason": "",
            "inferred_actions": [],
            "reconciliation": "none",
        }

    location_catalog = _build_location_catalog(known_locations, known_location_names)
    current_location_aliases = _collect_current_location_aliases(
        location_catalog,
        current_location_id=current_location_id,
        current_location_name=current_location_name,
    )

    if _has_transition_location_action(response_json):
        destination_token = _get_explicit_transition_destination(response_json)
        explicit_destination = _resolve_location_entry_from_token(
            destination_token=destination_token,
            known_locations=known_locations,
            location_catalog=location_catalog,
        )
        destination_id = str(explicit_destination.get("id", "") or "").strip()
        destination_name = str(explicit_destination.get("name", "") or "").strip() or destination_token

        if not destination_id:
            return {
                "valid": False,
                "reason": f"travel state sync guard: destination '{destination_name}' does not exist in module",
                "inferred_actions": [],
                "reconciliation": "none",
            }

        if destination_id == current_location_id or _normalize_text(destination_name) in current_location_aliases:
            return {
                "valid": False,
                "reason": "travel state sync guard: same-location travel commit is not allowed",
                "inferred_actions": [],
                "reconciliation": "none",
            }

        if not _is_topology_safe_destination(
            destination_id=destination_id,
            current_location_id=current_location_id,
            adjacent_location_ids=adjacent_location_ids,
            reachable_location_ids=reachable_location_ids,
            known_locations=known_locations,
        ):
            return {
                "valid": False,
                "reason": f"travel state sync guard: destination '{destination_name}' is not topology-safe from current location",
                "inferred_actions": [],
                "reconciliation": "none",
            }

        return {
            "valid": True,
            "reason": "",
            "inferred_actions": [],
            "reconciliation": "explicit_transition",
        }

    narration = str(response_json.get("narration", "") or "")
    normalized_narration = _normalize_text(narration)
    normalized_user_utterance = _normalize_text(user_utterance) if isinstance(user_utterance, str) else ""

    known_names = list(location_catalog.keys())
    mentions = _extract_location_mentions(normalized_narration, known_names)

    current_mentioned = any(name in current_location_aliases for name in mentions)
    non_current_mentions = sorted(name for name in mentions if name not in current_location_aliases)

    arrival_signal = _contains_any_pattern(normalized_narration, _ARRIVAL_PATTERNS)
    departure_signal = _contains_any_pattern(normalized_narration, _DEPARTURE_PATTERNS)
    if is_travel_intent and normalized_user_utterance:
        arrival_signal = arrival_signal or _contains_any_pattern(normalized_user_utterance, _ARRIVAL_PATTERNS)
        departure_signal = departure_signal or _contains_any_pattern(normalized_user_utterance, _DEPARTURE_PATTERNS)

    if current_mentioned and len(non_current_mentions) == 1 and arrival_signal and not departure_signal:
        return {
            "valid": False,
            "reason": "travel state sync guard: contradictory mixed-location travel narration without resolvable movement progression",
            "inferred_actions": [],
            "reconciliation": "none",
        }

    if _is_current_location_blocker_or_clarifier(normalized_narration) and not non_current_mentions:
        return {
            "valid": True,
            "reason": "",
            "inferred_actions": [],
            "reconciliation": "blocker_or_clarifier",
        }

    if not non_current_mentions and user_utterance:
        normalized_user_utterance = _normalize_text(user_utterance)
        user_mentions = _extract_location_mentions(normalized_user_utterance, known_names)
        non_current_mentions = sorted(name for name in user_mentions if name not in current_location_aliases)

    if not non_current_mentions:
        if is_travel_intent and normalized_user_utterance:
            user_mentions = _extract_location_mentions(
                normalized_user_utterance, known_names
            )
            if user_mentions and all(
                name in current_location_aliases for name in user_mentions
            ):
                return {
                    "valid": True,
                    "reason": "",
                    "inferred_actions": [],
                    "reconciliation": "same_location_destination",
                }
            return {
                "valid": False,
                "reason": "travel state sync guard: movement destination could not be resolved to a non-current authored location",
                "inferred_actions": [],
                "reconciliation": "none",
            }
        return {
            "valid": True,
            "reason": "",
            "inferred_actions": [],
            "reconciliation": "none",
        }

    if len(non_current_mentions) > 1:
        user_mentions = _extract_location_mentions(
            normalized_user_utterance, known_names
        )
        user_non_current_mentions = sorted(
            name
            for name in user_mentions
            if name not in current_location_aliases
        )
        if is_travel_intent and (
            len(user_non_current_mentions) > 1
            or (arrival_signal and not departure_signal)
        ):
            return {
                "valid": False,
                "reason": "travel state sync guard: movement destination is ambiguous",
                "inferred_actions": [],
                "reconciliation": "none",
            }
        return {
            "valid": True,
            "reason": "",
            "inferred_actions": [],
            "reconciliation": "ambiguous_destination",
        }

    destination_normalized = non_current_mentions[0]
    destination_entry = location_catalog.get(destination_normalized, {})
    destination_id = str(destination_entry.get("id", "") or "").strip()
    destination_name = str(destination_entry.get("name", "") or "").strip() or destination_normalized

    if destination_normalized in current_location_aliases:
        return {
            "valid": False,
            "reason": "travel state sync guard: same-location travel commit is not allowed",
            "inferred_actions": [],
            "reconciliation": "none",
        }

    if not _is_topology_safe_destination(
        destination_id=destination_id,
        current_location_id=current_location_id,
        adjacent_location_ids=adjacent_location_ids,
        reachable_location_ids=reachable_location_ids,
        known_locations=known_locations,
    ):
        return {
            "valid": False,
            "reason": f"travel state sync guard: destination '{destination_name}' is not topology-safe from current location",
            "inferred_actions": [],
            "reconciliation": "none",
        }

    # TABLETOP MODE: validation only; moves come from the narrated arrival rule.
    return {
        "valid": True,
        "reason": "",
        "inferred_actions": [],
        "reconciliation": "none",
    }


def _is_current_location_blocker_or_clarifier(normalized_narration: str) -> bool:
    """Return True if narration explicitly blocks/defers movement."""
    if _contains_any_pattern(normalized_narration, _BLOCKER_OR_ABORT_PATTERNS):
        return True

    if _contains_any_pattern(normalized_narration, _CLARIFICATION_PATTERNS):
        return True

    return False


def _has_explicit_location_commit_action(response_json: Dict[str, Any]) -> bool:
    """Return True when response already includes explicit location commit action."""
    actions = response_json.get("actions", [])
    if not isinstance(actions, list):
        return False

    for action in actions:
        if not isinstance(action, dict):
            continue
        action_type = action.get("action")
        if action_type == "transitionLocation":
            return True
        if action_type == "updatePartyTracker":
            parameters = action.get("parameters", {})
            if isinstance(parameters, dict) and parameters.get("currentLocationId"):
                return True
    return False


def _has_explicit_update_time_action(response_json: Dict[str, Any]) -> bool:
    """Return True when response already includes explicit updateTime."""
    actions = response_json.get("actions", [])
    if not isinstance(actions, list):
        return False

    for action in actions:
        if not isinstance(action, dict):
            continue
        if action.get("action") == "updateTime":
            return True
    return False


# TABLETOP MODE: only the narrator's own sentence may move the party, never quoted speech.
_QUOTED_SPEECH = r'"[^"]*(?:"|$)|\u201c[^\u201d]*(?:\u201d|$)|\u2018.*?(?:\u2019(?![a-z])|$)'


def _narrates_arrival_at(narration: str, location_name: str) -> bool:
    """Return True when one unquoted sentence has a non-negated arrival verb before the name."""
    unquoted = re.sub(
        _QUOTED_SPEECH,
        lambda quote: ". " if quote.group(0)[-2:-1] in (".", "!", "?") else " ",
        narration,
        flags=re.IGNORECASE | re.DOTALL,
    )
    moved = False  # "You step into a clearing. Before the <name>, ..." is also an arrival.
    for sentence in re.split(r"[.!?]+(?=\s|$)|\n+", unquoted):
        expanded = re.sub(r"n['\u2019]t\b", " not", sentence, flags=re.IGNORECASE)
        before, found, _ = f" {_normalize_text(expanded)} ".partition(f" {location_name} ")
        negated = bool(re.search(r"\b(?:never|not|cannot)\b", before))
        if found and not negated:
            if _contains_any_pattern(before, _ARRIVAL_PATTERNS) or (moved and before.strip() in ("before", "before the")):
                return True
        moved = not negated and bool(re.search(r"\b(?:you|party)\b.*\b(?:arrive|emerge|step (?:into|through))", before))
    return False


# TABLETOP MODE: Python moves the party only when the player's line asks to go.
def _asks_to_go(user_input: str, known_location_names: List[str]) -> bool:
    """Return True when the typed line asks to travel somewhere."""
    words = str(user_input or "").split("\n[Inventory Context:", 1)[0].strip()
    words = words.replace("\u2019", "'")
    words = re.sub(r"^\[[^\]\n]*\]:\s*", "", words)
    words = re.sub(
        r"^(?:(?:yes|yeah|aye|ok|okay|sure|alright)\b[\s,.!;:-]*)+",
        "",
        words,
        flags=re.IGNORECASE,
    )
    if classify_travel_intent(words, known_location_names=known_location_names):
        return True
    normalized = _normalize_text(words)
    return bool(
        re.search(r"\blead (?:on|the way)\b", normalized)
        or re.match(r"(?:down|up) the (?:stairs|steps|ladder)\b", normalized)
    )


def evaluate_narrated_location_arrival_decision(
    response_json: Dict[str, Any],
    user_input: str,
    current_location_id: str,
    current_area_id: str = "",
    known_location_names: Optional[List[str]] = None,
    module_locations: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Commit a location only when the player asked to go and the reply arrives there."""
    if _has_explicit_location_commit_action(response_json):
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    narration = str(response_json.get("narration", "") or "")
    normalized_narration = _normalize_text(narration)
    if not normalized_narration:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    location_catalog = _build_location_catalog(module_locations, known_location_names)
    if not location_catalog:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    if not _asks_to_go(user_input, list(location_catalog.keys())):
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    mentions = _extract_location_mentions(normalized_narration, list(location_catalog.keys()))
    if len(mentions) != 1 or not _narrates_arrival_at(narration, next(iter(mentions))):
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    candidate_ids: List[str] = []
    for mention in mentions:
        location_entry = location_catalog.get(mention, {})
        location_id = str(location_entry.get("id", "") or "").strip()
        if not location_id or location_id == current_location_id:
            continue
        candidate_ids.append(location_id)

    unique_ids = sorted(set(candidate_ids))
    if len(unique_ids) != 1:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    destination_id = unique_ids[0]
    destination_entry = None
    for _, entry in location_catalog.items():
        if str(entry.get("id", "") or "").strip() == destination_id:
            destination_entry = entry
            break

    if not isinstance(destination_entry, dict):
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    destination_name = str(destination_entry.get("name", "") or "").strip()
    destination_area_id = str(destination_entry.get("area_id", "") or "").strip()
    destination_area_name = str(destination_entry.get("area_name", "") or "").strip()
    if not destination_name:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    inferred_actions: List[Dict[str, Any]] = []
    if not _has_explicit_update_time_action(response_json):
        is_same_area = bool(
            current_area_id
            and destination_area_id
            and current_area_id == destination_area_id
        )
        inferred_actions.append(
            {
                "action": "updateTime",
                "parameters": {
                    "timeEstimate": 10 if is_same_area else 20,
                },
            }
        )

    inferred_action = {
        "action": "updatePartyTracker",
        "parameters": {
            "currentLocationId": destination_id,
            "currentLocation": destination_name,
            "currentAreaId": destination_area_id,
            "currentArea": destination_area_name,
        },
    }
    inferred_actions.append(inferred_action)
    return {
        "valid": True,
        "inferred_actions": inferred_actions,
        "reconciliation": "narrated_location_arrival_sync",
    }


def evaluate_startup_scene_location_recovery_decision(
    conversation_history: List[Dict[str, Any]],
    current_location_id: str,
    current_area_id: str = "",
    known_location_names: Optional[List[str]] = None,
    module_locations: Optional[List[Dict[str, Any]]] = None,
    max_messages: int = 12,
) -> Dict[str, Any]:
    """Recover stale startup location from recent uniquely resolved scene evidence."""
    if not isinstance(conversation_history, list) or not current_location_id:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    location_catalog = _build_location_catalog(module_locations, known_location_names)
    if not location_catalog:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    candidate_location_ids: List[str] = []
    recent_entries: List[Dict[str, Any]] = []

    for entry in reversed(conversation_history):
        if len(recent_entries) >= max_messages:
            break
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role") or "")
        if role not in {"assistant", "user"}:
            continue
        content = entry.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        recent_entries.append(entry)

    if not recent_entries:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    latest_transition_entry = None
    for entry in reversed(conversation_history):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("role") or "") != "user":
            continue
        content = str(entry.get("content") or "")
        if content.startswith("Location transition:"):
            latest_transition_entry = content
            break

    if latest_transition_entry:
        id_match = re.match(r"Location transition: (.+?) \(([A-Z]+\d+)\) to (.+?) \(([A-Z]+\d+)\)", latest_transition_entry)
        if id_match:
            destination_name = str(id_match.group(3) or "").strip()
            destination_id = str(id_match.group(4) or "").strip()
            if destination_id == current_location_id:
                return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

            destination_entry = location_catalog.get(_normalize_text(destination_name), {})
            destination_area_id = str(destination_entry.get("area_id", "") or "").strip() or current_area_id
            destination_area_name = str(destination_entry.get("area_name", "") or "").strip()
            return {
                "valid": True,
                "inferred_actions": [
                    {
                        "action": "updatePartyTracker",
                        "parameters": {
                            "currentLocationId": destination_id,
                            "currentLocation": destination_name,
                            "currentAreaId": destination_area_id,
                            "currentArea": destination_area_name,
                        },
                    }
                ],
                "reconciliation": "startup_transition_replay",
            }

    for entry in recent_entries:
        normalized_content = _normalize_text(str(entry.get("content") or ""))
        if not normalized_content:
            continue

        mentions = _extract_location_mentions(normalized_content, list(location_catalog.keys()))
        if len(mentions) != 1:
            continue

        mention = next(iter(mentions))
        location_entry = location_catalog.get(mention, {})
        location_id = str(location_entry.get("id", "") or "").strip()
        if not location_id or location_id == current_location_id:
            continue

        progress_signal = _contains_any_pattern(normalized_content, _PROGRESS_PATTERNS)
        arrival_signal = _contains_any_pattern(normalized_content, _ARRIVAL_PATTERNS)
        presence_signal = _contains_any_pattern(normalized_content, _SCENE_PRESENCE_PATTERNS)
        if progress_signal and not arrival_signal and not presence_signal:
            continue
        if not arrival_signal and not presence_signal:
            continue

        candidate_location_ids.append(location_id)

    unique_candidates = sorted(set(candidate_location_ids))
    if len(unique_candidates) != 1:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    destination_id = unique_candidates[0]
    destination_entry = None
    for _, entry in location_catalog.items():
        if str(entry.get("id", "") or "").strip() == destination_id:
            destination_entry = entry
            break

    if not isinstance(destination_entry, dict):
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    destination_name = str(destination_entry.get("name", "") or "").strip()
    destination_area_id = str(destination_entry.get("area_id", "") or "").strip() or current_area_id
    destination_area_name = str(destination_entry.get("area_name", "") or "").strip()
    if not destination_name:
        return {"valid": True, "inferred_actions": [], "reconciliation": "none"}

    inferred_action = {
        "action": "updatePartyTracker",
        "parameters": {
            "currentLocationId": destination_id,
            "currentLocation": destination_name,
            "currentAreaId": destination_area_id,
            "currentArea": destination_area_name,
        },
    }
    return {
        "valid": True,
        "inferred_actions": [inferred_action],
        "reconciliation": "startup_scene_location_recovery",
    }


def evaluate_travel_state_sync_guard(
    response_json: Dict[str, Any],
    is_travel_intent: bool,
    current_location_name: str,
    current_location_id: str = "",
    known_location_names: Optional[List[str]] = None,
    known_locations: Optional[List[Dict[str, Any]]] = None,
    adjacent_location_ids: Optional[List[str]] = None,
    reachable_location_ids: Optional[List[str]] = None,
) -> Tuple[bool, str]:
    """Validate travel narration/state sync for clear travel-intent turns.

    Returns:
        (True, "") when guard passes.
        (False, reason) when deterministic contradiction is detected.
    """
    decision = evaluate_travel_state_sync_decision(
        response_json=response_json,
        is_travel_intent=is_travel_intent,
        current_location_name=current_location_name,
        current_location_id=current_location_id,
        known_location_names=known_location_names,
        known_locations=known_locations,
        adjacent_location_ids=adjacent_location_ids,
        reachable_location_ids=reachable_location_ids,
    )
    return bool(decision.get("valid", True)), str(decision.get("reason", "") or "")
