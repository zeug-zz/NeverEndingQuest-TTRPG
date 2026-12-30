# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free tests: a person walks to another room (v2-world-weaver).

Runs on copies of the authored Thornwood outpost and plot.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.test_world_weaver import FOUR, SOLO, _TempCampaign, _history, _party  # noqa: E402

from core.managers import after_move, world_weaver  # noqa: E402
from core.memory import memory_db  # noqa: E402
from updates import save_game_manager  # noqa: E402
from utils import reset_campaign, weaver_moves  # noqa: E402

MODULE = "The_Thornwood_Watch"
AUTHORED = ROOT / "modules" / MODULE
AREA = Path("modules", MODULE, "areas", "RO001.json")
BU = Path("modules", MODULE, "areas", "RO001_BU.json")
SIGN = "an empty stool beside the tally slate"
WHY = "ask Brann where the slate's keeper went"
NO_DESTINATION = object()


def _at(room: str, members: list[str] = SOLO, time: str = "10:00:00") -> dict[str, Any]:
    return _party(room, members, module=MODULE, area="RO001", time=time)


class MoveTests(_TempCampaign):
    def setUp(self) -> None:
        super().setUp()
        self._fresh()

    def _fresh(self) -> None:
        shutil.rmtree("modules/" + MODULE, ignore_errors=True)
        shutil.rmtree("characters", ignore_errors=True)
        shutil.rmtree("data", ignore_errors=True)
        world_weaver.discard()
        world_weaver._job = None
        AREA.parent.mkdir(parents=True)
        for target in (AREA, BU):
            shutil.copy2(AUTHORED / "areas" / "RO001_BU.json", target)
        for name in ("module_plot.json", "module_plot_BU.json"):
            shutil.copy2(AUTHORED / "module_plot_BU.json", AREA.parents[1] / name)
        self.assertTrue(memory_db.init_memory_db())

    def _area(self) -> dict[str, Any]:
        return json.loads(AREA.read_text(encoding="utf-8"))

    def _room(self, room_id: str) -> dict[str, Any]:
        return next(r for r in self._area()["locations"] if r["locationId"] == room_id)

    def _names(self, room_id: str) -> list[str]:
        return weaver_moves._people(self._room(room_id))

    def _edit(self, room_id: str, change: Any) -> None:
        area = self._area()
        change(next(r for r in area["locations"] if r["locationId"] == room_id))
        AREA.write_text(json.dumps(area), encoding="utf-8")

    def _leave(self, source: str, who: str, goes_to: Any = "RO03",
               members: list[str] = SOLO, sign: str = SIGN,
               history: list[dict[str, str]] | None = None) -> mock.Mock:
        """Leave ``source`` at 10:00 and let the worker answer."""
        elsewhere = next(room for room in ("RO04", "RO01", "RO05")
                         if room not in (source, goes_to))
        thread = {"who": who, "wants": "a seat on a cart", "sign": sign,
                  "discover": WHY}
        if goes_to is not NO_DESTINATION:
            thread["goes_to"] = goes_to
        with mock.patch("utils.llm_router.llm.call",
                        return_value=json.dumps({"threads": [thread]})) as call:
            world_weaver.on_turn_end(_at(source, members), history or _history())
            world_weaver.on_turn_end(_at(elsewhere, members), history or _history())
            world_weaver._job.join(5)
        return call

    def _turn(self, room: str = "RO04", time: str = "11:00:00",
              members: list[str] = SOLO, **extra: Any) -> None:
        world_weaver.on_turn_end(dict(_at(room, members, time), **extra), _history())

    def _stays(self, source: str, name: str, **turn: Any) -> None:
        before = AREA.read_bytes()
        self._turn(**turn)
        self.assertEqual(AREA.read_bytes(), before)
        self.assertIn(name, self._names(source))

    def test_vera_moves_whole_and_once_and_is_explained(self) -> None:
        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                authored = BU.read_bytes()
                vera = next(n for n in self._room("RO02")["npcs"] if n["name"] == "Merchant Vera")
                call = self._leave("RO02", "Vera", members=members)
                system, request = [m["content"] for m in call.call_args_list[0].args[1]]
                self.assertIn("promised to meet, asked to wait, or left with a task", system)
                self.assertIn('"RO03": "Trader\'s Rest"', request)
                self.assertNotIn('"RO02":', request)
                self.assertNotIn("TW04", request)
                # Waiting: nothing is said about a walk that has not happened.
                self.assertIsNone(world_weaver.outbound_block(_at("RO02", members)))
                self._turn(members=members)
                self.assertNotIn("Merchant Vera", self._names("RO02"))
                arrived = self._room("RO03")["npcs"]
                self.assertEqual(arrived[-1], vera)
                self.assertEqual(len(arrived), 5)
                once = AREA.read_bytes()
                self._turn(time="15:00:00", members=members)
                self.assertEqual(AREA.read_bytes(), once)
                self.assertEqual(BU.read_bytes(), authored)

                old = world_weaver.outbound_block(_at("RO02", members, "11:00:00"))
                self.assertIn("Merchant Vera has left for Trader's Rest and is not here", old)
                self.assertNotIn(SIGN, old)
                new = world_weaver.outbound_block(_at("RO03", members, "11:00:00"))
                self.assertIn("WHO CAME HERE", new)
                self.assertIn("Merchant Vera", new)
                self.assertIn(WHY, new)
                self.assertNotIn(SIGN, new)
                self.assertFalse(world_weaver.has_news(_at("RO03", members, "11:00:00")))

    def test_tom_rides_from_the_command_post_to_the_depot(self) -> None:
        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                self._leave("RO01", "Messenger Tom", "RO02", members)
                self._turn(members=members)
                self.assertNotIn("Messenger Tom", self._names("RO01"))
                self.assertIn("Messenger Tom", self._names("RO02"))

    def test_player_request_survives_departure_rewrite_but_refusal_stays(self) -> None:
        from core.ai import adv_summary
        from utils.location_path_finder import query_authored_exits

        Path("schemas").mkdir()
        shutil.copy2(ROOT / "schemas/loca_schema.json", "schemas/loca_schema.json")
        Path("modules/logs").mkdir()
        name = "Messenger Tom"
        request = "Tom, could you meet the quartermaster at Trader's Rest?"
        hook = "Tom discussed a meeting with the quartermaster."
        for members in (SOLO, FOUR):
            for agreed in (True, False):
                with self.subTest(size=len(members), agreed=agreed):
                    self._fresh()
                    answer = "Tom nods and saddles his horse." if agreed else "Tom refuses."
                    history = [{"role": "user", "content": request, "active_pc": members[0]},
                               {"role": "assistant", "content": answer}]
                    room = self._room("RO01")
                    proposal = dict(room, plotHooks=room["plotHooks"] + [hook],
                                    adventureSummary="The party spoke to Tom.")
                    tracker = _at("RO04", members)
                    Path("party_tracker.json").write_text(json.dumps(tracker), encoding="utf-8")
                    with mock.patch.object(adv_summary, "llm") as router:
                        router.call.return_value = json.dumps(proposal)
                        adv_summary.update_location_json(answer, room, "RO001")
                    self.assertIn(hook, self._room("RO01")["plotHooks"])
                    self.assertNotIn(hook, BU.read_text(encoding="utf-8"))

                    call = self._leave("RO01", name, "RO03" if agreed else NO_DESTINATION,
                                       members, history=history)
                    system, body = [m["content"] for m in call.call_args_list[0].args[1]]
                    self.assertIn("that person is the one who goes there", system)
                    self.assertIn("A person who refused stays.", system)
                    self.assertIn('"RO03": "Trader\'s Rest"', body)
                    self.assertIn('People who may walk: ["Messenger Tom"]', body)
                    self.assertIn(request, body)
                    self.assertIn(answer, body)
                    if not agreed:
                        self._stays("RO01", name, members=members)
                        self.assertNotIn(name, self._names("RO03"))
                        continue

                    self._turn(members=members)
                    self.assertNotIn(name, self._names("RO01"))
                    self.assertIn(name, self._names("RO03"))
                    self.assertGreater(len(self._names("RO03")), 4)
                    exits = query_authored_exits(MODULE, "RO001", self._room("RO05"),
                                                 {"RO001": self._area()}, tracker=tracker)
                    arrival = next(e for e in exits if e["travel_id"] == "RO03")["arrival_npcs"]
                    self.assertEqual(len(arrival), 4)
                    self.assertEqual(arrival[0], name)
                    self._leave_for_traders_rest(members)
                    block = world_weaver.outbound_block(_at("RO03", members, "11:00:00"))
                    self.assertIn("WHO CAME HERE", block)
                    self.assertIn(name, block)

    def _leave_for_traders_rest(self, members: list[str]) -> None:
        with mock.patch("utils.llm_router.llm.call", return_value='{"threads": []}'):
            self._turn("RO03", members=members)
            world_weaver._job.join(5)

    def test_authored_hook_and_missing_backup_evidence_hold_tom(self) -> None:
        name = "Messenger Tom"
        hook = "Tom guards a sealed letter until morning."
        for members in (SOLO, FOUR):
            for backup in ("authored", "no file", "no room"):
                with self.subTest(size=len(members), backup=backup):
                    self._fresh()
                    self._leave("RO01", name, members=members)
                    self._edit("RO01", lambda r: r["plotHooks"].append(hook))
                    if backup == "authored":
                        BU.write_bytes(AREA.read_bytes())
                    elif backup == "no file":
                        BU.unlink()
                    else:
                        area = self._area()
                        area["locations"] = [r for r in area["locations"] if r["locationId"] != "RO01"]
                        BU.write_text(json.dumps(area), encoding="utf-8")
                    _, _, eligible = weaver_moves.offer(MODULE, "RO001", "RO01", _at("RO01", members))
                    self.assertNotIn(name, eligible)
                    self._stays("RO01", name, members=members)

    def test_the_explanation_outlives_a_reweave_and_ends_when_they_leave(self) -> None:
        self._leave("RO02", "Vera")
        self._turn()
        with mock.patch("utils.llm_router.llm.call", return_value='{"threads": []}'):
            for room in ("RO02", "RO04"):
                self._turn(room, "12:00:00")
            world_weaver._job.join(5)
        self.assertIn("WHO CAME HERE", world_weaver.outbound_block(_at("RO03")))
        self._edit("RO03", lambda r: r["npcs"].pop())
        self.assertNotIn("WHO CAME HERE", world_weaver.outbound_block(_at("RO03")) or "")

    def test_people_the_story_holds_stay(self) -> None:
        for source, who, name, to in (("RO03", "Sila", "Trader Sila", "RO02"),
                                      ("RO01", "Ranger Elen", "Ranger Elen", "RO02"),
                                      ("RO01", "Kira", "Scout Kira", "RO02"),
                                      ("RO01", "Rusk", "Rusk", "RO02")):
            for members in (SOLO, FOUR):
                with self.subTest(who=who, size=len(members)):
                    self._fresh()
                    self._leave(source, who, to, members)
                    self._stays(source, name, members=members)
                    self.assertNotIn(SIGN, world_weaver.outbound_block(_at(source)) or "")

    def test_each_refusal(self) -> None:
        vera = "Merchant Vera"

        def record(**fields: str):
            return lambda: self._edit("RO02", lambda r: r["npcs"][2].update(fields))

        def follower(text: str):
            def write() -> None:
                os.makedirs("data/runtime", exist_ok=True)
                Path("data/runtime/scene_followers.json").write_text(text, encoding="utf-8")
            return write

        def sheet() -> None:
            os.makedirs("characters", exist_ok=True)
            Path("characters/vera.json").write_text(json.dumps(
                {"name": "Vera", "status": "dead", "hitPoints": 0}), encoding="utf-8")

        def monster() -> None:
            self._edit("RO04", lambda r: r["monsters"].append({"name": vera}))

        def hidden() -> None:
            self._edit("RO02", lambda r: r.update(
                investigation_hooks=[{"reveals": "Merchant Vera is behind the crates"}]))

        cases = {
            "follower": follower(json.dumps({"followers": [{"display_name": "Vera"}]})),
            "unreadable follower store": follower("{broken"),
            "dead sheet": sheet,
            "dead record": record(status="dead"),
            "hidden record": record(disposition="hidden"),
            "hidden identity": hidden,
            "prisoner": record(attitude="A prisoner under guard."),
            "hostile": record(disposition="hostile"),
            "monster": monster,
        }
        for label, arrange in cases.items():
            with self.subTest(label):
                self._fresh()
                arrange()
                self._leave("RO02", "Vera")
                self._stays("RO02", vera)
        with self.subTest("party or companion"):
            for role in ("partyNPCs", "partyMembers"):
                self._fresh()
                self._leave("RO02", "Vera")
                self._stays("RO02", vera, **{role: [{"name": "Vera"}]})

    def test_ambiguous_and_unmatched_names(self) -> None:
        self._edit("RO02", lambda r: r["npcs"].append({"name": "Cook Vera"}))
        self._leave("RO02", "Vera")
        self._stays("RO02", "Merchant Vera")
        for who in ("the merchant", "Vera and Jeb", "Sila"):
            with self.subTest(who):
                self._fresh()
                self._leave("RO02", who)
                self._stays("RO02", "Merchant Vera")

    def test_a_changed_room_drops_the_move_but_new_prose_does_not(self) -> None:
        for room, change in (("RO02", lambda r: r["npcs"].pop()),
                             ("RO03", lambda r: r["npcs"].append({"name": "Stranger"}))):
            with self.subTest(room):
                self._fresh()
                self._leave("RO02", "Vera")
                self._edit(room, change)
                self._stays("RO02", "Merchant Vera")
        self._fresh()
        self._leave("RO02", "Vera")
        # The departure cleanup rewrites the left room's summary in the same file.
        self._edit("RO02", lambda r: r.update(adventureSummary="The party asked about barges."))
        self._turn()
        self.assertIn("Merchant Vera", self._names("RO03"))

    def test_bad_goes_to_leaves_the_thread_as_before(self) -> None:
        for bad in ("TW04", "RO02", "RO99", 3, None, ""):
            with self.subTest(goes_to=bad):
                self._fresh()
                self._leave("RO02", "Vera", bad)
                self._stays("RO02", "Merchant Vera")
                self.assertIn(SIGN, world_weaver.outbound_block(_at("RO02")))

    def test_it_waits_for_the_hour_the_party_and_the_cleanup(self) -> None:
        self._leave("RO02", "Vera")
        self._stays("RO02", "Merchant Vera", time="10:59:59")
        self._stays("RO02", "Merchant Vera", room="RO03")
        with mock.patch.object(after_move, "pending_room", return_value=True):
            self._stays("RO02", "Merchant Vera")
        self._turn()
        self.assertIn("Merchant Vera", self._names("RO03"))

    def test_a_return_to_the_old_room_drops_it(self) -> None:
        self._leave("RO02", "Vera")
        self._stays("RO02", "Merchant Vera", room="RO02")
        with mock.patch("utils.llm_router.llm.call", return_value="nonsense"):
            self._stays("RO02", "Merchant Vera", time="13:00:00")
            world_weaver._job.join(5)
        self._stays("RO02", "Merchant Vera", time="14:00:00")

    def test_a_reply_that_arrives_after_a_second_visit_proposes_nothing(self) -> None:
        release = threading.Event()
        reply = json.dumps({"threads": [{"who": "Vera", "wants": "w", "sign": SIGN,
                                         "discover": WHY, "goes_to": "RO03"}]})
        with mock.patch("utils.llm_router.llm.call",
                        side_effect=lambda *a, **k: release.wait(5) and reply):
            for room in ("RO02", "RO04", "RO02", "RO04"):
                self._turn(room, "10:00:00")
            release.set()
            world_weaver._job.join(5)
        self._stays("RO02", "Merchant Vera")

    def test_only_the_game_thread_writes_the_area(self) -> None:
        writers = []
        real = weaver_moves.safe_write_json

        def spy(path: str, data: Any) -> Any:
            writers.append((Path(path).name, threading.current_thread()))
            return real(path, data)

        with mock.patch.object(weaver_moves, "safe_write_json", spy):
            before = AREA.read_bytes()
            self._leave("RO02", "Vera")
            self.assertEqual((AREA.read_bytes(), writers), (before, []))
            self._turn()
        self.assertEqual(writers, [("RO001.json", threading.main_thread())])

    def _save(self, members: list[str] = SOLO) -> None:
        Path("party_tracker.json").write_text(json.dumps(_at("RO04", members)), encoding="utf-8")
        manager = save_game_manager.SaveGameManager()
        files = manager._collect_save_files("essential")[0]
        self.assertIn(AREA.as_posix(), files)
        for name in files:
            os.makedirs(os.path.dirname(os.path.join("kept", name)), exist_ok=True)
            shutil.copy2(name, os.path.join("kept", name))

    def _load(self) -> None:
        manager = save_game_manager.SaveGameManager()
        with mock.patch.object(manager, "_import_memory_package",
                               return_value={"status": "disabled"}), \
                mock.patch.object(manager, "_setup_restore_context"):
            ok, message = manager._execute_restore_core("kept", {})
        self.assertTrue(ok, message)

    def test_load_undoes_the_move(self) -> None:
        self._leave("RO02", "Vera")
        self._save()
        self._turn()
        self.assertIn("Merchant Vera", self._names("RO03"))
        self._load()
        self.assertIn("Merchant Vera", self._names("RO02"))
        self.assertNotIn("Merchant Vera", self._names("RO03"))

    def test_plain_and_nameless_room_people_are_tolerated_and_preserved(self) -> None:
        from core.managers.location_manager import _apply_departure_area

        plain_name = "Plain-name keeper"
        nameless = {"role": "Unnamed keeper"}
        thread = {"who": "Merchant Vera", "wants": "a seat", "sign": "a notice",
                  "discover": "ask at the bar"}
        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                for room_id in ("RO02", "RO04"):
                    self._edit(room_id, lambda room: room["npcs"].extend([plain_name, nameless]))
                _, before, eligible = weaver_moves.offer(
                    MODULE, "RO001", "RO02", _at("RO01", members))
                self.assertIn(plain_name, before["RO02"])
                self.assertNotIn("", before["RO02"])
                self.assertNotIn(plain_name, eligible)
                vera = next(n for n in self._room("RO02")["npcs"] if n.get("name") == thread["who"])
                self.assertEqual(weaver_moves.move(
                    MODULE, "RO001", "RO02", "RO04", "Vera", before, _at("RO01", members)),
                    thread["who"])
                for room_id in ("RO02", "RO04"):
                    self.assertIn(plain_name, self._room(room_id)["npcs"])
                    self.assertIn(nameless, self._room(room_id)["npcs"])

                key = "%s:RO001:RO02" % MODULE
                state = {"campaignId": "campaign-a", "jobsUsed": 0, "lastSeen": None,
                         "records": {key: {
                             "departedAt": "10:00:00", "threads": [thread],
                             "moved": {"to": "RO04", "name": thread["who"], **thread}}}}
                self.assertTrue(world_weaver._save_state(state))
                self.assertIn(thread["who"] + " has left for",
                              world_weaver.outbound_block(_at("RO02", members)) or "")

                baseline = self._area()
                rewritten = json.loads(json.dumps(baseline))
                next(r for r in rewritten["locations"] if r["locationId"] == "RO02")[
                    "npcs"].append(vera)
                Path("party_tracker.json").write_text(
                    json.dumps(_at("RO01", members)), encoding="utf-8")
                _apply_departure_area(str(AREA), MODULE, "RO001", baseline, rewritten)
                self.assertNotIn(thread["who"], self._names("RO02"))
                self.assertIn(thread["who"], self._names("RO04"))
                for room_id in ("RO02", "RO04"):
                    self.assertIn(plain_name, self._room(room_id)["npcs"])
                    self.assertIn(nameless, self._room(room_id)["npcs"])

    def test_brief_reads_plain_and_nameless_room_people_without_error(self) -> None:
        from utils import weaver_places

        plain_name = "Plain-name keeper"
        nameless = {"role": "Unnamed keeper"}
        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                self._edit("RO02", lambda room: room["npcs"].extend([plain_name, nameless]))
                Path("party_tracker.json").write_text(
                    json.dumps(_at("RO01", members)), encoding="utf-8")
                instructions, _, people = weaver_places.brief({}, MODULE, "RO001", "RO02")
                self.assertIn("place", instructions)
                self.assertIn(plain_name, people)
                self.assertNotIn("", people)

    def test_vera_departure_survives_narrative_rewrite_and_load_undoes_it(self) -> None:
        from core.ai import action_handler, adv_summary
        from core.managers.location_manager import _apply_departure_area

        vera_name = "Merchant Vera"
        sign = "Vera waves from the watch platform."
        line = "Merchant Vera has left for Scout's Watch and is not here"
        Path("schemas").mkdir()
        shutil.copy2(ROOT / "schemas/loca_schema.json", "schemas/loca_schema.json")
        Path("modules/logs").mkdir()
        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                self._save(members)
                vera = next(n for n in self._room("RO02")["npcs"] if n["name"] == vera_name)
                call = self._leave("RO02", vera_name, "RO04", members, sign)
                self.assertIn("visible in the room they left", call.call_args_list[0].args[1][0]["content"])
                self._turn("RO01", members=members)
                depot = _at("RO02", members, "11:00:00")
                old_block = world_weaver.outbound_block(depot)
                self.assertIn(line, old_block)
                self.assertNotIn(sign, old_block)
                self.assertFalse(world_weaver.has_news(depot))

                room = self._room("RO02")
                proposal = dict(room, npcs=room["npcs"] + [vera], adventureSummary="A brief visit.")
                Path("party_tracker.json").write_text(
                    json.dumps(_at("RO01", members)), encoding="utf-8")
                with mock.patch.object(adv_summary, "llm") as router:
                    router.call.return_value = json.dumps(proposal)
                    adv_summary.update_location_json("A short visit.", room, "RO001")
                self.assertNotIn(vera_name, self._names("RO02"))
                self.assertEqual(self._room("RO02")["adventureSummary"], "A brief visit.")

                baseline, rewritten = self._area(), self._area()
                next(r for r in rewritten["locations"] if r["locationId"] == "RO02").update(
                    proposal, adventureSummary="The visit ended.")
                _apply_departure_area(str(AREA), MODULE, "RO001", baseline, rewritten)
                self.assertNotIn(vera_name, self._names("RO02"))
                self.assertEqual(self._room("RO02")["adventureSummary"], "The visit ended.")
                with mock.patch("utils.llm_router.llm.call", return_value='{"threads": []}'):
                    self._turn("RO04", members=members)
                    world_weaver._job.join(5)
                self.assertEqual(self._names("RO04").count(vera_name), 1)
                self.assertIn(vera_name, world_weaver.outbound_block(_at("RO04", members)))

                self._load()
                self.assertEqual(self._names("RO02").count(vera_name), 1)
                self.assertNotIn(vera_name, self._names("RO04"))
                self.assertNotIn(line, world_weaver.outbound_block(depot) or "")

                # A real arrival has an explicit movement action, even with a stale room hint.
                self._leave("RO02", vera_name, "RO04", members)
                self._turn("RO01", members=members)
                self.assertIn(line, world_weaver.outbound_block(depot))
                decision = {"action": "move", "newLocation": "RO02"}
                with mock.patch.object(action_handler, "get_ai_npc_movement_decision", return_value=decision):
                    self.assertTrue(action_handler.move_background_npc(
                        vera_name, "Agrees to return with the party.", "RO02", depot))
                self.assertEqual(self._names("RO02").count(vera_name), 1)
                self.assertNotIn(vera_name, self._names("RO04"))
                self.assertNotIn(line, world_weaver.outbound_block(depot) or "")

    def test_only_eligible_people_are_offered_and_no_empty_move_offer(self) -> None:
        def restrict(room: dict, names: set[str]) -> None:
            for person in room["npcs"]:
                if person["name"] not in names:
                    person["disposition"] = "hostile"

        for members in (SOLO, FOUR):
            with self.subTest(size=len(members)):
                self._fresh()
                self._edit("RO02", lambda room: restrict(room, {"Merchant Vera"}))
                call = self._leave("RO02", "Vera", members=members)
                request = call.call_args_list[0].args[1][1]["content"]
                self.assertIn('People who may walk: ["Merchant Vera"]', request)
                self._fresh()
                self._edit("RO02", lambda room: restrict(room, set()))
                call = self._leave("RO02", "Vera", members=members)
                system, request = [m["content"] for m in call.call_args_list[0].args[1]]
                self.assertNotIn("goes_to", system)
                self.assertNotIn("People who may walk", request)

    def test_person_listed_in_another_room_is_not_offered_or_moved(self) -> None:
        for members in (SOLO, FOUR):
            for duplicate in ("Vera", {"name": "Vera"}):
                with self.subTest(size=len(members), duplicate=duplicate):
                    self._fresh()
                    self._edit("RO04", lambda room: room["npcs"].append(duplicate))
                    _, _, eligible = weaver_moves.offer(
                        MODULE, "RO001", "RO02", _at("RO02", members))
                    self.assertNotIn("Merchant Vera", eligible)
                    self._leave("RO02", "Vera", members=members)
                    self._stays("RO02", "Merchant Vera", members=members)
                    self.assertIn("Vera", self._names("RO04"))

                    self._fresh()
                    _, _, eligible = weaver_moves.offer(
                        MODULE, "RO001", "RO02", _at("RO02", members))
                    self.assertIn("Merchant Vera", eligible)

    def test_a_proposal_from_the_loaded_over_timeline_never_lands(self) -> None:
        self._turn("RO02", "10:00:00")
        self._save()
        self._leave("RO02", "Vera")
        self._load()
        self._stays("RO02", "Merchant Vera")

    def test_reset_undoes_the_move_and_the_proposal(self) -> None:
        for moved in (True, False):
            with self.subTest(moved=moved):
                self._fresh()
                self._leave("RO02", "Vera")
                if moved:
                    self._turn()
                with mock.patch.object(reset_campaign, "create_backup"), \
                        mock.patch.object(reset_campaign, "reset_global_state"), \
                        mock.patch.object(reset_campaign, "clear_all_files"):
                    reset_campaign.perform_reset_logic()
                self._stays("RO02", "Merchant Vera")
                self.assertNotIn("Merchant Vera", self._names("RO03"))


if __name__ == "__main__":
    unittest.main()
