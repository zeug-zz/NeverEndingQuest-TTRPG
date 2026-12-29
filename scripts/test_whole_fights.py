# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Whole fights played through the real combat loop with a stub model.

Typed lines go in through input(), the model is stubbed at the llm router, and
every other part (commands, commit, round changes, files) is the real code in a
temporary campaign under tmp/.
"""

import contextlib
import io
import json
import os
import re
import signal
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# The runtime uses the routed stub below; import needs neither a client nor logs.
_makedirs = os.makedirs


def _import_makedirs(path, *args, **kwargs):
    if path != "combat_logs":
        return _makedirs(path, *args, **kwargs)


with patch("utils.ai_client_factory.create_chat_client", return_value=SimpleNamespace()), \
     patch("os.makedirs", side_effect=_import_makedirs):
    from core.combat import combat_manager
from core.combat.commands import split_end_combat
from core.combat.enemy_turn import (
    build_enemy_prompt, check_enemy_reply, companion_damage_facts, down_facts,
    record_pc_enemy_hp_loss,
)
from core.combat.multi_pc.manager import cleanup_combat_manager, get_combat_manager
from core.combat.persistence import PARTY_DOWN_LINE
from core.combat.turn_recovery import TURN_FAILED_LINE
from core.generators import generate_prerolls as generate_prerolls_module
from core.generators.generate_prerolls import count_monster_attacks
from updates.save_game_manager import SaveGameManager
from utils.character_state_hygiene import apply_hp_delta, normalize_life_state_fields
from utils.llm_router import LLMRouter

REPO = Path(__file__).resolve().parents[1]
MODULE = "Fightbox"
HERO_NAMES = ("Acheron", "Merisiel", "Kira", "Vitreol")


class Stuck(BaseException):
    """The loop wanted more input or more model calls than any fight needs."""


def _dump(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _character(name, hp):
    return {
        "character_role": "player", "character_type": "player", "name": name,
        "type": "player", "size": "Medium", "level": 3, "race": "Human",
        "class": "Fighter", "alignment": "neutral good", "background": "Soldier",
        "status": "alive", "condition": "none", "condition_affected": [],
        "hitPoints": hp, "maxHitPoints": hp, "armorClass": 15, "initiative": 2,
        "speed": 30,
        "abilities": dict.fromkeys(("strength", "dexterity", "constitution",
                                    "intelligence", "wisdom", "charisma"), 12),
        "savingThrows": [], "skills": {}, "proficiencyBonus": 2,
        "senses": {"darkvision": 0, "passivePerception": 11},
        "languages": ["Common"],
        "proficiencies": {"armor": [], "weapons": [], "tools": []},
        "damageVulnerabilities": [], "damageResistances": [],
        "damageImmunities": [], "conditionImmunities": [], "classFeatures": [],
        "racialTraits": [],
        "backgroundFeature": {"name": "Rank", "description": "x", "source": "x"},
        "temporaryEffects": [], "injuries": [], "equipment_effects": [],
        "feats": [], "equipment": [], "attacksAndSpellcasting": [],
        "spellcasting": {"ability": "intelligence", "spellSaveDC": 10,
                         "spellAttackBonus": 2, "spells": {}, "spellSlots": {},
                         "preparedSpells": []},
        "currency": {"gold": 1, "silver": 0, "copper": 0},
        "experience_points": 0, "exp_required_for_next_level": 900,
        "personality_traits": "x", "ideals": "x", "bonds": "x", "flaws": "x",
    }


class NetworkBlocked(BaseException):
    """BaseException, so no client retry or "except Exception" swallows it."""


NETWORK_ATTEMPTS = []


def _no_network(*args, **_kwargs):
    NETWORK_ATTEMPTS.append(repr(args)[:200])
    raise NetworkBlocked("this test module never uses the network: %r" % (args,))


# Every way out of the process is shut for as long as this module's tests run.
_NETWORK_BLOCK = [
    patch.object(socket.socket, "connect", _no_network),
    patch.object(socket.socket, "connect_ex", _no_network),
    patch.object(socket.socket, "sendto", _no_network),
    patch.object(socket, "create_connection", _no_network),
    patch.object(socket, "getaddrinfo", _no_network),
]


def setUpModule():
    for blocked in _NETWORK_BLOCK:
        blocked.start()


def tearDownModule():
    for blocked in _NETWORK_BLOCK:
        blocked.stop()


def _router_stub(game):
    return lambda _router, task, messages, *args, **kwargs: game.call(task, messages)


class Campaign:
    """A temporary campaign plus the typed lines and model replies for it."""

    def __init__(self, pcs=1, hero_hp=30):
        (REPO / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="fight-", dir=REPO / "tmp")
        self.root = Path(self.temp.name)
        self.names = list(HERO_NAMES[:pcs])
        self.lines = []
        self.seen = []
        self.typed = ""
        self.calls = []
        self.batches = []
        self.enemy_damage = 1
        self.words = []
        self.enemy_words = []
        self.spread = False
        self.refusals = 0
        self.garbled = 0
        self.summary_fails = False
        self.out = io.StringIO()
        self.fights = 0
        (self.root / "modules" / "conversation_history").mkdir(parents=True)
        for shared in ("schemas", "prompts", "data"):
            os.symlink(REPO / shared, self.root / shared)
        for name in self.names:
            _dump(self.root / "characters" / (name.lower() + ".json"),
                  _character(name, hero_hp))
        _dump(self.root / "modules" / MODULE / "monsters" / "giant_rat.json",
              {"name": "Giant Rat", "hitPoints": 7, "armorClass": 12, "challengeRating": 0.125,
               "actions": [{"name": "Bite", "attackBonus": 4, "damageDice": "1d4"}]})
        _dump(self.root / "modules" / MODULE / "areas" / "A01.json",
              {"areaId": "A01", "locations": [self.location()]})
        _dump(self.root / "party_tracker.json", {
            "module": MODULE, "partyMembers": self.names, "partyNPCs": [],
            "active_character": self.names[0],
            "worldConditions": {
                "year": 1492, "month": "Ches", "day": 1, "time": "08:00:00",
                "currentLocationId": "A1", "currentAreaId": "A01",
                "currentLocation": "Cellar", "currentArea": "Keep",
                "activeCombatEncounter": "",
            },
        })

    @staticmethod
    def location():
        return {"locationId": "A1", "name": "Cellar", "encounters": []}

    def start_fight(self, rats=3, first="pcGroup", rat_hp=7):
        self.fights += 1
        self.encounter_id = "A1-E%d" % self.fights
        creatures = [{
            "name": name, "type": "player", "initiative": 15, "status": "alive",
            "conditions": [], "actions": {"actionType": "", "target": ""},
            "currentHitPoints": self.hero(name)["hitPoints"],
            "maxHitPoints": self.hero(name)["maxHitPoints"], "armorClass": 15,
        } for name in self.names]
        creatures += [{
            "name": "Giant Rat_%d" % (index + 1), "type": "enemy",
            "monsterType": "Giant Rat", "initiative": 8 - index,
            "status": "alive", "conditions": [], "actions": {"actionType": "", "target": ""},
            "currentHitPoints": rat_hp, "maxHitPoints": rat_hp, "armorClass": 12,
        } for index in range(rats)]
        _dump(self.encounter_path(), {
            "encounterId": self.encounter_id,
            "encounterSummary": "Rats in the cellar", "creatures": creatures,
            "initiativeRolls": {"dmGroup": 1 if first == "pcGroup" else 20},
            "initiativeMode": "two_group_phase1", "awaitingPcGroupRoll": True,
        })
        tracker = self.tracker()
        tracker["worldConditions"]["activeCombatEncounter"] = self.encounter_id
        _dump(self.root / "party_tracker.json", tracker)

    def encounter_path(self):
        return self.root / "modules" / "encounters" / (
            "encounter_%s.json" % self.encounter_id)

    def encounter(self):
        return _load(self.encounter_path())

    def tracker(self):
        return _load(self.root / "party_tracker.json")

    def hero(self, name):
        return _load(self.root / "characters" / (name.lower() + ".json"))

    def history(self):
        return _load(self.root / "modules" / "conversation_history" /
                     "combat_conversation_history.json")

    def creature(self, name):
        return next(c for c in self.encounter()["creatures"] if c["name"] == name)

    def living_rats(self):
        return [c["name"] for c in self.encounter()["creatures"]
                if c["type"] == "enemy" and c["status"] == "alive"]

    def standing(self):
        return [n for n in self.names if self.hero(n)["hitPoints"] > 0]

    def shown(self):
        return self.out.getvalue()

    # ---- typed lines and the stub model ----

    def read_input(self, prompt=""):
        while self.lines:
            line = self.lines.pop(0)
            if callable(line):
                line = line()
                if not isinstance(line, str):
                    continue
            self.typed = line
            self.seen.append(line)
            return line
        raise Stuck("loop asked for more input after %r" % self.seen[-5:])

    def reply(self, narration, actions):
        return json.dumps({
            "plan": "resolve", "narration": narration,
            "combat_round": self.encounter().get("combat_round", 1),
            "actions": actions,
        })

    def enemy_batch_reply(self):
        """What the enemy-phase prompt asks: every living rat acts, then stop."""
        rats, targets = self.living_rats(), self.standing()
        if self.enemy_words:
            return self.reply(*self.enemy_words.pop(0))
        if not rats:
            # The required response once every enemy is down.
            return self.reply("The last rat lies still.",
                              [{"action": "exit", "parameters": {}}])
        if not targets:
            return self.reply("The rats swarm the fallen.", [])
        bitten = {}
        for index, rat in enumerate(rats):
            target = targets[index % len(targets)] if self.spread else targets[0]
            bitten.setdefault(target, []).append(rat)
        narration = " ".join("%s bites %s." % (rat, target)
                             for target, biters in bitten.items() for rat in biters)
        return self.reply(narration, [
            _op(target, "hp_delta", "rat bites",
                delta=-self.enemy_damage * len(biters))
            for target, biters in bitten.items()])

    def words_reply(self):
        """A PC-phase reply to typed words: only the speaker acts.

        A test queues (narration, actions) for a turn that changes something.
        """
        narration, actions = self.words.pop(0) if self.words else (
            "%s holds their ground." % self.names[0], [])
        return self.reply(narration, actions)

    def enemy_turn_asked(self):
        """The last typed line made the loop ask for the enemies' turn."""
        return self.typed.split("]:")[-1].strip().startswith(
            ("/end", "end", "/init"))

    def call(self, task, messages, *args, **kwargs):
        """Stub for every model call the fight makes, at the router."""
        self.calls.append(task)
        if len(self.calls) > 400:
            raise Stuck("model called more than 400 times")
        if task == "combat_validation":
            refuse = self.refusals > 0
            self.refusals -= 1 if refuse else 0
            return json.dumps({"valid": not refuse, "feedback": {
                "positive": "ok", "negative": "Narration is inconsistent." if refuse else "",
                "recommendation": "Try again."}})
        if task == "combat_main":
            if self.garbled:
                self.garbled -= 1
                return "the rats hiss"
            if not self.enemy_turn_asked():
                return self.words_reply()
            cache = self.encounter()["preroll_cache"]
            self.batches.append((self.typed, cache["preroll_id"], cache["rolls"]))
            return self.enemy_batch_reply()
        if task == "updates":
            # The end-of-fight XP award is the one prose update in these fights.
            award = re.search(r"awarded (\d+) experience", str(messages[-1]["content"]))
            return json.dumps({"experience_points": int(award.group(1))} if award else {})
        if task == "combat_summary" and self.summary_fails:
            raise RuntimeError("summary model unavailable")
        return "The fight is over." if task == "combat_summary" else "{}"

    @contextlib.contextmanager
    def stubbed(self):
        """Stub model, no network, inside the temporary campaign."""
        with contextlib.chdir(self.root), \
                patch("builtins.input", self.read_input), \
                patch.object(LLMRouter, "call", _router_stub(self)), \
                contextlib.redirect_stdout(self.out):
            yield

    def run(self, lines):
        """Play until the fight returns. Returns (summary, player)."""
        self.lines = list(lines)

        def alarm(_signum, _frame):
            raise Stuck("fight hung")

        old_handler = signal.signal(signal.SIGALRM, alarm)
        signal.alarm(120)
        try:
            with self.stubbed():
                return combat_manager.run_combat_simulation(
                    self.encounter_id, self.tracker(), self.location())
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_handler)

    def run_until_stuck(self, lines):
        """Play the typed lines; the fight may end or ask for more."""
        with contextlib.suppress(Stuck):
            self.run(lines)

    def after_fight(self):
        """What action_handler does once the loop returns."""
        with self.stubbed():
            cleanup_combat_manager()

    def close(self):
        self.after_fight()
        self.temp.cleanup()


def _op(name, target, changes, **op):
    """An updateCharacterInfo or updateEncounter action, as the prompt asks."""
    if name.startswith("Giant Rat"):
        return {"action": "updateEncounter", "parameters": {
            "changes": changes, "ops": [dict(op=target, creature=name, **op)]}}
    return {"action": "updateCharacterInfo", "parameters": {
        "characterName": name, "changes": changes,
        "ops": [dict(op=target, **op)]}}


class _Turn:
    """An enemy turn of two living rats and one dead one against two PCs."""

    combat_phase = "ENEMY_PHASE"
    pc_phase_complete = True
    pc_states = {name: SimpleNamespace(current_hp=30, max_hp=30)
                 for name in ("Acheron", "Merisiel")}

    def __init__(self, dice=(18, 2), unacted=()):
        self.unacted = list(unacted)
        creatures = [{"name": name, "type": "player", "armorClass": 15,
                      "status": "alive"} for name in ("Acheron", "Merisiel")]
        creatures += [{"name": "Giant Rat_%d" % (n + 1), "type": "enemy",
                       "monsterType": "rat", "armorClass": 12, "maxHitPoints": 7,
                       "currentHitPoints": hp, "status": "alive"}
                      for n, hp in enumerate((7, 7, 0))]
        rolls = "d4: [3,2,4] | d6: [1]\nGiant Rat_1: STR:9\nGiant Rat_3: STR:8\n" + "".join(
            "Giant Rat_%d: Attack[%d] (1 attack available: Bite)\n" % (n + 1, die)
            for n, die in enumerate(dice))
        self.encounter = {"encounterId": "E", "combat_round": 1,
                          "creatures": creatures, "preroll_cache": {"rolls": rolls}}
        self.definitions = {"rat": {"actions": [{
            "name": "Bite", "attackBonus": 4, "damageDice": "1d4", "damageBonus": 2}]}}

    def get_available_pcs(self):
        return self.unacted

    def get_remaining_enemies_for_round(self):
        return ["Giant Rat_1", "Giant Rat_2"]

    def check(self, *actions, combat_round=2):
        reply = {"narration": "x", "combat_round": combat_round, "actions": list(actions)}
        refusal, _repairs = check_enemy_reply(
            reply, self.encounter, self.definitions, self)
        return refusal, reply


def _prose(changes):
    return {"action": "updateEncounter", "parameters": {"changes": changes}}


def _enemy_op(creature, delta):
    return {"action": "updateEncounter", "parameters": {
        "changes": "x", "ops": [{"op": "hp_delta", "creature": creature, "delta": delta}]}}


class EnemyTurnCheckTests(unittest.TestCase):
    def test_dead_or_unknown_creature_updates_are_dropped(self):
        for creature in ("Giant Rat_3", "giant-rat 3"):
            refusal, reply = _Turn().check(_enemy_op(creature, -1))
            self.assertIsNone(refusal)
            self.assertEqual([], reply["actions"])

    def test_an_op_for_no_known_creature_is_refused(self):
        for creature in ("Giant Rat_9", "", "Rat"):
            self.assertIsNotNone(_Turn().check(_enemy_op(creature, -1))[0], creature)

    def test_names_match_as_the_encounter_update_matches_them(self):
        for spelling in ("Giant Rat_2", "Giant Rat 2", "giant-rat 2"):
            action = _enemy_op(spelling, -3)
            refusal, reply = _Turn().check(action)
            self.assertIsNone(refusal)
            self.assertEqual([action], reply["actions"], spelling)
            turn = _Turn()
            # A dead "Giant Rat" must not swallow text about "Giant Rat 2".
            turn.encounter["creatures"].append(
                {"name": "Giant Rat", "type": "enemy", "currentHitPoints": 0})
            prose = _prose("%s takes 3 damage." % spelling)
            refusal, reply = turn.check(prose)
            self.assertIsNone(refusal)
            self.assertEqual([prose], reply["actions"], spelling)

    def test_a_dropped_enemy_update_still_answers_for_its_text(self):
        for text in ("Acheron takes 4 damage.", "Giant Rat_1 takes 4 damage."):
            action = _enemy_op("Giant Rat_3", -1)
            action["parameters"]["changes"] = text
            self.assertIsNotNone(_Turn().check(action)[0], text)

    def test_a_players_change_told_only_in_the_enemy_update_is_refused(self):
        for text in ("Acheron is reduced to 32 HP", "Acheron drops to 0",
                     "Acheron is restrained", "Acheron is now poisoned",
                     "Acheron regains 4 HP", "Acheron falls unconscious"):
            for action in (_prose(text), _enemy_op("Giant Rat_1", -1)):
                action["parameters"]["changes"] = text
                self.assertIsNotNone(_Turn().check(action)[0], text)
        # An HP update does not carry a condition.
        self.assertIsNotNone(_Turn().check(
            _prose("Acheron is restrained"),
            _op("Acheron", "hp_delta", "bite", delta=-5))[0])
        hurt = _op("Acheron", "condition_add", "web", condition="restrained")
        refusal, reply = _Turn().check(_prose("Acheron is restrained"), hurt)
        self.assertIsNone(refusal)
        self.assertEqual([hurt], reply["actions"])

    def test_harmless_mentions_of_a_player_are_still_dropped(self):
        for text in ("Acheron: miss", "no damage to Acheron",
                     "Attack[8] vs AC 19 misses Acheron"):
            refusal, reply = _Turn().check(_prose(text))
            self.assertIsNone(refusal, text)
            self.assertEqual([], reply["actions"], text)

    def test_damage_is_not_moved_when_the_pool_order_is_unknown(self):
        ally = _Turn()
        ally.encounter["creatures"].append(
            {"name": "Scout", "type": "npc", "status": "alive", "armorClass": 13})
        acted = _Turn()
        acted.get_remaining_enemies_for_round = lambda: ["Giant Rat_1"]
        downed = _Turn(dice=(18, 8))
        downed.encounter["creatures"][1].update(currentHitPoints=0, armorClass=10)
        for turn in (ally, acted, downed):
            self.assertIn("Acheron", turn.check(_enemy_op("Acheron", -5))[0] or "")

    def test_player_named_in_enemy_update_is_dropped_when_nothing_is_lost(self):
        hurt = _op("Acheron", "hp_delta", "bite", delta=-5)
        refusal, reply = _Turn().check(_prose(
            "Giant Rat_1 bites Acheron for 5 damage. Giant Rat_2 misses Merisiel."), hurt)
        self.assertIsNone(refusal)
        self.assertEqual([hurt], reply["actions"])

    def test_damage_told_only_in_the_enemy_update_is_refused(self):
        refusal, _reply = _Turn().check(_prose("Giant Rat_1 bites Acheron for 5 damage."))
        self.assertIn("Acheron", refusal)

    def test_hit_points_move_only_when_the_dice_prove_them(self):
        refusal, reply = _Turn().check(_enemy_op("Acheron", -5))
        self.assertIsNone(refusal)
        self.assertEqual(["updateCharacterInfo"], [a["action"] for a in reply["actions"]])
        self.assertEqual([{"op": "hp_delta", "delta": -5}],
                         reply["actions"][0]["parameters"]["ops"])
        for turn, delta in ((_Turn(), -4), (_Turn(dice=(18, 18)), -5),
                            (_Turn(dice=(3, 2)), -5)):
            refusal, reply = turn.check(_enemy_op("Acheron", delta))
            self.assertIn("Acheron", refusal)
            self.assertNotIn("updateCharacterInfo", [a["action"] for a in reply["actions"]])

    def test_one_hit_is_never_applied_twice(self):
        op = _enemy_op("Acheron", -5)
        for actions in ((op, _enemy_op("Acheron", -5)),
                        (op, _op("Merisiel", "hp_delta", "bite", delta=-5)),
                        (op, _op("Acheron", "hp_delta", "bite", delta=-5))):
            self.assertIsNotNone(_Turn().check(*actions)[0])

    def test_damage_is_never_refused_on_the_attack_die(self):
        # Advantage (Pack Tactics) rolls a second die Python cannot rule out.
        hurt = _op("Acheron", "hp_delta", "bite", delta=-5)
        refusal, reply = _Turn(dice=(2, 2)).check(hurt)
        self.assertIsNone(refusal)
        self.assertEqual([hurt], reply["actions"])

    def test_enemy_loss_beside_a_player_name_keeps_its_ops(self):
        action = _enemy_op("Giant Rat_1", -3)
        action["parameters"]["changes"] = (
            "Giant Rat_1 takes 3 damage from Acheron's Hellish Rebuke")
        refusal, reply = _Turn().check(action)
        self.assertIsNone(refusal)
        self.assertEqual("Giant Rat_1 hp_delta -3",
                         reply["actions"][0]["parameters"]["changes"])

    def test_round_is_held_while_a_player_has_not_acted(self):
        self.assertEqual(1, _Turn(unacted=["Acheron"]).check()[1]["combat_round"])
        self.assertEqual(2, _Turn().check()[1]["combat_round"])

    def test_prompt_lists_only_living_enemies_and_this_turns_dice(self):
        turn = _Turn()
        prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
        self.assertIn("Giant Rat_1 (HP 7/7, AC 12): Bite +4 to hit, 1d4+2", prompt)
        self.assertNotIn("Giant Rat_3", prompt)
        self.assertIn("Giant Rat_1: STR:9", prompt)
        self.assertIn("d4: [3,2,4]", prompt)
        self.assertEqual(1, prompt.count("rarely all on one"))


class CompanionDamageFactsTests(unittest.TestCase):
    """TABLETOP MODE: Real prompt math, with no sheet IO or model calls."""

    def scenario(self, pcs=1, dice=(12,), pool="1,2,3,4,5,6"):
        turn = CompanionAttackTests().companion_turn(pcs)
        turn.encounter["preroll_cache"]["rolls"] += (
            "\nScout Kira: %s (%s attack%s available: %s)\n"
            % (", ".join("Attack[%s]" % die for die in dice), len(dice),
               "s" if len(dice) != 1 else "", ", ".join(["Bow"] * len(dice))))
        turn.encounter["preroll_cache"]["rolls"] = turn.encounter["preroll_cache"]["rolls"].replace(
            "d4: [3,2,4] | d6: [1]", "d4: [3,2,4] | d6: [%s]" % pool)
        self.sheets = {"Scout Kira": {"attacksAndSpellcasting": [
            {"name": "Bow", "attackBonus": 4, "damageDice": "1d6", "damageBonus": 4}]}}
        return turn

    def prompt(self, turn, armor=""):
        with patch("utils.pc_manager.get_character_state", self.sheets.get):
            return build_enemy_prompt(turn.encounter, turn.definitions, turn, [], armor)

    def test_bonus_crit_and_tail_reservation_for_one_and_four_pcs(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.scenario(pcs, (12, 20, 1))
                before = json.dumps(turn.encounter, sort_keys=True)
                prompt = self.prompt(turn)
                self.assertIn("die 12, total to hit 16; hits Giant Rat_1, Giant Rat_2", prompt)
                self.assertIn("damage on a hit 10 (reserved dice [6], bonus +4)", prompt)
                self.assertIn("damage on a hit 13 (reserved dice [4, 5], bonus +4)", prompt)
                self.assertIn("critical: doubled damage dice", prompt)
                self.assertIn("die 1, total to hit 5; hits none; damage on a hit 0", prompt)
                self.assertIn("d6: [1,2,3]", prompt)
                self.assertNotIn("d6: [1,2,3,4,5,6]", prompt)
                self.assertEqual(before, json.dumps(turn.encounter, sort_keys=True))
                for fact in companion_damage_facts(turn.encounter, turn):
                    self.assertIn(fact, prompt)
                # Retries use the same facts even if a sheet is no longer readable.
                self.sheets.clear()
                self.assertEqual(prompt, self.prompt(turn))
                turn.encounter["combat_round"] = 2
                self.assertEqual([], companion_damage_facts(turn.encounter, turn))

    def test_cover_and_natural_rolls_use_prompt_ac(self):
        turn = self.scenario(dice=(12, 20, 1))
        prompt = self.prompt(turn, "Giant Rat_1: 17 (effective AC; base 12, three-quarters cover)\n"
                                  "Giant Rat_2: 100")
        self.assertIn("die 12, total to hit 16; hits none", prompt)
        self.assertIn("die 20, total to hit 24; hits Giant Rat_1, Giant Rat_2", prompt)
        self.assertIn("die 1, total to hit 5; hits none", prompt)
        self.assertIn("d6: [1,2,3,4]", prompt)

    def test_exact_ac_boundary_zero_bonus_and_natural_one(self):
        turn = self.scenario(dice=(12, 1))
        attack = self.sheets["Scout Kira"]["attacksAndSpellcasting"][0]
        attack.update(attackBonus=0, damageBonus=0)
        prompt = self.prompt(turn)
        self.assertIn("die 12, total to hit 12; hits Giant Rat_1, Giant Rat_2", prompt)
        self.assertIn("damage on a hit 6 (reserved dice [6], bonus +0)", prompt)
        turn = self.scenario(dice=(1,))
        self.sheets["Scout Kira"]["attacksAndSpellcasting"][0]["attackBonus"] = 100
        prompt = self.prompt(turn)
        self.assertIn("die 1, total to hit 101; hits none", prompt)
        self.assertIn("d6: [1,2,3,4,5,6]", prompt)

    def test_fallback_is_whole_companion_and_does_not_reserve_dice(self):
        for bad in ({}, {"name": "Bow", "attackBonus": 4, "damageDice": "spell"},
                    {"name": "Bow", "type": "spell", "attackBonus": 4, "damageDice": "1d6"},
                    {"name": "Bow", "damageDice": "1d6"},
                    {"name": "Bow", "attackBonus": "4", "damageDice": "1d6"}):
            turn = self.scenario()
            self.sheets["Scout Kira"] = {"attacksAndSpellcasting": [bad]}
            prompt = self.prompt(turn)
            self.assertEqual([], companion_damage_facts(turn.encounter, turn))
            self.assertIn("d6: [1,2,3,4,5,6]", prompt)
        turn = self.scenario(dice=(12, 20), pool="6,5")
        self.assertIn("d6: [6,5]", self.prompt(turn))
        self.assertEqual([], companion_damage_facts(turn.encounter, turn))

    def test_attack_names_only_when_mechanics_differ(self):
        turn = self.scenario(dice=(12, 12))
        self.sheets["Scout Kira"]["attacksAndSpellcasting"].append(
            {"name": "Dagger", "attackBonus": 2, "damageDice": "1d4", "damageBonus": 1})
        turn.encounter["preroll_cache"]["rolls"] = turn.encounter["preroll_cache"]["rolls"].replace(
            "available: Bow, Bow", "available: Bow, Dagger")
        prompt = self.prompt(turn)
        self.assertIn("attack 1 (Bow):", prompt)
        self.assertIn("attack 2 (Dagger):", prompt)
        self.assertIn("damage on a hit 5 (reserved dice [4], bonus +1)", prompt)

    def test_alternative_attacks_share_one_die_reservation(self):
        turn = self.scenario(pool="6")
        self.sheets["Scout Kira"]["attacksAndSpellcasting"].append(
            {"name": "Dagger", "attackBonus": 4, "damageDice": "1d6", "damageBonus": 1})
        turn.encounter["preroll_cache"]["rolls"] = turn.encounter["preroll_cache"]["rolls"].replace(
            "available: Bow)", "available: Bow or Dagger)")
        prompt = self.prompt(turn)
        self.assertIn("attack 1 (Bow):", prompt)
        self.assertIn("attack 1 (Dagger):", prompt)
        self.assertIn("d6: []", prompt)
        self.assertIn("damage on a hit 10", prompt)
        self.assertIn("damage on a hit 7", prompt)

    def test_finishing_restriction_and_pass_exception_for_both_party_sizes(self):
        for pcs in (1, 4):
            turn = self.scenario(pcs)
            # Keep a dead foe in the encounter; this is still a lone living foe.
            turn.encounter["creatures"][1]["currentHitPoints"] = 0
            prompt = self.prompt(turn)
            self.assertIn("Scout Kira may attack: none; must leave: Giant Rat_1", prompt)
            self.assertIn("Every possible hit is on a foe to leave: do not attack", prompt)
            self.assertNotIn("leader (unique highest", prompt)
            turn.pc_phase_event_ledger = []
            prompt = self.prompt(turn)
            self.assertIn("Companions MAY finish foes, including a lone foe", prompt)
            self.assertNotIn("must leave:", prompt)
            turn.pc_phase_event_ledger = [
                {"round": 0, "phase": "PC_PHASE", "actor": "Acheron", "kind": "attack_damage"}]
            self.assertIn("Companions MAY finish foes", self.prompt(turn))
            turn.pc_phase_event_ledger[0]["round"] = 1
            turn.pc_states["Acheron"].current_hp = 0
            self.assertIn("Companions MAY finish foes", self.prompt(turn))

    def test_opening_finishing_restriction_for_both_party_sizes(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.scenario(pcs)
                turn.encounter["creatures"][1]["currentHitPoints"] = 0
                turn.pc_phase_event_ledger = []
                turn.encounter["openingEnemyBatchPending"] = True
                prompt = self.prompt(turn)
                self.assertIn("Scout Kira may attack: none; must leave: Giant Rat_1", prompt)
                self.assertNotIn("Companions MAY finish foes", prompt)
                turn.pc_states["Acheron"].current_hp = 0
                prompt = self.prompt(turn)
                self.assertIn("Companions MAY finish foes", prompt)
                self.assertNotIn("must leave:", prompt)
                turn.pc_states["Acheron"].current_hp = 10
                turn.encounter["openingEnemyBatchPending"] = False
                prompt = self.prompt(turn)
                self.assertIn("Companions MAY finish foes", prompt)
                self.assertNotIn("must leave:", prompt)
                del turn.encounter["openingEnemyBatchPending"]
                prompt = self.prompt(turn)
                self.assertIn("Companions MAY finish foes", prompt)
                self.assertNotIn("must leave:", prompt)

    def test_passing_players_direct_a_companion_finish_for_one_and_four_pcs(self):
        line = "Python fact: finish %s this turn: Scout Kira attack 1 (Bow) against it now"
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.scenario(pcs)
                turn.encounter["creatures"][0]["currentHitPoints"] = 1
                turn.encounter["creatures"][1]["currentHitPoints"] = 1
                self.assertNotIn("Python fact: finish", self.prompt(turn))
                turn.pc_phase_event_ledger = []
                prompt = self.prompt(turn)
                self.assertIn(line % "Giant Rat_1", prompt)
                # One die fells one foe only.
                self.assertEqual(1, prompt.count("Python fact: finish"))
                turn.encounter["openingEnemyBatchPending"] = True
                self.assertNotIn("Python fact: finish", self.prompt(turn))
                del turn.encounter["openingEnemyBatchPending"]
                turn.encounter["creatures"][-1]["status"] = "charmed"
                self.assertNotIn("Python fact: finish", self.prompt(turn))
                # Two weapons on one die with different hit lists still fell one foe.
                turn = self.scenario(pcs)
                turn.pc_phase_event_ledger = []
                for foe in turn.encounter["creatures"][:2]:
                    foe["currentHitPoints"] = 1
                self.sheets["Scout Kira"]["attacksAndSpellcasting"].append(
                    {"name": "Dagger", "attackBonus": 0, "damageDice": "1d4", "damageBonus": 1})
                turn.encounter["preroll_cache"]["rolls"] = turn.encounter["preroll_cache"][
                    "rolls"].replace("available: Bow)", "available: Bow or Dagger)")
                self.assertEqual(1, self.prompt(turn, "Giant Rat_2: 14").count(
                    "Python fact: finish"))
                turn = self.scenario(pcs, dice=(1,))
                turn.encounter["creatures"][0]["currentHitPoints"] = 1
                turn.pc_phase_event_ledger = []
                self.assertNotIn("Python fact: finish", self.prompt(turn))

    def test_two_companions_cumulative_damage_uses_initiative_order(self):
        turn = self.scenario(pool="1,2,3,4,5,6")
        turn.encounter["creatures"][0]["currentHitPoints"] = 19
        turn.encounter["creatures"][1]["currentHitPoints"] = 0
        turn.encounter["creatures"].append({"name": "Dunn", "type": "npc"})
        self.sheets["Dunn"] = self.sheets["Scout Kira"]
        turn.encounter["preroll_cache"]["rolls"] += "\nDunn: Attack[12] (1 attack available: Bow)"
        turn.get_remaining_enemies_for_round = lambda: ["Scout Kira", "Dunn", "Giant Rat_1"]
        prompt = self.prompt(turn)
        self.assertIn("Scout Kira may attack: Giant Rat_1; must leave: none", prompt)
        self.assertIn("Dunn may attack: none; must leave: Giant Rat_1", prompt)
        self.assertIn("d6: [1,2,3,4]", prompt)

    def test_two_attacks_offer_one_safe_shot_per_foe_for_one_and_four_pcs(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.scenario(pcs, dice=(12, 12), pool="2,5,4")
                for foe in turn.encounter["creatures"]:
                    if foe["type"] == "enemy" and foe["currentHitPoints"] > 0:
                        foe.update(currentHitPoints=11, maxHitPoints=11)
                turn.encounter["creatures"].append({"name": "Dunn", "type": "npc"})
                self.sheets["Dunn"] = {"attacksAndSpellcasting": [
                    {"name": "Bow", "attackBonus": 4, "damageDice": "1d6", "damageBonus": 0}]}
                turn.encounter["preroll_cache"]["rolls"] += (
                    "\nDunn: Attack[12] (1 attack available: Bow)")
                turn.get_remaining_enemies_for_round = lambda: ["Scout Kira", "Dunn"]
                prompt = self.prompt(turn)
                self.assertIn(
                    "Scout Kira may attack: Giant Rat_1 (attack 1 only), "
                    "Giant Rat_2 (attack 1 only); must leave: none", prompt)
                self.assertIn("Each listed limit is per foe", prompt)
                # Only the offered 8 counts, not the withheld 9: 8 + 2 < 11.
                self.assertIn("Dunn may attack: Giant Rat_1, Giant Rat_2; must leave: none", prompt)
                for foe in turn.encounter["creatures"]:
                    if foe["type"] == "enemy" and foe["currentHitPoints"] > 0:
                        foe["currentHitPoints"] = 18
                self.assertIn(
                    "Scout Kira may attack: Giant Rat_1, Giant Rat_2; must leave: none",
                    self.prompt(turn))

    def test_safe_attacks_choose_the_largest_set_not_an_initiative_prefix(self):
        turn = self.scenario(dice=(12, 12, 12), pool="1,2,6")
        self.sheets["Scout Kira"]["attacksAndSpellcasting"][0]["damageBonus"] = 0
        for foe in turn.encounter["creatures"]:
            if foe["type"] == "enemy" and foe["currentHitPoints"] > 0:
                foe["currentHitPoints"] = 4
        self.assertIn(
            "Scout Kira may attack: Giant Rat_1 (attacks 2, 3 only), "
            "Giant Rat_2 (attacks 2, 3 only); must leave: none", self.prompt(turn))

    def test_dead_leader_is_not_replaced_by_next_highest(self):
        turn = self.scenario()
        turn.encounter["creatures"].append({
            "name": "Dead Boss", "type": "enemy", "currentHitPoints": 0, "maxHitPoints": 100})
        turn.encounter["creatures"][0]["maxHitPoints"] = 12
        prompt = self.prompt(turn)
        self.assertNotIn("leader (unique highest", prompt)
        self.assertNotIn("and the leader belong", prompt)

    def test_committed_pc_hp_loss_records_round_scoped_attack(self):
        from core.combat.multi_pc.manager import MultiPCCombatManager
        manager = MultiPCCombatManager()
        manager.initialize_from_party({"partyMembers": ["Acheron"]})
        manager.current_round = 3
        manager.pc_phase_complete = False
        before = {"combat_round": 3, "creatures": [
            {"name": "Bandit", "type": "enemy", "currentHitPoints": 10}]}
        after = {"creatures": [{"name": "Bandit", "type": "enemy", "currentHitPoints": 4}]}
        record_pc_enemy_hp_loss(before, after, manager, "turn-1")
        record_pc_enemy_hp_loss(before, after, manager, "turn-1")
        events = manager.pc_phase_event_ledger
        self.assertEqual(1, len(events))
        self.assertEqual(("attack_damage", "PC_PHASE", 3, "Acheron"),
                         tuple(events[0][k] for k in ("kind", "phase", "round", "actor")))
        manager.pc_phase_complete = True
        record_pc_enemy_hp_loss(before, after, manager, "turn-2")
        self.assertEqual(1, len(events))


class DownIsNotDeadTests(unittest.TestCase):
    def facts(self, sheet, *ops, name="Acheron"):
        encounter = {"creatures": [{"name": "Acheron", "type": "player"},
                                   {"name": "Giant Rat_1", "type": "enemy"}]}
        actions = [_op(name, "hp_delta", "x", delta=d) for d in ops]
        return down_facts(encounter, actions, lambda _name: sheet)

    def test_leftover_damage_below_maximum_is_unconscious(self):
        sheet = {"hitPoints": 9, "maxHitPoints": 22}
        for delta in (-9, -13, -30):
            line, = self.facts(sheet, delta)
            self.assertIn("Acheron is at 0 HP and unconscious (not dead)", line)

    def test_leftover_damage_of_maximum_or_more_is_dead(self):
        sheet = {"hitPoints": 9, "maxHitPoints": 22}
        for delta in (-31, -40):
            self.assertIn("Acheron is at 0 HP and dead", self.facts(sheet, delta)[0])
        # At 0 HP all of a hit is left over.
        down = {"hitPoints": 0, "maxHitPoints": 22}
        self.assertIn("dead", self.facts(down, -22)[0])
        self.assertIn("unconscious", self.facts(down, -21)[0])

    def test_recorded_state_decides_without_a_change(self):
        down = {"hitPoints": 0, "maxHitPoints": 22, "status": "unconscious"}
        self.assertIn("unconscious (not dead)", self.facts(down)[0])
        for dead in ({"status": "dead"}, {"deathSaves": {"failures": 3}}):
            self.assertIn("and dead", self.facts(dict(down, **dead))[0])

    def test_nobody_down_gives_no_fact(self):
        self.assertEqual([], self.facts({"hitPoints": 9, "maxHitPoints": 22}, -8))
        self.assertEqual([], self.facts({"hitPoints": 0, "maxHitPoints": 22}, 5))
        self.assertEqual([], self.facts(None, -99))
        self.assertEqual([], self.facts(
            {"hitPoints": 9, "maxHitPoints": 22}, -99, name="Giant Rat_1"))

    def test_enemy_prompt_states_who_is_down(self):
        turn = _Turn()
        turn.pc_states = dict(turn.pc_states)
        turn.pc_states["Acheron"] = SimpleNamespace(current_hp=0, max_hp=30)
        sheets = {"Acheron": {"hitPoints": 0, "maxHitPoints": 30}}
        with patch("utils.pc_manager.get_character_state", sheets.get):
            prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
        self.assertEqual(1, prompt.count("Acheron is at 0 HP and unconscious"))
        self.assertNotIn("Merisiel is at 0 HP", prompt)
        self.assertIn("One attack die is one attack", prompt)

    def test_restating_that_a_downed_player_is_unconscious_is_not_refused(self):
        for text in ("Acheron lies unconscious", "Acheron is knocked out"):
            turn = _Turn()
            turn.pc_states = dict(turn.pc_states)
            turn.pc_states["Acheron"] = SimpleNamespace(current_hp=0, max_hp=30)
            self.assertIsNone(turn.check(_prose(text))[0], text)
            # A death is still a change that must not be lost.
            self.assertIsNotNone(turn.check(_prose("Acheron is dead"))[0])


class CompanionAttackTests(unittest.TestCase):
    """A companion or player striking an enemy is not a change to the striker."""

    def companion_turn(self, pcs, acting=True):
        turn = _Turn()
        turn.pc_states = {n: SimpleNamespace(current_hp=30, max_hp=30)
                          for n in HERO_NAMES[:pcs]}
        turn.encounter["creatures"] = [
            c for c in turn.encounter["creatures"] if c["type"] == "enemy"]
        turn.encounter["creatures"] += [
            {"name": n, "type": "player", "armorClass": 15} for n in turn.pc_states]
        turn.encounter["creatures"].append({"name": "Scout Kira", "type": "npc"})
        pending = ["Giant Rat_1", "Giant Rat_2"] + (["Scout Kira"] if acting else [])
        turn.get_remaining_enemies_for_round = lambda: pending
        turn.pc_phase_event_ledger = [
            {"round": 1, "phase": "PC_PHASE", "actor": "Acheron", "kind": "attack_miss"}]
        return turn

    def test_companion_support_rule_and_turn_facts_for_one_and_four_pcs(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.companion_turn(pcs)
                turn.encounter["creatures"][0]["maxHitPoints"] = 12
                with patch("utils.pc_manager.get_character_state", return_value=None):
                    prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
                self.assertIn("The finishing blow and the leader belong to the players", prompt)
                self.assertIn("unless a player explicitly asks", prompt)
                self.assertNotIn("compare its damage with that enemy's current HP", prompt)
                self.assertIn("leader (unique highest maxHitPoints): Giant Rat_1", prompt)
                self.assertIn("Giant Rat_1 7/12; Giant Rat_2 7/7", prompt)
                self.assertIn("<guards|distracts|binds|heals|warns|attacks>", prompt)
                self.assertNotIn("Exception this turn", prompt)
                turn.pc_states["Acheron"].current_hp = 0
                with patch("utils.pc_manager.get_character_state", return_value=None):
                    prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
                self.assertIn("player character down: Acheron", prompt)
                self.assertIn("Exception this turn", prompt)
                turn.get_remaining_enemies_for_round = lambda: ["Giant Rat_1"]
                with patch("utils.pc_manager.get_character_state", return_value=None):
                    prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
                self.assertNotIn("COMPANION TURN", prompt)
                self.assertNotIn("Exception this turn", prompt)

    def test_a_lone_enemy_is_not_a_leader_for_one_and_four_pcs(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                turn = self.companion_turn(pcs)
                turn.encounter["creatures"] = [c for c in turn.encounter["creatures"]
                                               if c["type"] != "enemy" or c["name"] == "Giant Rat_1"]
                turn.get_remaining_enemies_for_round = lambda: ["Giant Rat_1", "Scout Kira"]
                turn.pc_states["Acheron"].current_hp = 0
                with patch("utils.pc_manager.get_character_state", return_value=None):
                    prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
                companion = prompt[prompt.index("COMPANION TURN"):prompt.index("Ally NPCs (")]
                self.assertNotIn("leader", companion)
                self.assertIn("Companions MAY finish foes", companion)
                self.assertNotIn("compare its damage", companion)
                self.assertIn("companions may finish enemies to protect the party", companion)

    def test_tied_enemies_have_no_leader(self):
        turn = self.companion_turn(4)
        with patch("utils.pc_manager.get_character_state", return_value=None):
            prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
        self.assertNotIn("leader (unique highest", prompt)

    def test_non_attack_companion_plans_are_accepted(self):
        for pcs in (1, 4):
            turn = self.companion_turn(pcs)
            for verb in ("guards", "distracts", "binds", "heals", "warns"):
                with self.subTest(pcs=pcs, verb=verb):
                    reply = {"plan": "Scout Kira %s near Acheron." % verb,
                             "narration": "Scout Kira holds the line.",
                             "combat_round": 2, "actions": []}
                    self.assertEqual((None, []), check_enemy_reply(
                        reply, turn.encounter, turn.definitions, turn))

    def test_typed_companion_request_survives_enemy_turn_history_projection(self):
        from core.combat.turn_commit import conversation_history_for_prompt

        request = "Scout Kira, finish Giant Rat_1 for me!"
        history = [
            {"role": "user", "content": "--- CURRENT COMBAT STATE ---\n"
             "--- END OF STATE & DICE ---\nPlayer: " + request},
            {"role": "user", "content": "--- CURRENT COMBAT STATE ---\nPlayer: /end"},
        ]
        history = combat_manager.clean_old_dm_notes(history)
        history = combat_manager.clean_combat_state_blocks(history)
        history.append({"role": "user", "content": "Enemies turn."})
        visible = conversation_history_for_prompt(history)
        self.assertIn(request, visible[0]["content"])

    def check(self, pcs, text, *extra):
        turn = _Turn()
        turn.encounter["creatures"] = [
            c for c in turn.encounter["creatures"]
            if c["type"] == "enemy" or c["name"] in ("Acheron", "Merisiel")[:pcs]]
        turn.encounter["creatures"].append(
            {"name": "Scout Kira", "type": "npc", "status": "alive"})
        action = _enemy_op("Giant Rat_1", -7)
        action["parameters"]["changes"] = text
        return turn.check(action, *extra)

    def test_an_attack_on_an_enemy_passes_and_keeps_only_its_ops(self):
        texts = (
            "%s's arrow strikes Giant Rat_1, dealing 7 damage",
            "%s hits Giant Rat_1 for 7 piercing damage",
            "%s attacks the Giant Rat_1 with a shortbow for 7 damage",
            "%s deals 7 damage to Giant Rat_1",
            "Giant Rat_1 HP 7->0 from %s",
            "Giant Rat_1 takes 7 damage from %s and dies",
            "%s shoots Giant Rat_1, which dies",
        )
        for pcs in (1, 4):
            for name in ("Scout Kira", "Acheron"):
                for text in texts:
                    with self.subTest(pcs=pcs, text=text % name):
                        refusal, reply = self.check(pcs, text % name)
                        self.assertIsNone(refusal)
                        action, = reply["actions"]
                        self.assertEqual("Giant Rat_1 hp_delta -7",
                                         action["parameters"]["changes"])

    def harm(self, pcs, plan, changes="Takes 5 damage.", conditions=(), sheet=None):
        turn = _Turn()
        turn.encounter["creatures"] = [
            c for c in turn.encounter["creatures"]
            if c["type"] == "enemy" or c["name"] in ("Acheron", "Merisiel")[:pcs]]
        turn.encounter["creatures"] += [
            {"name": "Scout Kira", "type": "npc", "status": "alive",
             "conditions": list(conditions)},
            {"name": "Dryad Sylara", "type": "npc", "status": "alive"}]
        hurt = _op("Acheron", "hp_delta", "x", delta=-5)
        hurt["parameters"]["changes"] = changes
        reply = {"plan": plan, "narration": "x", "combat_round": 2, "actions": [hurt]}
        with patch("utils.pc_manager.get_character_state", lambda _name: sheet):
            return check_enemy_reply(reply, turn.encounter, turn.definitions, turn)[0]

    def test_a_companion_never_harms_their_own_side(self):
        for pcs in (1, 4):
            for plan, changes in (
                    ("Scout Kira attacks Acheron.", "Takes 5 damage."),
                    (["Giant Rat_1 attacks Acheron", "Scout Kira attacks Acheron"], "x"),
                    ("Scout Kira attacks Dryad Sylara.", "Takes 5 damage."),
                    ("Scout Kira attacks Giant Rat_1.", "Takes 5 damage from Scout Kira."),
                    ("", "Scout Kira's arrow strikes Acheron for 5 damage")):
                with self.subTest(pcs=pcs, plan=plan, changes=changes):
                    self.assertIn("Scout Kira is a companion", self.harm(pcs, plan, changes))

    def test_an_enemy_hit_beside_a_companion_still_applies(self):
        for plan in ("Giant Rat_1 attacks Acheron. Scout Kira attacks Giant Rat_1.",
                     "Giant Rat_1 attacks Acheron. Scout Kira attacks Acheron's attacker.",
                     "Scout Kira does not attack Acheron; Scout Kira shouts."):
            self.assertIsNone(self.harm(1, plan, "Takes 5 damage from Giant Rat_1."), plan)

    def test_a_turned_companion_may_strike_their_own_side(self):
        plan = "Scout Kira attacks Acheron."
        self.assertIsNone(self.harm(1, plan, conditions=["charmed"]))
        for sheet in ({"condition_affected": ["confused"]},
                      {"temporaryEffects": [{"name": "Dominate Person"}]}):
            self.assertIsNone(self.harm(4, plan, sheet=sheet), sheet)

    def test_the_brawl_line_is_sent_once_and_only_with_an_acting_ally(self):
        turn = _Turn()
        line = "pull them apart or speak"
        self.assertNotIn(line, build_enemy_prompt(turn.encounter, turn.definitions, turn, []))
        turn.encounter["creatures"].append({"name": "Scout Kira", "type": "npc"})
        turn.get_remaining_enemies_for_round = lambda: ["Giant Rat_1", "Scout Kira"]
        prompt = build_enemy_prompt(turn.encounter, turn.definitions, turn, [])
        self.assertEqual(1, prompt.count(line))

    def test_a_change_to_a_hero_told_only_there_is_still_refused(self):
        texts = (
            "%s takes 5 damage",
            "%s takes 5 damage from Giant Rat_1",
            "Giant Rat_1 hits %s for 5 damage",
            "Giant Rat_1 deals 5 damage to %s",
            "%s hits Giant Rat_1 and takes 5 damage",
            "%s hits Giant Rat_1 for 7 damage and falls prone",
            "%s is hit by Giant Rat_1 for 5 damage",
            "%s HP 9->4 from Giant Rat_1",
        )
        for pcs in (1, 4):
            for name in ("Scout Kira", "Acheron"):
                for text in texts:
                    with self.subTest(pcs=pcs, text=text % name):
                        refusal, _reply = self.check(pcs, text % name)
                        self.assertIn("Take %s's name out" % name, refusal or "")

    def test_a_companions_recorded_hurt_passes(self):
        hurt = _op("Scout Kira", "hp_delta", "bite", delta=-5)
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                refusal, reply = self.check(pcs, "Scout Kira takes 5 damage", hurt)
                self.assertIsNone(refusal)
                self.assertIn(hurt, reply["actions"])


def _file_attacks(*names, **extra):
    """A monster file whose named actions all roll to hit and deal damage."""
    return dict(actions=[{"name": n, "attackBonus": 0 if n == "Multiattack" else 4,
                          "damageDice": "0d0" if n == "Multiattack" else "1d6"}
                         for n in names], **extra)


class MassiveDamageTests(unittest.TestCase):
    """Python records the death where the damage is applied to the sheet."""

    def test_leftover_of_maximum_kills_and_one_less_does_not(self):
        for delta, status in ((-31, "unconscious"), (-32, "dead")):
            sheet = {"hitPoints": 10, "maxHitPoints": 22, "status": "alive"}
            apply_hp_delta(sheet, delta)
            self.assertEqual(0, sheet["hitPoints"])
            self.assertEqual(status, normalize_life_state_fields(sheet)["status"])

    def test_killed_player_is_told_and_asked_no_death_save(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                game = Campaign(pcs=pcs, hero_hp=3)
                self.addCleanup(game.close)
                game.start_fight(rats=1)
                game.enemy_damage = 6
                # One PC: the fight ends by itself. Four: the others fight on.
                game.run_until_stuck(["/init 20", "/end"])
                self.assertEqual("dead", game.hero("Acheron")["status"])
                self.assertIn("Acheron takes massive damage and dies.", game.shown())
                self.assertNotIn("death saving throw", game.shown())
                self.assertEqual(pcs == 1, PARTY_DOWN_LINE in game.shown())

    def test_hp_command_kills_a_party_member_outright(self):
        game = Campaign(pcs=4, hero_hp=10)
        self.addCleanup(game.close)
        game.start_fight()
        game.run_until_stuck(["/init 20", "[Acheron]: /hp -20"])
        self.assertEqual("dead", game.hero("Acheron")["status"])
        self.assertIn("Dead.", game.shown())


class AttackCountTests(unittest.TestCase):
    def count(self, definition):
        names, number = count_monster_attacks(definition, "beast")
        return number, [a["name"] for a in names]

    def test_one_attack_when_the_file_says_nothing(self):
        spider = {"actions": [
            {"name": "Bite", "attackBonus": 5, "damageDice": "1d8"},
            {"name": "Bite (Poison)", "attackBonus": 0, "damageDice": "2d8"},
            {"name": "Web (Recharge 5-6)", "attackBonus": 5, "damageDice": ""}]}
        self.assertEqual((1, ["Bite", "Web (Recharge 5-6)"]), self.count(spider))
        self.assertEqual((1, ["beast attack"]), self.count({}))

    def test_a_bare_multiattack_gives_each_weapon_once_and_at_least_two(self):
        for names, number in ((("Multiattack", "Slam"), 2),
                              (("Multiattack", "Bite", "Claw"), 2),
                              (("Multiattack", "Scimitar", "Dagger", "Crossbow"), 3)):
            self.assertEqual(number, self.count(_file_attacks(*names))[0], names)
        special = _file_attacks("Bite", "Claw", "Tail",
                                specialAbilities=[{"name": "Multiattack"}])
        self.assertEqual(3, self.count(special)[0])

    def test_a_declared_multiattack_is_taken_as_written(self):
        declared = _file_attacks("Multiattack", "Bite", "Claw", multiattack=[
            {"action": "Claw", "count": 2}, {"action": "Bite", "count": 1}])
        self.assertEqual((3, ["Claw", "Claw", "Bite"]), self.count(declared))

    def test_the_preroll_line_offers_one_die_for_one_attack(self):
        encounter = {"creatures": [{"name": "Spider", "type": "enemy",
                                    "monsterType": "spider"}]}
        counted = count_monster_attacks(_file_attacks("Bite", "Web"), "spider")
        with patch.object(generate_prerolls_module, "get_monster_attacks",
                          return_value=counted):
            text = generate_prerolls_module.generate_prerolls(encounter, 1)
        line = next(x for x in text.splitlines() if x.startswith("Spider: Attack"))
        self.assertEqual(1, line.count("Attack["))
        self.assertIn("(1 attack available: Bite or Web)", line)


class WholeFightTests(unittest.TestCase):
    def setUp(self):
        NETWORK_ATTEMPTS.clear()
        self.addCleanup(lambda: self.assertEqual([], NETWORK_ATTEMPTS))

    def test_network_is_blocked(self):
        with self.assertRaises(NetworkBlocked):
            socket.create_connection(("api.openai.com", 443))
        with self.assertRaises(NetworkBlocked), socket.socket() as probe:
            probe.connect(("127.0.0.1", 9))
        NETWORK_ATTEMPTS.clear()

    def campaign(self, **kwargs):
        campaign = Campaign(**kwargs)
        self.addCleanup(campaign.close)
        return campaign

    def save_line(self, rolls):
        """Type this round's roll for whoever the fight is asking."""
        def line():
            name = get_combat_manager().get_next_pending_death_save_pc()
            self.assertIsNotNone(name, "no death save is pending")
            return "[%s]: %d" % (name, rolls[name])
        return line

    def check_round(self, game, round_number, phase="PC_PHASE"):
        """The files agree with each other and with the stated round."""
        encounter = game.encounter()
        self.assertEqual(round_number, encounter.get("combat_round", 1), game.seen)
        self.assertEqual(phase, encounter.get("combat_phase", "PC_PHASE"), game.seen)
        self.assertFalse(encounter.get("openingEnemyBatchPending"), game.seen)
        self.assertEqual(game.encounter_id,
                         game.tracker()["worldConditions"]["activeCombatEncounter"])
        for name in game.names:
            self.assertEqual(game.hero(name)["hitPoints"],
                             game.creature(name)["currentHitPoints"], name)
        self.assertTrue(game.history())

    def assert_over_and_next_fight_starts(self, game, result):
        self.assertIsNotNone(result[0], game.shown()[-3000:])
        self.assertEqual("", game.tracker()["worldConditions"]["activeCombatEncounter"])
        before = len(game.calls)
        game.after_fight()
        self.assertEqual(before, len(game.calls), "cleanup asked the model")
        for name in game.names:
            if game.hero(name)["hitPoints"] <= 0:
                _dump(game.root / "characters" / (name.lower() + ".json"),
                      _character(name, 30))
        game.start_fight(rats=1, rat_hp=1)
        second = game.run(["/init 20", "/att Giant Rat_1 18", "/dmg 9", "/end"])
        self.assertIsNotNone(second[0], game.shown()[-3000:])
        self.assertEqual("", game.tracker()["worldConditions"]["activeCombatEncounter"])

    def assert_fresh_dice(self, game):
        """No enemy batch is offered prerolls that an earlier batch used."""
        rolls = [batch[2] for batch in game.batches]
        self.assertEqual(len(rolls), len(set(rolls)), [b[:2] for b in game.batches])

    def test_one_pc_seven_rounds_won(self):
        game = self.campaign()
        game.start_fight(rats=3, rat_hp=7)
        lines = ["/init 20"]
        for round_number in range(1, 7):
            rat = "Giant Rat_%d" % ((round_number + 1) // 2)
            lines += ["/att %s 18" % rat, "/dmg 4", "/end",
                      lambda r=round_number: self.check_round(game, r + 1)]
        lines += [lambda: self.assertIn("SUMMARY:", json.dumps(game.history())),
                  "/att Giant Rat_3 18", "/dmg 9", "/end"]
        result = game.run(lines)
        self.assertEqual([], game.living_rats())
        self.assertLess(game.hero("Acheron")["hitPoints"], 30)
        self.assert_fresh_dice(game)
        self.assert_over_and_next_fight_starts(game, result)

    def test_four_pcs_down_death_save_healed_won(self):
        game = self.campaign(pcs=4)
        game.start_fight(rats=3, rat_hp=40)
        everyone = []
        for name in game.names:
            everyone += ["[%s]: /att Giant Rat_1 18" % name, "[%s]: /dmg 1" % name]

        def hit_hard(damage):
            return lambda: setattr(game, "enemy_damage", damage)

        def down():
            self.check_round(game, 3)
            self.assertEqual(0, game.hero("Acheron")["hitPoints"])

        heal = ("Merisiel pours a potion into Acheron, who stirs.",
                [_op("Acheron", "set_hp", "healed to 12", value=12)])
        result = game.run(
            ["/init 20"] + everyone + ["/end", lambda: self.check_round(game, 2),
             hit_hard(10)] + everyone + ["/end", down, hit_hard(0),
             "[Acheron]: 12", lambda: self.check_round(game, 3),
             lambda: game.words.append(heal), "[Merisiel]: I feed Acheron a potion.",
             lambda: self.assertEqual(12, game.hero("Acheron")["hitPoints"])]
            + ["[Acheron]: /end", lambda: self.check_round(game, 4), hit_hard(1)]
            + everyone + ["/end", lambda: self.check_round(game, 5)]
            + everyone + ["/end", lambda: self.check_round(game, 6)]
            + ["[Kira]: /att Giant Rat_1 18", "[Kira]: /dmg 99",
               "[Kira]: /att Giant Rat_2 18", "[Kira]: /dmg 99",
               "[Kira]: /att Giant Rat_3 18", "[Kira]: /dmg 99", "[Kira]: /end"])
        self.assertIn("Acheron", game.shown())
        self.assert_fresh_dice(game)
        self.assert_over_and_next_fight_starts(game, result)

    def test_enemies_yield(self):
        game = self.campaign()
        game.start_fight(rats=2)
        game.enemy_words.append(("The rats drop their scraps and scatter.", [
            # One updateEncounter for all of them, as the loop insists.
            {"action": "updateEncounter", "parameters": {"changes": "fled", "ops": [
                {"op": "set_status", "creature": rat, "status": "defeated"}
                for rat in ("Giant Rat_1", "Giant Rat_2")]}},
            {"action": "exit", "parameters": {}}]))
        result = game.run(["/init 20", "I stamp and roar at them!", "/end"])
        self.assert_over_and_next_fight_starts(game, result)

    def test_party_flees_even_when_the_summary_fails(self):
        game = self.campaign(pcs=4)
        game.start_fight()
        game.summary_fails = True
        game.words.append(("The party races for the stairs.", []))
        result = game.run(["/init 20", "We all run for the stairs!", "/end_combat"])
        self.assertNotIn("/end_combat does", game.shown())
        self.assertIn("We all run for the stairs!", game.seen)
        self.assertEqual([], game.words)
        self.assertIn("The party races for the stairs.", game.shown())
        game.summary_fails = False
        self.assert_over_and_next_fight_starts(game, result)

    def test_whole_party_down(self):
        """The fight ends by itself once no one can ever act again."""
        everyone_dies = [[1] * 4, [1] * 4]
        everyone_stable = [[12] * 4] * 3
        one_dies_first = [[1, 12, 12, 12], [1, 12, 12, 12], [None, 12, 12, 12]]
        one_stable_first = [[12, 1, 1, 1], [12] * 4, [12] * 4, [None, 12, 12, 12]]
        for rounds in (everyone_dies, everyone_stable, one_dies_first,
                       one_stable_first):
            with self.subTest(rounds=rounds):
                game = self.campaign(pcs=4, hero_hp=3)
                game.start_fight(rats=4)
                game.spread = True
                game.enemy_damage = 3
                lines = ["/init 20", "/end",
                         lambda: self.assertEqual([], game.standing())]
                for number, rolls in enumerate(rounds):
                    lines += ["/end"] if number else []
                    lines += [self.save_line(dict(zip(game.names, rolls)))
                              for roll in rolls if roll]
                # Any further request for input raises Stuck.
                result = game.run(lines)
                self.assertEqual([], game.lines)
                self.assertIn(PARTY_DOWN_LINE, game.shown())
                for index, name in enumerate(game.names):
                    dies = [r[index] for r in rounds].count(1) >= 2
                    sheet = game.hero(name)
                    self.assertEqual(0, sheet["hitPoints"], name)
                    self.assertEqual("dead" if dies else "unconscious",
                                     sheet["status"], name)
                self.assertEqual("", game.tracker()["worldConditions"]
                                 ["activeCombatEncounter"])
                game.after_fight()
                # A new fight with the same party ends at once, unasked.
                game.start_fight(rats=1)
                self.assertIsNotNone(game.run([])[0])
                self.assertEqual("", game.tracker()["worldConditions"]
                                 ["activeCombatEncounter"])

    def test_monster_without_challenge_rating_can_be_beaten(self):
        game = self.campaign()
        monster = game.root / "modules" / MODULE / "monsters" / "giant_rat.json"
        stats = _load(monster)
        del stats["challengeRating"]
        _dump(monster, stats)
        game.start_fight(rats=1)
        result = game.run(["/init 20", "/att Giant Rat_1 18", "/dmg 99", "/end"])
        self.assertIsNotNone(result[0], game.shown()[-3000:])
        self.assertEqual("", game.tracker()["worldConditions"]["activeCombatEncounter"])
        self.assertEqual(0, game.hero("Acheron")["experience_points"])

    def test_the_last_kill_ends_the_fight_once(self):
        """No extra /end once every enemy is down, by /dmg or by a turn."""
        kill = ("The rat is crushed.", [
            _op("Giant Rat_1", "hp_delta", "crushed", delta=-7),
        ])
        for path in ("/dmg", "turn"):
            for pcs in (1, 4):
                with self.subTest(path=path, pcs=pcs):
                    game = self.campaign(pcs=pcs)
                    game.start_fight(rats=1)
                    lines = ["/att Giant Rat_1 18", "/dmg 99"]
                    if path == "turn":
                        game.words.append(kill)
                        lines = ["I stamp on the rat."]
                    # Any further request for input raises Stuck.
                    result = game.run(["/init 20"] + lines)
                    # TABLETOP MODE: XP is added by Python, no model call.
                    self.assertEqual(0, game.calls.count("updates"))
                    xp = [game.hero(n)["experience_points"] for n in game.names]
                    self.assertTrue(all(value > 0 for value in xp), xp)
                    self.assertEqual(1, game.calls.count("combat_summary"))
                    self.assertEqual(path == "/dmg", "The fight is over." in game.shown())
                    self.assert_over_and_next_fight_starts(game, result)

    def test_sheets_hold_every_change_after_end_combat(self):
        game = self.campaign(pcs=4)
        game.start_fight(rats=1, rat_hp=30)

        def saved(name, hp, status):
            def check():
                self.assertEqual((hp, status), (game.hero(name)["hitPoints"],
                                                game.hero(name)["status"]), name)
            return check

        final = {}

        def manager_state():
            for name, state in get_combat_manager().pc_states.items():
                final[name] = (state.current_hp, state.status.value)

        result = game.run([
            "/init 20", "/end", saved("Acheron", 29, "alive"),
            "[Acheron]: /hp -4", saved("Acheron", 25, "alive"),
            "[Acheron]: /att Merisiel 18", "[Acheron]: /dmg 5",
            saved("Merisiel", 25, "alive"),
            "[Acheron]: /att Kira 18", "[Acheron]: /dmg 40",
            saved("Kira", 0, "unconscious"),
            "[Acheron]: /end", saved("Kira", 0, "unconscious"),
            "[Kira]: 12",
            lambda: self.assertEqual(1, game.hero("Kira")["deathSaves"]["successes"]),
            "[Kira]: /hp 3", saved("Kira", 3, "alive"),
            manager_state, "[Kira]: /end_combat"])
        before = len(game.calls)
        game.after_fight()
        self.assertEqual(before, len(game.calls), "cleanup asked the model")
        self.assertIsNotNone(result[0])
        for name in game.names:
            hp, status = final[name]
            sheet = game.hero(name)
            self.assertEqual(hp, sheet["hitPoints"], name)
            self.assertEqual({"dead": "dead", "incapacitated": "unconscious",
                              "stable": "unconscious"}.get(status, "alive"),
                             sheet["status"], name)

    def test_save_load_and_fight_on(self):
        game = self.campaign()
        game.start_fight(rats=2, rat_hp=30)
        turn = ["/att Giant Rat_1 18", "/dmg 4", "/end"]
        result = game.run(["/init 20"] + turn + turn + ["/save"] + turn + ["/quit"])
        self.assertEqual((None, None), result)
        self.assertEqual(4, game.encounter()["combat_round"])
        game.after_fight()
        with game.stubbed():
            manager = SaveGameManager()
            saved = manager.list_save_games()
            restored, message = manager.restore_save_game(saved[0]["save_folder"])
        self.assertTrue(restored, message)
        self.check_round(game, 3)
        result = game.run(
            turn + [lambda: self.check_round(game, 4),
                    "/att Giant Rat_1 18", "/dmg 99",
                    "/att Giant Rat_2 18", "/dmg 99", "/end"])
        self.assert_over_and_next_fight_starts(game, result)

    def test_turns_ended_in_words(self):
        game = self.campaign()
        game.start_fight(rats=1, rat_hp=30)
        result = game.run([
            "/init 20", "end turn", lambda: self.check_round(game, 2),
            "end", lambda: self.check_round(game, 3),
            # A sentence is answered but does not end the turn (see report).
            "That is my turn done.", lambda: self.check_round(game, 3),
            # The last /dmg ends the fight; no further turn is asked for.
            "/att Giant Rat_1 18", "/dmg 99"])
        self.assertIn("holds their ground", game.shown())
        self.assertEqual(2, len(game.batches))
        self.assert_over_and_next_fight_starts(game, result)

    def test_enemies_go_first(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                game = self.campaign(pcs=pcs)
                game.start_fight(rats=2, first="dmGroup", rat_hp=30)

                def turn(round_number, batches):
                    def check():
                        self.check_round(game, round_number)
                        self.assertEqual(batches, len(game.batches))
                    return check

                result = game.run([
                    "/init 2", turn(1, 1), "/att Giant Rat_1 18", "/dmg 4", "/end",
                    turn(2, 2), "I circle the rats.", turn(2, 2), "/end",
                    turn(3, 3), "/att Giant Rat_1 18", "/dmg 99",
                    "/att Giant Rat_2 18", "/dmg 99", "/end"])
                self.assert_fresh_dice(game)
                self.assert_over_and_next_fight_starts(game, result)

    def test_reply_refused_twice_then_accepted(self):
        game = self.campaign()
        game.start_fight(rats=1, rat_hp=30)
        result = game.run([
            "/init 20", lambda: setattr(game, "refusals", 2), "/end",
            lambda: self.check_round(game, 2),
            lambda: self.assertEqual(29, game.hero("Acheron")["hitPoints"]),
            # Refused on every try: the last reply is used and play goes on.
            lambda: setattr(game, "refusals", 5), "/end",
            lambda: self.check_round(game, 3),
            # Never readable: nothing changes, the player is told and retries.
            lambda: setattr(game, "garbled", 5), "/end",
            lambda: self.check_round(game, 3),
            lambda: self.assertIn(TURN_FAILED_LINE, game.shown()), "/end",
            lambda: self.check_round(game, 4),
            "/att Giant Rat_1 18", "/dmg 99", "/end"])
        self.assert_over_and_next_fight_starts(game, result)

    def test_unprovable_enemy_reply_never_changes_hit_points(self):
        game = self.campaign()
        game.start_fight(rats=1, rat_hp=30)
        wrong = ("The rat bites.", [_enemy_op("Acheron", -99)])
        result = game.run([
            "/init 20", lambda: setattr(game, "enemy_words", [wrong] * 5), "/end",
            lambda: self.check_round(game, 1),
            lambda: self.assertEqual(30, game.hero("Acheron")["hitPoints"]),
            lambda: self.assertIn(TURN_FAILED_LINE, game.shown()),
            lambda: self.assertNotIn("combat_validation", game.calls), "/end",
            "/att Giant Rat_1 18", "/dmg 99", "/end"])
        self.assert_over_and_next_fight_starts(game, result)

    def test_five_refusals_stop_and_wait_for_the_player(self):
        wrong = ("The rat bites.", [_enemy_op("Acheron", -99)])
        for first in ("pcGroup", "dmGroup"):
            with self.subTest(first=first):
                game = self.campaign()
                game.start_fight(rats=1, first=first, rat_hp=30)
                game.enemy_words = [wrong] * 5
                seen = []

                def refused():
                    seen.append(game.calls.count("combat_main"))
                    self.assertEqual(5, seen[-1])
                    self.assertEqual(30, game.hero("Acheron")["hitPoints"])
                    self.assertIn(TURN_FAILED_LINE, game.shown())
                    self.assertIn("/end_combat", TURN_FAILED_LINE)

                lines = ["/init 20", "/end"] if first == "pcGroup" else ["/init 2"]
                result = game.run(lines + [refused, "/end_combat"])
                self.assertEqual(5, game.calls.count("combat_main"))
                self.assertIsNotNone(result[0])
                self.assertEqual("", game.tracker()["worldConditions"]
                                 ["activeCombatEncounter"])

    def test_talk_after_a_miss_does_not_get_the_miss_again(self):
        for pcs in (1, 4):
            with self.subTest(pcs=pcs):
                game = self.campaign(pcs=pcs)
                game.start_fight(rats=1, rat_hp=30)
                asked = []

                def model(task, messages, *args, **kwargs):
                    asked.append([dict(m) for m in messages])
                    return Campaign.call(game, task, messages)

                game.call = model
                game.run_until_stuck(["/init 20", "/att Giant Rat_1 2",
                                      "Can I sing something rude at them?"])
                prompt = asked[0]
                record = next(m["content"] for m in prompt
                              if "and MISSED." in m.get("content", ""))
                told = record.split("[Already told to the players: ")[1][:-1]
                self.assertIn(told.replace("Rat_1", "Rat 1"), game.shown())
                self.assertIn("never retell them", prompt[-1]["content"])
                self.assertIn(
                    "open with someone's answer in fresh words and play along",
                    prompt[-1]["content"],
                )
                system = prompt[0]["content"]
                self.assertIn("one vivid detail about the blow", system)
                for demand in ("@NARRATION_STYLE", "per Active PC turn (sound/light",
                               "End narration with atmosphere", "tactical_prompting"):
                    self.assertNotIn(demand, system)

    def test_end_combat_with_words_ends_the_fight_and_keeps_them(self):
        lines = {1: "Enough, we are leaving this fight. /end_combat",
                 4: "[Kira]: /end_combat We slip away up the stairs."}
        for pcs, line in lines.items():
            with self.subTest(pcs=pcs):
                game = self.campaign(pcs=pcs)
                game.start_fight(rats=1, rat_hp=30)
                summarised = []

                def model(task, messages, *args, **kwargs):
                    if task == "combat_summary":
                        summarised.append(json.dumps(messages))
                    return Campaign.call(game, task, messages)

                game.call = model
                result = game.run(["/init 20", line])
                self.assertIsNotNone(result[0])
                self.assertNotIn("combat_main", game.calls)
                self.assertEqual("", game.tracker()["worldConditions"]
                                 ["activeCombatEncounter"])
                said = "leaving this fight" if pcs == 1 else "slip away up the stairs"
                self.assertIn(said, summarised[0])

    def test_end_combat_quoted_or_asked_about_does_not_count(self):
        for line in ("what does /end_combat do?", "should I type /end_combat?",
                     "Should I type /end_combat", "/end_combat does what?",
                     'I whisper "/end_combat"', 'She said "just /end_combat',
                     "I shout 'run /end_combat'", "Say /end_combat and we go"):
            with self.subTest(line=line):
                self.assertIsNone(split_end_combat(line))
        for line, words in (("/end_combat", ""), ("\\END_COMBAT!", ""),
                            ("We run. /end_combat.", "We run."),
                            ("/end_combat, can you hear me?", "can you hear me?")):
            with self.subTest(line=line):
                self.assertEqual(words, split_end_combat(line))

    def test_end_combat_ends_a_fight_saved_in_the_enemy_phase(self):
        game = self.campaign()
        game.start_fight(rats=1, rat_hp=30)

        def enemy_phase():
            manager = get_combat_manager()
            manager.pc_phase_complete = True
            self.assertEqual("ENEMY_PHASE", manager.combat_phase)

        result = game.run(["/init 20", enemy_phase, "/end_combat"])
        self.assertNotIn("combat_main", game.calls)
        self.assertIsNotNone(result[0])
        self.assertEqual("", game.tracker()["worldConditions"]["activeCombatEncounter"])

    def test_failed_commit_leaves_the_fight_as_it_was(self):
        real_write = combat_manager.safe_write_json
        for failing in ("encounter", "history", "characters"):
            with self.subTest(failing=failing):
                game = self.campaign()
                game.start_fight(rats=1, rat_hp=30)
                armed = [False]
                before = {}

                def write(path, payload, *args, **kwargs):
                    hit = armed[0] and {
                        "encounter": "encounter_" in str(path)
                        and "turn_receipts" in payload,
                        "history": "combat_conversation" in str(path)
                        and "combat_turn_commit" in json.dumps(payload),
                        "characters": "characters" in str(path),
                    }[failing]
                    if hit:
                        armed[0] = False
                        return False
                    return real_write(path, payload, *args, **kwargs)

                def arm():
                    armed[0] = True
                    before.update(hero=game.hero("Acheron"),
                                  encounter=game.encounter(),
                                  history=game.history(),
                                  shown=len(game.shown()))

                def unchanged():
                    self.assertFalse(armed[0], "the failure never fired")
                    self.assertEqual(before["hero"], game.hero("Acheron"))
                    self.assertEqual(before["encounter"], game.encounter())
                    self.assertEqual(before["history"], game.history())
                    self.assertEqual(
                        1, game.shown()[before["shown"]:].count(TURN_FAILED_LINE))

                with patch.object(combat_manager, "safe_write_json", write):
                    result = game.run([
                        "/init 20", arm, "/end", unchanged, "/end",
                        lambda: self.check_round(game, 2),
                        lambda: self.assertEqual(
                            29, game.hero("Acheron")["hitPoints"]),
                        "/att Giant Rat_1 18", "/dmg 99", "/end"])
                self.assert_over_and_next_fight_starts(game, result)


if __name__ == "__main__":
    unittest.main()
