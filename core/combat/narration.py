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
            "{actor}'s {shot} hisses past {target} and is gone.",
            "{actor} looses, and the {shot} skips along the ground behind {target}.",
            "{target} ducks, and {actor}'s {shot} cuts the air where it would have struck.",
            "{target} twists aside as the {shot} from {actor} whips past.",
            "With a dry whistle, the {shot} from {actor} sails over {target}.",
            "The {shot} from {actor} drops short, and {target} only flinches.",
        ),
        "hit": (
            "{actor}'s {shot} thuds home, and {target} flinches hard.",
            "{actor} lets fly; the {shot} catches {target} mid-step.",
            "{target} jerks as the {shot} from {actor} strikes.",
            "{target} sees the {shot} from {actor} a moment too late and reels.",
            "There is a sharp smack as {actor}'s {shot} hits, and {target} recoils.",
            "The {shot} from {actor} snaps across the gap. {target} staggers.",
        ),
        "bloodied": (
            "{actor}'s {shot} hits hard, and {target} sways, fighting to stay upright.",
            "{actor} sends the {shot} in deep; {target} is slow to straighten up.",
            "{target} shudders under {actor}'s {shot} and wavers badly.",
            "{target} takes the {shot} from {actor} and nearly folds.",
            "This one hurts: {actor}'s {shot} leaves {target} reeling.",
            "The {shot} from {actor} slams in, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s {shot} strikes home. {target} sways, folds and lies still.",
            "{actor} looses once more, and {target} crumples as the {shot} hits.",
            "{target} jolts as the {shot} from {actor} lands, then topples and does not rise.",
            "{target} manages half a step into {actor}'s {shot} and drops.",
            "One flat thud of the {shot} from {actor}, and {target} goes down.",
            "The {shot} from {actor} flies true. {target} pitches to the ground.",
        ),
    },
    "thrown": {
        "miss": (
            "{actor}'s throw flashes past {target} and clatters away.",
            "{actor} hurls hard, but the weapon skids along the ground beyond {target}.",
            "{target} jerks aside, and {actor}'s throw passes through empty air.",
            "{target} watches {actor}'s throw go wide by a hand.",
            "End over end the weapon flies from {actor}, just missing {target}.",
            "The throw from {actor} falls short, and {target} only flinches.",
        ),
        "hit": (
            "{actor}'s throw smacks into {target}, who recoils.",
            "{actor} whips the weapon across the gap, and {target} flinches as it strikes.",
            "{target} turns into {actor}'s throw and staggers.",
            "{target} is too slow for the throw from {actor} and reels.",
            "There is a heavy thud as the weapon from {actor} catches {target}.",
            "The throw from {actor} comes fast and low. {target} jerks with the impact.",
        ),
        "bloodied": (
            "{actor}'s throw hits so hard that {target} sways and struggles to recover.",
            "{actor} hurls the weapon with full force; {target} is slow to straighten up.",
            "{target} shudders under the throw from {actor} and wavers badly.",
            "{target} catches the worst of {actor}'s throw and nearly folds.",
            "This one hurts: the weapon from {actor} leaves {target} reeling.",
            "The throw from {actor} slams in, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s throw lands with a crack. {target} sways, folds and lies still.",
            "{actor} hurls one last time, and {target} crumples.",
            "{target} jolts as the throw from {actor} strikes, then topples and does not rise.",
            "{target} stumbles into {actor}'s throw and drops.",
            "One heavy thud from the weapon of {actor}, and {target} goes down.",
            "The throw from {actor} flies true. {target} pitches to the ground.",
        ),
    },
    "blade": {
        "miss": (
            "{actor}'s blade sings past {target} and meets only air.",
            "{actor} slashes, but the edge stops just short of {target}.",
            "{target} leans back, and {actor}'s blade flashes by.",
            "{target} twists away as {actor}'s blade carves the space left behind.",
            "A hiss of steel from {actor}, and {target} ducks under the cut.",
            "The cut from {actor} goes wide while {target} darts clear.",
        ),
        "hit": (
            "{actor}'s blade slips through, and {target} flinches hard.",
            "{actor} cuts in quickly; {target} recoils from the edge.",
            "{target} turns too late, and {actor}'s blade bites deep.",
            "{target} jerks as the edge of {actor}'s blade gets home.",
            "A quick flash of steel from {actor} sends {target} reeling.",
            "The cut from {actor} comes in low. {target} staggers.",
        ),
        "bloodied": (
            "{actor}'s blade bites hard, and {target} sways, fighting to stay upright.",
            "{actor} opens up with a long, fierce cut; {target} is slow to straighten up.",
            "{target} shudders under {actor}'s blade and wavers badly.",
            "{target} takes the full edge of {actor}'s blade and nearly folds.",
            "This one hurts: the cut from {actor} leaves {target} reeling.",
            "The blade of {actor} drives in, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s blade sweeps across. {target} sways, folds and lies still.",
            "{actor} strikes once more, and {target} crumples beneath the blade.",
            "{target} stiffens at the bite of {actor}'s blade, then topples and does not rise.",
            "{target} moves too slowly against {actor}'s cut and drops.",
            "One bright arc of steel from {actor}, and {target} goes down.",
            "The blade of {actor} flashes a last time. {target} pitches to the ground.",
        ),
    },
    "blunt": {
        "miss": (
            "{actor}'s swing whooshes past {target}.",
            "{actor} brings the weapon down, and it thumps the ground beside {target}.",
            "{target} ducks, and {actor}'s swing stirs only the air.",
            "{target} jerks aside before the blow from {actor} can fall.",
            "Wide and heavy, the swing from {actor} passes {target} by.",
            "The blow from {actor} comes round too late as {target} twists clear.",
        ),
        "hit": (
            "{actor}'s swing connects with a thump, and {target} reels.",
            "{actor} hammers in; {target} flinches under the weight.",
            "{target} shudders as the blow from {actor} lands.",
            "{target} cannot get clear of {actor}'s swing and staggers.",
            "There is a dull crunch of impact from {actor}, and {target} recoils.",
            "The weapon of {actor} comes round fast. {target} lurches with the hit.",
        ),
        "bloodied": (
            "{actor}'s swing lands so hard that {target} sways and fights to stay upright.",
            "{actor} puts full weight into the blow; {target} struggles to recover.",
            "{target} buckles halfway under {actor}'s swing and barely holds on.",
            "{target} takes the whole swing from {actor} and wavers badly.",
            "The blow from {actor} rocks {target}, who is slow to straighten up.",
            "This one hurts: every move {target} makes after {actor}'s swing comes slower.",
        ),
        "last": (
            "{actor}'s swing comes home. {target} sways, folds and lies still.",
            "{actor} brings the weapon round once more, and {target} crumples.",
            "{target} absorbs the blow from {actor} for one heartbeat, then topples.",
            "{target} reels under {actor}'s swing and drops.",
            "One great thump from {actor}, and {target} goes down.",
            "The blow from {actor} falls with full force. {target} pitches to the ground.",
        ),
    },
    "spell": {
        "miss": (
            "{actor}'s spell crackles past {target} and fizzles away.",
            "{actor} casts, but the magic bursts in empty air beside {target}.",
            "{target} ducks, and {actor}'s spell flashes overhead.",
            "{target} twists aside as the magic from {actor} streaks by.",
            "With a sharp hiss, the spell from {actor} goes wide of {target}.",
            "The power {actor} unleashes splashes over the ground, and {target} only flinches.",
        ),
        "hit": (
            "{actor}'s spell bursts against {target}, who recoils.",
            "{actor} speaks the word, and {target} jerks as the magic strikes.",
            "{target} cannot slip the spell from {actor} and reels.",
            "{target} flinches hard when the power of {actor} hits.",
            "Light flares from {actor}'s hand, and {target} staggers.",
            "The air snaps between {actor} and {target}. A shudder runs through {target}.",
        ),
        "bloodied": (
            "{actor}'s spell hits so hard that {target} sways and fights to stay upright.",
            "{actor} pours more into the magic; {target} is slow to straighten up.",
            "{target} shakes under the power of {actor} and wavers badly.",
            "{target} takes the full force of {actor}'s spell and nearly folds.",
            "This one hurts: the magic from {actor} leaves {target} reeling.",
            "The spell from {actor} slams home, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s spell flashes. {target} sways, folds and lies still.",
            "{actor} unleashes the magic, and {target} crumples where the light falls.",
            "{target} stiffens inside {actor}'s spell, then topples and does not rise.",
            "{target} shudders as the power of {actor} strikes, and drops.",
            "Light flares from {actor}'s hand, and {target} goes down.",
            "The magic of {actor} crashes in. {target} pitches to the ground.",
        ),
    },
    "unarmed": {
        "miss": (
            "{actor}'s blow whips past {target}.",
            "{actor} lashes out, but {target} slips out of reach.",
            "{target} ducks, and {actor}'s strike passes overhead.",
            "{target} leans away, and the blow from {actor} finds nothing.",
            "So close: the strike from {actor} stirs the air in front of {target}.",
            "The blow from {actor} goes wide as {target} twists clear.",
        ),
        "hit": (
            "{actor}'s blow snaps in, and {target} flinches.",
            "{actor} closes fast; {target} jerks as the strike lands.",
            "{target} is a moment slow, and a blow from {actor} brings a shudder.",
            "{target} recoils from a hard strike by {actor}.",
            "There is a solid thump from the blow of {actor}, and {target} staggers.",
            "The strike from {actor} comes out of nowhere. {target} reels.",
        ),
        "bloodied": (
            "{actor}'s blow hits so hard that {target} sways and fights to stay upright.",
            "{actor} drives in a fierce strike; {target} is slow to straighten up.",
            "{target} buckles halfway under {actor}'s blow and barely holds on.",
            "{target} takes the full force of {actor}'s strike and wavers badly.",
            "This one hurts: the blow from {actor} leaves {target} reeling.",
            "The strike from {actor} lands, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s blow comes home. {target} sways, folds and lies still.",
            "{actor} strikes once more, and {target} crumples.",
            "{target} rocks under the blow from {actor}, then topples and does not rise.",
            "{target} swings too late against the strike from {actor} and drops.",
            "One hard crack of a blow from {actor}, and {target} goes down.",
            "The strike from {actor} lands square. {target} pitches to the ground.",
        ),
    },
    "plain": {
        "miss": (
            "{actor}'s attack goes wide of {target}.",
            "{actor} lunges in, but {target} is no longer there.",
            "{target} ducks, and {actor}'s attack passes overhead.",
            "{target} twists aside and lets the attack from {actor} rush past.",
            "Close, very close: {actor} misses {target} by a finger.",
            "The attack from {actor} meets empty air as {target} jerks clear.",
        ),
        "hit": (
            "{actor}'s attack gets through, and {target} flinches hard.",
            "{actor} presses in; {target} recoils from the hit.",
            "{target} turns too late to stop {actor} and staggers.",
            "{target} jerks as the attack from {actor} lands.",
            "There is a hard thud as {actor} connects, and {target} reels.",
            "The attack from {actor} comes fast. A shudder runs through {target}.",
        ),
        "bloodied": (
            "{actor}'s attack hits so hard that {target} sways and fights to stay upright.",
            "{actor} presses home a fierce attack; {target} is slow to straighten up.",
            "{target} buckles halfway under the attack from {actor} and barely holds on.",
            "{target} takes the full force of {actor}'s attack and wavers badly.",
            "This one hurts: {actor} leaves {target} reeling.",
            "The attack from {actor} slams in, and every move {target} makes now comes slower.",
        ),
        "last": (
            "{actor}'s attack comes home. {target} sways, folds and lies still.",
            "{actor} attacks once more, and {target} crumples.",
            "{target} reels from the attack by {actor}, then topples and does not rise.",
            "{target} turns too slowly to meet {actor} and drops.",
            "One last rush from {actor}, and {target} goes down.",
            "The attack from {actor} lands square. {target} pitches to the ground.",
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
    "unarmed": r"\b(?:unarmed(?: strike)?|punch|kick|fist|headbutt)$",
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
    return re.sub(r"(^|\. )([a-z])", lambda m: m.group(1) + m.group(2).upper(), line)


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
