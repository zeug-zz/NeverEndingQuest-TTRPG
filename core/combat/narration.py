# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Combat Narration - Deterministic template selection and output.
Copyright (c) 2024 MoonlightByte
Licensed under Fair Source License 1.0

This software is free for non-commercial and educational use.
Commercial competing use is prohibited for 2 years from release.
See LICENSE file for full terms.
"""

import hashlib
import re
from collections import OrderedDict
from collections.abc import Mapping
from threading import Lock
from typing import Any, Callable, List, Optional, Sequence

# TABLETOP MODE: Publication-boundary stops are sandbox-authorized and inert by default.
from core.combat.display_tags import display_combatant_names
from core.combat.turn_fault_injection import maybe_inject_combat_turn_fault
from utils.character_identity import normalize_character_name
from utils.file_operations import safe_read_json


# TABLETOP MODE: Flavor only. HP, conditions, movement and equipment are
# resolved elsewhere; these lines must never imply an extra mechanical effect.
_ATTACK_LINES = {
    "projectile": {
        "miss": (
            "{actor}'s {shot} whistles past {target}.",
            "The {shot} from {actor} sails wide of {target}.",
            "{actor} looses {shot_article} {shot}, but the shot falls short of {target}.",
            "{shot_article} {shot} from {actor} streaks by {target} without landing.",
            "{actor}'s {shot} flies just clear of {target}.",
            "{actor} sends {shot_article} {shot} past {target}, close but wide.",
        ),
        "hit": (
            "{actor}'s {shot} strikes {target} with a sharp thud.",
            "The {shot} from {actor} finds the mark on {target}.",
            "{actor} sends {shot_article} {shot} straight into {target}.",
            "{shot_article} {shot} from {actor} flies true and catches {target}.",
            "{actor}'s {shot} reaches {target} in a blink and hits cleanly.",
            "{actor} looses {shot_article} {shot} that lands squarely on {target}.",
        ),
        "bloodied": (
            "{actor}'s {shot} hits hard; {target} is bloodied.",
            "{shot_article} {shot} from {actor} lands cleanly, leaving {target} bloodied.",
            "{actor} lands a telling {shot} on {target}, now bloodied.",
            "The {shot} from {actor} strikes true; {target} fights on, bloodied.",
            "{actor} sends {shot_article} {shot} home, and {target} is bloodied.",
            "{actor}'s {shot} finds the mark; {target} is bloodied but still fighting.",
        ),
        "last": (
            "{actor}'s {shot} strikes true, and {target} is out of the fight.",
            "{shot_article} {shot} from {actor} ends the fight for {target}.",
            "{actor} lands the last {shot} against {target}. The fight is over for {target}.",
            "The {shot} from {actor} finds the mark; {target} can fight no further.",
            "{actor} sends a final {shot} home against {target}, now out of the fight.",
            "{actor}'s decisive {shot} takes {target} out of the fight.",
        ),
    },
    "thrown": {
        "miss": (
            "{actor}'s throw sails wide of {target}.",
            "{actor} lets fly, but the thrown weapon misses {target}.",
            "A quick throw from {actor} falls short of {target}.",
            "{actor}'s thrown weapon spins past {target} without landing.",
            "The throw from {actor} skims by {target}, just wide.",
            "{actor}'s throw sends the weapon spinning past {target} without a hit.",
        ),
        "hit": (
            "{actor}'s throw flies true and hits {target}.",
            "A quick toss from {actor} lands squarely on {target}.",
            "{actor}'s thrown weapon strikes {target} with a solid thud.",
            "The throw from {actor} catches {target} cleanly.",
            "{actor} lets fly and the thrown weapon finds {target}.",
            "{actor}'s throw sends the weapon spinning straight into {target}.",
        ),
        "bloodied": (
            "{actor}'s throw hits hard; {target} is bloodied.",
            "A telling throw from {actor} leaves {target} bloodied.",
            "{actor}'s thrown weapon lands squarely; {target} fights on, bloodied.",
            "The throw from {actor} catches {target} cleanly, leaving {target} bloodied.",
            "{actor} lands a sharp toss against {target}, now bloodied.",
            "{actor}'s throw finds the mark, and {target} is bloodied but still fighting.",
        ),
        "last": (
            "{actor}'s throw takes {target} out of the fight.",
            "A final toss from {actor} ends the fight for {target}.",
            "{actor}'s thrown weapon lands true; {target} can fight no further.",
            "The throw from {actor} catches {target} squarely. The fight is over for {target}.",
            "{actor} lands a decisive throw against {target}, now out of the fight.",
            "{actor} lets fly one last time; the thrown weapon takes {target} out of the fight.",
        ),
    },
    "blade": {
        "miss": (
            "{actor}'s blade slices the air beside {target}.",
            "{actor} brings the blade across, but the edge misses {target}.",
            "The edge of {actor}'s blade flashes past {target}.",
            "{actor}'s blade cuts a clean arc without touching {target}.",
            "{actor} sweeps the blade past {target}, just wide.",
            "{actor}'s blade cuts nothing but air in front of {target}.",
        ),
        "hit": (
            "{actor}'s blade lands cleanly against {target}.",
            "{actor} catches {target} with the edge of the blade.",
            "The edge of {actor}'s blade finds {target}.",
            "{actor}'s blade flashes and strikes {target}.",
            "{actor} brings the blade across in a clean hit against {target}.",
            "A sharp cut from {actor}'s blade catches {target}.",
        ),
        "bloodied": (
            "{actor}'s blade lands a telling cut; {target} is bloodied.",
            "{actor} lands a clean blade strike against {target}, now bloodied.",
            "The edge of {actor}'s blade catches {target}, leaving {target} bloodied.",
            "A hard cut from {actor} leaves {target} bloodied but still fighting.",
            "{actor}'s blade flashes home; {target} fights on, bloodied.",
            "{actor} brings the blade across in a solid hit, and {target} is bloodied.",
        ),
        "last": (
            "{actor}'s blade lands the last blow; {target} is out of the fight.",
            "{actor} catches {target} with a final blade strike. The fight is over for {target}.",
            "The edge of {actor}'s blade finds the mark; {target} can fight no further.",
            "One last cut from {actor} ends the fight for {target}.",
            "{actor}'s blade flashes home, taking {target} out of the fight.",
            "{actor} lands a decisive cut against {target}, now out of the fight.",
        ),
    },
    "blunt": {
        "miss": (
            "{actor}'s heavy swing goes wide of {target}.",
            "{actor} swings at {target}, but the blow meets only air.",
            "The weight of {actor}'s swing carries the blow wide of {target}.",
            "{actor}'s weapon sweeps by {target} without a thud.",
            "{actor} brings the weapon around, but the swing passes clear of {target}.",
            "A ponderous blow from {actor} misses {target} by a hair.",
        ),
        "hit": (
            "{actor}'s heavy swing strikes {target} with a dull thump.",
            "{actor} brings the weapon around and lands a solid blow on {target}.",
            "The weight of {actor}'s blow lands squarely on {target}.",
            "{actor}'s weapon meets {target} with a flat smack.",
            "A weighty blow from {actor} thuds against {target}.",
            "{actor} lands a blunt strike against {target} with a meaty thud.",
        ),
        "bloodied": (
            "{actor}'s heavy blow lands; {target} is bloodied.",
            "{actor} catches {target} with a weighty swing, leaving {target} bloodied.",
            "The blunt strike from {actor} hits true; {target} fights on, bloodied.",
            "A dull thump marks {actor}'s hit against {target}, now bloodied.",
            "{actor}'s weapon lands with a solid thud; {target} is bloodied but still fighting.",
            "{actor} lands a telling blow with the full weight of the swing, and {target} is bloodied.",
        ),
        "last": (
            "{actor}'s heavy blow takes {target} out of the fight.",
            "{actor} lands a final blow with a dull thud. The fight is over for {target}.",
            "The weight of {actor}'s blow tells; {target} can fight no further.",
            "A last blunt strike from {actor} ends the fight for {target}.",
            "{actor}'s weapon lands with a solid thump, taking {target} out of the fight.",
            "{actor} lands a decisive swing against {target}, now out of the fight.",
        ),
    },
    "spell": {
        "miss": (
            "{actor}'s spell goes wide of {target}.",
            "{actor} casts at {target}, but the magic never finds the mark.",
            "The spell from {actor} passes {target} without a hit.",
            "{actor}'s magic flashes past {target}.",
            "{actor} sends a spell just clear of {target}.",
            "A spell from {actor} misses {target} by a whisker.",
        ),
        "hit": (
            "{actor}'s spell finds the mark on {target}.",
            "{actor} sends a spell straight into {target}.",
            "{actor}'s magic strikes {target} squarely.",
            "The spell from {actor} lands cleanly against {target}.",
            "A snap of magic marks {actor}'s hit on {target}.",
            "{actor} lands a clean spell strike against {target}.",
        ),
        "bloodied": (
            "{actor}'s spell strikes true; {target} is bloodied.",
            "{actor} lands a telling spell against {target}, now bloodied.",
            "{actor}'s magic hits hard, leaving {target} bloodied.",
            "The spell from {actor} finds the mark, and {target} fights on, bloodied.",
            "A clean hit from {actor}'s spell leaves {target} bloodied but still fighting.",
            "{actor} sends a spell home against {target}; {target} is bloodied.",
        ),
        "last": (
            "{actor}'s spell takes {target} out of the fight.",
            "{actor} lands a final spell against {target}. The fight is over for {target}.",
            "{actor}'s magic finds the mark; {target} can fight no further.",
            "The spell from {actor} ends the fight for {target}.",
            "A last pulse of magic from {actor} leaves {target} out of the fight.",
            "{actor} lands a decisive spell strike against {target}, now out of the fight.",
        ),
    },
    "unarmed": {
        "miss": (
            "{actor}'s unarmed strike goes wide of {target}.",
            "{actor} strikes without a weapon but misses {target}.",
            "{actor}'s bare strike catches nothing but air beside {target}.",
            "An unarmed blow from {actor} passes clear of {target}.",
            "{actor}'s unarmed blow misses {target} by a hair.",
            "{target} is just beyond the reach of {actor}'s unarmed strike.",
        ),
        "hit": (
            "{actor}'s unarmed strike lands with a thump against {target}.",
            "{actor} lands a clean bare strike against {target}.",
            "An unarmed blow from {actor} catches {target} squarely.",
            "{actor} strikes {target} without a weapon, a clean hit.",
            "{actor}'s bare strike hits {target} in a heartbeat.",
            "{actor} delivers a solid unarmed blow to {target}.",
        ),
        "bloodied": (
            "{actor}'s unarmed strike hits hard; {target} is bloodied.",
            "{actor} lands a telling unarmed blow against {target}, now bloodied.",
            "An unarmed blow from {actor} leaves {target} bloodied.",
            "{actor} catches {target} with a clean bare strike; {target} fights on, bloodied.",
            "{actor}'s bare strike lands squarely, leaving {target} bloodied but still fighting.",
            "{actor} lands a solid strike without a weapon, and {target} is bloodied.",
        ),
        "last": (
            "{actor}'s unarmed blow takes {target} out of the fight.",
            "{actor} lands the last unarmed strike. The fight is over for {target}.",
            "A decisive unarmed blow from {actor} ends the fight for {target}.",
            "{actor}'s bare strike finds the mark; {target} can fight no further.",
            "{actor} strikes without a weapon and takes {target} out of the fight.",
            "{actor} lands a final bare strike against {target}, now out of the fight.",
        ),
    },
    "plain": {
        "miss": (
            "{actor}'s attack misses {target}.",
            "{actor} comes close, but the attack goes wide of {target}.",
            "The attack from {actor} passes clear of {target}.",
            "{actor} presses the attack, but {target} goes untouched.",
            "A narrow miss from {actor} leaves {target} untouched.",
            "{actor}'s attack never finds the mark on {target}.",
        ),
        "hit": (
            "{actor}'s attack finds the mark on {target}.",
            "{actor} lands a clean hit against {target}.",
            "The attack from {actor} connects with {target}.",
            "{actor} catches {target} with a telling hit.",
            "A sure hit from {actor} lands against {target}.",
            "{target} takes a solid hit from {actor}'s attack.",
        ),
        "bloodied": (
            "{actor}'s hit lands, and {target} is bloodied.",
            "{actor} lands a telling hit against {target}, now bloodied.",
            "The attack from {actor} connects; {target} fights on, bloodied.",
            "{actor} catches {target} cleanly, leaving {target} bloodied.",
            "A solid hit from {actor} leaves {target} bloodied but still fighting.",
            "{actor}'s attack finds the mark; {target} is bloodied.",
        ),
        "last": (
            "{actor}'s attack takes {target} out of the fight.",
            "{actor} lands the last hit. The fight is over for {target}.",
            "A decisive hit from {actor} ends the fight for {target}.",
            "The attack from {actor} lands; {target} can fight no further.",
            "{actor} finds the mark and takes {target} out of the fight.",
            "{actor} lands a final hit against {target}, now out of the fight.",
        ),
    },
}

_FIGHT_COUNTS: OrderedDict[str, dict[tuple[str, str], int]] = OrderedDict()
_FIGHT_COUNTS_LOCK = Lock()
_MONSTER_ORDINALS = dict(zip(
    map(str, range(1, 21)),
    (
        "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
        "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
        "seventeenth", "eighteenth", "nineteenth", "twentieth",
    ),
))
_WEAPON_KINDS = {
    "projectile": r"(?:\b(?:crossbow|longbow|shortbow|bow)|^(?:arrow|bolt))$",
    "thrown": r"\b(?:dart|javelin|throwing (?:knife|axe|hammer))$",
    "blade": r"(?:sword|axe|dagger|knife|rapier|scimitar|sickle|glaive|halberd|pike|spear|trident|lance)$",
    "blunt": r"(?:club|mace|staff|maul|hammer|flail|morningstar)$",
    "unarmed": r"\b(?:unarmed(?: strike)?|punch|kick|fist|bite|claws?|talons?|headbutt)$",
}


def _identity(name: str) -> str:
    return " ".join(name.casefold().replace("_", " ").split())


def _weapon_key(name: Optional[str]) -> str:
    return re.sub(r"^(?:my|the|a|an) ", "", _identity(name or ""))


def _attack_kind(weapon: str, attack_type: str) -> str:
    if not weapon:
        return "plain"
    if attack_type == "spell" or weapon in {
        "fire bolt", "eldritch blast", "guiding bolt", "witch bolt", "magic missile",
        "ray of frost", "scorching ray", "shocking grasp", "chill touch", "thorn whip",
        "chromatic orb", "ice knife", "spiritual weapon", "produce flame",
        "acid arrow", "melf's acid arrow", "ray of sickness", "chaos bolt",
    }:
        return "spell"
    base_weapon = re.sub(r" \+\d+$", "", weapon)
    for kind, pattern in _WEAPON_KINDS.items():
        if re.search(pattern, base_weapon):
            return "thrown" if attack_type == "ranged" and kind in {"blade", "blunt"} else kind
    return "plain"


def _sheet(name: str, role: str) -> Mapping:
    if not name or role not in {"npc", "player", "pc"}:
        return {}
    character_id = normalize_character_name(name)
    data = safe_read_json(f"characters/{character_id}.json") if character_id else None
    return data if isinstance(data, Mapping) else {}


def _attack_type(weapon: str, sheet: Mapping) -> str:
    entries = sheet.get("attacksAndSpellcasting")
    if not weapon or not isinstance(entries, list):
        return ""
    types = {
        entry["type"].strip().casefold() for entry in entries
        if isinstance(entry, Mapping) and isinstance(entry.get("name"), str)
        and _weapon_key(entry["name"]) == weapon and isinstance(entry.get("type"), str)
    }
    return types.pop() if len(types) == 1 else ""


def combatant_display_name(
    name: str, role: str, monster_type: Optional[str] = None, *, sheet: Optional[Mapping] = None,
) -> str:
    """Use character sheets for proper names and articles only for common monsters."""
    if sheet is None:
        sheet = _sheet(name, role)
    proper_name = sheet.get("name")
    if isinstance(proper_name, str) and proper_name.strip():
        return proper_name.strip()
    display = display_combatant_names(name)
    if role == "enemy" and isinstance(monster_type, str) and monster_type.strip():
        normalized = _identity(name)
        base = _identity(monster_type)
        match = re.fullmatch(re.escape(base) + r"(?: ([0-9]+))?", normalized)
        if match:
            ordinal = _MONSTER_ORDINALS.get((match[1] or "").lstrip("0"))
            if ordinal:
                return f"the {ordinal} {base}"
            return f"the {normalized}"
    return display


def render_attack_line(
    encounter_id: Optional[str], actor: str, target: str, weapon_name: Optional[str] = None,
    *, attack_type: str = "", missed: bool = False, hp_before: Optional[int] = None,
    hp_after: Optional[int] = None, max_hp: Optional[int] = None,
) -> str:
    """Render one resolved attack, rotating each kind/outcome over the fight."""
    weapon = _weapon_key(weapon_name)
    kind = _attack_kind(weapon, attack_type)
    outcome = "miss" if missed else "hit"
    if not missed and isinstance(hp_after, int):
        if hp_after <= 0 and isinstance(hp_before, int) and hp_before > 0:
            outcome = "last"
        elif hp_after > 0 and isinstance(max_hp, int) and hp_after * 2 <= max_hp:
            outcome = "bloodied"
    templates = _ATTACK_LINES[kind][outcome]
    index = 0
    if isinstance(encounter_id, str) and encounter_id:
        with _FIGHT_COUNTS_LOCK:
            counts = _FIGHT_COUNTS.setdefault(encounter_id, {})
            _FIGHT_COUNTS.move_to_end(encounter_id)
            if len(_FIGHT_COUNTS) > 64:
                _FIGHT_COUNTS.popitem(last=False)
            key = kind, outcome
            index = counts.get(key)
            if index is None:
                digest = hashlib.sha256(encounter_id.encode("utf-8")).digest()
                index = int.from_bytes(digest, "big") % len(templates)
            counts[key] = (index + 1) % len(templates)
    shot = "bolt" if "crossbow" in weapon or weapon == "bolt" else "arrow"
    line = templates[index].format(
        actor=actor, target=target, shot=shot, shot_article="a" if shot == "bolt" else "an",
    )
    return line[:1].upper() + line[1:]


def render_encounter_attack(
    encounter: Mapping, actor: str, target: str, weapon_name: Optional[str] = None,
    *, missed: bool = False, hp_before: Optional[int] = None, hp_after: Optional[int] = None,
    max_hp: Optional[int] = None, actor_sheet: Optional[Mapping] = None,
) -> str:
    """Resolve display names and the actor's attack entry from encounter and sheet data."""
    rows = {
        _identity(row["name"]): row for row in encounter.get("creatures", [])
        if isinstance(row, Mapping) and isinstance(row.get("name"), str)
    }
    actor_row = rows.get(_identity(actor), {})
    target_row = rows.get(_identity(target), {})
    actor_role = actor_row.get("type", "player")
    if actor_sheet is None:
        actor_sheet = _sheet(actor_row.get("name", actor), actor_role)
    actor_display = combatant_display_name(
        actor_row.get("name", actor), actor_role, actor_row.get("monsterType"), sheet=actor_sheet,
    )
    target_display = combatant_display_name(
        target_row.get("name", target), target_row.get("type", "player"), target_row.get("monsterType"),
    )
    return render_attack_line(
        encounter.get("encounterId", encounter.get("id")), actor_display, target_display,
        weapon_name, attack_type=_attack_type(_weapon_key(weapon_name), actor_sheet),
        missed=missed, hp_before=hp_before, hp_after=hp_after, max_hp=max_hp,
    )


def select_deterministic_template(seed_parts: Sequence[Any], templates: Sequence[str]) -> str:
    """Select a legacy narration template using the original stable hash."""
    if not templates:
        return ""
    seed = "|".join(str(part or "") for part in seed_parts)
    digest = hashlib.sha1(seed.encode("utf-8")).digest()
    return templates[digest[0] % len(templates)]


def publish_combat_narration(
    narration: str,
    *,
    applied_id: Optional[str] = None,
    emit: Callable[[str], Any],
    flush: Callable[[], Any],
) -> Optional[str]:
    """Publish narration with private receipt correlation and legacy output."""
    if applied_id is not None:
        try:
            from utils.combat_latency_trace import trace_combat_observation

            trace_combat_observation(
                "combat_turn_success_publication",
                applied_id=applied_id,
            )
        except Exception:
            # Correlation telemetry is internal and must not alter delivery.
            pass
    def emit_with_publication_boundary(text: str) -> Any:
        emit(text)
        if applied_id is not None:
            maybe_inject_combat_turn_fault("during_success_publication")

    publish_combat_output(
        f"Dungeon Master: {narration}",
        emit=emit_with_publication_boundary if applied_id is not None else emit,
        flush=flush,
    )
    if applied_id is not None:
        maybe_inject_combat_turn_fault("after_success_publication")
    return applied_id


def publish_combat_output(
    output: str,
    *,
    emit: Callable[[str], Any],
    flush: Callable[[], Any],
) -> None:
    """Emit one legacy combat output line and flush immediately."""
    emit(display_combatant_names(output))  # TABLETOP MODE
    flush()
