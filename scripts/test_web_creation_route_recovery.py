#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Runtime regression tests for web Create-with-DM route fail-closed recovery."""

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.host_input import HostInputQueue, PlayerLine

try:
    from flask import Flask
    from web.routes.tabletop_party_routes import register_tabletop_party_routes
    ROUTE_IMPORT_ERROR = None
except Exception as import_error:  # pragma: no cover - guarded runtime dependency
    Flask = None
    register_tabletop_party_routes = None
    ROUTE_IMPORT_ERROR = import_error


class _RecordingQueue:
    def __init__(self, fail_on_put: bool = False):
        self.fail_on_put = fail_on_put
        self.items = []

    def put(self, item):
        if self.fail_on_put:
            raise RuntimeError("queue_put_failed")
        self.items.append(item)


class TestWebCreationRouteRecovery(unittest.TestCase):
    def setUp(self) -> None:
        if ROUTE_IMPORT_ERROR is not None:
            raise unittest.SkipTest(f"Route runtime dependencies unavailable: {ROUTE_IMPORT_ERROR}")

    def _build_client(self, queue, reservation=nullcontext):
        app = Flask(__name__)
        register_tabletop_party_routes(app, queue, creation_reservation=reservation)
        return app.test_client()

    def _party_tracker(self):
        return {
            "partyMembers": ["alpha"],
            "active_character": "alpha",
            "worldConditions": {"currentLocation": "Test Location"},
            "module": "Test_Module",
        }

    def test_create_player_marker_write_failure_fails_closed_without_abort(self) -> None:
        queue = HostInputQueue()
        queue.begin_gameplay_read()
        client = self._build_client(queue, lambda: queue.host_intent(wait_for_player=True))

        def fail_marker(*args, **kwargs):
            self.assertTrue(queue.player_busy())
            self.assertFalse(queue.offer_player(PlayerLine("ordinary gameplay", "Guide"), lambda: self.fail("echoed")))
            return False

        with patch("web.routes.tabletop_party_routes.backup_conversation_history", return_value=True), patch(
            "web.routes.tabletop_party_routes.safe_write_json", side_effect=fail_marker
        ), patch(
            "web.routes.tabletop_party_routes.pc_manager.get_party_tracker", return_value=self._party_tracker()
        ), patch(
            "web.routes.tabletop_party_routes.pc_manager.get_character_creation_prompt", return_value="prompt"
        ), patch(
            "web.routes.tabletop_party_routes.abort_character_creation_session"
        ) as abort_mock:
            response = client.post("/api/party/create_player", json={"name": "UnitTestMarkerWriteFailure"})

        self.assertEqual(response.status_code, 500)
        self.assertIn("Failed to activate character creation mode", response.get_json().get("error", ""))
        self.assertEqual(queue.qsize(), 0)
        abort_mock.assert_not_called()
        self.assertFalse(queue.player_busy())

    def test_activation_waits_through_player_dequeue_and_processing(self) -> None:
        queue = HostInputQueue()
        queue.begin_gameplay_read()
        self.assertTrue(queue.offer_player(PlayerLine("ordinary gameplay", "Guide"), lambda: None))
        client = self._build_client(queue, lambda: queue.host_intent(wait_for_player=True))
        waiting = Event()
        original_wait = queue.not_full.wait_for

        def observe_wait(predicate, timeout=None):
            waiting.set()
            return original_wait(predicate, timeout=2)

        with (
            patch.object(queue.not_full, "wait_for", side_effect=observe_wait),
            patch("web.routes.tabletop_party_routes.backup_conversation_history", return_value=True),
            patch("web.routes.tabletop_party_routes.safe_write_json", return_value=True) as write,
            patch("web.routes.tabletop_party_routes.pc_manager.get_party_tracker", return_value=self._party_tracker()),
            patch("web.routes.tabletop_party_routes.pc_manager.get_character_creation_prompt", return_value="prompt"),
            ThreadPoolExecutor(max_workers=1) as worker,
        ):
            response = worker.submit(
                client.post, "/api/party/create_player", json={"name": "UnitTestWaitForPlayer"}
            )
            try:
                self.assertTrue(waiting.wait(1))
                self.assertTrue(queue.player_busy())
                self.assertEqual(queue.get_nowait(), PlayerLine("ordinary gameplay", "Guide"))
                self.assertTrue(queue.player_busy())
                write.assert_not_called()
            finally:
                queue.begin_gameplay_read()
            self.assertEqual(response.result(timeout=2).status_code, 200)
            write.assert_called_once()
            self.assertTrue(queue.player_busy())
            self.assertEqual(queue.get_nowait(), "prompt")

    def test_activation_keeps_host_first_slot_through_enqueue_and_dequeue(self) -> None:
        queue = HostInputQueue()
        queue.begin_gameplay_read()
        client = self._build_client(queue, lambda: queue.host_intent(wait_for_player=True))

        def write_marker(*args, **kwargs):
            self.assertTrue(queue.player_busy())
            self.assertFalse(queue.offer_player(PlayerLine("ordinary gameplay", "Guide"), lambda: self.fail("echoed")))
            return True

        with (
            patch("web.routes.tabletop_party_routes.backup_conversation_history", return_value=True),
            patch("web.routes.tabletop_party_routes.safe_write_json", side_effect=write_marker),
            patch("web.routes.tabletop_party_routes.pc_manager.get_party_tracker", return_value=self._party_tracker()),
            patch("web.routes.tabletop_party_routes.pc_manager.get_character_creation_prompt", return_value="prompt"),
        ):
            response = client.post("/api/party/create_player", json={"name": "UnitTestHostFirst"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(queue.player_busy())
        self.assertEqual(queue.get_nowait(), "prompt")
        self.assertTrue(queue.player_busy())

    def test_create_player_post_marker_failure_aborts_stale_session(self) -> None:
        queue = _RecordingQueue(fail_on_put=True)
        client = self._build_client(queue)

        with patch("web.routes.tabletop_party_routes.backup_conversation_history", return_value=True), patch(
            "web.routes.tabletop_party_routes.safe_write_json", return_value=True
        ), patch(
            "web.routes.tabletop_party_routes.pc_manager.get_party_tracker", return_value=self._party_tracker()
        ), patch(
            "web.routes.tabletop_party_routes.pc_manager.get_character_creation_prompt", return_value="prompt"
        ), patch(
            "web.routes.tabletop_party_routes.abort_character_creation_session", return_value={"marker_removed": True}
        ) as abort_mock:
            response = client.post("/api/party/create_player", json={"name": "UnitTestQueueFailure"})

        self.assertEqual(response.status_code, 500)
        abort_mock.assert_called_once_with(reason="web_create_player_route_error")

    def test_finalize_creation_needs_retry_keeps_session_active(self) -> None:
        queue = _RecordingQueue()
        client = self._build_client(queue)

        with patch(
            "web.routes.tabletop_party_routes.finalize_character_creation_candidate",
            return_value={
                "status": "needs_retry",
                "audit_result_type": "schema_error",
                "missing_paths": ["$.backstory"],
                "corrective_guidance": "Provide missing backstory.",
            },
        ), patch("web.routes.tabletop_party_routes.abort_character_creation_session") as abort_mock:
            response = client.post("/api/party/finalize_creation", json={"character_data": {"name": "Retry Hero"}})

        self.assertEqual(response.status_code, 400)
        abort_mock.assert_not_called()

    def test_finalize_creation_terminal_error_aborts_session(self) -> None:
        queue = _RecordingQueue()
        client = self._build_client(queue)

        with patch(
            "web.routes.tabletop_party_routes.finalize_character_creation_candidate",
            return_value={"status": "error", "error_message": "finalizer_failure"},
        ), patch(
            "web.routes.tabletop_party_routes.is_creation_mode_active", return_value=True
        ), patch(
            "web.routes.tabletop_party_routes.abort_character_creation_session", return_value={"marker_removed": True}
        ) as abort_mock:
            response = client.post("/api/party/finalize_creation", json={"character_data": {"name": "Fail Hero"}})

        self.assertEqual(response.status_code, 500)
        abort_mock.assert_called_once_with(reason="web_finalize_creation_terminal_error")

    def test_finalize_creation_persist_failure_aborts_session(self) -> None:
        queue = _RecordingQueue()
        client = self._build_client(queue)

        with patch(
            "web.routes.tabletop_party_routes.finalize_character_creation_candidate",
            return_value={"status": "success", "character_data": {"name": "Persist Hero"}},
        ), patch(
            "web.routes.tabletop_party_routes.persist_dm_created_character",
            return_value={"success": False, "error": "disk_write_failed"},
        ), patch(
            "web.routes.tabletop_party_routes.is_creation_mode_active", return_value=True
        ), patch(
            "web.routes.tabletop_party_routes.abort_character_creation_session", return_value={"marker_removed": True}
        ) as abort_mock:
            response = client.post("/api/party/finalize_creation", json={"character_data": {"name": "Persist Hero"}})

        self.assertEqual(response.status_code, 500)
        abort_mock.assert_called_once_with(reason="web_finalize_creation_persist_failure")

    def test_finalize_terminal_error_without_active_creation_skips_abort(self) -> None:
        queue = _RecordingQueue()
        client = self._build_client(queue)

        with patch(
            "web.routes.tabletop_party_routes.finalize_character_creation_candidate",
            return_value={"status": "error", "error_message": "finalizer_failure"},
        ), patch(
            "web.routes.tabletop_party_routes.is_creation_mode_active", return_value=False
        ), patch("web.routes.tabletop_party_routes.abort_character_creation_session") as abort_mock:
            response = client.post("/api/party/finalize_creation", json={"character_data": {"name": "Fail Hero"}})

        self.assertEqual(response.status_code, 500)
        abort_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
