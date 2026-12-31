# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: Loading a save overlays, rather than erases, module files."""

import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.test_save_file_selection_and_diary import BASE, SaveFixtureCase, _files_under, _read, _write
from updates import save_game_manager

MONSTER = f"{BASE}/monsters/rat.json"
OTHER_MONSTER = f"{BASE}/monsters/wolf.json"
AREA = f"{BASE}/areas/a1.json"
SAVED = {MONSTER: '{"hp": 2}', OTHER_MONSTER: '{"hp": 4}', AREA: '{"version": 1}'}
INSTALLED = {MONSTER: '{"hp": 8}', OTHER_MONSTER: '{"hp": 12}', AREA: '{"version": 2}'}


class LoadKeepsModuleFilesTests(SaveFixtureCase):
    PCS = ("aria",)

    def _save_then_install(self) -> tuple[str, Path]:
        self.build(pcs=self.PCS)
        for path, text in SAVED.items():
            _write(path, text)
        folder, files = self.save()
        self.assertLessEqual(SAVED.keys(), files)
        for path, text in INSTALLED.items():
            _write(path, text)
        return folder, Path(BASE, "saved_games", folder)

    def _load(self, folder: str) -> str:
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)
        return message

    def _assert_files(self, expected: dict[str, str]) -> None:
        for path, text in expected.items():
            self.assertEqual(Path(path).read_text(encoding="utf-8"), text, path)
        self.assertEqual(_files_under(f"{BASE}/monsters"), {"rat.json", "wolf.json"})
        self.assertEqual(_files_under(f"{BASE}/areas"), {"a1.json", "a1_BU.json", "notes.md"})

    def test_old_save_leaves_installed_areas_and_monsters(self) -> None:
        folder, snapshot = self._save_then_install()
        for directory in ("areas", "monsters"):
            shutil.rmtree(snapshot / BASE / directory)
        stale_state = ("characters/stale.json", f"{BASE}/encounters/stale.json")
        for path in stale_state:
            _write(path, "{}")

        self._load(folder)

        self._assert_files(INSTALLED)
        for path in stale_state:
            self.assertFalse(Path(path).exists(), path)

    def test_new_save_restores_saved_areas_and_monsters(self) -> None:
        folder, _ = self._save_then_install()

        self._load(folder)

        self._assert_files(SAVED)

    def test_partial_save_updates_only_the_monster_it_has(self) -> None:
        folder, snapshot = self._save_then_install()
        (snapshot / OTHER_MONSTER).unlink()

        self._load(folder)

        self._assert_files({**SAVED, OTHER_MONSTER: INSTALLED[OTHER_MONSTER]})

    def test_partial_copy_does_not_damage_or_remove_monsters(self) -> None:
        folder, snapshot = self._save_then_install()
        (snapshot / OTHER_MONSTER).unlink()
        copy2 = shutil.copy2
        interrupted = []

        def fail_copy(source: str, dest: str, **kwargs) -> str:
            if Path(source) == snapshot / MONSTER:
                interrupted.append(Path(dest))
                Path(dest).write_text("{", encoding="utf-8")
                raise OSError("interrupted monster copy")
            return copy2(source, dest, **kwargs)

        with patch.object(save_game_manager.shutil, "copy2", side_effect=fail_copy):
            message = self._load(folder)

        self.assertIn("Failed to restore 1 files", message)
        self.assertEqual(len(interrupted), 1)
        self.assertNotEqual(interrupted[0].suffix, ".json")
        self._assert_files({**INSTALLED, AREA: SAVED[AREA]})


OTHER = "modules/Other_Mod"
PLOT = f"{OTHER}/module_plot.json"
ROOMS = f"{OTHER}/areas/b1.json"
QUEST_LIST = f"{OTHER}/player_quests_Other_Mod.json"
# What a visit never changes: neither copied into a save nor touched by a load.
UNTOUCHED = tuple(f"{OTHER}/{name}" for name in (
    "module_plot_BU.json", "areas/b1_BU.json", "module_context.json", "map_b1.json",
    "monsters/bat.json", "media/hall.jpg", "saved_games/save_old/module_plot.json",
))


class LoadUndoesOtherAdventureTests(SaveFixtureCase):
    PCS = ("aria",)

    def _save(self, quests: str | None = None) -> tuple[str, Path]:
        self.build(pcs=self.PCS)
        for path in (PLOT, ROOMS, *UNTOUCHED):
            _write(path, "saved")
        if quests:
            _write(QUEST_LIST, quests)
        folder, files = self.save()
        self.assertLessEqual({PLOT, ROOMS}, files)
        self.assertFalse(files & set(UNTOUCHED))
        return folder, Path(BASE, "saved_games", folder)

    def _play_and_load(self, folder: str) -> str:
        for path in (PLOT, ROOMS, QUEST_LIST, *UNTOUCHED):
            _write(path, "played")
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)
        for path in UNTOUCHED:
            self.assertEqual(_read(path), "played", path)
        return message

    def _assert_backed_up(self) -> None:
        kept = list(Path("modules/backups").glob(f"restore_backup_*/{QUEST_LIST}"))
        self.assertEqual([path.read_text(encoding="utf-8") for path in kept], ["played"])

    def test_load_undoes_play_and_removes_a_later_quest_list(self) -> None:
        folder, _ = self._save()

        self._play_and_load(folder)

        self.assertEqual((_read(PLOT), _read(ROOMS)), ("saved", "saved"))
        self.assertFalse(Path(QUEST_LIST).exists())
        self._assert_backed_up()

    def test_load_restores_a_quest_list_the_save_has(self) -> None:
        folder, _ = self._save(quests="saved")

        self._play_and_load(folder)

        self.assertEqual(_read(QUEST_LIST), "saved")
        self._assert_backed_up()

    def test_older_save_leaves_the_other_adventure_alone(self) -> None:
        folder, snapshot = self._save()
        shutil.rmtree(snapshot / OTHER)
        metadata_path = snapshot / "save_metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        del metadata["module_states"]
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        self._play_and_load(folder)

        self.assertEqual({_read(PLOT), _read(ROOMS), _read(QUEST_LIST)}, {"played"})


class LoadUndoesOtherAdventureFourPCTests(LoadUndoesOtherAdventureTests):
    PCS = ("aria", "bram", "cass", "dov")


class LoadKeepsModuleFilesFourPCTests(LoadKeepsModuleFilesTests):
    PCS = ("aria", "bram", "cass", "dov")


if __name__ == "__main__":
    unittest.main()
