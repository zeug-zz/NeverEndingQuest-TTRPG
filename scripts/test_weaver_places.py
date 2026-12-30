# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free tests: places change with game time (v2-world-weaver).

Runs on copies of the authored Thornwood outpost.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import test_weaver_moves as moves  # noqa: E402
from scripts.test_world_weaver import FOUR, SOLO, _TempCampaign, _history  # noqa: E402

from core.managers import world_weaver  # noqa: E402
from utils import reset_campaign, weaver_places  # noqa: E402

HEADER = "=== HOW PLACES STAND NOW"
TOWER = "Fresh boot prints circle the north tower."
TOWER_1 = "A lookout's bedroll and cold ash lie in the tower."
TOWER_2 = "Bandits hold the tower and flash the road by mirror."
THREAT = {
    "kind": "threat", "line": TOWER, "who": "Gorvek's lookout",
    "sign": "mud on the tower stair", "stop": "drive off the lookout or break the mirror",
    "steps": [{"line": TOWER_1, "sign": "a thread of smoke above the tower"},
              {"line": TOWER_2, "sign": "a mirror flashing from the tower"}],
}
SHRINE = "A fresh candle burns at the waystation shrine."
GOOD_PLACE = {
    "kind": "good", "line": SHRINE, "who": "carters using the safer road",
    "sign": "a smell of candle wax", "stop": "if the road turns dangerous again",
    "steps": [{"line": "The broken step is mended and bread is left out.",
               "sign": "hammering from the waystation"},
              {"line": "The waystation is swept and lit; carters rest there.",
               "sign": "lantern light and low singing"}],
}


def _at(room: str, day: int = 3, members: list[str] = SOLO) -> dict[str, Any]:
    party = moves._at(room, members)
    party["worldConditions"]["day"] = day
    return party


class PlaceTests(_TempCampaign):
    _fresh_world = moves.MoveTests._fresh
    _save = moves.MoveTests._save
    _load = moves.MoveTests._load

    def setUp(self) -> None:
        super().setUp()
        self._fresh_world()

    def _places(self) -> dict[str, Any]:
        return self._state().get("places", {})

    def _place(self, room: str) -> dict[str, Any]:
        return self._places()["The_Thornwood_Watch:RO001:" + room]

    def _hook(self, party: dict[str, Any]) -> None:
        world_weaver.on_turn_end(party, _history())
        if world_weaver._job is not None:
            world_weaver._job.join(5)
            self.assertFalse(world_weaver._job.is_alive())

    def _turn(self, room: str, day: int = 3, members: list[str] = SOLO) -> None:
        with mock.patch("utils.llm_router.llm.call", return_value="nonsense"):
            self._hook(_at(room, day, members))

    def _leave(self, room: str, reply: Any, day: int = 3, to: str = "RO04",
               members: list[str] = SOLO) -> mock.Mock:
        """Spend a turn in ``room``, walk to ``to`` and let the weaver answer."""
        self._turn(room, day, members)
        content = reply if isinstance(reply, str) else json.dumps(dict({"threads": []}, **reply))
        with mock.patch("utils.llm_router.llm.call", return_value=content) as call:
            self._hook(_at(to, day, members))
        return call

    def _block(self, room: str, day: int = 3, members: list[str] = SOLO) -> str:
        return world_weaver.outbound_block(_at(room, day, members)) or ""

    def _verdict(self, room: str, verdict: str, deed: str) -> dict[str, Any]:
        return {"places": [{"id": room, "is": verdict, "deed": deed}]}

    def _areas(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(moves.AREA.parent.glob("*.json"))}

    def test_ten_days_left_alone(self) -> None:
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._fresh_world()
                areas = self._areas()
                call = self._leave("RO06", {"place": THREAT}, members=members)
                system = call.call_args_list[0].args[1][0]["content"]
                self.assertIn('add "place"', system)
                self.assertNotIn("already has its threat", system)
                seen = []
                for day in range(3, 14):
                    self._turn("RO04", day, members)
                    place = self._place("RO06")
                    seen.append((day, place["line"], place["status"]))
                self.assertEqual(seen[:3], [(3, TOWER, "moving"), (4, TOWER_1, "moving"),
                                            (5, TOWER_2, "holding")])
                self.assertEqual({s[1:] for s in seen[2:]}, {(TOWER_2, "holding")})
                block = self._block("RO06", 13, members)
                self.assertIn(TOWER_2, block)
                self.assertIn("could be stopped or turned by: drive off", block)
                self.assertEqual(self._areas(), areas)

    def test_a_long_gap_gives_one_step_then_the_next_a_day_later(self) -> None:
        self._leave("RO06", {"place": THREAT})
        self._turn("RO04", 13)
        self._turn("RO04", 13)
        self.assertEqual(self._place("RO06")["line"], TOWER_1)
        self._turn("RO04", 14)
        self.assertEqual(self._place("RO06")["line"], TOWER_2)

    def test_no_step_while_the_party_is_there_or_the_moment_it_leaves(self) -> None:
        self._leave("RO06", {"place": THREAT})
        for day in (4, 5, 9):
            self._turn("RO06", day)
        self.assertEqual(self._place("RO06")["line"], TOWER)
        self._turn("RO04", 9)
        self.assertEqual(self._place("RO06")["line"], TOWER)
        self._turn("RO04", 10)
        self.assertEqual(self._place("RO06")["line"], TOWER_1)

    def test_a_deed_in_the_room_stops_it_for_good(self) -> None:
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._fresh_world()
                areas = self._areas()
                self._leave("RO06", {"place": THREAT}, members=members)
                self._turn("RO04", 4, members)
                call = self._leave("RO06", self._verdict("RO06", "stopped", "broke the mirror"),
                                   4, members=members)
                request = call.call_args_list[0].args[1][1]["content"]
                self.assertIn('"id": "RO06"', request)
                for day in range(4, 14):
                    self._turn("RO04", day, members)
                place = self._place("RO06")
                self.assertEqual((place["status"], place["line"], place["steps"]),
                                 ("stopped", TOWER_1, []))
                shown = self._block("RO06", 7, members)
                self.assertIn("stopped by what was done: broke the mirror", shown)
                self.assertNotIn(HEADER, self._block("RO06", 8, members))
                self.assertNotIn(HEADER, self._block("RO03", 5, members))
                self.assertEqual(self._areas(), areas)

    def test_talk_without_a_deed_does_not_stop_it(self) -> None:
        self._leave("RO06", {"place": THREAT})
        for verdict in (self._verdict("RO06", "holds", "said they would"),
                        self._verdict("RO06", "stopped", ""),
                        self._verdict("RO06", "eased", "   "),
                        {"places": [{"id": "RO06", "is": "stopped"}]},
                        {"places": "stopped"}):
            with self.subTest(verdict=verdict):
                self._leave("RO06", verdict)
                self.assertEqual(self._place("RO06")["status"], "moving")
        for day in range(3, 7):
            self._turn("RO04", day)
        self.assertEqual(self._place("RO06")["line"], TOWER_2)

    def test_a_deed_seen_from_another_room_eases_it(self) -> None:
        self._leave("RO06", {"place": THREAT})
        self._leave("RO03", self._verdict("RO06", "eased", "set a guard on the stair"), to="RO01")
        self.assertEqual(self._place("RO06")["status"], "eased")
        self._turn("RO01", 9)
        self.assertEqual(self._place("RO06")["line"], TOWER)

    def test_two_held_in_an_area_and_only_one_threat(self) -> None:
        self._leave("RO06", {"place": THREAT})
        call = self._leave("RO05", {"place": THREAT})
        self.assertIn("already has its threat", call.call_args_list[0].args[1][0]["content"])
        self.assertEqual(len(self._places()), 1)
        self._leave("RO05", {"place": GOOD_PLACE})
        self.assertEqual(sorted(p["kind"] for p in self._places().values()), ["good", "threat"])
        call = self._leave("RO02", {"place": GOOD_PLACE})
        self.assertNotIn('add "place"', call.call_args_list[0].args[1][0]["content"])
        self.assertEqual(len(self._places()), 2)
        # A stopped one frees the area, and its own room takes a new one.
        self._leave("RO02", self._verdict("RO06", "stopped", "broke the mirror"))
        self._leave("RO02", {"place": GOOD_PLACE})
        self.assertEqual(len(self._places()), 3)

    def test_neighbour_sign_and_news_once(self) -> None:
        self._leave("RO06", {"place": THREAT})
        self.assertEqual(self._block("RO04"), "")
        party = _at("RO03")
        self._turn("RO03")
        self.assertTrue(world_weaver.has_news(party))
        block = self._block("RO03")
        self.assertIn("from North Tower Overlook nearby (NEW), only this sign: mud on", block)
        self.assertNotIn(TOWER, block)
        self._turn("RO03")
        self.assertFalse(world_weaver.has_news(party))
        self.assertIn("(already noticed), only this sign: mud on", self._block("RO03"))
        # A step is news once more.
        self._turn("RO03", 4)
        self.assertTrue(world_weaver.has_news(_at("RO03", 4)))
        self.assertIn("(NEW), only this sign: a thread of smoke", self._block("RO03", 4))
        self._turn("RO03", 4)
        self.assertFalse(world_weaver.has_news(_at("RO03", 4)))
        self.assertIn("(part of the room): " + TOWER_1, self._block("RO06", 4))

    def test_only_one_change_is_news_in_a_turn(self) -> None:
        self._leave("RO06", {"place": THREAT})
        self._leave("RO05", {"place": GOOD_PLACE})
        self._turn("RO03")
        first = self._block("RO03")
        self.assertEqual(first.count("(NEW)"), 1)
        self.assertEqual(first.count("only this sign"), 1)
        self._turn("RO03")
        second = self._block("RO03")
        self.assertEqual(second.count("(NEW)"), 1)
        self.assertEqual(second.count("only this sign"), 2)
        self._turn("RO03")
        self.assertNotIn("(NEW)", self._block("RO03"))

    def test_place_news_defers_away_signs_until_actually_offered(self) -> None:
        sign = "A torn ribbon flutters from the rail."
        thread = {"who": "A passing courier", "wants": "shelter", "sign": sign,
                  "discover": "look under the stair"}
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._fresh_world()
                self._leave("RO06", {"place": THREAT, "threads": [thread]}, members=members)
                self._turn("RO06", members=members)
                party = _at("RO06", members=members)
                key = moves.MODULE + ":RO001:RO06"

                first = world_weaver.outbound_block(party)
                self.assertIn("(NEW): " + TOWER, first)
                self.assertNotIn("AWAY THREADS", first)
                world_weaver.on_turn_rejected()
                self._turn("RO06", members=members)
                self.assertTrue(self._place("RO06")["news"])
                self.assertIn("(NEW): " + TOWER, world_weaver.outbound_block(party))
                self._turn("RO06", members=members)
                self.assertFalse(self._place("RO06")["news"])
                self.assertFalse(self._state()["records"][key].get("signsShown"))

                self.assertTrue(world_weaver.has_news(party))
                self._turn("RO06", members=members)
                self.assertFalse(self._state()["records"][key].get("signsShown"))
                second = world_weaver.outbound_block(party)
                self.assertIn(sign, second)
                self.assertNotIn("(NEW)", second)
                world_weaver.on_turn_rejected()
                self._turn("RO06", members=members)
                self.assertFalse(self._state()["records"][key].get("signsShown"))
                self.assertIn(sign, world_weaver.outbound_block(party))
                self._turn("RO06", members=members)
                self.assertTrue(self._state()["records"][key]["signsShown"])
                self.assertFalse(world_weaver.has_news(party))

    def test_outbound_budget_with_max_length_fields(self) -> None:
        text = "x" * 200
        thread = dict.fromkeys(("who", "wants", "sign", "discover", "carrier"), text)
        place = dict.fromkeys(("line", "sign", "who", "stop"), text)
        area = moves.MODULE + ":RO001:"
        key = area + "RO03"
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._fresh_world()
                party = _at("RO03", members=members)
                self._turn("RO03", members=members)
                state = self._state()
                state["records"] = {
                    area + room: {"place": text, "moved": dict(thread, name=text, to="RO03")}
                    for room in ("RO02", "RO05", "RO06")
                }
                record = {"departedAt": "t" * 60, "threads": [thread] * 3}
                state["records"][key] = record
                local = dict(place, status="holding", news=False)
                neighbour = dict(local)
                state["places"] = {key: local, area + "RO06": neighbour}
                blocks = []
                with mock.patch.object(world_weaver.weaver_moves, "is_at", return_value=True):
                    for shown, local_news, near_news in (
                        (True, False, False), (False, False, False),
                        (False, True, False), (True, False, True),
                    ):
                        record["signsShown"] = shown
                        local["news"] = local_news
                        neighbour["news"] = near_news
                        self.assertTrue(world_weaver._save_state(state))
                        pending = dict(thread, place=text, campaignId="campaign-a",
                                       room=key, offers=0)
                        with mock.patch.object(world_weaver, "_pending_word", pending):
                            self.assertTrue(world_weaver.has_news(party))
                            self.assertNotIn("offered", pending)
                            block = world_weaver.outbound_block(party)
                            blocks.append(block)
                            self.assertEqual(bool(pending.get("offered")),
                                             shown and not (local_news or near_news))
                largest = max(map(len, blocks))
                print(f"Max outbound budget ({len(members)} PCs): {largest} chars", flush=True)
                self.assertLessEqual(largest, 2400)
                for block in blocks:
                    for line in block.splitlines():
                        if line.startswith("- "):
                            self.assertTrue(line.endswith(text), line)
                self.assertIn("WORD FROM ELSEWHERE", blocks[0])
                self.assertNotIn("WHO CAME HERE", blocks[0])
                self.assertIn("; sign: " + text, blocks[1])
                self.assertNotIn("AWAY THREADS", blocks[2])
                self.assertIn("here (NEW)", blocks[2])
                self.assertIn("nearby (NEW), only this sign: " + text, blocks[3])

    def test_nobody_in_the_party_and_no_named_death(self) -> None:
        for members in (SOLO, FOUR):
            bad = [dict(THREAT, who=members[-1].split("_")[0] + " at night"),
                   dict(THREAT, stop="Old Kessa keeps watch"),
                   dict(THREAT, line="Trader Sila lies dead in the tower."),
                   dict(THREAT, kind="doom"),
                   dict(THREAT, steps=THREAT["steps"][:1]),
                   dict(THREAT, sign=""),
                   dict(THREAT, line="x" * 201),
                   dict(THREAT, steps=[THREAT["steps"][0], {"line": "Kessa waits.", "sign": "s"}])]
            for proposal in bad:
                with self.subTest(pcs=len(members), proposal=proposal):
                    self._fresh_world()
                    self._leave("RO06", {"place": proposal}, members=members)
                    self.assertEqual(self._places(), {})
        self._fresh_world()
        self._leave("RO06", {"place": dict(THREAT, line="The dead pine by the tower is notched.")})
        self.assertEqual(len(self._places()), 1)

    def test_a_bad_reply_changes_nothing(self) -> None:
        thread = {"who": "The trader", "wants": "w", "sign": "s", "discover": "d"}
        self._leave("RO06", {"threads": [thread], "place": THREAT})
        held = self._state()
        for bad in ("nonsense", "[]", '{"threads": 3, "places": 3, "place": 3}'):
            with self.subTest(bad=bad):
                self._leave("RO06", bad)
                self.assertEqual(self._places(), held["places"])
                record = self._state()["records"]["The_Thornwood_Watch:RO001:RO06"]
                self.assertEqual(record["threads"], [thread])

    def test_a_party_back_in_the_room_gets_no_new_change(self) -> None:
        self._turn("RO06")
        with mock.patch.object(world_weaver.threading, "Thread") as thread:
            world_weaver.on_turn_end(_at("RO04"), _history())
        args = thread.call_args.kwargs["args"]
        world_weaver._job = None
        self._turn("RO06")
        with mock.patch("utils.llm_router.llm.call",
                        return_value=json.dumps({"threads": [], "place": THREAT})):
            world_weaver._weave(*args)
        self.assertEqual(self._places(), {})

    def test_load_and_reset_undo_it(self) -> None:
        self._leave("RO06", {"place": THREAT})
        Path("party_tracker.json").write_text(json.dumps(_at("RO04")), encoding="utf-8")
        self._save()
        areas = self._areas()
        self._turn("RO04", 9)
        self._leave("RO05", {"place": GOOD_PLACE}, 9)
        self._load()
        self.assertEqual([p["line"] for p in self._places().values()], [TOWER])
        with mock.patch.object(reset_campaign, "create_backup"), \
                mock.patch.object(reset_campaign, "reset_global_state"), \
                mock.patch.object(reset_campaign, "clear_all_files"):
            reset_campaign.perform_reset_logic()
        self.assertNotIn(HEADER, self._block("RO06"))
        self.assertEqual(self._areas(), areas)

    def test_an_answer_from_an_abandoned_timeline_never_lands(self) -> None:
        self._turn("RO06")
        with mock.patch.object(world_weaver.threading, "Thread") as thread:
            world_weaver.on_turn_end(_at("RO04"), _history())
        args = thread.call_args.kwargs["args"]
        world_weaver.invalidate()
        with mock.patch("utils.llm_router.llm.call",
                        return_value=json.dumps({"threads": [], "place": THREAT})):
            world_weaver._weave(*args)
        self.assertEqual(self._places(), {})

    def test_the_stored_cap_drops_ended_changes_first(self) -> None:
        places = {"M:A%d:r" % i: {"status": "moving" if i else "stopped"}
                  for i in range(weaver_places._MAX_PLACES)}
        reply = {"place": THREAT}
        self.assertTrue(weaver_places.apply(
            places, "The_Thornwood_Watch", "RO001", "RO06", reply, set(), set(), 0))
        self.assertEqual(len(places), weaver_places._MAX_PLACES)
        self.assertNotIn("M:A0:r", places)


if __name__ == "__main__":
    unittest.main()
