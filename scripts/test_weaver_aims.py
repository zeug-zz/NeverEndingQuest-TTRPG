# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Provider-free Faces tests at the real departure, persistence and prompt seams."""

import json
import threading
from pathlib import Path
from unittest import mock

from scripts import test_weaver_forces as forces
from scripts import test_world_weaver as fixture

weaver = fixture.world_weaver
AREA = forces.AREA
AXLE = {"who": "Gareth Flint", "wants": "Fit a dry-oak axle before market.",
        "next": "Set the oak blank on trestles.", "over": False}
HELPED = dict(AXLE, next="Shape the axle from the oak the party brought.")
DONE = dict(HELPED, next="The party fitted it before Gareth Flint arrived.", over=True)
SIGN = dict(fixture.GOOD, who="Gareth Flint", wants="Finish the morning's work",
            sign="Gareth Flint's maker stamp is on the fresh shavings.")
STORY = (
    "I ask Gareth Flint to look at the bent axle.",
    "We bring Gareth Flint a seasoned oak blank.",
    "We fit the axle before Gareth Flint gets back from the ford.",
)


def context(call: mock.Mock) -> dict:
    text = call.call_args_list[1].args[1][1]["content"]
    return json.loads(text.rsplit("\n\nArea context:\n", 1)[1])


class AimTests(fixture._TempCampaign):
    _restore = fixture.SaveRestoreResetTests._restore

    def _fresh(self, members: list[str]) -> None:
        weaver.discard()
        weaver._job = None
        self._word_sources()
        self.area_path = Path("modules/Test_Module/areas/R01.json")
        people = ([{"name": name} for name in members + [
            "Gareth Flint", "Gareth Moss", "Elen", "Elen Reed", "Old Kessa",
            "Pip Toll", "Fen Ash", "Mara Bell", "Wren Gable", "Aster Knot", "Basil Vale",
        ]] + [{"name": "Lorn Shale", "disposition": "hostile"}])
        rooms = [{"locationId": f"A{i:02d}", "name": name, "npcs": [], "monsters": []}
                 for i, name in enumerate(("Mill Yard", "Ford", "Market", "Cooperage",
                                           "Weir", "Towpath", "Bridge", "Dry Yard"), 1)]
        rooms[0].update(npcs=people, monsters=["Basil Vale"])
        rooms[2]["plotHooks"] = ["Wren Gable waits for the bell."]
        self.area_path.write_text(json.dumps({"locations": rooms}), encoding="ascii")
        self.area_path.with_name("R01_BU.json").write_text(
            self.area_path.read_text(encoding="ascii"), encoding="ascii")
        (self.area_path.parents[1] / "module_plot.json").write_text(json.dumps({
            "plotPoints": [{"title": "Mara Bell's toll", "status": "pending", "sideQuests": [
                {"title": "Find Aster Knot", "status": "pending"}]},
                {"title": "Elen Reed retired", "status": "completed"}],
        }), encoding="ascii")
        Path("characters").mkdir(exist_ok=True)
        Path("characters/fen.json").write_text('{"name":"Fen Ash","status":"dead"}', encoding="ascii")
        followers = Path("data/runtime/scene_followers.json")
        followers.parent.mkdir(parents=True, exist_ok=True)
        followers.write_text('{"followers":[{"source_npc_name":"Pip Toll"}]}', encoding="ascii")
        weaver.on_turn_end(self._at("A01", members, 3), [])

    def _at(self, room: str, members: list[str], day: int) -> dict:
        tracker = fixture._party(room, members)
        tracker["worldConditions"]["day"] = day
        return tracker

    def _depart(self, members: list[str], room: str, day: int, assessment: dict | str,
                line: str, weave: dict | None = None) -> mock.Mock:
        history = [{"role": "user", "content": "Player: " + line}]
        answer = json.dumps(assessment) if isinstance(assessment, dict) else assessment
        replies = [json.dumps(weave or {"threads": []}), answer]
        with mock.patch.object(fixture.llm_router.llm, "call", side_effect=replies) as call:
            weaver.on_turn_end(self._at(room, members, day), history)
            weaver._job.join(5)
            self.assertFalse(weaver._job.is_alive())
        self.assertGreaterEqual(call.call_count, 1)
        for sent in call.call_args_list:
            self.assertEqual(sent.args[0], "world_weaver")
            self.assertEqual(sent.kwargs, {"allow_fallback": False})
        return call

    def test_axle_three_days_cooldown_and_narrator_boundary(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                first = self._depart(members, "A02", 3, dict(forces.WANTS, aims=[AXLE]), STORY[0])
                self.assertEqual(context(first)["eligible names"], ["Gareth Flint"])
                self.assertEqual(self._state()["aims"][AREA], [AXLE])
                same_day = self._depart(members, "A03", 3, {}, STORY[0], {"threads": [SIGN]})
                self.assertEqual(same_day.call_count, 1)
                self.assertIn(AXLE["next"], same_day.call_args.args[1][1]["content"])
                block = weaver.outbound_block(self._at("A02", members, 3))
                self.assertIn(SIGN["sign"], block)
                self.assertNotIn(AXLE["wants"], block)
                self.assertNotIn(AXLE["next"], block)
                second = self._depart(members, "A04", 4, dict(forces.WANTS, aims=[HELPED]), STORY[1])
                self.assertEqual(context(second)["earlier aims"], [AXLE])
                self.assertEqual(self._state()["aims"][AREA], [HELPED])
                third = self._depart(members, "A05", 5, dict(forces.WANTS, aims=[DONE]), STORY[2])
                self.assertEqual(context(third)["earlier aims"], [HELPED])
                self.assertEqual(self._state()["aims"][AREA], [DONE])
                for day, room in ((6, "A06"), (7, "A07"), (8, "A08")):
                    call = self._depart(members, room, day, dict(forces.WANTS, aims=[AXLE]), STORY[0])
                    self.assertNotIn("Private aims:", call.call_args_list[0].args[1][1]["content"])
                    self.assertEqual(context(call)["eligible names"], [] if day < 8 else ["Gareth Flint"])
                    self.assertEqual(self._state()["aims"][AREA], [DONE if day < 8 else AXLE])

    def test_exact_names_and_exclusions(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                names = ["Gareth Flint", "Elen Reed", "Mara Bell", "Wren Gable", "Aster Knot",
                         "Basil Vale", "Lorn Shale", "Old Kessa", "Pip Toll", "Fen Ash", *members]
                call = self._depart(members, "A02", 3, dict(forces.WANTS, aims=[AXLE]),
                                    "We speak about " + ", ".join(names) + ".")
                self.assertEqual(context(call)["eligible names"], ["Elen Reed", "Gareth Flint"])
                self.assertEqual(self._state()["aims"][AREA], [AXLE])

    def test_weaver_can_show_the_next_step_but_not_quote_the_aim(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self._depart(members, "A02", 3, dict(forces.WANTS, aims=[AXLE]), STORY[0])
                visible = dict(SIGN, sign=AXLE["next"])
                self._depart(members, "A03", 3, {}, STORY[0], {"threads": [visible]})
                self.assertIn(AXLE["next"], weaver.outbound_block(self._at("A02", members, 3)))
                echo = dict(visible, wants=AXLE["wants"])
                call = self._depart(members, "A04", 3, {}, STORY[0], {"threads": [echo]})
                self.assertIn(AXLE["wants"], call.call_args.args[1][1]["content"])
                self.assertNotIn(AREA + "A03", self._state()["records"])

    def test_extreme_name_cannot_consume_the_persistent_context_budget(self) -> None:
        self._fresh(fixture.SOLO)
        area = json.loads(self.area_path.read_text(encoding="ascii"))
        long_name = "Ada" + "x" * 3600
        area["locations"][0]["npcs"].append(long_name)
        self.area_path.write_text(json.dumps(area), encoding="ascii")
        call = self._depart(fixture.SOLO, "A02", 3, dict(forces.WANTS, aims=[AXLE]),
                            f"I ask {long_name} and Gareth Flint about the axle.")
        self.assertEqual(context(call)["eligible names"], ["Gareth Flint"])

    def test_bad_missing_or_oversize_aims_and_independent_forces(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                line = "I ask Gareth Flint, Gareth Moss, and Elen Reed about the repairs."
                elen = dict(AXLE, who="Elen Reed")
                self._depart(members, "A02", 3, dict(forces.WANTS, aims=[AXLE, elen]), line)
                saved = self._state()
                self.assertEqual(saved["aims"][AREA], [AXLE, elen])
                too_many = [AXLE, elen, dict(AXLE, who="Gareth Moss")]
                bad_forces = dict(forces.WANTS, Good={"want": "no", "movement": True})
                attempts = (
                    dict(bad_forces, aims=too_many), dict(bad_forces, aims=[dict(DONE, who="Gareth")]),
                    {}, "not JSON", dict(forces.WANTS, aims=[dict(DONE, over="yes")]),
                )
                for day, answer in enumerate(attempts, 4):
                    self._depart(members, f"A{day - 1:02d}", day, answer, line)
                    self.assertEqual(self._state()["aims"], saved["aims"])
                    expected = 9 if day == 8 else 7
                    self.assertEqual(self._state()["forces"][AREA]["Good"]["standing"], expected)
                self._depart(members, "A01", 9, forces.WANTS, line)
                self.assertEqual(self._state()["aims"], saved["aims"])
                self.assertEqual(self._state()["forces"][AREA]["Good"]["standing"], 10)

    def test_context_trims_rooms_and_names_not_the_earlier_aims(self) -> None:
        rooms = {f"A{i}": "Old map notes " * 20 for i in range(24)}
        eligible = [f"Resident {i:02d} " + "X" * 65 for i in range(80)]
        earlier = [AXLE, dict(HELPED, who="Elen Reed")]
        messages = weaver.weaver_forces.assessment(STORY[1], {"area": "R01", "place": "Mill Yard"},
                                                   rooms, [], forces.WANTS, eligible, earlier)
        text = messages[1]["content"].rsplit("\n\nArea context:\n", 1)[1]
        self.assertLessEqual(len(text), weaver.weaver_forces.CONTEXT_LIMIT)
        parsed = json.loads(text)
        self.assertEqual(parsed["earlier aims"], earlier)
        self.assertEqual(parsed["earlier forces"], forces.WANTS)
        self.assertLess(len(parsed["nearby places"]), len(rooms))
        self.assertLess(len(parsed["eligible names"]), len(eligible))

    def test_load_reset_and_stale_assessment(self) -> None:
        for members in (fixture.SOLO, fixture.FOUR):
            with self.subTest(members=members):
                self._fresh(members)
                self._depart(members, "A02", 3, dict(forces.WANTS, aims=[AXLE]), STORY[0])
                saved = self._state()
                save = Path("save_faces/modules")
                save.mkdir(parents=True, exist_ok=True)
                (save / "world_weaver.json").write_text(json.dumps(saved), encoding="ascii")
                self._depart(members, "A03", 4, dict(forces.WANTS, aims=[HELPED]), STORY[1])
                self.assertEqual(self._state()["aims"][AREA], [HELPED])
                started, release = threading.Event(), threading.Event()

                def dispatch(*args, **kwargs):
                    if call.call_count == 1:
                        return '{"threads":[]}'
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release the assessment")
                    return json.dumps(dict(forces.WANTS, aims=[DONE]))

                with mock.patch.object(fixture.llm_router.llm, "call", side_effect=dispatch) as call:
                    weaver.on_turn_end(self._at("A04", members, 5),
                                       [{"role": "user", "content": "Player: " + STORY[2]}])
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
