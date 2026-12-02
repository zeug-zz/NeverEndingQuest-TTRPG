#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Byte-compatibility and failure tests for the atomic JSON writer."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRATCH_ROOT = PROJECT_ROOT / "tmp"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.file_operations import AtomicFileWriter


def _character(index, name):
    """Build one realistic player-character state record."""
    character_id = "pc-{0:02d}".format(index + 1)
    return {
        "character_id": character_id,
        "name": name,
        "player": "Player {0}".format(index + 1),
        "species": "Half-elf",
        "class": "Bard",
        "level": 5,
        "hit_points": {"current": 31 - index, "maximum": 31},
        "ability_scores": {
            "strength": 10,
            "dexterity": 14,
            "constitution": 12,
            "intelligence": 13,
            "wisdom": 11,
            "charisma": 16,
        },
        "inventory": [
            {"name": "Linen-wrapped map", "quantity": 1},
            {"name": "Caf\u00e9 receipt", "quantity": 1},
        ],
        "notes": "Keeps a caf\u00e9 receipt beside the harbor map.",
    }


def _party_payload(character_count):
    """Build a character/party snapshot for a one- or four-PC party."""
    names = ["Zo\u00eb", "Bram", "Ilyana", "Tomas"]
    characters = [
        _character(index, names[index])
        for index in range(character_count)
    ]
    party_ids = [character["character_id"] for character in characters]
    return {
        "party_tracker": {
            "module": "The Glass Harbor",
            "player_characters": [
                {
                    "character_id": character["character_id"],
                    "name": character["name"],
                    "player": character["player"],
                }
                for character in characters
            ],
            "active_pc_id": party_ids[0],
            "worldConditions": {
                "currentLocationId": "HBR001",
                "currentLocation": "The Lantern Caf\u00e9",
                "weather": "mist over the harbor",
            },
        },
        "characters": {
            character["character_id"]: character
            for character in characters
        },
    }


def _checkpoint_payload():
    """Build a large checkpoint-shaped payload with 10,000 event records."""
    events = [
        {
            "seq": index,
            "kind": "checkpoint",
            "actor": "pc-{0}".format((index % 4) + 1),
            "state": (
                "Tide marker {0} recorded at the harbor caf\u00e9."
            ).format(index % 97),
        }
        for index in range(10000)
    ]
    return {
        "campaign_id": "glass-harbor",
        "checkpoint_sequence": len(events),
        "location": "The Lantern Caf\u00e9",
        "events": events,
    }


def _effective_kwargs(json_kwargs):
    options = {"indent": 2, "ensure_ascii": False}
    if json_kwargs:
        options.update(json_kwargs)
    return options


def _write_json_dump_reference(path, data, dump_kwargs):
    with path.open("w", encoding="utf-8") as reference:
        json.dump(data, reference, **dump_kwargs)
        reference.write("\n")


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestAtomicJsonSinglePassEncode(unittest.TestCase):
    def setUp(self):
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self._temp_dir = tempfile.TemporaryDirectory(dir=SCRATCH_ROOT)
        self.scratch = Path(self._temp_dir.name)

    def tearDown(self):
        self._temp_dir.cleanup()

    def _assert_byte_identity(self, label, payload, json_kwargs):
        target = self.scratch / "{0}-writer.json".format(label)
        reference = self.scratch / "{0}-reference.json".format(label)
        effective_kwargs = _effective_kwargs(json_kwargs)
        _write_json_dump_reference(reference, payload, effective_kwargs)

        original_dumps = json.dumps
        writer = AtomicFileWriter()
        with patch(
            "utils.file_operations.json.dumps", wraps=original_dumps
        ) as serializer:
            result = writer.write_json(
                str(target),
                payload,
                create_backup=False,
                acquire_lock=False,
                json_kwargs=json_kwargs,
            )

        self.assertTrue(result)
        serializer.assert_called_once_with(payload, **effective_kwargs)
        self.assertEqual(target.read_bytes(), reference.read_bytes())
        self.assertEqual(_sha256(target), _sha256(reference))

    def test_one_pc_character_party_bytes_match_json_dump(self):
        payload = _party_payload(1)
        for label, options in (
            ("default", None),
            (
                "sorted-ascii",
                {"indent": 2, "ensure_ascii": True, "sort_keys": True},
            ),
        ):
            with self.subTest(options=label):
                self._assert_byte_identity(
                    "one-pc-{0}".format(label), payload, options
                )

    def test_four_pc_party_bytes_match_json_dump(self):
        payload = _party_payload(4)
        for label, options in (
            ("default", None),
            (
                "sorted-ascii",
                {"indent": 2, "ensure_ascii": True, "sort_keys": True},
            ),
        ):
            with self.subTest(options=label):
                self._assert_byte_identity(
                    "four-pc-{0}".format(label), payload, options
                )

    def test_checkpoint_bytes_match_json_dump(self):
        payload = _checkpoint_payload()
        for label, options in (
            ("default", None),
            (
                "sorted-ascii",
                {"indent": 2, "ensure_ascii": True, "sort_keys": True},
            ),
        ):
            with self.subTest(options=label):
                self._assert_byte_identity(
                    "checkpoint-{0}".format(label), payload, options
                )

    def test_non_serializable_data_leaves_destination_and_temp_untouched(self):
        target = self.scratch / "existing.json"
        original_bytes = b'{"stable": true}\n'
        target.write_bytes(original_bytes)
        writer = AtomicFileWriter()
        callback = Mock()
        payload = {"not_json": object()}

        with patch.object(writer, "create_backup") as create_backup:
            result = writer.write_json(
                str(target),
                payload,
                data_commit_callback=callback,
                acquire_lock=False,
            )

        self.assertFalse(result)
        self.assertEqual(target.read_bytes(), original_bytes)
        self.assertFalse(Path(str(target) + ".tmp").exists())
        create_backup.assert_not_called()
        callback.assert_not_called()

    def test_transformer_backup_and_callback_order_is_preserved(self):
        target = self.scratch / "transformed.json"
        target.write_bytes(b'{"value": "prior"}\n')
        submitted = {"value": "submitted"}
        order = []
        writer = AtomicFileWriter()
        original_create_backup = writer.create_backup
        original_dumps = json.dumps

        def transform(filepath, data, current_data, current_exists):
            order.append("transformer")
            self.assertEqual(filepath, str(target))
            self.assertIs(data, submitted)
            self.assertTrue(current_exists)
            self.assertEqual(current_data, {"value": "prior"})
            return {
                "value": data["value"] + "-transformed",
                "previous": current_data["value"],
            }

        def serialize(data, **kwargs):
            order.append("serialize")
            return original_dumps(data, **kwargs)

        def create_backup(filepath):
            order.append("backup")
            return original_create_backup(filepath)

        callback_calls = []

        def callback(filepath, submitted_data, committed_data):
            order.append("callback")
            callback_calls.append(
                (
                    filepath,
                    submitted_data,
                    committed_data,
                    target.read_bytes(),
                )
            )

        with (
            patch(
                "utils.file_operations.json.dumps",
                side_effect=serialize,
            ),
            patch.object(writer, "create_backup", side_effect=create_backup),
        ):
            result = writer.write_json(
                str(target),
                submitted,
                acquire_lock=False,
                data_transformer=transform,
                data_commit_callback=callback,
            )

        expected_committed = {
            "value": "submitted-transformed",
            "previous": "prior",
        }
        expected_bytes = (
            original_dumps(expected_committed, indent=2, ensure_ascii=False)
            + "\n"
        ).encode("utf-8")
        self.assertTrue(result)
        self.assertEqual(order, ["transformer", "serialize", "backup", "callback"])
        self.assertEqual(len(callback_calls), 1)
        self.assertEqual(callback_calls[0][0], str(target))
        self.assertIs(callback_calls[0][1], submitted)
        self.assertEqual(callback_calls[0][2], expected_committed)
        self.assertEqual(callback_calls[0][3], expected_bytes)
        self.assertEqual(target.read_bytes(), expected_bytes)


if __name__ == "__main__":
    unittest.main()
