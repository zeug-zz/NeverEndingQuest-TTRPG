# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free tests for scene-follower presence and strip classification."""

import unittest

from utils.scene_follower_state import (
    follower_is_scene_present,
    follower_visible_in_strip,
)


class TestFollowerRecursionRepro(unittest.TestCase):
    """Reproduce optional-metadata recursion with the real helper functions."""

    def test_explicit_visibility_without_lifecycle_or_disposition(self):
        record = {
            "entity_id": "thorn_touched_dryad_sylara",
            "current_location": "RO01",
            "source_module": "The_Thornwood_Watch",
            "source_npc_name": "Thorn-Touched Dryad Sylara",
            "source_entity_slug": "thorn_touched_dryad_sylara",
            "visible_in_strip": True,
        }

        self.assertTrue(follower_is_scene_present(record))
        self.assertTrue(follower_visible_in_strip(record))

    def test_identity_only_record_without_optional_state(self):
        record = {
            "entity_id": "identity_only_follower",
            "source_entity_slug": "identity_only_follower",
        }

        self.assertFalse(follower_is_scene_present(record))
        self.assertFalse(follower_visible_in_strip(record))


class TestFollowerCharacterization(unittest.TestCase):
    """Lock non-recursing follower-state outcomes before changing the helper."""

    def test_present_lifecycle_without_visibility_is_not_strip_visible(self):
        record = {
            "entity_id": "present_follower",
            "lifecycle_state": "present",
        }

        self.assertTrue(follower_is_scene_present(record))
        self.assertFalse(follower_visible_in_strip(record))

    def test_guarded_guide_is_present_and_strip_visible(self):
        record = {
            "entity_id": "guarded_guide",
            "lifecycle_state": "restrained",
            "disposition": "guarded_guide",
            "visible_in_strip": True,
        }

        self.assertTrue(follower_is_scene_present(record))
        self.assertTrue(follower_visible_in_strip(record))

    def test_cleanup_state_overrides_explicit_visibility(self):
        record = {
            "entity_id": "hidden_follower",
            "lifecycle_state": "hidden",
            "visible_in_strip": True,
        }

        self.assertFalse(follower_is_scene_present(record))
        self.assertFalse(follower_visible_in_strip(record))


if __name__ == "__main__":
    unittest.main()
