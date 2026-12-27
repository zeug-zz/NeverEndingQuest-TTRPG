# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# Licensed under the Fair Source License, Version 1.0. See LICENSE.

import re
from secrets import SystemRandom

from updates.update_character_info import update_character_info
from utils.character_ops_routing import HitDiceBalance
from utils.character_state_hygiene import is_mechanically_dead
from utils.pc_manager import get_character_state, get_party_tracker, update_party_tracker
from utils.player_lines import party_name

_dice = SystemRandom()

HIT_DIE = {
    "barbarian": 12, "fighter": 10, "paladin": 10, "ranger": 10,
    "bard": 8, "cleric": 8, "druid": 8, "monk": 8, "rogue": 8, "warlock": 8,
    "sorcerer": 6, "wizard": 6,
}
COMBAT_REFUSAL = "You cannot spend hit dice during combat."


def _refusal(sheet: dict) -> str:
    name = sheet["name"]
    if sheet["hitPoints"] < 1 or is_mechanically_dead(sheet):
        return f"{name} must be alive with at least 1 HP to spend hit dice."
    if sheet["hitPoints"] >= sheet["maxHitPoints"]:
        return f"{name} is already at full HP."
    if sheet.get("hitDiceRemaining", sheet["level"]) <= 0:
        return f"{name} has no hit dice left."
    return ""


def set_rest_window(short: bool) -> None:
    def apply(tracker: dict) -> None:
        world = tracker.setdefault("worldConditions", {})
        if short and not world.get("activeCombatEncounter"):
            world["shortRestOpen"] = True
        else:
            world.pop("shortRestOpen", None)

    tracker = update_party_tracker(apply)
    if tracker is None:
        raise RuntimeError("Could not save the short rest window.")
    if short and tracker["worldConditions"].get("shortRestOpen"):
        for member in tracker.get("partyMembers", []):
            sheet = get_character_state(member)
            if sheet and not _refusal(sheet):
                print(f"Dungeon Master: {sheet['name']} has {sheet.get('hitDiceRemaining', sheet['level'])}"
                      # TABLETOP MODE: The noun agrees with the printed total.
                      f" of {sheet['level']} hit {'die' if sheet['level'] == 1 else 'dice'}"
                      f" ({sheet['hitPoints']} of {sheet['maxHitPoints']} HP)."
                      " Type /hd 1 to spend one.", flush=True)


def handle_hit_dice(text: str) -> str | None:
    tag = re.match(r"^\[([^\]\n]*)\]:\s*", text.strip())
    command = text.strip()[tag.end():] if tag else text
    parts = command.split()
    if not parts or parts[0].lower() != "/hd":
        return None
    tracker = get_party_tracker()
    world = tracker.get("worldConditions", {})
    if world.get("activeCombatEncounter"):
        return COMBAT_REFUSAL
    if not world.get("shortRestOpen"):
        return "No short rest is open for spending hit dice."
    members = tracker.get("partyMembers", [])
    name = tag[1] if tag else tracker.get("active_character") or (members[0] if len(members) == 1 else "")
    actor = party_name(name, members)
    sheet = get_character_state(actor) if actor in members else None
    if not sheet:
        return "Select a party character to spend hit dice."
    refusal = _refusal(sheet)
    if refusal:
        return refusal
    usage = "Usage: /hd [positive count] [one roll per die, each from 1 to the die size]."
    try:
        count, *rolls = map(int, parts[1:] or ["1"])
    except ValueError:
        return usage
    die = HIT_DIE.get(sheet["class"].lower().split()[0]) if sheet["class"].strip() else None
    if not die:
        return f"No hit die size is known for {sheet['name']}'s class."
    if count < 1 or (rolls and (len(rolls) != count or not all(1 <= r <= die for r in rolls))):
        return usage
    remaining = sheet.get("hitDiceRemaining", sheet["level"])
    if count > remaining:
        # TABLETOP MODE: One remaining die is singular.
        return f"{sheet['name']} has only {remaining} hit {'die' if remaining == 1 else 'dice'} left."
    con = (sheet["abilities"]["constitution"] - 10) // 2
    rolls = rolls or [_dice.randint(1, die) for _ in range(count)]
    healed = min(sheet["maxHitPoints"] - sheet["hitPoints"], sum(max(1, r + con) for r in rolls))
    ops = [{"op": "hp_delta", "delta": healed}, HitDiceBalance(op="hit_dice_balance", value=remaining - count)]
    if not update_character_info(actor, "", character_role="player", ops=ops):
        return "Could not save the hit dice spend."
    return (f"{sheet['name']} spends {count} hit {'die' if count == 1 else 'dice'} and regains {healed} HP"
            # TABLETOP MODE: One remaining die is singular.
            f" ({sheet['hitPoints'] + healed} of {sheet['maxHitPoints']} HP). "
            f"{remaining - count} hit {'die' if remaining - count == 1 else 'dice'} left.")
