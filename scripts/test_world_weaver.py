# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free tests for the world weaver (v2-world-weaver)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

# Imports create log directories relative to cwd, so leave the checkout first.
_IMPORT_DIR = tempfile.mkdtemp(prefix="world_weaver_import_", dir=ROOT / "tmp")
_ORIGINAL_CWD = os.getcwd()
os.chdir(_IMPORT_DIR)
try:
    import model_config
    from core.ai import prompt_assembly
    from core.managers import world_weaver
    from core.memory import memory_db, story_moments
    from updates import save_game_manager
    from utils import llm_router, reset_campaign
finally:
    os.chdir(_ORIGINAL_CWD)
    shutil.rmtree(_IMPORT_DIR)

SOLO = ["mira"]
FOUR = ["mira", "thorin_oakenshield", "lyra", "bram"]
GOOD = {"who": "The innkeeper", "wants": "a buyer", "sign": "a new notice",
        "discover": "ask at the bar"}


def _party(location: str, members: list[str] = SOLO, module: str = "Test Module",
           time: str = "10:00:00", area: str = "R01") -> dict[str, Any]:
    return {
        "module": module,
        "partyMembers": list(members),
        "partyNPCs": [{"name": "Old Kessa"}],
        "worldConditions": {"year": 1492, "month": "Springmonth", "day": 3,
                            "time": time, "currentAreaId": area,
                            "currentLocationId": location, "currentLocation": "Place " + location},
    }


def _history() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "SECRET SYSTEM TEXT"},
        {"role": "user", "content": "Location transition: Road (A00) to Inn (A01)"},
        {"role": "user", "content": "Dungeon Master Note: HIDDEN NOTE. Player: I name the cat Biscuit."},
        {"role": "assistant", "content": json.dumps({"narration": "Biscuit purrs.", "actions": []})},
        {"role": "user", "content": "Location transition: Inn (A01) to Yard (A02)"},
        {"role": "assistant", "content": "ARRIVAL AT YARD"},
    ]


def _messages() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "rules"},
        {"role": "assistant", "content": "earlier"},
        {"role": "user", "content": "I look around."},
    ]


def _compose(party: dict[str, Any], retry: int = 1, correction: str | None = None):
    return prompt_assembly.compose_narrator_prompt(_messages(), party, retry, correction)


def _wire(value: Any) -> bytes:
    return json.dumps(value).encode("utf-8")


class _TempCampaign(unittest.TestCase):
    def setUp(self) -> None:
        previous = os.getcwd()
        directory = tempfile.mkdtemp(prefix="world_weaver_", dir=ROOT / "tmp")
        self.addCleanup(shutil.rmtree, directory, True)
        os.chdir(directory)
        self.addCleanup(os.chdir, previous)
        os.makedirs("modules")
        self._campaign("campaign-a")
        world_weaver._job = None
        world_weaver.invalidate()
        patcher = mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _campaign(self, campaign_id: str) -> None:
        Path("modules/campaign.json").write_text(
            json.dumps({"campaign_instance_id": campaign_id}), encoding="utf-8")

    def _state(self) -> dict[str, Any]:
        return json.loads(Path("modules/world_weaver.json").read_text(encoding="utf-8"))

    def _seed(self, location: str = "A01", threads: list | None = None,
              campaign_id: str = "campaign-a", jobs: int = 0) -> None:
        Path("modules/world_weaver.json").write_text(json.dumps({
            "campaignId": campaign_id, "jobsUsed": jobs,
            "lastSeen": {"module": "Test_Module", "areaId": "R01",
                         "locationId": location},
            "records": {"Test_Module:R01:" + location: {
                "departedAt": "then", "threads": threads or [GOOD]}},
        }), encoding="utf-8")

    def _fake_call(self, outcome: Any):
        def call(*_args: Any, **_kwargs: Any) -> Any:
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        patcher = mock.patch.object(llm_router.llm, "call", side_effect=call)
        fake = patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def _word_sources(self) -> None:
        self.assertTrue(memory_db.init_memory_db())
        path = Path("modules/Test_Module/areas/R01.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"locations": [
            {"locationId": "A%02d" % i, "npcs": [], "monsters": []}
            for i in range(10)
        ]}), encoding="utf-8")

    def _depart(self, members: list[str] = SOLO) -> None:
        """Observe A01, leave it for A02 and wait for the worker."""
        world_weaver.on_turn_end(_party("A01", members), _history())
        world_weaver.on_turn_end(_party("A02", members), _history())
        if world_weaver._job is not None:
            world_weaver._job.join(5)
            self.assertFalse(world_weaver._job.is_alive())


class VisitTests(_TempCampaign):
    def test_historical_fight_and_plain_narration_are_play(self) -> None:
        from utils import combat_summary_history as combat_history

        prose = (
            "The sentinel was killed defending the stairs.\n"
            "Aftermath (final; overrides older room text): Party down: Kestrel."
        )
        combat = [
            {"role": "user", "content": "A combat turn",
             "player_lines": ["Kestrel: I bar the door.", "Finch: I sound the horn."]},
            {"role": "assistant", "content": f"Combat Summary: {prose}"},
        ]
        with mock.patch.object(combat_history, "safe_json_load", return_value=combat):
            record = combat_history.build_historical_combat_summary_message(prose)
        self.assertIn("None of those named stands", record)
        self.assertIn("What the players typed:", record)
        history = [
            _history()[1],
            {"role": "assistant", "content": "Mist drifts in from the road."},
            {"role": "assistant", "content": "[SYSTEM: Combat recovery initiated]"},
            {"role": "user", "content": record},
            {"role": "assistant", "content": "A loose flagstone settles underfoot."},
            {"role": "assistant", "content": "=== LOCATION SUMMARY ===\nRetrospective, not a reply."},
            _history()[4],
            {"role": "assistant", "content": "The yard smells of rain."},
        ]
        self.assertEqual(world_weaver._visit_text(history, "A01"), "\n".join((
            "Narrator: Mist drifts in from the road.",
            f"Narrator: {prose}",
            "Players: Kestrel: I bar the door.",
            "Players: Finch: I sound the horn.",
            "Narrator: A loose flagstone settles underfoot.",
        )))

    @staticmethod
    def _solo_note(plot: str) -> str:
        """Return a representative one-PC note without evaluating host source."""
        return (
            "Dungeon Master Note: Current date and time: 1492 Springmonth 3, "
            "10:00:00, spring season. "
            "Current module: Test Module. "
            "Active Player Characters (User Controlled): Mira. "
            "Accompanied by Party NPCs (DM Controlled): Old Kessa. "
            "Party stats: Mira HP 12/12.\n"
            "The party is at the Lantern Inn.\n"
            f"Plot points:\n{plot}\n"
            "Active side quests for this location:\nInvestigate the notice board.\n"
            "Monsters in this location:\nNone.\n"
            "Traps in this location:\nNone.\n"
        )

    def test_ten_turn_visit_keeps_only_play_from_runtime_notes(self) -> None:
        from core.ai.conversation_utils import build_active_pc_user_message
        from core.ai.inventory_context_integration import build_enhanced_dm_note
        from core.combat.prompts import CombatPromptInputs, assemble_combat_prompt
        from utils.combat_summary_history import build_historical_combat_summary_message
        from utils.multi_pc_dm_note import build_multi_pc_dm_note

        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                party = _party("A01", members)
                party["active_character"] = members[0]
                hidden = "SECRET: An unseen barge waits upstream. " * 160
                if len(members) == 1:
                    note = self._solo_note(hidden)
                else:
                    note = build_multi_pc_dm_note(
                        party, {}, party["worldConditions"], "1492 Springmonth 3",
                        "spring", "Test Module", "A01", hidden, "", "", "", "",
                    )
                self.assertGreater(len(note), 6000)
                before, departure = _history()[1], _history()[4]
                history = [
                    before,
                    {"role": "user", "content": "Error Note: Player: FAKE INPUT."},
                    {"role": "user", "content": note},
                    {"role": "user", "content": "--- PLAYER ACTION ---\nEnemies turn.\n\nReturn JSON only."},
                    {"role": "assistant", "content": '{"actions":["not narration"]}'},
                ]
                expected = []
                for turn in range(10):
                    typed = f"I inspect carving {turn}, looking for a mark made by a left-handed mason."
                    narration = f"Carving {turn} is dusted with chalk. " + (
                        "Under the rim, a thin layer of silver catches the light. "
                        "Along the lip there are four strokes in the shape of a reed. "
                        "The lowest mark is green where the stone meets the water. "
                        "The sound of running water makes it hard to hear anyone on the bank. "
                    ) * 12
                    enriched = f"{typed}\n[Inventory Context: concealed item]"
                    if turn == 8:
                        content = assemble_combat_prompt(CombatPromptInputs(
                            "--- ROUND INFO ---", hidden, "", "", "", enriched, "Return JSON only.",
                        )).user_prompt
                    elif turn == 9:
                        content = typed
                    else:
                        content = build_enhanced_dm_note(note, enriched)
                    history.extend((
                        build_active_pc_user_message(content, party),
                        {"role": "assistant", "content": json.dumps({
                            "narration": narration, "actions": ["hidden action"],
                        })},
                    ))
                    expected.extend((f"Players: {typed}", f"Narrator: {narration.strip()}"))
                aftermath = "The sentinel fell at the foot of the stairs."
                history.append({"role": "user", "content": build_historical_combat_summary_message(aftermath)})
                expected.append(f"Narrator: {aftermath}")
                history.extend((departure, {"role": "assistant", "content": '{"narration":"Yard."}'}))
                self.assertEqual(world_weaver._visit_text(history, "A01"), "\n".join(expected))


class NarratorBlockTests(_TempCampaign):
    def test_no_record_and_switch_off_are_byte_identical(self) -> None:
        for members in (SOLO, FOUR):
            party = _party("A01", members)
            with mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False):
                baseline = _wire(_compose(party))
            self.assertEqual(_wire(_compose(party)), baseline)
            self._seed()
            with mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False):
                with mock.patch.object(world_weaver, "safe_read_json") as read:
                    self.assertEqual(_wire(_compose(party)), baseline)
                    world_weaver.on_turn_end(party, _history())
                read.assert_not_called()
            os.remove("modules/world_weaver.json")

    def test_current_location_threads_reach_the_narrator(self) -> None:
        self._seed()
        for members in (SOLO, FOUR):
            messages, boundaries = _compose(_party("A01", members))
            index = boundaries["world_threads"][0]
            block = messages[index]["content"]
            self.assertEqual(messages[index]["role"], "system")
            self.assertEqual(messages[index + 1], _messages()[-1])
            with mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False):
                baseline, _ = _compose(_party("A01", members))
            self.assertEqual(messages[:index] + messages[index + 1:], baseline)
            for text in ("possibilities, not facts", "Narrator-only", "a new notice",
                         "ask at the bar", "Party left: then", "Now: 1492 Springmonth 3"):
                self.assertIn(text, block)
            names = dict(prompt_assembly.narrator_named_block_bytes(
                messages, boundaries, [len(m["content"]) for m in messages]))
            self.assertEqual(names["world_threads"], len(block))
            self.assertEqual(names["dm_note_and_player_input"], len("I look around."))

    def test_signs_are_shown_once_per_visit(self) -> None:
        self._seed()
        party = _party("A01")
        arrival = world_weaver.outbound_block(party)
        self.assertIn("sign: a new notice", arrival)
        with mock.patch.object(world_weaver, "_save_state", wraps=world_weaver._save_state) as save:
            world_weaver.on_turn_end(party, [])
            world_weaver.on_turn_end(party, [])
        save.assert_called_once()

        staying = world_weaver.outbound_block(party)
        self.assertNotIn("sign:", staying)
        self.assertNotIn("a new notice", staying)
        self.assertIn("who: The innkeeper; wants: a buyer; discover: ask at the bar", staying)
        self.assertIn("These signs have already been noticed:", staying)

        world_weaver.on_turn_end(_party("A02"), [])
        self.assertIsNone(world_weaver._job)
        self.assertIsNone(world_weaver.outbound_block(_party("A02")))
        self.assertIn("sign: a new notice", world_weaver.outbound_block(party))
        world_weaver.on_turn_end(party, [])
        self.assertIn("sign: a new notice", world_weaver.outbound_block(party))

    def test_compose_step_order_with_continuity_and_milestones(self) -> None:
        self._seed()
        messages = [{"role": "system", "content": "@DUNGEON_MASTER"}] + _messages()[1:]
        with mock.patch.object(prompt_assembly, "build_continuity_block", return_value="local"), \
                mock.patch("core.memory.memory_retrieval.build_campaign_milestones",
                           return_value="deeds"):
            _, boundaries = prompt_assembly.compose_narrator_prompt(
                messages, _party("A01"), 0, "Try again.")
        self.assertEqual(
            [name for name in boundaries if name != "singularity"],
            ["story_moment_instruction", "committed_continuity", "milestones",
             "world_threads", "retry_correction"])

    def test_retry_keeps_block_before_player_turn(self) -> None:
        self._seed()
        messages, boundaries = _compose(_party("A01"), 2, "Try again.")
        self.assertIn("AWAY THREADS", messages[boundaries["world_threads"][0]]["content"])
        self.assertEqual(messages[-1]["content"], "Try again.")

    def test_foreign_or_broken_state_shows_nothing(self) -> None:
        party = _party("A01")
        baseline = _wire(_compose(party))
        self._seed()
        for other in (_party("A09"), _party("A01", module="Other")):
            self.assertIsNone(world_weaver.outbound_block(other))
        self._campaign("campaign-b")
        self.assertEqual(_wire(_compose(party)), baseline)
        before = self._state()
        world_weaver.on_turn_end(_party("A05"), _history())
        self.assertEqual(self._state(), before)
        os.remove("modules/campaign.json")
        self.assertEqual(_wire(_compose(party)), baseline)
        self._campaign("campaign-a")
        for bad in ("{not json", "[]", '{"campaignId": "campaign-a"}'):
            Path("modules/world_weaver.json").write_text(bad, encoding="utf-8")
            self.assertEqual(_wire(_compose(party)), baseline)
        self._seed(threads=[{"who": 7}])
        self.assertEqual(_wire(_compose(party)), baseline)

    def test_block_is_bounded(self) -> None:
        longest = {key: "x" * 200 for key in GOOD}
        self._seed(threads=[longest] * 3)
        block = world_weaver.outbound_block(_party("A01"))
        self.assertLessEqual(len(block), 1200)
        self.assertIn("- who: ", block)


class WeaveTests(_TempCampaign):
    def test_first_observation_and_same_place_make_no_call(self) -> None:
        fake = self._fake_call(json.dumps({"threads": [GOOD]}))
        world_weaver.on_turn_end(_party("A01"), _history())
        world_weaver.on_turn_end(_party("A01", time="23:00:00"), _history())
        self.assertIsNone(world_weaver._job)
        fake.assert_not_called()

    def test_departure_stores_threads_from_the_visit_only(self) -> None:
        for members in (SOLO, FOUR):
            fake = self._fake_call(
                "```json\n" + json.dumps({"threads": [GOOD]}) + "\n```")
            self._depart(members)
            self.assertEqual(fake.call_count, 2)
            args, kwargs = fake.call_args_list[0]
            self.assertEqual(args[0], "world_weaver")
            self.assertEqual(kwargs, {"allow_fallback": False})
            request = args[1][1]["content"]
            self.assertIn("Players: I name the cat Biscuit.\nNarrator: Biscuit purrs.", request)
            for hidden in ("SECRET", "HIDDEN", "ARRIVAL", "transition"):
                self.assertNotIn(hidden, request)
            record = self._state()["records"]["Test_Module:R01:A01"]
            self.assertEqual(record["threads"], [GOOD])
            self.assertEqual(self._state()["jobsUsed"], 2)
            self.assertIn("a new notice", world_weaver.outbound_block(_party("A01", members)))
            self.assertIsNone(world_weaver.outbound_block(_party("A02", members)))
            os.remove("modules/world_weaver.json")

    def test_reused_room_id_in_another_area_is_another_place(self) -> None:
        for members in (SOLO, FOUR):
            fake = self._fake_call(json.dumps({"threads": [GOOD]}))
            other = _party("A01", members, area="R02")
            world_weaver.on_turn_end(_party("A01", members), _history())
            world_weaver.on_turn_end(other, _history())
            world_weaver._job.join(5)
            self.assertEqual(fake.call_count, 2)
            self.assertEqual(list(self._state()["records"]), ["Test_Module:R01:A01"])
            self.assertIsNone(world_weaver.outbound_block(other))
            self.assertIn("a new notice",
                          world_weaver.outbound_block(_party("A01", members)))
            os.remove("modules/world_weaver.json")

    def test_entries_without_an_area_are_ignored(self) -> None:
        self._seed()
        state = self._state()
        state["lastSeen"] = {"module": "Test_Module", "locationId": "A01"}
        state["records"] = {"Test_Module:A01": state["records"]["Test_Module:R01:A01"]}
        Path("modules/world_weaver.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertIsNone(world_weaver.outbound_block(_party("A01")))
        fake = self._fake_call('{"threads": []}')
        world_weaver.on_turn_end(_party("A02"), _history())
        fake.assert_not_called()
        self.assertEqual(self._state()["lastSeen"]["areaId"], "R01")

    def test_turn_end_does_not_wait_and_only_latest_departure_starts_later(self) -> None:
        started, release = threading.Event(), threading.Event()

        def blocked(*_args: Any, **_kwargs: Any) -> str:
            started.set()
            release.wait(5)
            return json.dumps({"threads": [GOOD]})

        with mock.patch.object(llm_router.llm, "call", side_effect=blocked) as fake:
            world_weaver.on_turn_end(_party("A01"), _history())
            world_weaver.on_turn_end(_party("A02"), _history())
            job = world_weaver._job
            try:
                self.assertTrue(started.wait(5))
                self.assertTrue(job.daemon)
                world_weaver.on_turn_end(_party("A03"), _history())
                world_weaver.on_turn_end(_party("A04"), _history())
                self.assertIs(world_weaver._job, job)
                self.assertTrue(job.is_alive())
                self.assertEqual(self._state()["jobsUsed"], 1)
            finally:
                release.set()
                job.join(5)
            self.assertEqual(fake.call_count, 2)
            world_weaver.on_turn_end(_party("A04"), [])
            world_weaver._job.join(5)
            self.assertEqual(fake.call_count, 3)
            self.assertEqual(set(self._state()["records"]), {
                "Test_Module:R01:A01", "Test_Module:R01:A03",
            })

    def test_failures_keep_the_earlier_record(self) -> None:
        too_long = dict(GOOD, sign="x" * 201)
        outcomes = (
            TimeoutError("timeout"), llm_router.GameLLMTerminalError("quota"),
            "not json", "[]", None, '{"threads": "no"}',
            json.dumps({"threads": [too_long]}),
            json.dumps({"threads": [{"who": "x"}]}),
        )
        for outcome in outcomes:
            self._seed()
            fake = self._fake_call(outcome)
            world_weaver.on_turn_end(_party("A02"), _history())
            world_weaver._job.join(5)
            self.assertEqual(fake.call_count, 2 if isinstance(outcome, TimeoutError) else 1)
            record = self._state()["records"]["Test_Module:R01:A01"]
            self.assertEqual(record["threads"], [GOOD], repr(outcome))
            self.assertEqual(record["departedAt"], "1492 Springmonth 3 10:00:00")
            mock.patch.stopall()
            mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", True).start()

    def test_sdk_timeout_retries_and_can_publish(self) -> None:
        from openai import APITimeoutError

        self._seed()
        with mock.patch.object(llm_router.llm, "call", side_effect=[
            APITimeoutError(request=mock.Mock()), json.dumps({"threads": []}), "{}",
        ]) as fake:
            world_weaver.on_turn_end(_party("A02"), _history())
            world_weaver._job.join(5)
        self.assertEqual(fake.call_count, 3)
        self.assertEqual(fake.call_args_list[0], fake.call_args_list[1])
        self.assertEqual(self._state()["records"], {})
        self.assertEqual(self._state()["jobsUsed"], 2)

    def test_earlier_threads_are_sent_and_empty_reply_drops_them(self) -> None:
        self._seed()
        fake = self._fake_call('{"threads": []}')
        world_weaver.on_turn_end(_party("A02"), _history())
        world_weaver._job.join(5)
        first_call = fake.call_args_list[0]
        self.assertIn(json.dumps([GOOD]), first_call[0][1][1]["content"])
        self.assertIn(
            "Avoid repeating the same kind of sign or word twice in a row.",
            first_call[0][1][0]["content"],
        )
        self.assertEqual(self._state()["records"], {})

    def test_threads_develop_across_a_return(self) -> None:
        first = dict(GOOD, who="The cat Biscuit", sign="a tuft of fur")
        second = dict(first, sign="Biscuit wears a ribbon")
        transition = "Location transition: %s to %s"
        inn, yard = "Inn (A01)", "Yard (A02)"
        # The first visit is compressed by the time the party has come back.
        revisit = [
            {"role": "user", "content": transition % ("Road (A00)", inn)},
            {"role": "assistant",
             "content": "=== LOCATION SUMMARY ===\n\nSTALE SUMMARY"},
            {"role": "user", "content": transition % (inn, yard)},
            {"role": "user", "content": "STALE YARD LINE"},
            {"role": "user", "content": transition % (yard, inn)},
            {"role": "user",
             "content": "Dungeon Master Note: hidden. Player: Biscuit hates rain."},
            {"role": "assistant",
             "content": json.dumps({"narration": "Rain starts.", "actions": []})},
            {"role": "user", "content": transition % (inn, yard)},
        ]
        for members in (SOLO, FOUR):
            replies = [json.dumps({"threads": [first]}), "{}",
                       json.dumps({"threads": [second]}), "not json"]
            with mock.patch.object(llm_router.llm, "call",
                                   side_effect=replies) as fake:
                self._depart(members)
                for _ in range(2):
                    # Walking back: nothing said in the yard, so no call for it.
                    world_weaver.on_turn_end(_party("A01", members), [])
                    world_weaver.on_turn_end(_party("A02", members), revisit)
                    world_weaver._job.join(5)
            self.assertEqual(fake.call_count, 4)
            for call, earlier in zip(fake.call_args_list[2:], (first, second)):
                request = call[0][1][1]["content"]
                self.assertIn("Earlier threads: " + json.dumps([earlier]), request)
                self.assertIn("Players: Biscuit hates rain.\nNarrator: Rain starts.",
                              request)
                for absent in ("STALE", "hidden", "I name the cat"):
                    self.assertNotIn(absent, request)
            record = self._state()["records"]["Test_Module:R01:A01"]
            self.assertEqual(record["threads"], [second])
            self.assertIn("Biscuit wears a ribbon",
                          world_weaver.outbound_block(_party("A01", members)))
            os.remove("modules/world_weaver.json")
            world_weaver._job = None

    def test_party_member_threads_are_dropped(self) -> None:
        threads = [dict(GOOD, who=name) for name in
                   ("Thorin the dwarf", "old Kessa", "The miller")]
        self._fake_call(json.dumps({"threads": threads}))
        self._depart(FOUR)
        record = self._state()["records"]["Test_Module:R01:A01"]
        self.assertEqual([t["who"] for t in record["threads"]], ["The miller"])

    def test_job_cap_stops_calls(self) -> None:
        self.assertEqual(model_config.WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN, 500)
        self._seed(jobs=500)
        fake = self._fake_call(json.dumps({"threads": []}))
        world_weaver.on_turn_end(_party("A02"), _history())
        fake.assert_not_called()
        self.assertEqual(self._state()["records"]["Test_Module:R01:A01"]["threads"], [GOOD])

    def test_only_twenty_locations_are_kept(self) -> None:
        self._seed()
        state = self._state()
        state["records"] = {
            "Test_Module:R01:B%d" % i: {"departedAt": "then", "threads": [GOOD]}
            for i in range(20)
        }
        Path("modules/world_weaver.json").write_text(json.dumps(state), encoding="utf-8")
        self._fake_call(json.dumps({"threads": [GOOD]}))
        world_weaver.on_turn_end(_party("A02"), _history())
        world_weaver._job.join(5)
        records = self._state()["records"]
        self.assertEqual(len(records), 20)
        self.assertIn("Test_Module:R01:A01", records)
        self.assertNotIn("Test_Module:R01:B0", records)

    def test_invalidation_fences_running_and_waiting_departures(self) -> None:
        for abandon in (world_weaver.discard, world_weaver.invalidate):
            started, release = threading.Event(), threading.Event()

            def blocked(*_args: Any, **_kwargs: Any) -> str:
                started.set()
                release.wait(5)
                return json.dumps({"threads": [GOOD]})

            with mock.patch.object(llm_router.llm, "call", side_effect=blocked) as fake:
                world_weaver.on_turn_end(_party("A01"), _history())
                world_weaver.on_turn_end(_party("A02"), _history())
                job = world_weaver._job
                try:
                    self.assertTrue(started.wait(5))
                    world_weaver.on_turn_end(_party("A03"), _history())
                    self.assertIsNotNone(world_weaver._waiting)
                    abandon()
                    self.assertIsNone(world_weaver._waiting)
                finally:
                    release.set()
                    job.join(5)
                world_weaver.on_turn_end(_party("A03"), [])
                fake.assert_called_once()
            self.assertIsNone(world_weaver.outbound_block(_party("A01")))
            if os.path.exists("modules/world_weaver.json"):
                os.remove("modules/world_weaver.json")


class WordTravelsTests(_TempCampaign):
    HEADER = "=== WORD FROM ELSEWHERE"
    THREAD = dict(GOOD, carrier="A passing peddler")

    def setUp(self) -> None:
        super().setUp()
        self._word_sources()

    def _left(self, members: list[str] = SOLO) -> None:
        self._fake_call(json.dumps({"threads": [self.THREAD]}))
        self._depart(members)

    def _move(self, room: str, members: list[str] = SOLO, **kwargs: Any) -> str:
        party = _party(room, members, **kwargs)
        world_weaver.on_turn_end(party, [])
        return world_weaver.outbound_block(party) or ""

    def test_offered_until_accepted_then_gone_for_both_parties(self) -> None:
        for members in (SOLO, FOUR):
            self._left(members)
            self.assertNotIn(self.HEADER, self._move("A03", members, time="10:59:59"))
            block = self._move("A04", members, time="12:00:00")
            for text in (self.HEADER, "Place A01", "A passing peddler", GOOD["who"],
                         GOOD["sign"], "unconfirmed hearsay", "heard from the carrier", "not fact",
                         "Answer the player first", "in THIS reply", "brief sentence",
                         "in their own voice", "not as a report",
                         "If nobody is present, leave it unsaid",
                         "Player statements and game state win", "Take no game action"):
                self.assertIn(text, block)
            for hidden in (GOOD["wants"], GOOD["discover"]):
                self.assertNotIn(hidden, block)
            self.assertLessEqual(len(block), 1200)
            messages, boundaries = _compose(_party("A04", members))
            self.assertIn(self.HEADER, messages[boundaries["world_threads"][0]]["content"])
            self.assertEqual(self._move("A04", members, time="13:00:00"), block)
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            accepted = [{"role": "user", "content": "I listen."},
                         {"role": "assistant", "content": '{"narration": "Your host says a peddler passed at noon and told her the innkeeper put up a notice.", "actions": []}'},
                        {"role": "system", "content": "An action failed; do not repeat the turn."}]
            world_weaver.on_turn_end(_party("A04", members), accepted)
            self.assertIsNone(world_weaver.outbound_block(_party("A04", members)))
            self.assertEqual(self._state()["records"]["Test_Module:R01:A01"]["delivered"], [0])
            self.assertNotIn(self.HEADER, self._move("A05", members, time="14:00:00"))
            world_weaver.discard()

    def test_ignored_word_has_three_turns_then_can_travel_again(self) -> None:
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._left(members)
                party = _party("A03", members, time="12:00:00")
                world_weaver.on_turn_end(party, [])
                history = []
                for narration in ("A peddler speaks.", "You see a new door.",
                                  "The innkeeper nods."):
                    self.assertTrue(world_weaver.has_news(party))
                    for _ in range(2):  # Rebuilding the prompt is not a new turn.
                        self.assertIn(self.HEADER, world_weaver.outbound_block(party))
                    history += [
                        {"role": "user", "content": "I listen."},
                        {"role": "assistant", "content": json.dumps({
                            "narration": narration, "actions": ["innkeeper notice"],
                        })},
                    ]
                    world_weaver.on_turn_end(party, history)
                    self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
                self.assertFalse(world_weaver.has_news(party))
                self.assertIsNone(world_weaver.outbound_block(party))
                self.assertIn(self.HEADER, self._move("A04", members, time="13:00:00"))
                world_weaver.discard()

    def test_one_hour_not_moves_and_no_pick_while_staying(self) -> None:
        self._left()
        self._move("A03")
        self.assertNotIn(self.HEADER, self._move("A04"))
        self.assertNotIn(self.HEADER, self._move("A04", time="11:00:00"))
        self.assertIn(self.HEADER, self._move("A05", time="11:00:00"))

    def test_missing_or_invalid_carrier_keeps_thread_but_never_travels(self) -> None:
        for carrier in (None, "", " ", 7, [], "x" * 201):
            self._fake_call(json.dumps({"threads": [dict(GOOD, carrier=carrier)]}))
            self._depart()
            self._move("A03", time="11:00:00")
            self.assertNotIn(self.HEADER, self._move("A04", time="12:00:00"))
            self.assertEqual(self._state()["records"]["Test_Module:R01:A01"]["threads"], [GOOD])
            world_weaver.discard()

    def test_party_and_companion_carriers_are_dropped_not_the_thread(self) -> None:
        for members in (SOLO, FOUR):
            for name in members + ["Old Kessa"]:
                parsed = world_weaver._parse_reply(
                    json.dumps({"threads": [dict(GOOD, carrier="Word from " + name)]}),
                    world_weaver._party_names(_party("A01", members)))
                self.assertEqual(parsed, [GOOD])

    def test_leaving_before_delivery_allows_later_pick(self) -> None:
        for members in (SOLO, FOUR):
            self._left(members)
            self.assertIn(self.HEADER, self._move("A03", members, time="12:00:00"))
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            self.assertIn(self.HEADER, self._move("A04", members, time="13:00:00"))
            self.assertIsNone(world_weaver.outbound_block(_party("A03", members)))
            self.assertIn(self.HEADER, self._move("A03", members, time="14:00:00"))
            world_weaver.discard()

    def test_refused_or_exhausted_turn_and_unoffered_word_do_not_deliver(self) -> None:
        for members in (SOLO, FOUR):
            self._left(members)
            party = _party("A03", members, time="12:00:00")
            old = [{"role": "user", "content": "Earlier"},
                   {"role": "assistant", "content": "An earlier accepted reply"}]
            world_weaver.on_turn_end(party, old)
            # Even an accepted reply cannot consume something never rendered.
            accepted = old + [{"role": "user", "content": "Look"},
                              {"role": "assistant", "content": '{"narration":"The innkeeper put up a notice."}'}]
            world_weaver.on_turn_end(party, accepted)
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            self.assertIn(self.HEADER, world_weaver.outbound_block(party))
            # No new reply since that offer: the earlier unoffered reply is not delivery.
            world_weaver.on_turn_end(party, accepted + [{"role": "system", "content": "A note"}])
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            self.assertIn(self.HEADER, world_weaver.outbound_block(party))
            # Failed/refused attempts never append an assistant reply to history.
            world_weaver.on_turn_rejected()
            self.assertIn(self.HEADER, world_weaver.outbound_block(party))
            world_weaver.on_turn_rejected()
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            self.assertIsNone(world_weaver.outbound_block(party))
            world_weaver.discard()

    def test_clock_including_midnight_month_and_year_rollover(self) -> None:
        for members in (SOLO, FOUR):
            for departed, now, eligible in (
                ("1492 Springmonth 3 10:00:00", "1492 Springmonth 3 10:59:59", False),
                ("1492 Springmonth 3 10:00:00", "1492 Springmonth 3 11:00:00", True),
                ("1492 Springmonth 3 23:30:00", "1492 Springmonth 4 00:10:00", False),
                ("1492 Springmonth 3 23:30:00", "1492 Springmonth 4 00:30:00", True),
                ("1492 Springmonth 28 23:30:00", "1492 Bloommonth 1 00:10:00", False),
                ("1492 Yearend 28 23:30:00", "1493 Firstmonth 1 00:30:00", True),
                ("1492 Springmonth 3 10:00:00", "1492 Springmonth 2 12:00:00", False),
                ("unknown", "1492 Springmonth 3 12:00:00", False),
                ("then", "1492 Springmonth 3 12:00:00", False),
                ("1492 Springmonth 3 10:00:00", "unknown", False),
                ("1492 Springmonth 3 10:00:00", "1492 Unknownmonth 3 12:00:00", False),
                ("1492 Springmonth 3 10:00:00", "1492 Springmonth 3 25:00:00", False),
            ):
                with self.subTest(members=members, departed=departed, now=now):
                    self._seed(threads=[self.THREAD])
                    state = self._state()
                    state["lastSeen"]["locationId"] = "A02"
                    state["records"]["Test_Module:R01:A01"]["departedAt"] = departed
                    Path(world_weaver.STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
                    party = _party("A03", members)
                    with mock.patch.object(world_weaver, "_world_time", return_value=now):
                        world_weaver.on_turn_end(party, [])
                        block = world_weaver.outbound_block(party) or ""
                    self.assertEqual(self.HEADER in block, eligible)
                    world_weaver.discard()

    def test_present_who_dead_who_and_dead_carrier_are_not_marked(self) -> None:
        for members in (SOLO, FOUR):
            for field in ("npcs", "monsters"):
                self._left(members)
                path = Path("modules/Test_Module/areas/R01.json")
                area = json.loads(path.read_text(encoding="utf-8"))
                area["locations"][3][field] = [{"name": GOOD["who"]}]
                path.write_text(json.dumps(area), encoding="utf-8")
                self.assertNotIn(self.HEADER, self._move("A03", members, time="12:00:00"))
                self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
                self.assertIn(self.HEADER, self._move("A04", members, time="12:00:00"))
                # Recheck at rendering, not just at arrival.
                area["locations"][4][field] = [{"name": GOOD["who"]}]
                path.write_text(json.dumps(area), encoding="utf-8")
                self.assertIsNone(world_weaver.outbound_block(_party("A04", members)))
                world_weaver.discard()
                self._word_sources()
            for name in (GOOD["who"], self.THREAD["carrier"]):
                self._left(members)
                Path("characters").mkdir(exist_ok=True)
                sheet = {"name": name, "character_id": "npc-word", "status": "alive"}
                self.assertTrue(world_weaver.safe_write_json("characters/word.json", sheet))
                self.assertTrue(world_weaver.safe_write_json("characters/word.json", dict(sheet, status="dead")))
                self.assertNotIn(self.HEADER, self._move("A03", members, time="12:00:00"))
                # Removing the sheet still leaves the committed death evidence.
                Path("characters/word.json").unlink()
                self.assertNotIn(self.HEADER, self._move("A04", members, time="12:00:00"))
                self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
                # A real return-to-life supersedes that death.
                self.assertTrue(world_weaver.safe_write_json("characters/word.json", dict(sheet, status="dead")))
                self.assertTrue(world_weaver.safe_write_json(
                    "characters/word.json", sheet, _life_transition_context="resurrection"))
                self.assertIn(self.HEADER, self._move("A05", members, time="12:00:00"))
                world_weaver.discard()
                Path("characters/word.json").unlink()

    def test_dead_sheet_without_memory_id_and_lookup_failures_suppress_word(self) -> None:
        self._left()
        Path("characters").mkdir(exist_ok=True)
        path = Path("characters/legacy.json")
        path.write_text(json.dumps({"name": GOOD["who"], "status": "dead"}))
        self.assertNotIn(self.HEADER, self._move("A03", time="12:00:00"))
        path.unlink()
        self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))
        for broken in (Path(memory_db.DEFAULT_MEMORY_DB_PATH),
                       Path("modules/Test_Module/areas/R01.json"), path):
            original = broken.read_bytes() if broken.exists() else None
            broken.write_text("broken")
            self.assertIsNone(world_weaver.outbound_block(_party("A04")))
            if original is None:
                broken.unlink()
            else:
                broken.write_bytes(original)
        self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])

    def test_present_carrier_is_allowed_but_current_party_carrier_is_not(self) -> None:
        self._left()
        path = Path("modules/Test_Module/areas/R01.json")
        area = json.loads(path.read_text(encoding="utf-8"))
        area["locations"][3]["npcs"] = [{"name": self.THREAD["carrier"]}]
        path.write_text(json.dumps(area), encoding="utf-8")
        self.assertIn(self.HEADER, self._move("A03", time="12:00:00"))
        party = _party("A03", members=SOLO + [self.THREAD["carrier"]])
        self.assertIsNone(world_weaver.outbound_block(party))

    def test_other_module_excluded_and_departed_room_unchanged(self) -> None:
        self._left()
        self._move("A03", time="11:00:00")
        self.assertNotIn(self.HEADER, self._move("A04", module="Other", time="12:00:00"))
        block = world_weaver.outbound_block(_party("A01"))
        self.assertIn("AWAY THREADS", block)
        self.assertNotIn(self.HEADER, block)
        self.assertNotIn(self.HEADER, self._move("A01", time="13:00:00"))

    def test_legacy_state_does_not_move_until_releft(self) -> None:
        self._seed(threads=[self.THREAD])
        before = self._state()
        self._move("A01")  # Adding a display name is not a move.
        self.assertEqual(self._state()["records"]["Test_Module:R01:A01"]["threads"],
                         before["records"]["Test_Module:R01:A01"]["threads"])
        self.assertNotIn("moves", self._state())
        self._move("A02")
        self._move("A03", time="11:00:00")
        self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))

    def test_legacy_record_without_departure_metadata_never_travels(self) -> None:
        self._seed(location="A09", threads=[self.THREAD])
        state = self._state()
        state["lastSeen"]["locationId"] = "A01"
        Path(world_weaver.STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
        for room in ("A02", "A03", "A04"):
            self.assertNotIn(self.HEADER, self._move(room, time="12:00:00"))

    def test_picking_is_independent_of_busy_job_cap_and_empty_visit(self) -> None:
        self._left()
        for busy, cap in ((True, 500), (False, 0), (False, 500)):
            self._move("A01")
            self._move("A02")
            self._move("A03", time="11:00:00")
            state = self._state()
            state["records"]["Test_Module:R01:A01"].pop("delivered", None)
            Path(world_weaver.STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
            with mock.patch.object(world_weaver, "_job") as job, \
                    mock.patch.object(model_config, "WORLD_WEAVER_MAX_JOBS_PER_CAMPAIGN", cap), \
                    mock.patch.object(llm_router.llm, "call") as call:
                job.is_alive.return_value = busy
                self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))
                call.assert_not_called()

    def test_discard_and_invalidate_clear_pending_word(self) -> None:
        for abandon in (world_weaver.discard, world_weaver.invalidate):
            self._left()
            self._move("A03", time="11:00:00")
            self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))
            abandon()
            self.assertIsNone(world_weaver.outbound_block(_party("A04")))
            world_weaver.discard()

    def test_failed_save_does_not_deliver_or_consume_word(self) -> None:
        self._left()
        self._move("A03", time="11:00:00")
        before = Path(world_weaver.STATE_FILE).read_bytes()
        with mock.patch.object(world_weaver, "safe_write_json", return_value=False):
            self.assertEqual(self._move("A04", time="12:00:00"), "")
        self.assertEqual(Path(world_weaver.STATE_FILE).read_bytes(), before)
        self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))

    def test_failed_delivery_write_keeps_word_and_no_delivery_mark(self) -> None:
        for members in (SOLO, FOUR):
            self._left(members)
            party = _party("A03", members, time="12:00:00")
            self.assertIn(self.HEADER, self._move("A03", members, time="12:00:00"))
            accepted = [{"role": "user", "content": "Listen"},
                        {"role": "assistant", "content": '{"narration":"The innkeeper put up a notice."}'}]
            with mock.patch.object(world_weaver, "safe_write_json", return_value=False):
                world_weaver.on_turn_end(party, accepted)
            self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
            self.assertIn(self.HEADER, world_weaver.outbound_block(party))
            world_weaver.discard()

    def test_one_longest_waiting_thread_and_bounded_append(self) -> None:
        self._left()
        state = self._state()
        oldest = state["records"]["Test_Module:R01:A01"]
        oldest["threads"].append(dict(self.THREAD, sign="second sign"))
        state["records"]["Test_Module:R01:A00"] = dict(
            oldest, departedAt="1492 Springmonth 3 11:00:00", place="Younger place")
        # TABLETOP MODE: A04's signs were noticed already, so they do not hold the word back.
        state["records"]["Test_Module:R01:A04"] = {
            "departedAt": "then", "threads": [GOOD], "signsShown": True}
        Path(world_weaver.STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
        self._move("A03", time="11:00:00")
        block = self._move("A04", time="12:00:00")
        self.assertIn("AWAY THREADS", block)
        self.assertEqual(block.count(self.HEADER), 1)
        self.assertNotIn("second sign", block)
        self.assertNotIn("Younger place", block)
        self.assertLessEqual(len(block), 2402)
        world_weaver.on_turn_end(_party("A04"), [
            {"role": "user", "content": "Listen"},
            {"role": "assistant", "content": '{"narration":"The innkeeper put up a notice."}'}])
        self.assertIn("second sign", self._move("A05", time="13:00:00"))

    def test_pending_word_obeys_enable_and_campaign_checks(self) -> None:
        self._left()
        self._move("A03", time="11:00:00")
        self.assertIn(self.HEADER, self._move("A04", time="12:00:00"))
        with mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False):
            self.assertIsNone(world_weaver.outbound_block(_party("A04")))
        self._campaign("campaign-b")
        self.assertIsNone(world_weaver.outbound_block(_party("A04")))

    @staticmethod
    def _visit(room: str, leaving_for: str) -> list[dict[str, str]]:
        return [{"role": "user", "content": "Player: I look around the room."},
                {"role": "assistant", "content": json.dumps({"narration": "Narration in %s." % room})},
                {"role": "user", "content": "Location transition: Room (%s) to Next (%s)" % (room, leaving_for)}]

    def _turn(self, party: dict[str, Any], history: list[dict[str, Any]]) -> None:
        world_weaver.on_turn_end(party, history)
        if world_weaver._job is not None:
            world_weaver._job.join(5)
            self.assertFalse(world_weaver._job.is_alive())

    def test_fresh_signs_take_the_turn_and_the_word_waits(self) -> None:
        accepted = [{"role": "user", "content": "I listen."},
                    {"role": "assistant", "content": '{"narration": "The innkeeper put up a notice.", "actions": []}'}]
        for members in (SOLO, FOUR):
            with self.subTest(pcs=len(members)):
                self._left(members)  # A01 keeps the word's thread; the party is at A02
                self._turn(_party("A03", members, time="11:00:00"), self._visit("A02", "A03"))
                self._fake_call(json.dumps({"threads": [GOOD]}))  # A03 keeps plain signs
                self._turn(_party("A04", members, time="11:30:00"), self._visit("A03", "A04"))
                self._turn(_party("A03", members, time="12:00:00"), self._visit("A04", "A03"))
                party = _party("A03", members, time="12:00:00")
                self.assertFalse(world_weaver.has_news(_party("A09", members)))

                # Fresh signs take the turn: the word is held back, not offered or delivered.
                self.assertTrue(world_weaver.has_news(party))
                signs = world_weaver.outbound_block(party) or ""
                self.assertIn("sign: a new notice", signs)
                self.assertNotIn(self.HEADER, signs)
                self.assertNotIn("offered", world_weaver._pending_word)

                # Staying through a turn notices the signs; the word goes out next turn.
                self._turn(party, [])
                self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
                self.assertTrue(world_weaver.has_news(party))
                self.assertIn(self.HEADER, world_weaver.outbound_block(party))
                self.assertTrue(world_weaver._pending_word["offered"])
                self._turn(party, accepted)
                self.assertEqual(self._state()["records"]["Test_Module:R01:A01"]["delivered"], [0])
                self.assertFalse(world_weaver.has_news(party))
                self.assertNotIn(self.HEADER, world_weaver.outbound_block(party) or "")
                world_weaver.discard()

    def test_has_news_is_false_when_switched_off(self) -> None:
        self._left()
        self._turn(_party("A03", time="11:00:00"), self._visit("A02", "A03"))
        self.assertTrue(world_weaver.has_news(_party("A03", time="11:00:00")))
        with mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", False):
            self.assertFalse(world_weaver.has_news(_party("A03", time="11:00:00")))


class HeardTests(_TempCampaign):
    """v2-people-aims PR2: what the people of the departed room heard."""

    HEADER = "=== WHAT THE PEOPLE HERE HAVE HEARD ==="
    order = 0

    def _room(self) -> None:
        path = Path("modules/Test_Module/areas/R01.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"locations": [
            {"locationId": "A01", "npcs": [{"name": "Innkeeper"}, {"name": "Old Kessa"}],
             "monsters": [{"name": "Malarok"}]},
            {"locationId": "A02", "npcs": [{"name": "Yard Boy"}]},
        ]}), encoding="utf-8")

    def _heard(self, words: str, hearers: list[str], scope: str = "campaign-a",
               module: str = "Test Module") -> None:
        """Record a decision through the real accepted-moment recorder."""
        self.assertTrue(memory_db.init_memory_db())
        os.makedirs("characters", exist_ok=True)
        Path("characters/mira.json").write_text(json.dumps({
            "name": "mira", "character_id": "mira", "character_type": "player",
        }), encoding="utf-8")
        self.order += 1
        result = story_moments.deliver_story_moments(
            {"narration": "So be it.", "story_moments": [{
                "kind": "decision", "speaker": "mira", "words": words,
                "about": [], "hearers": hearers,
            }]},
            "[mira]: " + words,
            _party("A01", module=module),
            story_moments.UtteranceSource(
                "scene-%d" % self.order, scope,
                "2026-01-02T00:00:%02dZ" % self.order, self.order),
        )
        self.assertEqual(result.deliveries[0].status, "recorded", result)

    def _sent(self, members: list[str]) -> list[dict[str, str]]:
        fake = self._fake_call(json.dumps({"threads": [GOOD]}))
        self._depart(members)
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(
            self._state()["records"]["Test_Module:R01:A01"]["threads"], [GOOD])
        os.remove("modules/world_weaver.json")
        mock.patch.stopall()
        mock.patch.object(model_config, "ENABLE_WORLD_WEAVER", True).start()
        return fake.call_args_list[0][0][1]

    def test_only_departed_residents_who_heard_are_reported(self) -> None:
        self._room()
        self._heard("We burn the mill.", ["Malarok", "Old Kessa", "Yard Boy"])
        self._campaign("campaign-b")
        self._heard("Other campaign.", ["Innkeeper"], scope="campaign-b")
        self._campaign("campaign-a")
        self._heard("Other module.", ["Innkeeper"], module="Elsewhere")
        for members in (SOLO, FOUR):
            system, request = [message["content"] for message in self._sent(members)]
            self.assertIn("saw, heard or were told", system)
            self.assertEqual(request.partition(self.HEADER)[2].strip().splitlines(), [
                '- mira said: "We burn the mill." (heard by: Malarok)'])
            self.assertIn("Players: I name the cat Biscuit.", request)

    def test_resident_listed_as_npc_and_monster_heard_the_plan(self) -> None:
        self._room()
        path = Path("modules/Test_Module/areas/R01.json")
        area = json.loads(path.read_text(encoding="utf-8"))
        for key in ("npcs", "monsters"):
            area["locations"][0][key].append({"name": "Gorvek"})
        path.write_text(json.dumps(area), encoding="utf-8")
        self._heard("We burn the mill.", ["Gorvek"])
        for members in (SOLO, FOUR):
            request = self._sent(members)[1]["content"]
            self.assertEqual(request.partition(self.HEADER)[2].strip().splitlines(), [
                '- mira said: "We burn the mill." (heard by: Gorvek)'])

    def test_nothing_heard_or_broken_memory_weaves_as_before(self) -> None:
        for members in (SOLO, FOUR):
            before = self._sent(members)  # No area and no memory at all.
            self.assertNotIn(self.HEADER, before[1]["content"])
            self.assertEqual(before[0]["content"], world_weaver._INSTRUCTIONS)
            self._room()
            self.assertEqual(self._sent(members), before)
            self._heard("Whisper.", ["Old Kessa"])
            self.assertEqual(self._sent(members), before)
            Path(memory_db.DEFAULT_MEMORY_DB_PATH).write_text("not SQLite")
            self.assertEqual(self._sent(members), before)
            os.remove(memory_db.DEFAULT_MEMORY_DB_PATH)
            shutil.rmtree("modules/Test_Module")

    def test_memory_is_read_off_the_game_thread(self) -> None:
        readers: list[str] = []

        def read(*_args: Any, **_kwargs: Any) -> str:
            readers.append(threading.current_thread().name)
            return ""

        with mock.patch.object(world_weaver, "build_people_heard_block", read):
            self._sent(SOLO)
        self.assertEqual(readers, ["world-weaver"])


class SaveRestoreResetTests(_TempCampaign):
    def _restore(self, save_path: str) -> None:
        manager = save_game_manager.SaveGameManager()
        with mock.patch.object(manager, "_import_memory_package",
                               return_value={"status": "disabled"}), \
                mock.patch.object(manager, "_setup_restore_context"):
            ok, message = manager._execute_restore_core(save_path, {})
        self.assertTrue(ok, message)

    def test_save_includes_the_state_file(self) -> None:
        manager = save_game_manager.SaveGameManager()
        for mode in ("essential", "full"):
            self.assertTrue(manager.should_include_file("modules/world_weaver.json", mode))

    def test_restore_without_the_file_leaves_none(self) -> None:
        self._seed()
        os.makedirs("save_empty")
        generation = world_weaver._generation
        self._restore("save_empty")
        self.assertFalse(os.path.exists("modules/world_weaver.json"))
        self.assertGreaterEqual(world_weaver._generation, generation + 2)

    def test_restore_brings_back_the_saved_file(self) -> None:
        self._seed(threads=[dict(GOOD, sign="saved sign")])
        os.makedirs("save_one/modules")
        shutil.copy2("modules/world_weaver.json", "save_one/modules/world_weaver.json")
        self._seed(threads=[dict(GOOD, sign="future sign")])
        self._restore("save_one")
        block = world_weaver.outbound_block(_party("A01"))
        self.assertIn("saved sign", block)
        self.assertNotIn("future sign", block)

    def test_restore_clears_pending_word_even_when_restoring_its_delivery_state(self) -> None:
        self._word_sources()
        self._fake_call(json.dumps({"threads": [WordTravelsTests.THREAD]}))
        self._depart()
        for room in ("A03", "A04"):
            world_weaver.on_turn_end(_party(room, time="12:00:00"), [])
        self.assertIn(WordTravelsTests.HEADER, world_weaver.outbound_block(_party("A04")))
        os.makedirs("save_word/modules")
        shutil.copy2(world_weaver.STATE_FILE, "save_word/modules/world_weaver.json")
        self._restore("save_word")
        self.assertIsNone(world_weaver.outbound_block(_party("A04")))
        self.assertNotIn("delivered", self._state()["records"]["Test_Module:R01:A01"])
        world_weaver.on_turn_end(_party("A05", time="13:00:00"), [])
        self.assertIn(WordTravelsTests.HEADER, world_weaver.outbound_block(_party("A05")))

    def test_reset_removes_the_file(self) -> None:
        self._seed()
        with mock.patch.object(reset_campaign, "create_backup"), \
                mock.patch.object(reset_campaign, "discover_modules", return_value=[]), \
                mock.patch.object(reset_campaign, "reset_global_state"), \
                mock.patch.object(reset_campaign, "clear_all_files"):
            reset_campaign.perform_reset_logic()
        self.assertFalse(os.path.exists("modules/world_weaver.json"))


class CallSiteTests(unittest.TestCase):
    def test_main_calls_the_hook_once_before_compression(self) -> None:
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        hook = "world_weaver.on_turn_end(party_tracker_data, conversation_history)"
        self.assertEqual(source.count(hook), 1)
        compress = source.index(
            "_queue_after_move(", source.index(hook))
        self.assertLess(compress - source.index(hook), 300)


if __name__ == "__main__":
    unittest.main()
