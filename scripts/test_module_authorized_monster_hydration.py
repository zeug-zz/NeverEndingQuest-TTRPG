#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Regression tests for module-authorized monster hydration."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from utils.module_monster_authority import (
    authorize_module_monster,
    build_module_monster_authority,
    materialize_authorized_monster_file,
    resolve_authorized_monster_reference,
    role_block_for_person,
)


class TestModuleMonsterAuthority(unittest.TestCase):
    def test_night_cultist_is_authorized_from_authored_module_content(self):
        result = authorize_module_monster("Night_of_the_Restless_Dead", "Cultist")
        self.assertTrue(result["authorized"])
        self.assertEqual(result["slug"], "cultist")
        self.assertTrue(result["sources"])

    def test_night_cult_fanatic_is_not_authorized(self):
        result = authorize_module_monster("Night_of_the_Restless_Dead", "Cult Fanatic")
        self.assertFalse(result["authorized"])
        self.assertEqual(result["slug"], "cult_fanatic")

    def test_an_ordinary_person_can_brawl_in_any_module(self):
        with patch("utils.module_monster_authority.subprocess.run") as mock_run:
            result = materialize_authorized_monster_file(
                "Keep_of_Doom", "Commoner", "core/generators/monster_builder.py",
                allow_generation=False, dry_run=True,
            )
        self.assertTrue(result["ok"], result)
        self.assertEqual("commoner", result["canonical_slug"])
        mock_run.assert_not_called()
        self.assertFalse(authorize_module_monster("Keep_of_Doom", "Drunk")["authorized"])

    def test_unauthorized_monster_fails_closed_without_hydration(self):
        with (
            patch(
                "utils.module_monster_authority.find_reusable_monster_path"
            ) as mock_reuse,
            patch("utils.module_monster_authority.subprocess.run") as mock_run,
        ):
            result = materialize_authorized_monster_file(
                "Night_of_the_Restless_Dead",
                "Cult Fanatic",
                "core/generators/monster_builder.py",
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_class"], "unauthorized_monster_reference")
        mock_reuse.assert_not_called()
        mock_run.assert_not_called()

    def test_authorized_missing_monster_attempts_builder_hydration(self):
        builder_calls = []

        def _record_builder(args, capture_output, text):
            builder_calls.append(args)
            return SimpleNamespace(returncode=1, stdout="", stderr="builder failed")

        def _exists_side_effect(path):
            path_str = str(path)
            if path_str.endswith("monsters/cultist.json"):
                return False
            return True

        with (
            patch(
                "utils.module_monster_authority.find_reusable_monster_path",
                return_value=None,
            ),
            patch(
                "utils.module_monster_authority.os.path.exists",
                side_effect=_exists_side_effect,
            ),
            patch(
                "utils.module_monster_authority.subprocess.run",
                side_effect=_record_builder,
            ),
        ):
            result = materialize_authorized_monster_file(
                "Night_of_the_Restless_Dead",
                "Cultist",
                "core/generators/monster_builder.py",
                compendium_lookup={},
                allow_generation=True,
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_class"], "authorized_monster_hydration_failed")
        self.assertEqual(builder_calls[0][0], sys.executable)
        self.assertIn("--module", builder_calls[0])
        self.assertIn("Night_of_the_Restless_Dead", builder_calls[0])

    def test_flavored_cultist_leader_resolves_to_cultist_for_hydration(self):
        builder_calls = []
        authority = {
            "cultist": {
                "sources": [{"type": "authored_area_content", "name": "Cultist"}]
            },
        }

        def _record_builder(args, capture_output, text):
            builder_calls.append(args)
            return SimpleNamespace(returncode=1, stdout="", stderr="builder failed")

        def _exists_side_effect(path):
            path_str = str(path)
            if path_str.endswith("monsters/cultist.json"):
                return False
            return True

        with (
            patch(
                "utils.module_monster_authority.build_module_monster_authority",
                return_value=authority,
            ),
            patch(
                "utils.module_monster_authority.find_reusable_monster_path",
                return_value=None,
            ),
            patch(
                "utils.module_monster_authority.os.path.exists",
                side_effect=_exists_side_effect,
            ),
            patch(
                "utils.module_monster_authority.subprocess.run",
                side_effect=_record_builder,
            ),
        ):
            result = materialize_authorized_monster_file(
                "Night_of_the_Restless_Dead",
                "Cultist Leader",
                "core/generators/monster_builder.py",
                compendium_lookup={},
                allow_generation=True,
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_class"], "authorized_monster_hydration_failed")
        self.assertEqual(result.get("canonical_slug"), "cultist")
        self.assertEqual(builder_calls[0][2], "Cultist")

    def test_authorized_hydration_passes_authored_context_file(self):
        captured_context = {}

        def _exists_side_effect(path):
            path_str = str(path)
            if path_str.endswith("monsters/cultist.json"):
                return False
            return True

        def _record_builder(args, capture_output, text):
            self.assertIn("--context-file", args)
            context_index = args.index("--context-file") + 1
            context_path = args[context_index]
            self.assertTrue(os.path.exists(context_path))
            with open(context_path, "r", encoding="utf-8") as handle:
                captured_context.update(json.load(handle))
            return SimpleNamespace(returncode=1, stdout="", stderr="builder failed")

        with (
            patch(
                "utils.module_monster_authority.find_reusable_monster_path",
                return_value=None,
            ),
            patch(
                "utils.module_monster_authority.os.path.exists",
                side_effect=_exists_side_effect,
            ),
            patch(
                "utils.module_monster_authority.subprocess.run",
                side_effect=_record_builder,
            ),
        ):
            result = materialize_authorized_monster_file(
                "Night_of_the_Restless_Dead",
                "Cultist",
                "core/generators/monster_builder.py",
                compendium_lookup={},
                allow_generation=True,
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_class"], "authorized_monster_hydration_failed")
        self.assertEqual(captured_context.get("module"), "Night_of_the_Restless_Dead")
        self.assertIn("requested_name", captured_context)
        self.assertIn("monster_name", captured_context)
        self.assertIn("monster_slug", captured_context)

    def test_structured_monster_not_filtered_by_npc_overlap(self):
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp_dir:
            module_dir = Path(temp_dir) / "Overlap_Module"
            areas_dir = module_dir / "areas"
            areas_dir.mkdir(parents=True, exist_ok=True)

            (module_dir / "module_context.json").write_text(
                json.dumps(
                    {
                        "npcs": {
                            "echoes_of_the_party": {
                                "name": "Echoes of the Party"
                            }
                        }
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            (areas_dir / "TMS001.json").write_text(
                json.dumps(
                    {
                        "areaId": "TMS001",
                        "locations": [
                            {
                                "locationId": "G04",
                                "monsters": [
                                    {
                                        "name": "Echoes of the Party",
                                        "type": "Aberration",
                                    }
                                ],
                            }
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            with patch(
                "utils.module_monster_authority.ModulePathManager"
            ) as mock_manager:
                manager_instance = mock_manager.return_value
                manager_instance.module_dir = str(module_dir)
                manager_instance.get_area_ids.return_value = ["TMS001"]
                manager_instance.get_area_path.side_effect = lambda area_id: str(
                    areas_dir / f"{area_id}.json"
                )

                authority = build_module_monster_authority("Overlap_Module")

            self.assertIn("echoes_of_the_party", authority)
            sources = authority["echoes_of_the_party"].get("sources") or []
            self.assertTrue(
                any(source.get("type") == "authored_structured_monster" for source in sources)
            )

    def test_schema_complete_existing_file_remains_authoritative(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = os.path.join(tmpdir, "cultist.json")
            with open(target_path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "name": "Cultist",
                        "size": "Medium",
                        "alignment": "lawful evil",
                        "armorClass": 12,
                    },
                    handle,
                )

            resolved_reference = {
                "authorized": True,
                "canonical_slug": "cultist",
                "canonical_name": "Cultist",
                "requested_slug": "cultist",
                "resolution_mode": "exact",
                "sources": [{"type": "authored_area_content", "name": "Cultist"}],
            }

            with (
                patch(
                    "utils.module_monster_authority.ModulePathManager"
                ) as mock_manager,
                patch(
                    "utils.module_monster_authority.resolve_authorized_monster_reference",
                    return_value=resolved_reference,
                ),
                patch(
                    "utils.module_monster_authority.find_reusable_monster_path",
                    return_value=None,
                ),
            ):
                manager_instance = mock_manager.return_value
                manager_instance.get_monster_path.return_value = target_path

                result = materialize_authorized_monster_file(
                    "Night_of_the_Restless_Dead",
                    "Cultist",
                    "core/generators/monster_builder.py",
                    compendium_lookup={},
                    allow_generation=False,
                )

        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("source"), "existing")

    def test_schema_incomplete_existing_file_fails_closed_without_generation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = os.path.join(tmpdir, "restless_spirit.json")
            with open(target_path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "name": "Restless Spirit",
                        "type": "undead",
                        "description": "A spectral remnant.",
                    },
                    handle,
                )

            resolved_reference = {
                "authorized": True,
                "canonical_slug": "restless_spirit",
                "canonical_name": "Restless Spirit",
                "requested_slug": "restless_spirit",
                "resolution_mode": "exact",
                "sources": [{"type": "authored_area_content", "name": "Restless Spirit"}],
            }

            with (
                patch(
                    "utils.module_monster_authority.ModulePathManager"
                ) as mock_manager,
                patch(
                    "utils.module_monster_authority.resolve_authorized_monster_reference",
                    return_value=resolved_reference,
                ),
                patch(
                    "utils.module_monster_authority.find_reusable_monster_path",
                    return_value=None,
                ),
            ):
                manager_instance = mock_manager.return_value
                manager_instance.get_monster_path.return_value = target_path

                result = materialize_authorized_monster_file(
                    "Murder_at_the_Drowning_Lass",
                    "Restless Spirit",
                    "core/generators/monster_builder.py",
                    compendium_lookup={
                        "restless_spirit": {
                            "name": "Restless Spirit",
                            "description": "A spectral remnant.",
                        }
                    },
                    allow_generation=False,
                )

        self.assertFalse(result.get("ok"))
        self.assertEqual(
            result.get("error_class"), "authorized_monster_provider_unavailable"
        )
        insufficiency = result.get("insufficient_deterministic_sources") or []
        self.assertTrue(
            any(item.startswith("schema_incomplete_existing:") for item in insufficiency)
        )
        self.assertTrue(
            any(item.startswith("schema_incomplete_bestiary:") for item in insufficiency)
        )

    def test_schema_incomplete_reuse_is_skipped_and_bestiary_wins(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = os.path.join(tmpdir, "cultist.json")
            reusable_path = os.path.join(tmpdir, "reusable_cultist.json")
            with open(reusable_path, "w", encoding="utf-8") as handle:
                json.dump({"name": "Cultist", "type": "humanoid"}, handle)

            resolved_reference = {
                "authorized": True,
                "canonical_slug": "cultist",
                "canonical_name": "Cultist",
                "requested_slug": "cultist",
                "resolution_mode": "exact",
                "sources": [{"type": "authored_area_content", "name": "Cultist"}],
            }

            with (
                patch(
                    "utils.module_monster_authority.ModulePathManager"
                ) as mock_manager,
                patch(
                    "utils.module_monster_authority.resolve_authorized_monster_reference",
                    return_value=resolved_reference,
                ),
                patch(
                    "utils.module_monster_authority.find_reusable_monster_path",
                    return_value=reusable_path,
                ),
            ):
                manager_instance = mock_manager.return_value
                manager_instance.get_monster_path.return_value = target_path

                result = materialize_authorized_monster_file(
                    "Night_of_the_Restless_Dead",
                    "Cultist",
                    "core/generators/monster_builder.py",
                    compendium_lookup={
                        "cultist": {
                            "name": "Cultist",
                            "size": "Medium",
                            "alignment": "lawful evil",
                            "armorClass": 12,
                        }
                    },
                    allow_generation=False,
                )

            with open(target_path, "r", encoding="utf-8") as handle:
                persisted = json.load(handle)

        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("source"), "bestiary")
        self.assertEqual(persisted.get("armorClass"), 12)

    def test_schema_incomplete_bestiary_falls_through_to_generation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = os.path.join(tmpdir, "restless_spirit.json")
            builder_path = os.path.join(tmpdir, "monster_builder.py")
            with open(builder_path, "w", encoding="utf-8") as handle:
                handle.write("# placeholder builder")

            resolved_reference = {
                "authorized": True,
                "canonical_slug": "restless_spirit",
                "canonical_name": "Restless Spirit",
                "requested_slug": "restless_spirit",
                "resolution_mode": "exact",
                "sources": [{"type": "authored_area_content", "name": "Restless Spirit"}],
            }

            def _mock_builder(args, capture_output, text):
                with open(target_path, "w", encoding="utf-8") as handle:
                    json.dump(
                        {
                            "name": "Restless Spirit",
                            "size": "Medium",
                            "alignment": "chaotic evil",
                            "armorClass": 13,
                        },
                        handle,
                    )
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            with (
                patch(
                    "utils.module_monster_authority.ModulePathManager"
                ) as mock_manager,
                patch(
                    "utils.module_monster_authority.resolve_authorized_monster_reference",
                    return_value=resolved_reference,
                ),
                patch(
                    "utils.module_monster_authority.find_reusable_monster_path",
                    return_value=None,
                ),
                patch(
                    "utils.module_monster_authority.subprocess.run",
                    side_effect=_mock_builder,
                ),
            ):
                manager_instance = mock_manager.return_value
                manager_instance.get_monster_path.return_value = target_path

                result = materialize_authorized_monster_file(
                    "Murder_at_the_Drowning_Lass",
                    "Restless Spirit",
                    builder_path,
                    compendium_lookup={
                        "restless_spirit": {
                            "name": "Restless Spirit",
                            "description": "A spectral remnant.",
                        }
                    },
                    allow_generation=True,
                )

        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("source"), "generated")


class TestCanonicalMonsterReferenceResolution(unittest.TestCase):
    def test_exact_match_stays_exact(self):
        authority = {
            "cultist": {
                "sources": [{"type": "authored_area_content", "name": "Cultist"}]
            },
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead", "Cultist"
            )

        self.assertTrue(result["authorized"])
        self.assertEqual(result["resolution_mode"], "exact")
        self.assertEqual(result["canonical_slug"], "cultist")

    def test_canonicalizable_flavor_resolves_unique_base(self):
        authority = {
            "cultist": {
                "sources": [{"type": "authored_area_content", "name": "Cultist"}]
            },
            "skeleton": {
                "sources": [{"type": "authored_area_content", "name": "Skeleton"}]
            },
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead", "Cultist Leader"
            )

        self.assertTrue(result["authorized"])
        self.assertEqual(result["resolution_mode"], "subset_unique")
        self.assertEqual(result["canonical_slug"], "cultist")

    def test_adjective_flavor_resolves_without_modifier_collision(self):
        authority = {
            "cultist": {
                "sources": [{"type": "authored_area_content", "name": "Cultist"}]
            },
            "red": {"sources": [{"type": "authored_area_content", "name": "Red"}]},
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead", "Red-Cloaked Cultist"
            )

        self.assertTrue(result["authorized"])
        self.assertEqual(result["resolution_mode"], "subset_unique")
        self.assertEqual(result["canonical_slug"], "cultist")

    def test_exact_stronger_variant_remains_exact(self):
        authority = {
            "bandit": {
                "sources": [{"type": "authored_area_content", "name": "Bandit"}]
            },
            "bandit_captain": {
                "sources": [{"type": "authored_area_content", "name": "Bandit Captain"}]
            },
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead", "Bandit Captain"
            )

        self.assertTrue(result["authorized"])
        self.assertEqual(result["resolution_mode"], "exact")
        self.assertEqual(result["canonical_slug"], "bandit_captain")

    def test_made_up_variant_takes_the_nearest_of_its_family(self):
        both = {
            "bandit": {"sources": [{"name": "Bandit"}]},
            "bandit_captain": {"sources": [{"name": "Bandit Captain"}]},
        }
        only_skeleton = {"skeleton": {"sources": [{"name": "Skeleton"}]}}
        cases = [
            (both, "Bandit Leader", "bandit_captain"),
            (both, "Bandit Boss", "bandit_captain"),
            (both, "Hooded Bandit", "bandit"),
            (both, "Bandit Sergeant", "bandit"),
            (only_skeleton, "Bandit Leader", "bandit"),  # no captain in the bestiary
            (only_skeleton, "Hooded Bandit", "bandit"),
            (only_skeleton, "Bandit", ""),
            (only_skeleton, "Bandit Captain", "bandit"),  # nearest it has
        ]
        for authority, requested, expected in cases:
            # TABLETOP MODE: these expectations are the average-level-3-and-up behaviour.
            with self.subTest(requested=requested, authority=list(authority)), patch(
                "utils.module_monster_authority.build_module_monster_authority",
                return_value=authority,
            ), patch(
                "utils.module_monster_authority._leader_block_allowed",
                return_value=True,
            ):
                result = resolve_authorized_monster_reference("Any_Module", requested)
            self.assertEqual(result["canonical_slug"], expected)
            self.assertEqual(result["authorized"], bool(expected))

    def test_ambiguous_label_fails_closed(self):
        authority = {
            "skeleton": {
                "sources": [{"type": "authored_area_content", "name": "Skeleton"}]
            },
            "guard": {"sources": [{"type": "authored_area_content", "name": "Guard"}]},
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead", "Skeleton Guard"
            )

        self.assertFalse(result["authorized"])
        self.assertEqual(result["resolution_mode"], "ambiguous")
        self.assertEqual(result["reason"], "ambiguous_candidates")
        self.assertEqual(sorted(result["candidates"]), ["guard", "skeleton"])

    def test_nonsense_label_fails_closed(self):
        authority = {
            "cultist": {
                "sources": [{"type": "authored_area_content", "name": "Cultist"}]
            },
        }
        with patch(
            "utils.module_monster_authority.build_module_monster_authority",
            return_value=authority,
        ):
            result = resolve_authorized_monster_reference(
                "Night_of_the_Restless_Dead",
                "Abyssal Grave-Priest of the Hollow Sun",
            )

        self.assertFalse(result["authorized"])
        self.assertEqual(result["resolution_mode"], "unauthorized")
        self.assertEqual(result["reason"], "no_canonical_match")


class TestMadeUpLeaderByPartyLevel(unittest.TestCase):
    """TABLETOP MODE: a made-up leader takes the plain block below average level 3."""

    BOTH = {
        "bandit": {"sources": [{"name": "Bandit"}]},
        "bandit_captain": {"sources": [{"name": "Bandit Captain"}]},
    }
    BESTIARY = {
        "bandit": {"name": "Bandit"},
        "bandit_captain": {"name": "Bandit Captain"},
    }

    def _resolve_in_party(self, sheet_levels, requested, authority=None, lookup=None):
        """Resolve in a temp party folder; a None level means no readable sheet."""
        previous_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            os.chdir(tmpdir)
            try:
                with open("party_tracker.json", "w", encoding="utf-8") as handle:
                    json.dump({"partyMembers": list(sheet_levels)}, handle)
                os.makedirs("characters")
                for name, level in sheet_levels.items():
                    if level is None:
                        continue
                    sheet_path = os.path.join("characters", name.lower() + ".json")
                    with open(sheet_path, "w", encoding="utf-8") as handle:
                        json.dump({"name": name, "level": level}, handle)
                with (
                    patch(
                        "utils.module_monster_authority.build_module_monster_authority",
                        return_value=authority or {},
                    ),
                    patch(
                        "utils.module_monster_authority.load_monster_compendium_lookup",
                        return_value=lookup or {},
                    ),
                ):
                    return resolve_authorized_monster_reference("Any_Module", requested)
            finally:
                os.chdir(previous_cwd)

    def test_one_pc_below_level_three_takes_plain_block(self):
        result = self._resolve_in_party({"Aria": 2}, "Bandit Leader", self.BOTH)
        self.assertEqual(result["canonical_slug"], "bandit")
        self.assertEqual(result["resolution_mode"], "subset_unique")

    def test_one_pc_at_level_three_takes_leader_block(self):
        result = self._resolve_in_party({"Aria": 3}, "Bandit Leader", self.BOTH)
        self.assertEqual(result["canonical_slug"], "bandit_captain")

    def test_four_pcs_average_below_three_takes_plain_block(self):
        result = self._resolve_in_party(
            {"Aria": 1, "Brom": 2, "Cass": 2, "Dov": 2}, "Bandit Boss", self.BOTH
        )
        self.assertEqual(result["canonical_slug"], "bandit")

    def test_four_pcs_average_three_or_more_takes_leader_block(self):
        result = self._resolve_in_party(
            {"Aria": 3, "Brom": 3, "Cass": 4, "Dov": 4}, "Bandit Leader", self.BOTH
        )
        self.assertEqual(result["canonical_slug"], "bandit_captain")

    def test_four_pcs_average_two_and_a_half_stays_plain(self):
        # Raw average 2.5 is under 3; rounding must not lift it to the leader block.
        result = self._resolve_in_party(
            {"Aria": 2, "Brom": 2, "Cass": 3, "Dov": 3}, "Bandit Leader", self.BOTH
        )
        self.assertEqual(result["canonical_slug"], "bandit")

    def test_unreadable_levels_take_plain_block(self):
        result = self._resolve_in_party(
            {"Aria": None, "Brom": None}, "Bandit Leader", self.BOTH
        )
        self.assertEqual(result["canonical_slug"], "bandit")

    def test_below_level_three_keeps_leader_block_when_no_plain_block(self):
        result = self._resolve_in_party(
            {"Aria": 1},
            "Bandit Leader",
            {"bandit_captain": {"sources": [{"name": "Bandit Captain"}]}},
        )
        self.assertTrue(result["authorized"])
        self.assertEqual(result["canonical_slug"], "bandit_captain")

    def test_bestiary_same_family_branch_follows_party_level(self):
        low = self._resolve_in_party({"Aria": 1}, "Bandit Leader", lookup=self.BESTIARY)
        high = self._resolve_in_party({"Aria": 5}, "Bandit Leader", lookup=self.BESTIARY)
        self.assertEqual(low["resolution_mode"], "same_family")
        self.assertEqual(low["canonical_slug"], "bandit")
        self.assertEqual(high["canonical_slug"], "bandit_captain")
        self.assertEqual(high["canonical_name"], "Bandit Captain")

    def test_real_named_captain_is_not_changed_below_level_three(self):
        result = self._resolve_in_party({"Aria": 1}, "Bandit Captain", self.BOTH)
        self.assertEqual(result["resolution_mode"], "exact")
        self.assertEqual(result["canonical_slug"], "bandit_captain")


class TestNamedPersonRoleBlock(unittest.TestCase):
    """TABLETOP MODE: a named person with a role does not fight as a commoner."""

    BLOCK = {"size": "Medium", "alignment": "Any", "armorClass": 12}

    def _role_block(self, person, levels, module_blocks=(), other_blocks=(), npcs=()):
        previous_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            os.chdir(tmpdir)
            try:
                os.makedirs("characters")
                names = [f"pc{index}" for index in range(len(levels))]
                files = {"party_tracker.json": {"module": "Here", "partyMembers": names}}
                for name, level in zip(names, levels):
                    files[f"characters/{name}.json"] = {"level": level}
                files["modules/Here/module_context.json"] = {
                    "npcs": [{"name": name} for name in npcs]
                }
                for module, blocks in (("Here", module_blocks), ("Other", other_blocks)):
                    for slug in blocks:
                        files[f"modules/{module}/monsters/{slug}.json"] = self.BLOCK
                for path, payload in files.items():
                    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                    with open(path, "w", encoding="utf-8") as handle:
                        json.dump(payload, handle)
                slug = role_block_for_person("Here", person)
                if slug:
                    self.assertTrue(os.path.exists(f"modules/Here/monsters/{slug}.json"))
                return slug
            finally:
                os.chdir(previous_cwd)

    def test_ranger_takes_guard_and_never_a_named_monster(self):
        for levels in ([1], [1, 2, 2, 2]):
            slug = self._role_block(
                "Ranger Marcus", levels, ["corrupted_ranger_thane", "guard"]
            )
            self.assertEqual(slug, "guard")
        self.assertIsNone(
            self._role_block("Ranger Marcus", [1], ["corrupted_ranger_thane"])
        )

    def test_block_is_borrowed_from_another_module(self):
        self.assertEqual(
            self._role_block("Ranger Marcus", [1], other_blocks=["guard"]), "guard"
        )

    def test_module_npc_data_gives_the_role_and_level_picks_the_block(self):
        blocks = ["bandit", "bandit_captain"]
        npcs = ["Captured Bandit Leader Rusk"]
        for levels, expected in (
            ([1], "bandit"),
            ([2, 2, 3, 3], "bandit"),
            ([3], "bandit_captain"),
            ([3, 3, 4, 4], "bandit_captain"),
        ):
            with self.subTest(levels=levels):
                slug = self._role_block("Rusk", levels, blocks, npcs=npcs)
                self.assertEqual(slug, expected)

    def test_person_without_a_role_or_block_stays_a_commoner(self):
        self.assertIsNone(self._role_block("Old Tom", [1], ["guard"]))
        self.assertIsNone(self._role_block("Priest Ama", [1], ["cultist"]))


class TestCombatBuilderSourceContracts(unittest.TestCase):
    def test_combat_builder_uses_authorized_materialization_helper(self):
        file_path = os.path.join(
            PROJECT_ROOT, "core", "generators", "combat_builder.py"
        )
        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()

        self.assertIn(
            "from utils.module_monster_authority import materialize_authorized_monster_file",
            source,
        )
        self.assertIn(
            "resolution_result = materialize_authorized_monster_file(", source
        )
        self.assertIn('error_class = resolution_result.get("error_class"', source)
        self.assertIn('error_message = resolution_result.get("error_message"', source)
        self.assertIn(
            'display_name = str(monster_resolution.get("display_name")', source
        )
        self.assertIn('"monsterType": canonical_monster_type', source)

    def test_action_handler_surfaces_new_monster_failure_classes(self):
        file_path = os.path.join(PROJECT_ROOT, "core", "ai", "action_handler.py")
        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()

        self.assertIn("unauthorized_monster_reference", source)
        self.assertIn("authorized_monster_hydration_failed", source)
        self.assertIn("authored module content", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
