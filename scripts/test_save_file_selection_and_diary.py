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
from unittest.mock import patch

from core.memory import players_diary, session_diary
from core.memory.memory_db import init_memory_db
from core.memory.memory_ingest import backfill_memory_db_from_histories
from updates import save_game_manager

MODULE = "Test_Mod"
BASE = f"modules/{MODULE}"
DIARY = players_diary.PLAYERS_DIARY_PATH
BOOKMARK = players_diary.PLAYERS_DIARY_BOOKMARK_PATH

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
        self.root = tempfile.mkdtemp(prefix="save_select_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.chdir(self.root)
        self.addCleanup(os.chdir, self.old_cwd)
        for name in ("MEMORY_PARITY_ENABLED", "SESSION_DIARY_ENABLED"):
            patcher = patch.object(save_game_manager, name, False)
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
        expected = SAVED_ESSENTIAL | {DIARY, BOOKMARK}
        for mode, wanted in (("essential", expected), ("full", expected | SAVED_FULL_ONLY)):
            with self.subTest(mode=mode):
                folder, copied = self.save(mode=mode)
                self.assertEqual(wanted, copied)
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

    def journal(self, *summaries):
        _write("journal.json", json.dumps({"entries": [{"summary": text} for text in summaries]}))

    def save_without_diary(self):
        """A save as made before saves held the Diary."""
        _write(DIARY, "saved chronicle")
        _write(BOOKMARK, "{}")
        folder, _copied = self.save()
        save_path = f"{BASE}/saved_games/{folder}"
        os.remove(f"{save_path}/{DIARY}")
        os.remove(f"{save_path}/{BOOKMARK}")
        return folder

    def restore(self, folder):
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)

    def open_diary(self, generation):
        with patch.object(players_diary, "_generate_markdown_from_prompt", return_value=generation) as model:
            shown = players_diary.get_or_update_players_diary(
                journal_path=os.path.abspath("journal.json"),
                diary_path=os.path.abspath(DIARY),
                bookmark_path=os.path.abspath(BOOKMARK),
            )
        return shown, model

    def play_on(self):
        self.journal("saved beat", "NEWER beat")
        _write(DIARY, "NEWER chronicle")
        _write(BOOKMARK, '{"last_processed_index": 1}')

    def assert_newer_diary_backed_up(self):
        backups = os.listdir("modules/backups")
        backups = [name for name in backups if os.path.exists(f"modules/backups/{name}/{DIARY}")]
        self.assertEqual(1, len(backups))
        self.assertEqual("NEWER chronicle", _read(f"modules/backups/{backups[0]}/{DIARY}"))
        self.assertTrue(os.path.exists(f"modules/backups/{backups[0]}/{BOOKMARK}"))

    def test_load_brings_back_that_games_diary(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.build(pcs)
                self.journal("saved beat")
                _write(DIARY, "saved chronicle")
                _write(BOOKMARK, '{"last_processed_index": 0}')
                folder, _copied = self.save()
                self.play_on()

                self.restore(folder)

                self.assertEqual("saved chronicle", _read(DIARY))
                self.assert_newer_diary_backed_up()
                shown, model = self.open_diary({"status": "error"})
                self.assertEqual("saved chronicle", shown["markdown"])
                model.assert_not_called()
                shutil.rmtree("modules")

    def test_old_save_rebuilds_from_the_loaded_journal(self):
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.build(pcs)
                self.journal("saved beat")
                folder = self.save_without_diary()
                save_path = f"{BASE}/saved_games/{folder}"
                before = _files_under(save_path)
                self.play_on()

                self.restore(folder)

                self.assertFalse(os.path.exists(DIARY))
                self.assertFalse(os.path.exists(BOOKMARK))
                self.assertEqual(before, _files_under(save_path))
                self.assert_newer_diary_backed_up()
                shown, model = self.open_diary({"status": "success", "markdown": "rebuilt"})
                self.assertEqual("rebuilt", shown["markdown"].strip())
                self.assertIn("saved beat", model.call_args.args[0])
                self.assertNotIn("NEWER", model.call_args.args[0])
                shutil.rmtree("modules")

    def test_old_save_without_a_model_leaves_the_saved_entries_view(self):
        self.build()
        self.journal("saved beat")
        folder = self.save_without_diary()
        self.play_on()

        self.restore(folder)
        shown, _model = self.open_diary({"status": "error", "message": "no provider"})

        # Empty markdown makes the Diary tab list the confirmed entries.
        self.assertEqual("", shown["markdown"])


class LoadWithoutMemoryPackageTests(SaveFixtureCase):
    """Loading an old save empties memory, so the player must be able to get back."""

    PARTIES = DiaryRestoreTests.PARTIES
    DB = "data/memory.db"
    CONVERSATION = "modules/conversation_history/conversation_history.json"
    COMBAT = "modules/conversation_history/combat_conversation_history.json"
    HISTORIES = ("journal.json", CONVERSATION, COMBAT)

    def setUp(self):
        super().setUp()
        for name in ("MEMORY_PARITY_ENABLED", "SESSION_DIARY_ENABLED"):
            patcher = patch.object(save_game_manager, name, True)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, name in ((session_diary.llm, "call"), (players_diary, "_generate_markdown_from_prompt")):
            patcher = patch.object(target, name, return_value="from a model")
            self.addCleanup(patcher.stop)
            setattr(self, "model_" + name.strip("_"), patcher.start())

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
        with patch.object(save_game_manager, "MEMORY_PARITY_ENABLED", False), \
                patch.object(save_game_manager, "SESSION_DIARY_ENABLED", False):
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
        self.model_generate_markdown_from_prompt.assert_not_called()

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


if __name__ == "__main__":
    unittest.main()
