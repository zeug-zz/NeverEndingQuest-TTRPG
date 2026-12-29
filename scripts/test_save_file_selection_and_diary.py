# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Which files a save copies, and which Diary a loaded game shows."""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from core.managers import after_move
from core.memory import memory_ingest
from utils.llm_router import llm
from core.memory.journal_pages import read_journal_pages
from core.memory.memory_db import init_memory_db
from core.memory.memory_ingest import backfill_memory_db_from_histories
from updates import plot_update, save_game_manager
from utils import reset_campaign

MODULE = "Test_Mod"
BASE = f"modules/{MODULE}"
DIARY = "data/players_diary.md"
BOOKMARK = "data/players_diary_bookmark.json"
QUESTS = f"{BASE}/player_quests_{MODULE}.json"
FOLLOWER_STORE = "data/runtime/scene_followers.json"  # TABLETOP MODE

SAVED_ESSENTIAL = {
    "party_tracker.json",
    "current_location.json",
    "journal.json",
    "player_storage.json",
    "training_data.json",
    "data/spell_repository.json",
    "data/companion_memories/nim_memories.json",
    "modules/conversation_history/conversation_history.json",
    "modules/conversation_history/chat_history.json",
    "modules/conversation_history/combat_conversation_history.json",
    "characters/aria.json",
    "characters/nested/deep.json",
    "web/static/portraits/aria.png",
    f"{BASE}/module_plot.json",
    f"{BASE}/module_context.json",
    f"{BASE}/areas/a1.json",
    f"{BASE}/areas/a1_BU.json",
    f"{BASE}/characters/mo.json",
    f"{BASE}/monsters/rat.json",
    f"{BASE}/encounters/e1.json",
    f"{BASE}/portraits/aria.png",
    "modules/Other_Mod/portraits/old_friend.png",
    "modules/campaign.json",
    "modules/world_registry.json",
    "modules/effects_tracker.json",
    "modules/default/effects_tracker.json",
    "modules/world_weaver.json",
    "modules/campaign_archives/x_conversation_001.json",
    "modules/campaign_summaries/x_summary_001.json",
    "modules/encounters/encounter_1.json",
}
SAVED_FULL_ONLY = {
    "modules/conversation_history/second_model_history.json",
    "modules/conversation_history/third_model_history.json",
    "combat_logs/round/one.json",
}
STRAY_PORTRAITS = {
    "tmp/run1/web/static/portraits/aria.png",
    "tmp/run1/modules/Test_Mod/portraits/aria.png",
    "modules/backups/restore_backup_1/web/static/portraits/aria.png",
    "scratch/portraits/loose.png",
}
NEVER_SAVED = {
    "combat_logs/round/one.log",
    f"{BASE}/module_plot_BU.json",  # matched by no list entry, before or now
    f"{BASE}/areas/notes.md",
    f"{BASE}/saved_games/save_old/characters/aria.json",
    "characters/test_scratch/x.json",
    "characters/aria.json.bak",
    "modules/Other_Mod/areas/b1.json",
    "data/unrelated.json",
    "notes.md",
}


def _write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _files_under(folder):
    return {
        os.path.relpath(os.path.join(root, name), folder).replace("\\", "/")
        for root, _dirs, names in os.walk(folder)
        for name in names
    } - {"save_metadata.json", "save_metadata.json.bak"}


class SaveFixtureCase(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.root = tempfile.mkdtemp(prefix="save_select_", dir=os.path.abspath("tmp"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.chdir(self.root)
        self.addCleanup(os.chdir, self.old_cwd)
        patcher = patch.object(save_game_manager, "MEMORY_PARITY_ENABLED", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, pcs=("aria",)):
        for path in SAVED_ESSENTIAL | SAVED_FULL_ONLY | STRAY_PORTRAITS | NEVER_SAVED:
            _write(path, "{}")
        _write("party_tracker.json", json.dumps(
            {"module": MODULE, "partyMembers": list(pcs), "partyNPCs": [], "worldConditions": {}}
        ))
        for pc in pcs:
            _write(f"characters/{pc}.json", "{}")

    def save(self, mode="essential"):
        manager = save_game_manager.SaveGameManager()
        ok, message = manager.create_save_game("test", mode)
        self.assertTrue(ok, message)
        folder = manager.list_save_games()[0]["save_folder"]
        return folder, _files_under(f"{manager.get_save_directory()}/{folder}")


class SaveSelectionTests(SaveFixtureCase):
    def test_copies_the_listed_files_and_no_stray_portraits(self):
        self.build()
        _write(DIARY, "chronicle")
        _write(BOOKMARK, "{}")
        # TABLETOP MODE: every save carries the scene follower store, written on save.
        expected = SAVED_ESSENTIAL | {FOLLOWER_STORE}
        for mode, wanted in (("essential", expected), ("full", expected | SAVED_FULL_ONLY)):
            with self.subTest(mode=mode):
                folder, copied = self.save(mode=mode)
                self.assertEqual(wanted, copied)
                self.assertEqual(_read(DIARY), "chronicle")
                self.assertEqual(_read(BOOKMARK), "{}")
                shutil.rmtree(f"{BASE}/saved_games/{folder}")

    def test_essential_list_is_built_once(self):
        self.build()
        manager = save_game_manager.SaveGameManager()
        with patch.object(manager, "get_essential_files", wraps=manager.get_essential_files) as listed:
            ok, message = manager.create_save_game("test")
        self.assertTrue(ok, message)
        self.assertEqual(1, listed.call_count)


class DiaryRestoreTests(SaveFixtureCase):
    PARTIES = (("aria",), ("aria", "bram", "cass", "dov"))

    def test_pending_rest_checkpoint_obeys_save_and_load_barriers(self):
        from threading import Event

        from core.ai import cumulative_summary
        from core.managers import after_move

        for pcs in self.PARTIES:
            for loading in (False, True):
                with self.subTest(pcs=len(pcs), loading=loading):
                    self.build(pcs)
                    self.journal("saved page")
                    if loading:
                        folder, _ = self.save()
                    history = [{"role": "user", "content": "[fixture turn]"},
                               {"role": "assistant", "content": "[fixture reply]"}]
                    tracker = {"partyMembers": list(pcs), "worldConditions": {"currentLocation": "Hall"}}
                    release = Event()
                    real_wait = after_move._wait_for_compute

                    def summarize(*args):
                        if not release.wait(5):
                            raise TimeoutError("fixture did not reach the barrier")
                        return "rest page"

                    def reach_barrier(jobs, deadline):
                        self.assertEqual(len(jobs), 1)
                        self.assertEqual(["saved page"], [p["summary"] for p in read_journal_pages()])
                        release.set()
                        real_wait(jobs, deadline)

                    with (
                        patch.object(cumulative_summary, "generate_enhanced_summary_from_messages",
                                     side_effect=summarize) as generate,
                        patch.object(cumulative_summary, "update_journal_with_summary",
                                     wraps=cumulative_summary.update_journal_with_summary) as apply,
                        patch.object(cumulative_summary, "status_updating_journal") as status,
                    ):
                        try:
                            self.assertEqual(
                                cumulative_summary.maybe_create_long_rest_journal_checkpoint(history, tracker),
                                "queued",
                            )
                            history[0]["content"] = "[late fixture turn]"
                            tracker["partyMembers"].clear()
                            with patch.object(after_move, "_wait_for_compute", side_effect=reach_barrier) as wait:
                                if loading:
                                    self.restore(folder)
                                else:
                                    folder, _ = self.save()
                            wait.assert_called_once()
                            after_move.apply_ready()
                            apply.assert_called_once()
                            location, messages, party = generate.call_args.args
                            self.assertEqual((location, messages[0]["content"], party["partyMembers"]),
                                             ("Hall", "[fixture turn]", list(pcs)))
                            expected = ["saved page"] if loading else ["saved page", "rest page"]
                            self.assertEqual(expected, [p["summary"] for p in read_journal_pages()])
                            saved = json.loads(_read(f"{BASE}/saved_games/{folder}/journal.json"))
                            self.assertEqual(expected, [entry["summary"] for entry in saved["entries"]])
                            status.assert_not_called()
                        finally:
                            release.set()
                            after_move.join(5)
                    shutil.rmtree("modules")

    def journal(self, *summaries):
        _write("journal.json", json.dumps({"entries": [{"summary": text} for text in summaries]}))

    def save_without_diary(self):
        """New saves omit the retired Diary without touching the owner's files."""
        _write(DIARY, "saved chronicle")
        _write(BOOKMARK, "{}")
        folder, _copied = self.save()
        save_path = f"{BASE}/saved_games/{folder}"
        self.assertFalse(os.path.exists(f"{save_path}/{DIARY}"))
        self.assertFalse(os.path.exists(f"{save_path}/{BOOKMARK}"))
        return folder

    def restore(self, folder):
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)

    def play_on(self):
        self.journal("saved beat", "NEWER beat")
        _write(DIARY, "NEWER chronicle")
        _write(BOOKMARK, '{"last_processed_index": 1}')

    def test_old_save_with_retired_diary_loads_without_touching_owners_files(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.build(pcs)
                self.journal("saved beat")
                _write(DIARY, "saved chronicle")
                _write(BOOKMARK, '{"last_processed_index": 0}')
                folder, _copied = self.save()
                # Simulate a historical package that carries both old artifacts.
                save_path = f"{BASE}/saved_games/{folder}"
                _write(f"{save_path}/{DIARY}", "saved chronicle")
                _write(f"{save_path}/{BOOKMARK}", '{"last_processed_index": 0}')
                self.play_on()

                self.restore(folder)

                self.assertEqual("NEWER chronicle", _read(DIARY))
                self.assertEqual('{"last_processed_index": 1}', _read(BOOKMARK))
                self.assertEqual(["saved beat"], [p["summary"] for p in read_journal_pages()])
                shutil.rmtree("modules")

    def test_load_without_retired_diary_keeps_owners_files_and_reads_restored_journal(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.build(pcs)
                self.journal("saved beat")
                folder = self.save_without_diary()
                save_path = f"{BASE}/saved_games/{folder}"
                before = _files_under(save_path)
                self.play_on()

                self.restore(folder)

                self.assertEqual("NEWER chronicle", _read(DIARY))
                self.assertEqual('{"last_processed_index": 1}', _read(BOOKMARK))
                self.assertEqual(before, _files_under(save_path))
                self.assertEqual(["saved beat"], [p["summary"] for p in read_journal_pages()])
                shutil.rmtree("modules")

    def test_load_without_retired_files_does_not_create_them(self):
        self.build()
        self.journal("saved beat")
        folder = self.save_without_diary()
        self.play_on()
        os.remove(DIARY)
        os.remove(BOOKMARK)

        self.restore(folder)
        self.assertFalse(os.path.exists(DIARY))
        self.assertFalse(os.path.exists(BOOKMARK))
        self.assertEqual(["saved beat"], [p["summary"] for p in read_journal_pages()])


class QuestRefreshSaveLoadTests(SaveFixtureCase):
    """Save and Load drain the background quest rewrite before they act."""

    def test_save_pressed_at_once_then_load_keeps_the_loaded_game(self):
        for pcs in DiaryRestoreTests.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.check_save_and_load(pcs)
                shutil.rmtree("modules")

    def check_save_and_load(self, pcs):
        self.build(pcs)
        plot = f"{BASE}/module_plot.json"
        _write(plot, json.dumps({"plotPoints": [{"id": "P1"}]}))
        _write(QUESTS, '{"quests": {}}')
        manager = save_game_manager.SaveGameManager()
        ok, message = manager.create_save_game("before quest")
        self.assertTrue(ok, message)
        old_folder = Path(manager.last_save_path).name
        destination = Path(manager.get_save_directory(), "quest_save")
        destination.mkdir(exist_ok=True)
        release = Event()

        def model(*, task, messages, **kwargs):
            status = "completed" if "completed" in messages[-1]["content"] else "in progress"
            if task == "plot_update":
                return json.dumps({"P1": {"status": status}})
            self.assertTrue(after_move.in_job())
            self.assertTrue(release.wait(5), "formatting blocked the plot update")
            return json.dumps({"P1": status})

        def published():
            return json.loads(_read(QUESTS))["quests"]

        @after_move.gameplay
        def run_game():
            def held_departure():
                self.fail("quest refresh took the held departure")

            after_move.defer(lambda: None, prepare=held_departure, room=(MODULE, "A1", "L1"))
            for status in ("in progress", "completed"):
                plot_update.update_plot("P1", status, "", "module_plot.json")
            self.assertTrue(after_move.deferred())
            self.assertEqual(published(), {})
            after_move.flush()
            self.assertFalse(after_move.has_work())
            release.set()
            with patch.object(manager, "_create_save_directory", return_value=str(destination)):
                ok, message = manager.create_save_game("after quest")
            self.assertTrue(ok, message)
            self.assertEqual(published()["P1"]["playerDescription"], "completed")
            saved = json.loads((destination / plot).read_text(encoding="utf-8"))
            self.assertEqual(saved["plotPoints"][0]["status"], "completed")

            release.clear()
            plot_update.update_plot("P1", "completed", "", "module_plot.json")
            release.set()
            with patch.object(manager, "_save_current_game_first", return_value=None):
                ok, message = manager.restore_save_game_global(MODULE, old_folder)
            self.assertTrue(ok, message)
            loaded = _read(plot), _read(QUESTS)
            after_move.apply_ready()
            self.assertEqual((_read(plot), _read(QUESTS)), loaded)
            self.assertEqual(json.loads(loaded[0]), {"plotPoints": [{"id": "P1"}]})

        with (
            patch.object(plot_update, "load_schema", return_value={}),
            patch.object(llm, "call", side_effect=model),
            patch.object(after_move, "model_slot", wraps=after_move.model_slot) as slot,
        ):
            try:
                run_game()
            finally:
                release.set()
                after_move.join(5)
        self.assertEqual(slot.call_count, 3)
        self.assertFalse(after_move.take_reload())


class LoadWithoutMemoryPackageTests(SaveFixtureCase):
    """Loading an old save empties memory, so the player must be able to get back."""

    PARTIES = DiaryRestoreTests.PARTIES
    DB = "data/memory.db"
    CONVERSATION = "modules/conversation_history/conversation_history.json"
    COMBAT = "modules/conversation_history/combat_conversation_history.json"
    HISTORIES = ("journal.json", CONVERSATION, COMBAT)

    def setUp(self):
        super().setUp()
        parity = patch.object(save_game_manager, "MEMORY_PARITY_ENABLED", True)
        parity.start()
        self.addCleanup(parity.stop)
        model = patch.object(llm, "call", side_effect=AssertionError("unexpected model call"))
        self.model_call = model.start()
        self.addCleanup(model.stop)

    def histories(self, tag):
        _write("journal.json", json.dumps({"entries": [{"summary": f"{tag} journal"}]}))
        _write(self.CONVERSATION, json.dumps([{"role": "user", "content": f"{tag} talk"}]))
        _write(self.COMBAT, json.dumps([{"role": "user", "content": f"{tag} fight"}]))

    def remembered(self):
        conn = sqlite3.connect(self.DB)
        try:
            return {row[0] for row in conn.execute("SELECT content FROM journal_entries")}
        finally:
            conn.close()

    def old_save(self, pcs, lacks=()):
        """A save with no memory package, then play that goes on past it."""
        shutil.rmtree("modules", ignore_errors=True)
        shutil.rmtree("data", ignore_errors=True)
        self.build(pcs)
        self.histories("saved")
        # This fixture represents a save made before history sync and memory export.
        with patch.object(save_game_manager, "MEMORY_PARITY_ENABLED", False), \
                patch.object(memory_ingest, "sync_memory_from_histories"):
            folder, _copied = self.save()
        for path in lacks:
            os.remove(f"{BASE}/saved_games/{folder}/{path}")
        self.histories("NEWER")
        self.assertTrue(init_memory_db(self.DB))
        self.assertEqual("success", backfill_memory_db_from_histories(db_path=self.DB)["status"])
        return folder

    def load(self, folder):
        return save_game_manager.SaveGameManager().restore_save_game_global(MODULE, folder)

    def listed(self):
        return {s["save_folder"]: s for s in save_game_manager.SaveGameManager().list_save_games_global()}

    def test_current_game_is_saved_first_and_can_be_loaded_again(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                folder = self.old_save(pcs)
                before = self.remembered()
                self.assertEqual({"NEWER journal", "NEWER talk", "NEWER fight"}, before)

                ok, message = self.load(folder)
                self.assertTrue(ok, message)

                self.assertEqual({"saved journal", "saved talk", "saved fight"}, self.remembered())
                saves = self.listed()
                added = [s for name, s in saves.items() if name != folder]
                self.assertEqual([f"Before loading {folder}"], [s["description"] for s in added])
                self.assertTrue(added[0]["memory_package_present"])

                ok, message = self.load(added[0]["save_folder"])
                self.assertTrue(ok, message)
                self.assertEqual(before, self.remembered())
                self.assertEqual(set(saves), set(self.listed()))
        self.model_call.assert_not_called()

    def test_histories_the_save_lacks_do_not_keep_newer_play(self):
        folder = self.old_save(("aria",), lacks=self.HISTORIES)

        ok, message = self.load(folder)

        self.assertTrue(ok, message)
        self.assertEqual(set(), self.remembered())
        for path in self.HISTORIES:
            self.assertFalse(os.path.exists(path), path)

    def test_load_by_folder_name_alone_also_saves_first(self):
        folder = self.old_save(("aria",))

        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)

        self.assertTrue(ok, message)
        self.assertEqual(2, len(self.listed()))

    def test_archive_list_says_which_archive_lacks_memory(self):
        self.build()
        manager = save_game_manager.SaveGameManager()
        for name, extra in (("old", []), ("new", ["save_1/memory_db_package/manifest.json"])):
            os.makedirs("archive_exports", exist_ok=True)
            with zipfile.ZipFile(f"archive_exports/{name}.zip", "w") as archive:
                for entry in ["save_1/save_metadata.json", *extra]:
                    archive.writestr(entry, "{}")

        listed = {a["zip_name"]: a for a in manager.list_archive_exports()}

        self.assertFalse(listed["old.zip"]["memory_package_present"])
        self.assertTrue(listed["new.zip"]["memory_package_present"])
        self.assertEqual("save_1", listed["old.zip"]["save_folder"])

    def test_a_save_with_memory_gets_no_extra_save(self):
        self.build()
        self.histories("saved")
        self.assertTrue(init_memory_db(self.DB))
        folder, _copied = self.save()

        ok, message = self.load(folder)

        self.assertTrue(ok, message)
        self.assertEqual([folder], list(self.listed()))

    def assert_not_loaded(self, folder):
        before = self.remembered()
        on_disk = sorted(os.listdir(f"{BASE}/saved_games"))
        ok, message = self.load(folder)
        self.assertFalse(ok, message)
        self.assertIn("Nothing was loaded", message)
        self.assertIn("NEWER", _read("journal.json"))
        self.assertEqual(before, self.remembered())
        self.assertEqual([folder], list(self.listed()))
        self.assertEqual(on_disk, sorted(os.listdir(f"{BASE}/saved_games")))

    def test_nothing_is_loaded_when_the_first_save_fails(self):
        folder = self.old_save(("aria",))
        with patch.object(save_game_manager, "export_memory_db_package",
                          return_value={"status": "error", "message": "disk full"}):
            self.assert_not_loaded(folder)

    def test_nothing_is_loaded_when_the_first_save_is_incomplete(self):
        folder = self.old_save(("aria",))
        real_copy = shutil.copy2

        def copy(source, dest):
            if source == "journal.json":
                raise OSError("disk full")
            return real_copy(source, dest)

        with patch.object(save_game_manager.shutil, "copy2", side_effect=copy):
            self.assert_not_loaded(folder)


class SceneFollowerSaveTests(SaveFixtureCase):
    """TABLETOP MODE: the scene follower store travels with every save and reset."""

    PARTIES = DiaryRestoreTests.PARTIES
    STORE = FOLLOWER_STORE
    NOBODY = {"followers": []}
    CAPTIVE = {
        "followers": [{
            "entity_id": "gorn",
            "display_name": "Gorn",
            "current_location": "cellar",
            "since_turn": 3,
            "disposition": "captive",
            "lifecycle_state": "captive",
            "visible_in_strip": True,
        }]
    }

    def fresh(self, pcs):
        """Empty the temporary campaign (the cwd), then build a party of pcs."""
        for name in os.listdir("."):
            if os.path.isdir(name):
                shutil.rmtree(name)
            else:
                os.remove(name)
        self.build(pcs)

    def store(self, data):
        _write(self.STORE, json.dumps(data))

    def stored(self):
        return json.loads(_read(self.STORE))

    def saved_store(self, folder):
        return json.loads(_read(f"{BASE}/saved_games/{folder}/{self.STORE}"))

    def restore(self, folder):
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)

    def test_captive_taken_after_save_is_gone_after_load(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                folder, _copied = self.save()
                self.store(self.CAPTIVE)

                self.restore(folder)

                self.assertEqual(self.NOBODY, self.stored())

    def test_captive_freed_after_save_is_back_after_load(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                self.store(self.CAPTIVE)
                folder, _copied = self.save()
                self.store(self.NOBODY)

                self.restore(folder)

                self.assertEqual(self.CAPTIVE, self.stored())

    def test_save_with_no_followers_writes_an_empty_store(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                self.assertFalse(os.path.exists(self.STORE))

                folder, copied = self.save()

                self.assertIn(self.STORE, copied)
                self.assertEqual(self.NOBODY, self.saved_store(folder))
                self.assertEqual(self.NOBODY, self.stored())

    def test_save_keeps_an_existing_store_as_it_is(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                _write(self.STORE, "not json")

                folder, _copied = self.save()

                self.assertEqual("not json", _read(f"{BASE}/saved_games/{folder}/{self.STORE}"))
                self.assertEqual("not json", _read(self.STORE))

    def test_save_fails_when_the_empty_store_cannot_be_written(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                with patch.object(save_game_manager, "save_followers", return_value=False):
                    ok, message = save_game_manager.SaveGameManager().create_save_game("test")
                self.assertFalse(ok)
                self.assertIn("scene follower store", message)

    def test_old_save_without_the_store_leaves_the_running_store_alone(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                folder, _copied = self.save()
                os.remove(f"{BASE}/saved_games/{folder}/{self.STORE}")
                self.store(self.CAPTIVE)

                with patch.object(save_game_manager, "info") as logged:
                    self.restore(folder)

                self.assertEqual(self.CAPTIVE, self.stored())
                self.assertTrue(any(
                    "Save has no scene follower store" in str(call.args[0])
                    for call in logged.call_args_list
                ))

    def test_reset_clears_the_store(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.fresh(pcs)
                self.store(self.CAPTIVE)

                with patch.object(reset_campaign, "create_backup"), \
                        patch.object(reset_campaign, "discover_modules", return_value=[]), \
                        patch.object(reset_campaign, "reset_global_state"), \
                        patch.object(reset_campaign, "clear_all_files"):
                    reset_campaign.perform_reset_logic()

                self.assertFalse(os.path.exists(self.STORE))


if __name__ == "__main__":
    unittest.main()
