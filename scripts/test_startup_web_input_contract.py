#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Source-contract checks for startup web-input raw-mode handling."""

import ast
import queue
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utils.host_input import HostInputQueue, PlayerLine, gameplay_prompt


def _load_web_interface_source() -> str:
    project_root = Path(__file__).resolve().parents[1]
    return (project_root / "web" / "web_interface.py").read_text(encoding="utf-8")


def _extract_handler(source: str, start_marker: str, end_marker: str) -> str:
    start_index = source.find(start_marker)
    end_index = source.find(end_marker)
    assert start_index != -1, f"Missing handler start marker: {start_marker}"
    assert end_index != -1 and end_index > start_index, f"Missing handler end marker: {end_marker}"
    return source[start_index:end_index]


def test_handle_user_input_skips_character_tagging_during_startup_incomplete() -> None:
    source = _load_web_interface_source()
    handler_source = _extract_handler(
        source,
        "@socketio.on('user_input')",
        "@socketio.on('action')",
    )

    assert 'party_tracker = safe_json_load("party_tracker.json") or {}' in handler_source, (
        "Web input handler should load party tracker state"
    )
    assert 'startup_incomplete = party_tracker.get("startup_incomplete") is True' in handler_source, (
        "Web input handler should detect startup-incomplete onboarding state"
    )
    assert "if character_name and not startup_incomplete:" in handler_source, (
        "Web input handler should skip character tagging during startup onboarding"
    )
    assert "queued_input = user_input" in handler_source, (
        "Startup onboarding path should preserve raw input without character tagging"
    )
    assert "user_input_queue.put(queued_input)" in handler_source, (
        "Web input handler should queue the processed input"
    )


def test_handle_user_input_echoes_before_queueing() -> None:
    source = _load_web_interface_source()
    handler_source = _extract_handler(
        source,
        "@socketio.on('user_input')",
        "@socketio.on('action')",
    )

    emit_pos = handler_source.find("emit('game_output', message)")
    cache_pos = handler_source.find("add_to_message_cache(message)")
    queue_pos = handler_source.find("user_input_queue.put(queued_input)")

    assert emit_pos != -1, "Web input handler should echo the user input to chat"
    assert cache_pos != -1, "Web input handler should cache echoed user input"
    assert queue_pos != -1, "Web input handler should queue the processed user input"
    assert emit_pos < queue_pos, (
        "User input should be echoed before queueing so combat feedback cannot overtake it"
    )
    assert cache_pos < queue_pos, (
        "Cached user input should be recorded before queueing the processed input"
    )


class TestWebInputAuthority(unittest.TestCase):
    def test_plain_input_is_trusted_only_and_cli_still_uses_input(self) -> None:
        tree = ast.parse(_load_web_interface_source())
        web_input_node = next(
            node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WebInput"
        )
        namespace = {
            "HostInputQueue": HostInputQueue,
            "PlayerLine": PlayerLine,
            "speaker_name": lambda name: name,
            "Iterator": Iterator,
            "contextmanager": contextmanager,
            "queue": queue,
            "socketio": SimpleNamespace(emit=lambda *args: None),
        }
        exec(compile(ast.Module(body=[web_input_node], type_ignores=[]), "web_input", "exec"), namespace)
        slot = HostInputQueue()
        stream = namespace["WebInput"](slot)
        open_read = slot.begin_gameplay_read

        with (
            patch("sys.stdin", stream),
            patch("core.managers.status_manager.status_ready"),
            patch("utils.character_creator.is_creation_mode_active", return_value=False) as creation_active,
            patch.object(slot, "begin_gameplay_read", wraps=slot.begin_gameplay_read) as begin,
        ):
            open_read()
            self.assertTrue(slot.offer_player(PlayerLine("ordinary gameplay", "Guide"), lambda: None))
            slot.put("yes")
            self.assertEqual(input(), "yes")
            begin.assert_not_called()
            self.assertFalse(stream.last_input_was_player)
            self.assertTrue(slot.player_busy())

            creation_active.return_value = True
            slot.put("[Guide]: Trusted control")
            with gameplay_prompt():
                self.assertEqual(input(), "[Guide]: Trusted control")
            begin.assert_called_once_with(allow_player=False)
            self.assertFalse(stream.last_input_was_player)
            self.assertEqual(slot.qsize(), 1)

            creation_active.return_value = False
            with gameplay_prompt():
                self.assertEqual(input(), "[Guide]: ordinary gameplay")
            self.assertTrue(stream.last_input_was_player)

            def admit_on_open(*, allow_player):
                open_read(allow_player=allow_player)
                self.assertTrue(slot.offer_player(PlayerLine("Move north", "Guide"), lambda: None))

            begin.side_effect = admit_on_open
            with gameplay_prompt():
                self.assertEqual(input(), "[Guide]: Move north")
            self.assertTrue(stream.last_input_was_player)

            slot.put("trusted follow-up")
            self.assertEqual(input(), "trusted follow-up")
            self.assertFalse(stream.last_input_was_player)
            self.assertTrue(slot.player_busy())

            combat_path = Path(__file__).resolve().parents[1] / "core/combat/combat_manager.py"
            combat_tree = ast.parse(combat_path.read_text(encoding="utf-8"))
            reader = next(
                node for node in ast.walk(combat_tree)
                if isinstance(node, ast.FunctionDef) and node.name == "read_input"
            )
            namespace["nullcontext"] = nullcontext
            exec(compile(ast.Module(body=[reader], type_ignores=[]), "combat_input", "exec"), namespace)
            read_combat = namespace["read_input"]
            queue_read = slot.read
            read_modes = []

            def check_combat_read(*, allow_player):
                read_modes.append((allow_player, slot.player_busy()))
                if slot.qsize() == 0:
                    slot.put("synthetic host reply")
                return queue_read(allow_player=allow_player)

            with (
                patch("core.managers.after_move.apply_ready"),
                patch("core.managers.after_move.input_pause", side_effect=nullcontext),
                patch("core.managers.after_move.has_work", return_value=False),
                patch("core.managers.after_move.join"),
                patch.object(slot, "read", side_effect=check_combat_read),
            ):
                begin.side_effect = None
                begin.reset_mock()
                self.assertEqual(read_combat("Roll: ", True), "synthetic host reply")
                self.assertEqual(read_modes, [(False, True)])
                begin.assert_not_called()
                self.assertFalse(stream.last_input_was_player)
                begin.side_effect = admit_on_open
                self.assertEqual(read_combat("Action: ", False), "[Guide]: Move north")
                self.assertTrue(stream.last_input_was_player)

        with patch("sys.stdin", SimpleNamespace(readline=lambda: "cli answer\n")):
            with gameplay_prompt():
                self.assertEqual(input(), "cli answer")


def main() -> None:
    test_handle_user_input_skips_character_tagging_during_startup_incomplete()
    test_handle_user_input_echoes_before_queueing()
    print("[PASS] startup web input contract checks")


if __name__ == "__main__":
    main()
