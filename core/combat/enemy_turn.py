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
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_DEAD = ("dead", "defeated")
_CLAIMS_HP_LOSS = re.compile(
    r"\b[1-9]\d*\s+(?:\w+\s+)?damage\b|\b(?:takes?|loses?)\s+[1-9]|\d\s*->\s*\d", re.I)
_CHANGES_STATE = re.compile(
    _CLAIMS_HP_LOSS.pattern + r"|\b(?:regains?|heals?)\s+[1-9]"
    r"|\b(?:prone|restrained|poisoned|stunned|unconscious|dies|flees|surrenders)\b", re.I)


def _alive(creature: Mapping[str, Any]) -> bool:
    hp = creature.get("currentHitPoints")
    return (not isinstance(hp, int) or hp > 0) and str(
        creature.get("status", "alive")).lower() not in _DEAD


def _named(text: str, name: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I))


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


def may_advance_round(encounter: Mapping[str, Any], manager: Any) -> bool:
    """True when this enemy turn is allowed to close the round."""
    return bool(manager.pc_phase_complete and not manager.get_available_pcs()
                and encounter.get("openingEnemyBatchPending") is not True)


def build_enemy_prompt(
    encounter: Mapping[str, Any], definitions: Mapping[str, Any],
    manager: Any, ally_lines: Sequence[str], armor_block: str = "",
) -> str:
    """Only living enemies, their attacks, this turn's dice and one update rule."""
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    creatures = {c.get("name"): c for c in encounter.get("creatures", [])}
    pending = manager.get_remaining_enemies_for_round()
    # The host's AC lines already carry cover.
    armor = dict(line.split(": ", 1) for line in armor_block.splitlines() if ": " in line)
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
    pools = re.search(r"^d4: \[.*$", rolls, re.M)
    saves = [line for line in rolls.splitlines() if "STR:" in line and any(
        line.startswith(n + ":") for n, c in creatures.items() if c.get("type") == "npc")]
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    return "\n".join([
        "--- ROUND INFO ---", "combat_round: %s" % current, "",
        "--- CREATURE STATES ---", "Acting now, in this order:", *enemies,
        "Targets:", *targets, "",
        "--- DICE POOLS ---",
        "Damage dice: in list order, for hits only (natural 20: twice as many); "
        "never reuse a die spent this round.",
        pools.group(0) if pools else "", *saves,
        "Hit: die + bonus >= target AC. Natural 1 misses. A miss has no damage and "
        "no contact in the narration.", "",
        "UPDATES, by target:",
        "- Player character or ally NPC hurt: updateCharacterInfo {characterName, "
        "changes, ops:[{op:\"hp_delta\",delta:-N}]}",
        "- Enemy whose own HP or condition changes: one updateEncounter "
        "{encounterId:\"%s\", changes, ops:[{op:\"hp_delta\",creature,delta}]}. "
        "Never name a player there." % encounter.get("encounterId"),
        "- Miss or no change: no action.", "",
        "--- PLAYER ACTION ---", "Enemies turn.", "",
        "Return JSON {plan, narration, combat_round, actions}. plan: one sentence "
        "per actor, each starting \"<name> attacks <target>\". combat_round: %d. "
        "Narrate only these actors, then stop. Ask no one anything."
        % (int(current) + may_advance_round(encounter, manager)),
    ])


def _proven_damage(
    name: str, encounter: Mapping[str, Any], definitions: Mapping[str, Any],
    attackers: Sequence[Mapping[str, Any]],
) -> Optional[int]:
    """Damage to this PC when exactly one roll this turn hits anyone, else None."""
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    targets = [c for c in encounter.get("creatures", [])
               if c.get("type") != "enemy" and _alive(c)]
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


def _unhittable(
    creature: Mapping[str, Any], encounter: Mapping[str, Any],
    definitions: Mapping[str, Any], attackers: Sequence[Mapping[str, Any]],
) -> bool:
    """True only when no roll this turn can reach this PC's AC and nothing else can."""
    rolls = str(encounter.get("preroll_cache", {}).get("rolls", ""))
    if creature.get("conditions") or not attackers:
        return False
    for attacker in attackers:
        definition = definitions.get(attacker.get("monsterType"), {})
        actions = definition.get("actions", [])
        dice = _dice(rolls, str(attacker.get("name")))
        # A damaging action without an attack bonus may be a saving throw.
        if not dice or not actions or definition.get("spellcasting") or any(
                a.get("damageDice") and not a.get("attackBonus") for a in actions):
            return False
        best = max(a.get("attackBonus") or 0 for a in actions)
        if any(d == 20 or (d != 1 and d + best >= (creature.get("armorClass") or 0)) for d in dice):
            return False
    return True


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
    current = encounter.get("combat_round", encounter.get("current_round", 1))
    if (isinstance(reply.get("combat_round"), int) and reply["combat_round"] > current
            and not may_advance_round(encounter, manager)):
        reply["combat_round"] = current
        repairs.append("combat_round held at %s" % current)

    creatures = {str(c.get("name", "")).lower(): c for c in encounter.get("creatures", [])}
    pending = [creatures.get(str(n).lower(), {}) for n in manager.get_remaining_enemies_for_round()]
    attackers = [c for c in pending if c.get("type") == "enemy" and _alive(c)]
    players = [c for c in creatures.values() if c.get("type") == "player"]
    updates: Dict[str, List[Dict[str, Any]]] = {}
    for a in actions:
        if a.get("action") == "updateCharacterInfo":
            params = a.get("parameters", {})
            updates.setdefault(str(params.get("characterName", "")).lower(), []).append(params)
    player_updated = any(str(c.get("name")).lower() in updates for c in players)
    kept, moved = [], []

    for action in actions:
        params = action.get("parameters", {})
        if action.get("action") == "updateCharacterInfo":
            target = creatures.get(str(params.get("characterName", "")).lower(), {})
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
            target = creatures.get(ref.lower())
            if ref and (target is None or (target.get("type") == "enemy" and not _alive(target))):
                repairs.append("dropped op for %s" % ref)
            elif target and target.get("type") == "player":
                name, delta = target["name"], op.get("delta")
                damage = _proven_damage(name, encounter, definitions, attackers)
                # One hit must never be applied twice: move only into an empty slate.
                if (op.get("op") != "hp_delta" or damage is None or delta != -damage
                        or player_updated or moved):
                    return ("Remove the %s op for %s from updateEncounter and give %s's hit "
                            "points only in updateCharacterInfo, from this turn's dice."
                            % (op.get("op"), name, name)), repairs
                moved.append((name, delta))
                repairs.append("moved %s's %s to updateCharacterInfo" % (name, delta))
            else:
                enemy_ops.append(op)
        if ops and not enemy_ops:
            repairs.append("dropped updateEncounter with no living enemy change")
            continue
        if ops:
            params["ops"] = enemy_ops
            text = str(params.get("changes", ""))

        named = [c for c in creatures.values() if _named(text, str(c.get("name")))]
        heroes = [c for c in named if c.get("type") == "player"]
        if not heroes:
            if not ops and named and not any(_alive(c) for c in named):
                repairs.append("dropped update naming only dead creatures")
                continue
            kept.append(action)
            continue
        clauses = re.split(r"[.;\n]+", text)
        other_clauses = [clause for clause in clauses
                         if not any(_named(clause, c["name"]) for c in heroes)]
        lost = []
        for hero in heroes:
            covered = any(not own.get("ops") or any(
                o.get("op") == "hp_delta" for o in own["ops"])
                for own in updates.get(hero["name"].lower(), []))
            if not covered and any(
                    _named(clause, hero["name"]) and _CLAIMS_HP_LOSS.search(clause)
                    for clause in clauses) and not _unhittable(
                        hero, encounter, definitions, attackers):
                lost.append(hero["name"])
        if ops or lost or any(_CHANGES_STATE.search(clause) for clause in other_clauses):
            name = (lost or [heroes[0]["name"]])[0]
            return ("Take %s's name out of updateEncounter (enemy changes go in its ops) and, "
                    "if %s lost hit points, say so only in updateCharacterInfo for %s."
                    % (name, name, name)), repairs
        repairs.append("dropped updateEncounter that changed no enemy")

    for name, delta in moved:
        params = {"characterName": name, "changes": "Takes %d damage." % -delta,
                  "ops": [{"op": "hp_delta", "delta": delta}]}
        updates[name.lower()] = [params]
        kept.append({"action": "updateCharacterInfo", "parameters": params})

    for hero in players:
        loses = any(o.get("op") == "hp_delta" and isinstance(o.get("delta"), int)
                    and o["delta"] < 0
                    for params in updates.get(str(hero.get("name")).lower(), [])
                    for o in params.get("ops") or [])
        allies = any(c.get("type") != "enemy" for c in pending)
        if loses and not allies and _unhittable(hero, encounter, definitions, attackers):
            return ("No attack die this turn can reach %s's AC %s, so delete the hp_delta "
                    "for %s and narrate a miss." % (hero["name"], hero.get("armorClass"),
                                                    hero["name"])), repairs
    reply["actions"] = kept
    return None, repairs
