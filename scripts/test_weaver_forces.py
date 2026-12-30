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
    _restore = fixture.SaveRestoreResetTests._restore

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

    def test_load_reset_and_running_assessment(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh()
                self._turn("A01", members, 3)
                self._leave("A02", members, 3)
                saved = self._state()
                save = Path("save_forces/modules")
                save.mkdir(parents=True, exist_ok=True)
                (save / "world_weaver.json").write_text(json.dumps(saved), encoding="ascii")
                self._leave("A03", members, 4)
                self.assertNotEqual(self._state()["forces"], saved["forces"])
                started, release = threading.Event(), threading.Event()

                def blocked(*args, **kwargs):
                    if not started.is_set():
                        started.set()
                        if not release.wait(5):
                            raise TimeoutError("test did not release the assessment")
                    return json.dumps(WANTS)

                with mock.patch.object(fixture.llm_router.llm, "call") as call:
                    call.side_effect = lambda *a, **k: '{"threads":[]}' if call.call_count == 1 else blocked()
                    weaver.on_turn_end(self._at("A04", members, 5), VISIT)
                    try:
                        self.assertTrue(started.wait(5))
                        self._restore(str(save.parent))
                    finally:
                        release.set()
                        weaver._job.join(5)
                    self.assertFalse(weaver._job.is_alive())
                    self.assertEqual(call.call_count, 2)
                self.assertEqual(self._state(), saved)
                with mock.patch.object(fixture.reset_campaign, "create_backup"), \
                        mock.patch.object(fixture.reset_campaign, "discover_modules", return_value=[]), \
                        mock.patch.object(fixture.reset_campaign, "reset_global_state"), \
                        mock.patch.object(fixture.reset_campaign, "clear_all_files"):
                    fixture.reset_campaign.perform_reset_logic()
                self.assertFalse(Path(weaver.STATE_FILE).exists())
