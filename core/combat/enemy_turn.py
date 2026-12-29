# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: The enemy turn's prompt, and what Python can prove about the reply.

Only structured data is read: encounter creatures, monster files, the preroll
text Python wrote and the reply's actions. Narration is never interpreted, so a
miss described as a hit without an HP change is not caught here.
"""

import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from utils.character_state_hygiene import is_massive_damage, is_mechanically_dead

_DEAD = ("dead", "defeated")
_CLAIMS_HP_LOSS = re.compile(
    r"\b[1-9]\d*\s+(?:\w+\s+)?damage\b"
    r"|\b(?:takes?|loses?)\s+[1-9]\d*\b(?!\s+(?:attacks?|steps?|actions?|turns?))"
    r"|\bHP[:\s]*(\d+)\s*->\s*(?!\1\b)\d", re.I)
_CHANGES_STATE = re.compile(
    _CLAIMS_HP_LOSS.pattern + r"|\b(?:regains?|heals?)\s+[1-9]"
    r"|\b(?:prone|restrained|poisoned|stunned|unconscious|dies|flees|surrenders)\b", re.I)
_HP_WORDS = (r"\b(?:regains?|heals?)\s+[1-9]\d*"
             r"|\b(?:reduced|drops?|dropped|falls?|fell|down)\s+to\s+\d+")
_CONDITIONS = (r"\b(?:prone|restrained|poisoned|stunned|blinded|charmed|deafened|frightened"
               r"|grappled|incapacitated|paralyzed|petrified|invisible)\b")
_DOWN = r"\b(?:unconscious|dies|dying|is\s+dead|knocked\s+out)\b"
_RESTATES_DOWN = re.compile(r"\b(?:unconscious|knocked\s+out)\b", re.I)
# TABLETOP MODE: Wording that says whose loss it is, whoever struck.
_HITS = (r"(?:hits?|strikes?|struck|shoots?|shot|slash(?:es|ed)?|stabs?|stabbed|wounds?|wounded"
         r"|pierces?|pierced|cuts?|catches|caught|attacks?|attacked)")
_AMOUNT = r"\d+(?:\W+\w+)??\W+damage"
# Each claim a player's text can make, with the ops that would carry it.
_PLAYER_CLAIMS = (
    (re.compile(_CLAIMS_HP_LOSS.pattern + "|" + _HP_WORDS, re.I), {"hp_delta", "set_hp"}),
    (re.compile(_CONDITIONS, re.I), {"condition_add", "condition_remove"}),
    (re.compile(_DOWN, re.I), {"hp_delta", "set_hp", "condition_add"}),
)


# TABLETOP MODE: Who turns on their own side, and the wording of an attack.
_TURNED = re.compile(r"charm|dominat|confus", re.I)
_ATTACK_VERBS = r"(?:attacks?|shoots?|hits?|strikes?|stabs?|slashes)"


def _alive(creature: Mapping[str, Any]) -> bool:
    hp = creature.get("currentHitPoints")
    return (not isinstance(hp, int) or hp > 0) and str(
        creature.get("status", "alive")).lower() not in _DEAD


def _name_key(value: Any) -> str:
    """The encounter update's own name matching, so the two cannot disagree."""
    # Imported late: that module loads the model router, which turn.py must not.
    from updates.update_encounter import _normalize_name_key
    return _normalize_name_key(value)


def _name_pattern(creature: Mapping[str, Any]) -> str:
    """Match a name in text the way the encounter update matches op references."""
    words = _name_key(creature.get("name", "")).split()
    pattern = r"(?<!\w)" + r"[\s_-]+".join(map(re.escape, words)) + r"(?!\w)"
    if creature.get("type") != "player":
        # "Giant Rat" is not named by "Giant Rat 2" ("Giant Rat 2 damage" is).
        pattern += r"(?![\s_-]+\d+\b(?!\s+(?:\w+\s+)?damage))"
    return pattern


def _named(text: str, creature: Mapping[str, Any]) -> bool:
    return bool(re.search(_name_pattern(creature), text, re.I))


def _dice(rolls: str, name: str) -> List[int]:
    line = re.search(r"^" + re.escape(name) + r": (Attack\[.*?) \(", rolls, re.M)
    return [int(value) for value in re.findall(r"\d+", line.group(1))] if line else []


def _attacks(definition: Mapping[str, Any]) -> str:
    texts = []
    for action in definition.get("actions", []):
        text = str(action.get("name", "attack"))
        if action.get("attackBonus"):
            text += " %+d to hit" % action["attackBonus"]
        if action.get("damageDice"):
            bonus = action.get("damageBonus")
            text += ", %s%s %s" % (action["damageDice"], "%+d" % bonus if bonus else "",
                                   action.get("damageType", ""))
        texts.append(text.strip())
    return "; ".join(texts) or "see monster template"


def _state(creature: Mapping[str, Any]) -> str:
    conditions = creature.get("conditions")
    return ", " + ", ".join(map(str, conditions)) if conditions else ""


def down_facts(
    encounter: Mapping[str, Any], actions: Sequence[Any] = (),
    sheet_of: Optional[Callable[[str], Optional[Mapping[str, Any]]]] = None,
) -> List[str]:
    """One sentence per party member who is down once these actions are applied."""
    facts = []
    for name, _sheet, dead in _down_party(encounter, actions, sheet_of):
        state = "dead" if dead else "unconscious (not dead)"
        facts.append("Python fact: %s is at 0 HP and %s. This is correct, even where "
                     "a rule says 0 HP means dead." % (name, state))
    return facts


# TABLETOP MODE: A turn that kills says so in its own narration.
def with_deaths(
    narration: str, encounter: Mapping[str, Any], actions: Sequence[Any],
    sheet_of: Optional[Callable[[str], Optional[Mapping[str, Any]]]] = None,
) -> str:
    """The narration, plus one sentence for each party member these actions kill."""
    for name, sheet, dead in _down_party(encounter, actions, sheet_of):
        if dead and not is_mechanically_dead(sheet):
            narration += " %s takes massive damage and dies." % name
    return narration


def _down_party(encounter, actions, sheet_of):
    """(name, sheet, dead) for each party member at 0 HP after these actions.

    Dead means recorded dead on the sheet, or damage left over after 0 HP of at
    least maximum HP. Hit points clamp at 0 as the sheet update clamps them.
    """
    if sheet_of is None:
        from utils.pc_manager import get_character_state as sheet_of
    for creature in encounter.get("creatures", []):
        name = creature.get("name")
        if creature.get("type") == "enemy" or not name:
            continue
        sheet = sheet_of(name)
        if not isinstance(sheet, dict) or not isinstance(sheet.get("hitPoints"), int):
            continue
        hp, max_hp, dead = sheet["hitPoints"], sheet.get("maxHitPoints"), is_mechanically_dead(sheet)
        for op in _ops_for(name, actions):
            delta, value = op.get("delta"), op.get("value", op.get("hp"))
            if op.get("op") == "hp_delta" and isinstance(delta, int):
                dead = dead or is_massive_damage(hp, delta, max_hp)
                hp = max(0, hp + delta)
            elif op.get("op") == "set_hp" and isinstance(value, int):
                hp = max(0, value)
        if dead or hp <= 0:
            yield name, sheet, dead


def _ops_for(name: str, actions: Sequence[Any]) -> List[Mapping[str, Any]]:
    """The structured character ops these actions carry for one party member."""
    ops: List[Mapping[str, Any]] = []
    for action in actions:
        if not isinstance(action, dict) or action.get("action") != "updateCharacterInfo":
            continue
        params = action.get("parameters")
        if not isinstance(params, dict) or not isinstance(params.get("ops"), list):
            continue
        if _name_key(params.get("characterName", "")) == _name_key(name):
            ops += [op for op in params["ops"] if isinstance(op, dict)]
    return ops


def may_advance_round(encounter: Mapping[str, Any], manager: Any) -> bool:
    """True when this enemy turn is allowed to close the round."""
    return bool(manager.pc_phase_complete and not manager.get_available_pcs()
                and encounter.get("openingEnemyBatchPending") is not True)


# TABLETOP MODE: The same counter requested in the prompt is Python's fact.
def authoritative_reply_round(
    encounter: Mapping[str, Any], manager: Any, user_input: str,
) -> Optional[int]:
    """Return the certain round for a PC turn or the explicit enemy batch."""
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    if type(current) is not int or current < 1 or manager is None:
        return None
    phase = getattr(manager, "combat_phase", None)
    if phase == "PC_PHASE":
        return current
    if phase == "ENEMY_PHASE" and user_input.strip() == "Enemies turn.":
        return current + may_advance_round(encounter, manager)
    return None


def repair_reply_round(
    reply: Dict[str, Any], encounter: Mapping[str, Any], manager: Any, user_input: str,
) -> List[str]:
    """Correct only the counter; never infer or change hit points."""
    expected = authoritative_reply_round(encounter, manager, user_input)
    if expected is None or (
        type(reply.get("combat_round")) is int and reply["combat_round"] == expected
    ):
        return []
    reply["combat_round"] = expected
    return ["combat_round set to Python fact %s" % expected]


# TABLETOP MODE: Reserve companion damage at the tail, leaving enemy front reads intact.
def _companion_attacks(name, rolls, foes, armor, sheet, pools):
    """Return known per-die outcomes and a new pool, or fall back for the whole NPC."""
    dice = _dice(rolls, name)
    line = re.search(r"^" + re.escape(name) + r": Attack\[.*? \([^:]+: (.*)\)$", rolls, re.M)
    attacks = sheet.get("attacksAndSpellcasting") if isinstance(sheet, Mapping) else None
    if not dice or not line or not isinstance(attacks, list):
        return None
    names = line[1].split(" or " if len(dice) == 1 else ", ")
    by_name = {a.get("name"): a for a in attacks if isinstance(a, Mapping)}
    chosen = [by_name.get(n) for n in names]
    if not chosen or (len(dice) > 1 and len(chosen) != len(dice)):
        return None
    if any(not a or type(a.get("attackBonus")) is not int
           or type(a.get("damageBonus", 0)) is not int
           or str(a.get("type", "")).lower() in ("spell", "spellcasting")
           or not re.fullmatch(r"[1-9]\d*d[1-9]\d*", str(a.get("damageDice")))
           for a in chosen):
        return None
    if any(type(armor.get(f["name"])) is not int for f in foes):
        return None
    remaining = {size: list(values) for size, values in pools.items()}
    outcomes = []
    # At most the generated attack dice and named sheet attacks are considered.
    for index, die in enumerate(dice):
        options = chosen if len(dice) == 1 else [chosen[index]]
        # Alternative weapons share this die's reservation; reserve the largest
        # tail slice needed per size, not one separate attack per option.
        slot_pools = {size: list(values) for size, values in remaining.items()}
        used = {}
        for attack in options:
            total = die + attack["attackBonus"]
            hits = [f["name"] for f in foes if die == 20 or (
                die != 1 and total >= armor[f["name"]])]
            count, size = map(int, attack["damageDice"].split("d"))
            count = count * (2 if die == 20 else 1) if hits else 0
            values = slot_pools.get(size, [])
            if count > len(values):
                return None
            spent = values[-count:] if count else []
            used[size] = max(used.get(size, 0), count)
            outcomes.append({
                "die_index": index, "die": die, "attack": attack["name"],
                "total": total, "hits": hits, "dice": spent,
                "bonus": attack.get("damageBonus", 0),
                "shape": (attack["attackBonus"], attack["damageDice"], attack.get("damageBonus", 0)),
                "damage": max(0, sum(spent) + attack.get("damageBonus", 0)) if hits else 0,
            })
        for size, count in used.items():
            if count:
                del remaining[size][-count:]
    return outcomes, remaining


def _companion_context_key(encounter, manager):
    return (encounter.get("encounterId"), encounter.get("combat_round", encounter.get("current_round", 1)),
            str(encounter.get("preroll_cache", {}).get("rolls", "")),
            tuple(manager.get_remaining_enemies_for_round()),
            tuple((c.get("name"), c.get("type"), c.get("currentHitPoints"),
                   c.get("armorClass"), c.get("status"))
                  for c in encounter.get("creatures", [])))


def companion_damage_facts(encounter: Mapping[str, Any], manager: Any) -> List[str]:
    """Read the exact Python figures supplied to this pending enemy batch's prompt."""
    context = getattr(manager, "companion_damage_context", None)
    if not isinstance(context, dict) or context.get("key") != _companion_context_key(encounter, manager):
        return []
    return list(context["facts"])


def _prepare_companion_damage(encounter, manager, armor):
    from utils.pc_manager import get_character_state

    context = getattr(manager, "companion_damage_context", None)
    key = _companion_context_key(encounter, manager)
    if isinstance(context, dict) and context.get("key") == key and context.get("armor") == armor:
        return context["known"], context["pool"]
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    pool_line = re.search(r"^d4: \[.*$", rolls, re.M)
    pools = {int(size): [int(v) for v in re.findall(r"\d+", values)]
             for size, values in re.findall(r"\bd(\d+): \[([\d,\s]*)\]", pool_line[0] if pool_line else "")}
    creatures = {c.get("name"): c for c in encounter.get("creatures", [])}
    foes = [c for c in creatures.values() if c.get("type") == "enemy" and _alive(c)]
    facts, known = [], {}
    for name in manager.get_remaining_enemies_for_round():
        creature = creatures.get(name, {})
        if creature.get("type") != "npc" or not _alive(creature):
            continue
        result = _companion_attacks(name, rolls, foes, armor, get_character_state(name), pools)
        if result is None:
            continue
        outcomes, pools = result
        known[name] = outcomes
        differs = len({o["shape"] for o in outcomes}) > 1
        for o in outcomes:
            facts.append("Python fact: %s attack %s%s: die %s, total to hit %s; hits %s; "
                         "damage on a hit %s (reserved dice %s, bonus %+d)%s." % (
                             name, o["die_index"] + 1, " (%s)" % o["attack"] if differs else "",
                             o["die"], o["total"], ", ".join(o["hits"]) or "none",
                             o["damage"], o["dice"], o["bonus"],
                             "; critical: doubled damage dice" if o["die"] == 20 else ""))
    if facts:
        facts.insert(0, "Python fact: companion attack figures below are authoritative. Use "
                     "these exact totals, hit targets and damage; narrate them, do not "
                     "recalculate. Their reserved dice are unavailable to every other actor "
                     "even if a companion holds back. Alternatives for one die are choices, not extra attacks.")
    pool_text = " | ".join("d%s: [%s]" % (size, ",".join(map(str, values)))
                           for size, values in pools.items())
    pool_text = pool_text if pools else (pool_line[0] if pool_line else "")
    manager.companion_damage_context = {
        "key": key, "armor": armor, "facts": facts, "known": known, "pool": pool_text,
    }
    return known, pool_text


# TABLETOP MODE: Only current-round structured PC actions protect the last blow.
PC_ATTACK_ROUND = "pc_attack_round"


def _player_attacked(encounter, manager):
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    recorded = encounter.get(PC_ATTACK_ROUND)
    if type(recorded) is int and recorded == current:
        return True
    return any(e.get("round") == current and e.get("phase") == "PC_PHASE"
               and e.get("actor") in manager.pc_states
               and e.get("kind") in {
                   "attack_miss", "attack_hit_pending_damage", "attack_damage", "spell_damage",
               } for e in getattr(manager, "pc_phase_event_ledger", []))


def stage_pc_attack(encounter: Dict[str, Any], manager: Any) -> bool:
    """Stamp a locally applied attack before its encounter write."""
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    if encounter.get(PC_ATTACK_ROUND) == current or not _player_attacked(encounter, manager):
        return False
    encounter[PC_ATTACK_ROUND] = current
    return True


def record_pc_enemy_hp_loss(
    before: Mapping[str, Any], after: Dict[str, Any], manager: Any, source_key: Optional[str],
) -> None:
    """Stage attack evidence, or record the ledger event given a committed source key."""
    if manager is None or manager.combat_phase != "PC_PHASE" or not manager.current_pc_name:
        return
    old = {c.get("name"): c.get("currentHitPoints") for c in before.get("creatures", [])
           if c.get("type") == "enemy"}
    losses = [c["name"] for c in after.get("creatures", []) if c.get("type") == "enemy"
               and type(old.get(c.get("name"))) is int
               and type(c.get("currentHitPoints")) is int
               and c["currentHitPoints"] < old[c["name"]]]
    if losses and source_key is None:
        after[PC_ATTACK_ROUND] = before.get("combat_round", before.get("current_round", 1))
        return
    if losses:
        manager.record_pc_phase_event(
            "attack_damage", manager.current_pc_name,
            facts={"enemy_hp_loss": losses, "source": "committed_pc_phase_hp_loss"},
            source_key="companion-last-blow:" + source_key,
            round_number=before.get("combat_round", before.get("current_round", 1)),
            phase="PC_PHASE",
        )


# TABLETOP MODE: Offer the largest safe set of attack dice, not all or nothing.
def _safe_companion_attacks(outcomes, target, hp, earlier):
    per_die = {}
    for outcome in outcomes:
        if target in outcome["hits"]:
            index = outcome["die_index"]
            per_die[index] = max(per_die.get(index, 0), outcome["damage"])
    offered, damage = [], 0
    # Nonnegative damage: cheapest first maximizes cardinality; ties use die order.
    for index in sorted(per_die, key=lambda i: (per_die[i], i)):
        if type(hp) is int and earlier + damage + per_die[index] >= hp:
            break
        offered.append(index)
        damage += per_die[index]
    return sorted(offered), damage, len(per_die)


def _companion_targets(known, foes, leader):
    """Per-foe limits; later companions count only earlier offered damage."""
    possible, lines = {}, []
    for name, outcomes in known.items():
        held, allowed = [], []
        for foe in foes:
            target = foe["name"]
            offered, damage, count = _safe_companion_attacks(
                outcomes, target, foe.get("currentHitPoints"), possible.get(target, 0))
            if target == leader or (count and not offered):
                held.append(target)
                continue
            limit = "" if len(offered) == count else " (%s %s only)" % (
                "attack" if len(offered) == 1 else "attacks",
                ", ".join(str(i + 1) for i in offered))
            allowed.append(target + limit)
            possible[target] = possible.get(target, 0) + damage
        hits = {target for outcome in outcomes for target in outcome["hits"]}
        lines.append("%s may attack: %s; must leave: %s, unless a player asked it to. %s" % (
            name, ", ".join(allowed) or "none", ", ".join(held) or "none",
            "Every possible hit is on a foe to leave: do not attack; guard, distract, "
            "bind or warn instead." if hits and hits.issubset(held) else
            "Against foes to leave, guard, distract, bind or warn instead."))
    return lines + [
        "Each listed limit is per foe; never reuse an attack die or combine safe "
        "attacks across foes in a way that fells one."
    ] if lines else []


# TABLETOP MODE: When players pass, name the figures that end a foe.
def _companion_finishers(known, foes, creatures):
    """One line per foe the unused companion attack dice can fell."""
    able = [(name, o) for name, outcomes in known.items()
            if not _is_turned(creatures[name]) for o in outcomes if o["damage"]]
    able.sort(key=lambda pair: pair[1]["damage"])
    spent, lines = set(), []
    for foe in sorted((f for f in foes if type(f.get("currentHitPoints")) is int),
                      key=lambda f: f["currentHitPoints"]):
        best = {(n, o["die_index"]): o for n, o in able
                if foe["name"] in o["hits"] and (n, o["die_index"]) not in spent}
        used, damage = [], 0
        for key in sorted(best, key=lambda k: -best[k]["damage"]):
            if damage < foe["currentHitPoints"]:
                used.append(key)
                damage += best[key]["damage"]
        if damage >= foe["currentHitPoints"]:
            spent.update(used)
            lines.append("Python fact: finish %s this turn: %s against it now instead of "
                         "guarding, unless a player asked to spare it." % (foe["name"], ", ".join(
                             "%s attack %d (%s)" % (n, i + 1, best[n, i]["attack"])
                             for n, i in used)))
    return lines


def build_enemy_prompt(
    encounter: Mapping[str, Any], definitions: Mapping[str, Any],
    manager: Any, ally_lines: Sequence[str], armor_block: str = "",
) -> str:
    """Only living enemies, their attacks, this turn's dice and one update rule."""
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    creatures = {c.get("name"): c for c in encounter.get("creatures", [])}
    pending = manager.get_remaining_enemies_for_round()
    # TABLETOP MODE: Read the very same effective AC (including cover) as the prompt.
    armor = dict(line.split(": ", 1) for line in armor_block.splitlines() if ": " in line)
    numeric_armor = {c["name"]: c.get("armorClass") for c in creatures.values()}
    for name, value in armor.items():
        match = re.match(r"^\d+\b", value)
        if match:
            numeric_armor[name] = int(match[0])
    known, pool_text = _prepare_companion_damage(encounter, manager, numeric_armor)
    # TABLETOP MODE: Companions support the players, with this turn's known facts.
    allies_act = any(creatures.get(n, {}).get("type") == "npc" for n in pending)
    companion_turn = []
    if allies_act:
        foes = [c for c in creatures.values() if c.get("type") == "enemy"]
        maxima = [c["maxHitPoints"] for c in foes if type(c.get("maxHitPoints")) is int]
        leaders = [c["name"] for c in foes if maxima and c.get("maxHitPoints") == max(maxima)]
        living = [c for c in foes if _alive(c)]
        many = len(living) > 1  # TABLETOP MODE: Dead foes do not make a leader.
        leader = (leaders[0] if many and len(leaders) == 1
                  and any(c["name"] == leaders[0] for c in living) else None)
        down_pcs = [n for n, c in creatures.items() if c.get("type") == "player"
                    and n in manager.pc_states and manager.pc_states[n].current_hp <= 0]
        standing = any(n in manager.pc_states and manager.pc_states[n].current_hp > 0
                       for n, c in creatures.items() if c.get("type") == "player")
        # TABLETOP MODE: Leave opening finishes to players who have not acted yet.
        restricted = standing and not down_pcs and (
            encounter.get("openingEnemyBatchPending") is True
            or _player_attacked(encounter, manager))
        companion_turn = [
            "COMPANION TURN: A companion guards, distracts, binds, heals, warns, or "
            "strikes at what threatens a player character. " + (
                "The finishing blow and the leader belong to the players; hold back "
                "from likely finishing blows and leave the leader to them" if leader else
                "The finishing blow belongs to the players; hold back from likely "
                "finishing blows") + ", unless a player explicitly asks for it "
            "in the conversation. Follow that request, not an invented order."
            if restricted else
            "COMPANION TURN: Players passed without attacking this round or a player is "
            "down. Companions MAY finish foes, including a lone foe"
            + (" and fight the leader" if leader else "")
            + "; a fight where players only /end must still be able to end.",
            "Python fact: enemy HP now: " + "; ".join("%s %s/%s" % (
                c["name"], c.get("currentHitPoints"), c.get("maxHitPoints")) for c in foes),
            *(["Python fact: leader (unique highest maxHitPoints): " + leader] if leader else []),
            *(_companion_targets(known, living, leader) if restricted
              else _companion_finishers(known, living, creatures)),
        ]
        if down_pcs:
            companion_turn.append(
                "Python fact: player character down: %s. Exception this turn: companions "
                "may finish enemies%s to protect the party." % (
                    ", ".join(down_pcs), " or fight the leader" if leader else ""))
    # The host's AC lines already carry cover.
    enemies, targets = [], []
    for name in pending:
        creature = creatures.get(name, {})
        dice = ", ".join(map(str, _dice(rolls, name)))
        if creature.get("type") != "enemy":
            line = re.search(r"^" + re.escape(name) + r": Attack\[.*$", rolls, re.M)
            enemies.append("- %s (ally NPC). %s" % (name, line.group(0) if line else ""))
        elif _alive(creature):
            enemies.append("- %s (HP %s/%s, AC %s%s): %s. Attack die: %s" % (
                name, creature.get("currentHitPoints"), creature.get("maxHitPoints"),
                armor.get(name, creature.get("armorClass")), _state(creature),
                _attacks(definitions.get(creature.get("monsterType"), {})), dice))
    for name, creature in creatures.items():
        state = manager.pc_states.get(name)
        if creature.get("type") == "player" and state:
            targets.append("- %s: HP %s/%s, AC %s%s%s" % (
                name, state.current_hp, state.max_hp,
                armor.get(name, creature.get("armorClass")), _state(creature),
                ", down" if state.current_hp <= 0 else ""))
    targets += ["- %s (ally NPC), AC %s" % (line, armor.get(line.split(":")[0], "?"))
                for line in ally_lines]
    saves = [line for line in rolls.splitlines() if "STR:" in line and any(
        line.startswith("%s:" % n) and (c.get("type") == "npc" or (
            c.get("type") == "enemy" and _alive(c))) for n, c in creatures.items())]
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    return "\n".join([
        "--- ROUND INFO ---", "combat_round: %s" % current, "",
        "--- CREATURE STATES ---", "Acting now, in this order:", *enemies,
        "Targets:", *targets, *down_facts(encounter), "",
        "--- DICE POOLS ---",
        "Damage dice: in list order, for hits only (natural 20: twice as many); "
        "never reuse a die spent this round.",
        pool_text,
        *companion_damage_facts(encounter, manager),
        *(["Saving throw dice:", *saves] if saves else []),
        "One attack die is one attack.",
        "Hit: die + bonus >= target AC. Natural 1 misses. A miss has no damage and "
        "no contact in the narration.", "",
        "UPDATES, by target:",
        "- Player character or ally NPC hurt: updateCharacterInfo {characterName, "
        "changes, ops:[{op:\"hp_delta\",delta:-N}]}",
        "- Enemy whose own HP or condition changes: one updateEncounter "
        "{encounterId:\"%s\", changes, ops:[{op:\"hp_delta\",creature,delta}]}. "
        "Never name a player there." % encounter.get("encounterId"),
        "- Miss or no change: no action.", "",
        # TABLETOP MODE: What companions do, above all in a brawl a player starts.
        *companion_turn,
        *(["Ally NPCs (unless charmed, dominated or confused) never attack a player "
           "character or ally; if a player starts a brawl with someone unarmed or helpless, "
           "they hold back, pull them apart or speak, as fits them (the plan sentence says "
           "that instead), and use weapons only when a life is at stake.", ""]
          if allies_act else []),
        # TABLETOP MODE: Who enemies go for, so a pack does not all focus one hero.
        "Enemies act by their nature and place, usually attacking whoever is nearest "
        "or struck them last, rarely all on one; pack beasts may still pair up.", "",
        "--- PLAYER ACTION ---", "Enemies turn.", "",
        "Return JSON {plan, narration, combat_round, actions}. plan: one sentence "
        "per actor. Enemies start \"<name> attacks <target>\". "
        + ("Allies start \"<name> <guards|distracts|binds|heals|warns|attacks> ...\"; "
           "support without a state change needs no action. " if allies_act else "")
        + "combat_round: %d. "
        "Narrate only these actors, then stop. Ask no one anything."
        % (int(current) + may_advance_round(encounter, manager)),
    ])


def _proven_damage(
    name: str, encounter: Mapping[str, Any], definitions: Mapping[str, Any],
    attackers: Sequence[Mapping[str, Any]],
) -> Optional[int]:
    """Damage to this PC when exactly one roll this turn hits anyone, else None."""
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    creatures = encounter.get("creatures", [])
    # An ally or an enemy not acting now may already have spent dice from the pool.
    if any(c.get("type") != "player" and _alive(c) and c not in attackers
           for c in creatures):
        return None
    # A hit on a downed character spends dice too, so it counts.
    targets = [c for c in creatures if c.get("type") != "enemy"]
    hits = []
    for attacker in attackers:
        actions = [a for a in definitions.get(attacker.get("monsterType"), {}).get(
            "actions", []) if a.get("damageDice")]
        dice = _dice(rolls, str(attacker.get("name")))
        if len(actions) != 1 or len(dice) != 1 or not actions[0].get("attackBonus"):
            return None
        total = dice[0] + actions[0]["attackBonus"]
        struck = [t.get("name") for t in targets if dice[0] == 20 or (
            dice[0] != 1 and total >= (t.get("armorClass") or 99))]
        if struck:
            hits.append((actions[0], dice[0], struck))
    if len(hits) != 1 or name not in hits[0][2] or any(t.get("coverType") for t in targets):
        return None
    action, die, _struck = hits[0]
    shape = re.fullmatch(r"(\d+)d(\d+)", str(action["damageDice"]))
    pool = shape and re.search(r"\bd%s: \[([\d,]+)\]" % shape.group(2), rolls)
    if not pool:
        return None
    count = int(shape.group(1)) * (2 if die == 20 else 1)
    values = [int(value) for value in pool.group(1).split(",")]
    return sum(values[:count]) + int(action.get("damageBonus") or 0) if count <= len(values) else None


def _take_out(name: str) -> str:
    return ("Take %s's name out of updateEncounter (enemy changes go in its ops) and, "
            "if %s's hit points or conditions changed, say so only in updateCharacterInfo "
            "for %s." % (name, name, name))


# TABLETOP MODE: Companions never harm their own side.
def _is_turned(ally: Mapping[str, Any]) -> bool:
    """True when the encounter or the sheet says this ally is not in control."""
    from utils.pc_manager import get_character_state
    sheet = get_character_state(ally.get("name")) or {}
    effects = [e.get("name") if isinstance(e, dict) else e
               for e in sheet.get("temporaryEffects") or []]
    states = (ally.get("conditions"), ally.get("status"), sheet.get("condition"),
              sheet.get("condition_affected"), effects)
    return bool(_TURNED.search(str(states)))


def _loses_hp(params: Mapping[str, Any]) -> bool:
    ops = params.get("ops")
    if not ops:
        return bool(_CLAIMS_HP_LOSS.search(str(params.get("changes", ""))))
    return any(o.get("op") == "set_hp" or (o.get("op") == "hp_delta" and str(
        o.get("delta")).startswith("-")) for o in ops)


def _ally_harm(
    plan: Any, creatures: Mapping[str, Mapping[str, Any]],
    updates: Mapping[str, Sequence[Mapping[str, Any]]],
) -> Optional[Tuple[str, str]]:
    """(ally, friend) when the reply has a companion attacking their own side.

    Ops name no source, so only the reply's plan and the hurt character's own
    changes text are read; narration and dice are not. An attack told only
    there, or one using part of a name, is missed.
    """
    parts = plan.values() if isinstance(plan, dict) else plan
    plan_text = " . ".join(map(str, parts)) if not isinstance(plan, str) else plan
    friends = [c for c in creatures.values() if c.get("type") != "enemy" and c.get("name")]
    for ally in (c for c in friends if c.get("type") == "npc"):
        striker = _name_pattern(ally)
        for friend in (c for c in friends if c is not ally):
            attack = r"(?<!\w)%s(?:'s(?:\W+\w+){1,2}?)?\W+%s\W+(?:the\W+)?%s(?!'s)" % (
                striker, _ATTACK_VERBS, _name_pattern(friend))
            source = attack + r"|\b(?:from|by)\W+" + striker
            harmed = re.search(attack, plan_text, re.I) or any(
                _loses_hp(u) and re.search(source, str(u.get("changes", "")), re.I)
                for u in updates.get(_name_key(friend["name"]), []))
            if harmed and not _is_turned(ally):
                return ally["name"], friend["name"]
    return None


def check_enemy_reply(
    reply: Dict[str, Any], encounter: Mapping[str, Any],
    definitions: Mapping[str, Any], manager: Any,
) -> Tuple[Optional[str], List[str]]:
    """Repair the reply in place; return (refusal sentence or None, repairs made)."""
    repairs: List[str] = []
    actions = reply.get("actions")
    if not isinstance(actions, list) or not all(
            isinstance(a, dict) and isinstance(a.get("parameters", {}), dict)
            and all(isinstance(o, dict) for o in a.get("parameters", {}).get("ops") or [])
            for a in actions):
        return "Return actions as a list of {action, parameters} objects.", repairs
    # TABLETOP MODE: Correct missing, stale and excessive counters alike.
    repairs.extend(repair_reply_round(reply, encounter, manager, "Enemies turn."))

    creatures = {_name_key(c.get("name", "")): c
                 for c in encounter.get("creatures", [])}
    attackers = [c for c in (creatures.get(_name_key(n), {})
                             for n in manager.get_remaining_enemies_for_round())
                 if c.get("type") == "enemy" and _alive(c)]
    updates: Dict[str, List[Dict[str, Any]]] = {}
    for a in actions:
        if a.get("action") == "updateCharacterInfo":
            params = a.get("parameters", {})
            key = _name_key(params.get("characterName", ""))
            updates.setdefault(key, []).append(params)
    # TABLETOP MODE: Refused whole, so no hit points move for it.
    harm = _ally_harm(reply.get("plan") or [], creatures, updates)
    if harm:
        return ("%s is a companion and must not attack %s. Change %s's plan sentence and "
                "narration so %s is not attacked, and remove the damage %s caused; keep "
                "what enemies did." % (harm[0], harm[1], harm[0], harm[1], harm[0])), repairs
    player_updated = any(
        c.get("type") == "player" and key in updates for key, c in creatures.items())
    living_enemies = [c for c in creatures.values()
                      if c.get("type") == "enemy" and _alive(c)]
    enemy = "(?:%s)" % ("|".join(map(_name_pattern, living_enemies)) or r"(?!)")
    enemy_claim = re.compile(
        r"%s\W+(?:(?:which|is|falls|goes|gets|now)\W+){0,2}(?:(?:takes?|suffers?|loses?)\s+\d+|%s|%s|%s"
        r"|HP[:\s]*\d+\s*->\s*\d+|flees|surrenders)" % (enemy, _HP_WORDS, _CONDITIONS, _DOWN)
        # TABLETOP MODE: An attack on an enemy names the attacker; the loss is the enemy's.
        + r"|\b%s\W+(?:the\W+)?%s(?:\W+with(?:\W+\w+){1,3}?)?\W+(?:for|dealing|doing)\W+%s"
        % (_HITS, enemy, _AMOUNT)
        + r"|\b%s\W+(?:to|on|against)\W+(?:the\W+)?%s" % (_AMOUNT, enemy), re.I)
    kept, moved = [], []

    for action in actions:
        params = action.get("parameters", {})
        if action.get("action") == "updateCharacterInfo":
            target = creatures.get(_name_key(params.get("characterName", "")), {})
            if target.get("type") == "enemy" and not _alive(target):
                repairs.append("dropped update for dead %s" % target["name"])
                continue
        if action.get("action") != "updateEncounter":
            kept.append(action)
            continue

        ops = params.get("ops") if isinstance(params.get("ops"), list) else []
        text = str(params.get("changes", ""))
        enemy_ops = []
        for op in ops:
            ref = str(op.get("creature") or op.get("name") or op.get("target") or "")
            target = creatures.get(_name_key(ref))
            if target is None:
                return ('updateEncounter has an op for "%s", which is no creature here; '
                        "use the exact names listed." % ref), repairs
            if target.get("type") == "enemy" and not _alive(target):
                repairs.append("dropped op for %s" % ref)
            elif target.get("type") != "enemy":
                name, delta = target["name"], op.get("delta")
                damage = (_proven_damage(name, encounter, definitions, attackers)
                          if target.get("type") == "player" else None)
                # One hit must never be applied twice: move only into an empty slate.
                if (op.get("op") != "hp_delta" or damage is None or delta != -damage
                        or player_updated or moved):
                    return ("Remove the %s op for %s from updateEncounter and give %s's hit "
                            "points only in updateCharacterInfo, from this turn's dice."
                            % (op.get("op"), name, name)), repairs
                moved.append((name, delta))
                updates[_name_key(name)] = [{"ops": [{"op": "hp_delta"}]}]
                repairs.append("moved %s's %s to updateCharacterInfo" % (name, delta))
            else:
                enemy_ops.append(op)
        dropped = bool(ops) and not enemy_ops
        if enemy_ops:
            params["ops"] = enemy_ops

        named = [c for c in creatures.values() if _named(text, c)]
        heroes = [c for c in named if c.get("type") != "enemy"]
        clauses = re.split(r"[.;\n]+", text)
        rest = [enemy_claim.sub("", clause) for clause in clauses]
        for hero in heroes:
            own = updates.get(_name_key(hero["name"]), [])
            # TABLETOP MODE: "from/by <hero>" says who struck, not who was hurt.
            source = re.compile(r"\b(?:from|by)\W+" + _name_pattern(hero), re.I)
            # TABLETOP MODE: Saying a downed player is unconscious changes nothing.
            state = manager.pc_states.get(hero["name"])
            down = state is not None and state.current_hp <= 0
            for claim, carriers in _PLAYER_CLAIMS:
                covered = any(not u.get("ops") or any(
                    o.get("op") in carriers for o in u["ops"]) for u in own)
                if not covered and any(
                        _named(source.sub("", clause), hero)
                        and claim.search(_RESTATES_DOWN.sub("", clause) if down else clause)
                        for clause in rest):
                    return _take_out(hero["name"]), repairs
        if dropped:
            # Every op was for the dead or moved: the text must not claim more.
            if rest != clauses:
                return ("updateEncounter tells of a living enemy's change that no op "
                        "carries; put it in ops."), repairs
            repairs.append("dropped updateEncounter with no living enemy change")
            continue
        if not heroes:
            if not ops and named and not any(_alive(c) for c in named):
                repairs.append("dropped update naming only dead creatures")
                continue
            kept.append(action)
            continue
        other_clauses = [clause for clause in clauses
                         if not any(_named(clause, c) for c in heroes)]
        if not ops and (rest != clauses or any(
                _CHANGES_STATE.search(clause) for clause in other_clauses)):
            return _take_out(heroes[0]["name"]), repairs
        if ops:
            # The ops carry the change; only the prose naming a player goes.
            params["changes"] = "; ".join("%s %s %s" % (
                op.get("creature") or op.get("name") or op.get("target"), op.get("op"),
                op.get("delta", op.get("hp", op.get("condition", op.get("status")))))
                for op in enemy_ops)
            repairs.append("rewrote the enemy update's text from its ops")
            kept.append(action)
            continue
        repairs.append("dropped updateEncounter that changed no enemy")

    for name, delta in moved:
        params = {"characterName": name, "changes": "Takes %d damage." % -delta,
                  "ops": [{"op": "hp_delta", "delta": delta}]}
        kept.append({"action": "updateCharacterInfo", "parameters": params})

    reply["actions"] = kept
    return None, repairs
