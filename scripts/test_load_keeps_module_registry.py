# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Loading an old save must not make installed modules look new again."""

import json
import unittest

from core.generators.module_stitcher import ModuleStitcher
from scripts.test_save_file_selection_and_diary import SaveFixtureCase, _write
from updates import save_game_manager

REGISTRY = "modules/world_registry.json"
INSTALLED = ("Test_Mod", "Later_Mod")


def _registry(*names):
    return {"modules": {name: {"moduleName": name} for name in names}, "areas": {}}


def _install(name):
    _write(
        f"modules/{name}/areas/a1.json",
        json.dumps({"areaId": f"{name}_A", "areaName": name, "locations": []}),
    )


class LoadKeepsModuleRegistryTests(SaveFixtureCase):
    def old_save(self, registry_at_save):
        self.build()
        _install("Test_Mod")
        _write(REGISTRY, json.dumps(registry_at_save))
        folder, files = self.save()
        self.assertIn(REGISTRY, files)
        return folder

    def load(self, folder):
        ok, message = save_game_manager.SaveGameManager().restore_save_game(folder)
        self.assertTrue(ok, message)

    def new_modules(self):
        return ModuleStitcher().detect_new_modules()

    def test_installed_modules_stay_known_and_a_new_one_is_still_detected(self):
        folder = self.old_save(_registry("Test_Mod"))
        _install("Later_Mod")
        _write(REGISTRY, json.dumps(_registry(*INSTALLED)))
        _install("Unknown_Mod")

        self.load(folder)

        self.assertEqual(self.new_modules(), ["Unknown_Mod"])

    def test_saved_registry_is_used_when_this_machine_has_none(self):
        folder = self.old_save(_registry("Test_Mod"))
        _write(REGISTRY, json.dumps(_registry()))

        self.load(folder)

        self.assertEqual(self.new_modules(), [])


if __name__ == "__main__":
    unittest.main()
