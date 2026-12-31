# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests of the world weaver's private influences."""

import json
import threading
from pathlib import Path
from unittest import mock

from scripts import test_world_weaver as fixture

weaver = fixture.world_weaver
WANTS = {
    "Good": {"want": "Set up shared soup kitchens along the river.", "movement": 99},
    "Evil": {"want": "Let a ferryman profit from the stranded carts.", "movement": -99},
    "Order": {"want": "Have the wharf agree on one crossing schedule.", "movement": 1},
    "Chaos": {"want": "Encourage builders to try several rafts.", "movement": 0},
    "Balance": {"want": "Keep both banks supplied until the flood recedes.", "movement": 0},
}
PLACE = {"kind": "good", "line": "A cookpot steams by the ferry steps.",
         "who": "The reed cutters", "sign": "The air smells of onions.",
         "stop": "Offer the cooks a sheltered hearth nearby.",
         "steps": [{"line": "A second pot goes on.", "sign": "More bowls hang from a pole."},
                   {"line": "Night shifts take over.", "sign": "A lantern lights the steps."}]}
VISIT = [{"role": "assistant", "content":
          "After the party hauled stranded flour from the shallows, reed cutters came to help."}]
AREA = "Test_Module:R01:"


class ForcesTests(fixture._TempCampaign):

    def setUp(self) -> None:
        super().setUp()
        self._fresh()

    def _fresh(self) -> None:
        weaver.discard()
        weaver._job = None
        area = Path("modules/Test_Module/areas/R01.json")
        area.parent.mkdir(parents=True, exist_ok=True)
        area.write_text(json.dumps({"locations": [
            {"locationId": key, "name": name, "npcs": [], "monsters": []}
            for key, name in zip(("A01", "A02", "A03", "A04", "A05"),
                                 ("Ferry Steps", "Ropewalk", "Willow Bank", "Old Wharf", "Dry Yard"))
        ]}), encoding="ascii")

    def _at(self, room: str, members: list[str], day: int, area: str = "R01") -> dict:
        tracker = fixture._party(room, members, area=area)
        tracker["worldConditions"].update(day=day, currentLocation={
            "A01": "Ferry Steps", "A02": "Ropewalk", "A03": "Willow Bank",
            "A04": "Old Wharf", "A05": "Dry Yard",
        }[room])
        return tracker

    def _turn(self, room: str, members: list[str], day: int, history: list | None = None,
              area: str = "R01") -> None:
        weaver.on_turn_end(self._at(room, members, day, area), history or [])
        if weaver._job is not None:
            weaver._job.join(5)
            self.assertFalse(weaver._job.is_alive())

    def _leave(self, to: str, members: list[str], day: int, weave: dict | None = None,
               assessment: dict | Exception = WANTS, area: str = "R01") -> mock.Mock:
        before = self._state()["jobsUsed"]
        charges = []
        answer = json.dumps(weave if weave is not None else {"threads": []})

        def dispatch(*args, **kwargs):
            if call.call_count == 1:
                return answer
            charges.append((self._state()["jobsUsed"], threading.current_thread().name))
            if isinstance(assessment, Exception):
                raise assessment
            return json.dumps(assessment)

        with mock.patch.object(fixture.llm_router.llm, "call", side_effect=dispatch) as call:
            self._turn(to, members, day, VISIT, area)
        for sent in call.call_args_list:
            self.assertEqual(sent.args[0], "world_weaver")
            self.assertEqual(sent.kwargs, {"allow_fallback": False})
        if charges:
            self.assertEqual(charges, [(before + 2, "world-weaver")])
        return call

    def test_daily_attempt_shared_across_areas_and_charged_before_call(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self.assertEqual(self._leave("A02", members, 3, assessment=TimeoutError()).call_count, 2)
                self.assertEqual(self._leave("A01", members, 3, area="R02").call_count, 1)
                self.assertEqual(self._leave("A03", members, 3).call_count, 1)
                self.assertEqual(self._state()["jobsUsed"], 4)
                self.assertNotIn("forces", self._state())
                self.assertEqual(self._leave("A04", members, 4).call_count, 2)
                self.assertEqual(self._state()["jobsUsed"], 6)

    def test_cap_and_clamped_standings_and_malformed_reply(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 2)
                for day, room in enumerate(("A02", "A03", "A04"), 3):
                    self._leave(room, members, day)
                forces = self._state()["forces"][AREA]
                self.assertEqual(forces["Good"]["standing"], 10)
                self.assertEqual(forces["Evil"]["standing"], 0)
                bad = dict(WANTS, Order={"want": "x" * 201, "movement": True})
                self._leave("A05", members, 6, assessment=bad)
                self.assertEqual(self._state()["forces"][AREA], forces)
                cap = self._state()["jobsUsed"] + 1
                with mock.patch.object(fixture.model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", cap):
                    self.assertEqual(self._leave("A01", members, 7).call_count, 1)
                    self.assertEqual(self._leave("A02", members, 8).call_count, 0)
                self.assertEqual(self._state()["jobsUsed"], cap)

    def test_assessment_carries_forces_and_stopped_deed(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self._leave("A02", members, 3, weave={"threads": [], "place": PLACE})
                stopped = {"threads": [], "places": [
                    {"id": "A01", "is": "stopped", "deed": "Moved the kitchen under shelter."}]}
                day_two = self._leave("A03", members, 4, weave=stopped)
                messages = day_two.call_args_list[1].args[1]
                request = messages[1]["content"]
                context = json.loads(request.split("Area context:\n", 1)[1])
                self.assertEqual(context["earlier forces"], {
                    "Good": {"want": WANTS["Good"]["want"], "standing": 7},
                    "Evil": {"want": WANTS["Evil"]["want"], "standing": 3},
                    "Order": {"want": WANTS["Order"]["want"], "standing": 6},
                    "Chaos": {"want": WANTS["Chaos"]["want"], "standing": 5},
                    "Balance": {"want": WANTS["Balance"]["want"], "standing": 5},
                })
                self.assertEqual(len(context["held changes"]), 1)
                self.assertEqual({key: context["held changes"][0][key]
                                  for key in ("kind", "status", "deed")}, {
                    "kind": "good", "status": "stopped",
                    "deed": "Moved the kitchen under shelter.",
                })
                self.assertIn("Carry an earlier want on", messages[0]["content"])

    def test_long_room_context_keeps_forces_and_valid_json(self) -> None:
        previous = {axis: {"want": record["want"], "standing": 5}
                    for axis, record in WANTS.items()}
        rooms = {"A%03d" % index: "Room " + "x" * 120 for index in range(100)}
        messages = weaver.weaver_forces.assessment(
            "The party helped.", {"area": "R01", "place": "Ferry Steps"}, rooms, [], previous)
        context_text = messages[1]["content"].split("Area context:\n", 1)[1]
        context = json.loads(context_text)
        self.assertLessEqual(len(context_text), weaver.weaver_forces.CONTEXT_LIMIT)
        self.assertEqual(context["earlier forces"], previous)
        self.assertLess(len(context["nearby places"]), len(rooms))

    def test_only_accepted_changes_count_and_two_displace_the_leader(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                before = self._leave("A02", members, 3).call_args_list[0].args[1]
                self.assertEqual(before, [
                    {"role": "system", "content": weaver._INSTRUCTIONS + weaver.weaver_places._NEW},
                    {"role": "user", "content":
                     "Time of departure: 1492 Springmonth 3 10:00:00\nEarlier threads: []\n"
                     "The visit:\nNarrator: " + VISIT[0]["content"]},
                ])
                change = {"threads": [], "place": PLACE}
                first = self._leave("A03", members, 4, weave=change)
                self.assertIn("leaning A: " + WANTS["Good"]["want"], first.call_args_list[0].args[1][1]["content"])
                self._leave("A04", members, 4, weave=change)
                self.assertEqual(self._state()["forceStreaks"][AREA], ["Good", 2])
                third = self._leave("A05", members, 4, weave=change)
                prompt = third.call_args_list[0].args[1][1]["content"]
                self.assertNotIn(WANTS["Good"]["want"], prompt)
                self.assertIn("leaning A: " + WANTS["Order"]["want"], prompt)
                self.assertEqual(self._state()["forceStreaks"][AREA], ["Good", 2])
                self._leave("A01", members, 4, weave={"threads": [], "places": [
                    {"id": "A02", "is": "stopped", "deed": "Moved the kitchen under shelter."}]})
                self.assertEqual(self._state()["forceStreaks"][AREA], ["Good", 2])
                self._leave("A05", members, 4, weave=change)
                self.assertEqual(self._state()["forceStreaks"][AREA], ["Order", 1])

    def test_ordinary_words_survive_in_wants_and_changes(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self._leave("A02", members, 3)
                want = "Restore order to the market before carts lose their balance."
                sign = "It smells good, and someone is leaning a ladder by the wall."
                self._leave("A03", members, 4, weave={"threads": [], "place": dict(PLACE, sign=sign)},
                            assessment=dict(WANTS, Order={"want": want, "movement": 1}))
                self.assertIn(sign, weaver.outbound_block(self._at("A02", members, 4)) or "")
                self.assertEqual(self._state()["forces"][AREA]["Order"]["want"], want)
                call = self._leave("A04", members, 4)
                self.assertIn("leaning B: " + want, call.call_args_list[0].args[1][1]["content"])

    def test_private_inputs_stay_out_of_narrator_and_weave_labels(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self._leave("A02", members, 3)
                thread = dict(fixture.GOOD, sign="A row of warm bowls.")
                call = self._leave("A03", members, 3, weave={"threads": [thread], "place": PLACE})
                system, body = [message["content"] for message in call.call_args_list[0].args[1]]
                self.assertEqual(body.split("\n\n")[-2:], [
                    "leaning A: " + WANTS["Good"]["want"], "leaning B: " + WANTS["Order"]["want"],
                ])
                block = weaver.outbound_block(self._at("A02", members, 3))
                self.assertIn(PLACE["sign"], block)
                for axis, record in WANTS.items():
                    self.assertNotIn(axis, system)
                    self.assertNotIn(axis, body)
                    self.assertNotIn(axis, block)
                    self.assertNotIn(record["want"], block)
                self.assertNotIn("leaning", block)

    def test_the_next_day_changes_the_forces(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self._leave("A02", members, 3)
                previous = self._state()["forces"]
                self._leave("A03", members, 4)
                self.assertNotEqual(self._state()["forces"], previous)


NAME = "Malarok the Corruptor"
FOE = {"want": "Bind the old ford to the stone.", "step": "Buy up the ferry rope.", "over": False}
NEXT = dict(FOE, step="Close the ferry house doors.")
ROPE = dict(fixture.GOOD, sign="Every coil on the ropewalk carries a sold tag.")


class FoeTests(fixture._TempCampaign):
    """The adventure's enemy: picked by Python, one step a day, told once."""

    _restore = fixture.SaveRestoreResetTests._restore

    def _fresh(self, members: list[str], description: str = "") -> None:
        weaver.discard()
        weaver._job = None
        self.module = Path("modules/Test_Module")
        for part in ("areas", "monsters"):
            (self.module / part).mkdir(parents=True, exist_ok=True)
        self.rooms = [{"locationId": f"A{i:02d}", "name": f"Room {i}", "npcs": [], "monsters": []}
                      for i in range(1, 17)]
        self._write("areas/R01.json", {"locations": self.rooms})
        for slug, name in (("malarok", NAME), ("gorvek", "Bandit Captain Gorvek"), ("wolf", "Wolf")):
            self._write(f"monsters/{slug}.json", {"name": name})
        self.points = [
            {"title": "The ford", "status": "pending", "description": "Bandit Captain Gorvek holds it."},
            {"title": "The end", "status": "pending", "description": description or f"Find {NAME} below."},
        ]
        self._write("module_plot.json", {"plotPoints": self.points})
        self.members, self.here = members, 1
        weaver.on_turn_end(self._at(1, 3), [])

    def _write(self, part: str, value: dict) -> None:
        (self.module / part).write_text(json.dumps(value), encoding="ascii")

    def _at(self, room: int, day: int) -> dict:
        tracker = fixture._party(f"A{room:02d}", self.members)
        tracker["worldConditions"]["day"] = day
        return tracker

    def _go(self, day: int, answer: dict | None = None, weave: dict | str | None = None,
            line: str = "We rest a while.") -> mock.Mock:
        self.left, self.here = self.here, self.here + 1
        assessment = WANTS if answer is None else dict(WANTS, foe=answer)
        replies = [weave if isinstance(weave, str) else json.dumps(weave or {"threads": []}),
                   json.dumps(assessment)]
        with mock.patch.object(fixture.llm_router.llm, "call", side_effect=replies) as call:
            weaver.on_turn_end(self._at(self.here, day), [{"role": "user", "content": "Player: " + line}])
            weaver._job.join(5)
            self.assertFalse(weaver._job.is_alive())
        return call

    def _sent(self, call: mock.Mock, index: int = 0) -> str:
        return "\n".join(message["content"] for message in call.call_args_list[index].args[1])

    def _facts(self, call: mock.Mock) -> dict:
        return json.loads(call.call_args_list[1].args[1][1]["content"].rsplit("\n\nArea context:\n", 1)[1])

    def _published(self) -> bool:
        return f"{AREA}A{self.left:02d}" in self._state()["records"]

    def _find(self, tracker: dict | None = None) -> str:
        return weaver.weaver_forces.find_foe(
            "Test_Module", tracker or self._at(1, 3), {}).get("name", "")

    def test_one_call_a_day_and_a_step_goes_until_one_publication(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                first = self._go(3, FOE)
                self.assertEqual(first.call_count, 2)
                self.assertNotIn("Enemy's step", self._sent(first))
                self.assertEqual(self._facts(first)["foe"]["name"], NAME)
                self.assertIn('return "foe"', self._sent(first, 1))
                self.assertEqual(self._state()["foes"]["Test_Module"], dict(FOE, told=False))
                unused = (
                    {"threads": []}, "not JSON", {"threads": "bad"},
                    {"threads": [dict(ROPE, sign=FOE["step"])]},
                    {"threads": [dict(ROPE, wants=FOE["want"])]},
                    {"threads": [dict(ROPE, sign="Malarok's mark is on the coils.")]},
                )
                for weave in unused:
                    call = self._go(3, weave=weave)
                    self.assertEqual(call.call_count, 1)
                    self.assertIn(FOE["step"], self._sent(call))
                    self.assertNotIn(FOE["want"], self._sent(call))
                    self.assertFalse(self._published())
                    self.assertFalse(self._state()["foes"]["Test_Module"]["told"])
                self.assertIn(FOE["step"], self._sent(self._go(3, weave={"threads": [ROPE]})))
                self.assertTrue(self._published())
                self.assertEqual(self._state()["foes"]["Test_Module"], dict(FOE, told=True))
                block = weaver.outbound_block(self._at(self.left, 3))
                self.assertIn(ROPE["sign"], block)
                for secret in (FOE["want"], FOE["step"], "Malarok"):
                    self.assertNotIn(secret, block)
                self.assertNotIn("Enemy's step", self._sent(self._go(3)))
                second = self._go(4, NEXT)
                self.assertNotIn("Enemy's step", self._sent(second))
                self.assertEqual({k: self._facts(second)["foe"][k] for k in ("want", "step")},
                                 {k: FOE[k] for k in ("want", "step")})
                self.assertEqual(self._state()["foes"]["Test_Module"], dict(NEXT, told=False))
                third = self._go(5, FOE, {"threads": [ROPE]})
                self.assertIn(NEXT["step"], self._sent(third))
                self.assertEqual(self._state()["foes"]["Test_Module"], dict(FOE, told=False))

    def test_a_published_place_alone_uses_the_step(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self._go(3, FOE)
                self._go(3, weave={"place": PLACE})
                self.assertEqual(len(self._state()["places"]), 1)
                self.assertTrue(self._state()["foes"]["Test_Module"]["told"])

    def test_bad_replies_spare_the_rest_and_over_is_permanent(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self._go(3, FOE)
                stored = self._state()["foes"]
                bad = ("no", {"want": "a", "step": "b"}, dict(FOE, step="x" * 101),
                       dict(FOE, want=""), dict(FOE, over="yes"), dict(FOE, step="two\nlines"))
                for day, answer in enumerate(bad, 4):
                    before = self._state()["forces"][AREA]["Good"]["standing"]
                    self._go(day, answer)
                    self.assertEqual(self._state()["foes"], stored)
                    self.assertEqual(self._state()["forces"][AREA]["Good"]["standing"], min(10, before + 2))
                self._go(10, {"want": "", "step": "", "over": True})
                self.assertTrue(self._state()["foes"]["Test_Module"]["over"])
                for day in (11, 12):
                    call = self._go(day, NEXT)
                    self.assertNotIn("Enemy's step", self._sent(call))
                    self.assertNotIn("foe", self._facts(call))
                    self.assertNotIn('return "foe"', self._sent(call, 1))
                    self.assertTrue(self._state()["foes"]["Test_Module"]["over"])

    def test_a_learnt_name_is_allowed_and_remembered(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                named = {"threads": [dict(ROPE, sign="Malarok's mark is on the coils.")]}
                call = self._go(3, weave=named)
                self.assertFalse(self._published())  # Withheld even before the first foe reply.
                self.assertEqual(call.call_count, 1)
                self._go(3, FOE)
                self._go(3, weave=named, line="Who is Malarok?")
                self.assertTrue(self._published())
                self.assertTrue(self._state()["foes"]["Test_Module"]["known"])
                self._go(3, weave=named)
                self.assertTrue(self._published())

    def test_python_holds_the_line_and_promotes_nobody(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self.assertEqual(self._find(), NAME)
                for companion in ({"partyNPCs": [{"name": NAME}]},):
                    self.assertEqual(self._find(dict(self._at(1, 3), **companion)), "")
                followers = Path("data/runtime/scene_followers.json")
                followers.parent.mkdir(parents=True, exist_ok=True)
                followers.write_text(json.dumps({"followers": [{"name": NAME}]}), encoding="ascii")
                self.assertEqual(self._find(), "")
                followers.unlink()
                Path("modules/encounters").mkdir(exist_ok=True)
                self.rooms[4]["encounters"] = [{"encounterId": "A05-E1"}]
                self._write("areas/R01.json", {"locations": self.rooms})
                self.assertEqual(self._find(), NAME)  # A missing fight file says nothing.
                for status in ("alive", "dead", "defeated", "unconscious", "surrendered"):
                    Path("modules/encounters/encounter_A05-E1.json").write_text(json.dumps(
                        {"creatures": [{"name": NAME + "_1", "status": status}]}), encoding="ascii")
                    self.assertEqual(self._find(), NAME if status == "alive" else "", status)
                call = self._go(3, FOE)
                self.assertNotIn("foe", self._facts(call))
                self.assertNotIn("foes", self._state())
                Path("modules/encounters/encounter_A05-E1.json").unlink()
                self.points[1]["status"] = "completed"
                self._write("module_plot.json", {"plotPoints": self.points})
                self.assertEqual(self._find(), "")
                (self.module / "module_plot.json").unlink()
                self.points[1]["status"] = "not started"
                self._write("module_plot_BU.json", {"plotPoints": self.points})
                self.assertEqual(self._find(), NAME)
                (self.module / "module_plot_BU.json").unlink()

    def test_older_state_loads_and_load_undoes_the_step(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self._seed()  # A state file from before foes existed.
                self.assertNotIn("foes", self._state())
                self._go(3, FOE)
                saved = self._state()
                self.assertEqual(saved["foes"]["Test_Module"], dict(FOE, told=False))
                save = Path("save_foe/modules")
                save.mkdir(parents=True, exist_ok=True)
                (save / "world_weaver.json").write_text(json.dumps(saved), encoding="ascii")
                self._go(3, weave={"threads": [ROPE]})
                self.assertTrue(self._state()["foes"]["Test_Module"]["told"])
                self._restore(str(save.parent))
                self.assertEqual(self._state(), saved)

    def test_a_long_plot_point_is_trimmed_to_the_context_limit(self) -> None:
        self._fresh(fixture.SOLO, f"Find {NAME}. " + "Old lore. " * 600)
        call = self._go(3, FOE)
        text = call.call_args_list[1].args[1][1]["content"].rsplit("\n\nArea context:\n", 1)[1]
        self.assertLessEqual(len(text), weaver.weaver_forces.CONTEXT_LIMIT)
        self.assertEqual(self._facts(call)["foe"]["name"], NAME)
