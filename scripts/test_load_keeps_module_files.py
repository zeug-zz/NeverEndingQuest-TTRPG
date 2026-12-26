# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""TABLETOP MODE: Loading a save overlays, rather than erases, module files."""

import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.test_save_file_selection_and_diary import BASE, SaveFixtureCase, _files_under, _write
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


class LoadKeepsModuleFilesFourPCTests(LoadKeepsModuleFilesTests):
    PCS = ("aria", "bram", "cass", "dov")


if __name__ == "__main__":
    unittest.main()
