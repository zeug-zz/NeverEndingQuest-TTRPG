# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Which files a save copies, and which Diary a loaded game shows."""

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core.memory import players_diary
from updates import save_game_manager

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The last commit whose save walked the whole tree.
OLD_COMMIT = "cc122115"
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
        self.parity_off(save_game_manager)

    def parity_off(self, module):
        for name in ("MEMORY_PARITY_ENABLED", "SESSION_DIARY_ENABLED"):
            patcher = patch.object(module, name, False)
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

    def save(self, module=save_game_manager, mode="essential"):
        manager = module.SaveGameManager()
        ok, message = manager.create_save_game("test", mode)
        self.assertTrue(ok, message)
        folder = manager.list_save_games()[0]["save_folder"]
        return folder, _files_under(f"{manager.get_save_directory()}/{folder}")

    def old_code(self):
        shown = subprocess.run(
            ["git", "show", f"{OLD_COMMIT}:updates/save_game_manager.py"],
            cwd=REPO_ROOT, capture_output=True, timeout=30, check=False,
        )
        if shown.returncode != 0:
            self.skipTest(f"{OLD_COMMIT} is not in this clone")
        holder = tempfile.mkdtemp(prefix="save_old_code_")
        self.addCleanup(shutil.rmtree, holder, ignore_errors=True)
        path = os.path.join(holder, "old_save_game_manager.py")
        with open(path, "wb") as handle:
            handle.write(shown.stdout)
        spec = importlib.util.spec_from_file_location("old_save_game_manager", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.parity_off(module)
        return module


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

    def test_same_list_as_before_except_strays_and_diary(self):
        old = self.old_code()
        self.build()
        _write(DIARY, "chronicle")
        _write(BOOKMARK, "{}")
        for mode in ("essential", "full"):
            with self.subTest(mode=mode):
                folder, before = self.save(old, mode)
                shutil.rmtree(f"{BASE}/saved_games/{folder}")
                folder, after = self.save(mode=mode)
                shutil.rmtree(f"{BASE}/saved_games/{folder}")
                self.assertEqual(STRAY_PORTRAITS, before - after)
                self.assertEqual({DIARY, BOOKMARK}, after - before)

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
        old = self.old_code()
        for pcs in self.PARTIES:
            with self.subTest(pcs=len(pcs)):
                self.build(pcs)
                self.journal("saved beat")
                _write(DIARY, "saved chronicle")
                folder, copied = self.save(old)
                self.assertNotIn(DIARY, copied)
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
        folder, _copied = self.save()
        self.play_on()

        self.restore(folder)
        shown, _model = self.open_diary({"status": "error", "message": "no provider"})

        # Empty markdown makes the Diary tab list the confirmed entries.
        self.assertEqual("", shown["markdown"])


if __name__ == "__main__":
    unittest.main()
