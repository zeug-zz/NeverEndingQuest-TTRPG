# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free S6 acknowledgement-cut consumer integration tests."""

from __future__ import annotations

import ast
import asyncio
import importlib
import io
import json
import logging
import os
import queue
import tempfile
import threading
import unittest
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

from flask import Flask

from web.extensions import n4_host_controls
from web.extensions.n4_host_controls.ledger import ControlError
from web.extensions.n4_host_controls.routes import HostControlState, _arm_cut
from web.extensions.n4_host_controls.types import HostControlServices
from web.extensions.player import PLAYER_NAMESPACE, create_app
from web.extensions.player.auth import PlayerSecurity, PlayerSessionIdentity
from web.extensions.player.capabilities import (
    PLAYER_HTTP_ALLOWLIST,
    PLAYER_SOCKET_EVENT_ALLOWLIST,
)
from web.extensions.player.contracts import PROTOCOL_VERSION
from web.extensions.player.gateway import PlayerSnapshot
from web.extensions.player.runtime_gateway import PlayerRuntimeGateway

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_TOKEN = "T" * 43
MARKER_SENTINEL = "private-marker-value-do-not-leak"
BOOKING_ID = "booking-ack-cut"
RUN_ID = "run-ack-cut"
SOURCE_SHA = "a" * 40
MANIFEST_SHA256 = "b" * 64
INSTANCE_ID = MARKER_SENTINEL
PARTY_SHAPES = {
    "1pc": ("Acheron",),
    "4pc": ("Acheron", "Merisiel", "Blairen", "Thorin"),
}


@contextmanager
def _capture_logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root_logger = logging.getLogger()
    previous_level = root_logger.level
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(handler)
    try:
        yield stream
    finally:
        root_logger.removeHandler(handler)
        root_logger.setLevel(previous_level)
        handler.flush()


class _PlayerHarness:
    """Drive the real player app and runtime gateway without a listener."""

    def __init__(
        self,
        members: tuple[str, ...],
        ack_cut_consumer: Any,
        session_ids: tuple[str, ...] = ("session-one",),
        sid_prefix: str = "player",
    ) -> None:
        self.members = members
        self.runtime_queue: queue.Queue[str] = queue.Queue()
        self.canonical_lock = threading.RLock()
        self.echoes: list[dict[str, object]] = []
        self.canonical_state: dict[str, object] = {
            "mutation_count": 0,
            "actions": [],
        }
        active_character = members[0]

        def read_party_state() -> Mapping[str, object]:
            return {
                "partyMembers": list(members),
                "active_character": active_character,
                "active_character_revision": 0,
                "startup_incomplete": False,
            }

        self.gateway = PlayerRuntimeGateway(
            self.runtime_queue,
            read_party_state=read_party_state,
            canonical_state_lock=self.canonical_lock,
            busy_probe=lambda: False,
            echo_input=lambda message: self.echoes.append(dict(message)),
            snapshot_reader=lambda: PlayerSnapshot(revision=0, projection={}),
            ack_cut_consumer=ack_cut_consumer,
        )
        self.security = PlayerSecurity(lambda: None)
        self.identities: dict[str, PlayerSessionIdentity] = {}
        self.session_ids = session_ids
        for index, session_id in enumerate(session_ids):
            session_epoch = f"e{index + 1}" + ("x" * 32)
            self.assert_session_registered(session_id, session_epoch)
            self.identities[f"{sid_prefix}-{index + 1}"] = PlayerSessionIdentity(
                instance_id=self.security.server_instance_id,
                session_id=session_id,
                session_epoch=session_epoch,
            )

        self.app = create_app(gateway=self.gateway, security=self.security)
        self.emitted: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.app.socket_server.emit = self._capture_emit
        self._authorize_patch = mock.patch.object(
            self.security,
            "authorize_socket_event",
            side_effect=lambda sid: sid in self.identities,
        )
        self._identity_patch = mock.patch.object(
            self.security,
            "session_context_for_socket",
            side_effect=lambda sid: self.identities.get(sid),
        )
        self._authorize_patch.start()
        self._identity_patch.start()

    def assert_session_registered(self, session_id: str, session_epoch: str) -> None:
        if not self.security.limiters.register_session(session_id, session_epoch):
            raise AssertionError("player fixture session registration failed")

    async def submit(
        self,
        sid: str,
        request_id: str,
        text: str,
        *,
        character_name: str | None = None,
    ) -> None:
        identity = self.identities[sid]
        payload = {
            "schema_version": PROTOCOL_VERSION,
            "instance_id": identity.instance_id,
            "session_epoch": identity.session_epoch,
            "request_id": request_id,
            "character_name": (
                self.members[0] if character_name is None else character_name
            ),
            "active_character_revision": 0,
            "text": text,
        }
        await self.app._handle_player_input(sid, payload)

    def apply_queued_actions(self) -> list[str]:
        actions = self.canonical_state["actions"]
        if not isinstance(actions, list):
            raise AssertionError("canonical action fixture is invalid")
        while True:
            try:
                action = self.runtime_queue.get_nowait()
            except queue.Empty:
                break
            actions.append(action)
            self.canonical_state["mutation_count"] = (
                int(self.canonical_state["mutation_count"]) + 1
            )
        return list(actions)

    def close(self) -> None:
        self._authorize_patch.stop()
        self._identity_patch.stop()

    async def _capture_emit(self, *args: object, **kwargs: object) -> None:
        self.emitted.append((args, kwargs))

    def receipt_events(self) -> list[tuple[str, Mapping[str, object]]]:
        events: list[tuple[str, Mapping[str, object]]] = []
        for args, kwargs in self.emitted:
            if (
                len(args) >= 2
                and args[0] == "player.input.receipt"
                and isinstance(args[1], Mapping)
            ):
                recipient = kwargs.get("to")
                if isinstance(recipient, str):
                    events.append((recipient, args[1]))
        return events


class AckCutFixture(unittest.TestCase):
    def setUp(self) -> None:
        (PROJECT_ROOT / "tmp").mkdir(parents=True, exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="n4-ack-cut-",
            dir=str(PROJECT_ROOT / "tmp"),
        )
        self.checkout = Path(self.temp_dir.name) / "checkout"
        self.checkout.mkdir()
        (self.checkout / ".git").write_text("fixture git marker", encoding="ascii")
        self.capture_root = self.checkout / "tmp" / "combat_capture"
        (self.capture_root / "modules" / "Capture_Arena").mkdir(parents=True)
        self._write_token()
        self._write_marker()
        self.services = self._services(self.capture_root)
        self.player_harnesses: list[_PlayerHarness] = []

    def tearDown(self) -> None:
        for harness in self.player_harnesses:
            harness.close()
        self._load_controls(enabled=False)
        self.temp_dir.cleanup()

    def _write_token(self) -> None:
        token_path = self.capture_root / ".n4-harness-token"
        token_path.write_bytes(TEST_TOKEN.encode("ascii"))
        os.chmod(token_path, 0o600)

    def _write_marker(self, *, instance_id: str = INSTANCE_ID) -> None:
        marker = {
            "schema_id": "n4-capture-arena.v1",
            "booking_id": BOOKING_ID,
            "run_id": RUN_ID,
            "source_sha": SOURCE_SHA,
            "manifest_sha256": MANIFEST_SHA256,
            "instance_id": instance_id,
            "fixture_id": "Capture_Arena",
            "resolved_real_path": str(self.capture_root.resolve()),
            "host_port": 8360,
            "player_port": 8370,
        }
        (self.capture_root / ".n4-capture-arena.json").write_text(
            json.dumps(marker, ensure_ascii=True, sort_keys=True),
            encoding="ascii",
        )

    def _services(self, root: Path) -> HostControlServices:
        runtime_queue: queue.Queue[str] = queue.Queue()
        return HostControlServices(
            runtime_root=root,
            get_party_tracker=lambda: {},
            read_active_pc_state=lambda: ("Acheron", 0),
            get_party_character_states=lambda _party: {},
            get_character_state=lambda _name: None,
            update_party_tracker=lambda _mutator: {},
            runtime_queue=runtime_queue,
            busy_probe=lambda: False,
        )

    def _load_controls(
        self,
        *,
        enabled: bool,
        runtime_root: Path | None = None,
        invalid_marker: bool = False,
    ) -> tuple[bool, Flask]:
        if invalid_marker:
            self._write_marker(instance_id="wrong-instance")
        selected_root = runtime_root or self.capture_root
        app = Flask("n4-ack-cut-test", static_folder=None)
        bindings = {
            "booking_id": BOOKING_ID,
            "run_id": RUN_ID,
            "source_sha": SOURCE_SHA,
            "manifest_sha256": MANIFEST_SHA256,
            "instance_id": INSTANCE_ID,
        }
        environment = {
            "NEQ_N4_R2_HOST_CONTROLS": "1" if enabled else "0",
            "NEQ_N4_BOOKING_ID": BOOKING_ID,
            "NEQ_N4_RUN_ID": RUN_ID,
            "NEQ_N4_SOURCE_SHA": SOURCE_SHA,
            "NEQ_N4_MANIFEST_SHA256": MANIFEST_SHA256,
            "NEQ_N4_INSTANCE_ID": INSTANCE_ID,
        }
        services = self._services(selected_root)
        with mock.patch.dict(os.environ, environment):
            module = importlib.reload(n4_host_controls)
            registered = module.register_n4_host_controls(app, services)
        self.controls = module
        self.host_app = app
        self.host_state = app.extensions.get("n4_host_controls")
        return registered, app

    def _make_player_harness(
        self,
        *,
        party_shape: str = "1pc",
        consumer: Any | None = None,
        session_ids: tuple[str, ...] = ("session-one",),
        sid_prefix: str = "player",
    ) -> _PlayerHarness:
        selected_consumer = (
            consumer
            if consumer is not None
            else self.controls.consume_armed_ack_cut
        )
        harness = _PlayerHarness(
            PARTY_SHAPES[party_shape],
            selected_consumer,
            session_ids,
            sid_prefix,
        )
        self.player_harnesses.append(harness)
        return harness

    def _assert_no_sensitive_values(
        self,
        harness: _PlayerHarness,
        logs: str,
    ) -> None:
        corpus = logs + json.dumps(
            [
                {
                    "recipient": recipient,
                    "receipt": dict(receipt),
                }
                for recipient, receipt in harness.receipt_events()
            ],
            ensure_ascii=True,
            sort_keys=True,
        )
        for value in (TEST_TOKEN, MARKER_SENTINEL, INSTANCE_ID, BOOKING_ID, RUN_ID):
            self.assertNotIn(value, corpus)


class N4AckCutConsumerTests(AckCutFixture):
    def test_unregistered_flag_invalid_marker_and_wrong_root_are_inert(self) -> None:
        cases: tuple[tuple[str, dict[str, object]], ...] = (
            ("flag-unset", {"enabled": False}),
            (
                "wrong-root",
                {
                    "enabled": True,
                    "runtime_root": self.checkout / "tmp" / "not-combat-capture",
                },
            ),
            ("invalid-marker", {"enabled": True, "invalid_marker": True}),
        )
        wrong_root = self.checkout / "tmp" / "not-combat-capture"
        (wrong_root / "modules" / "Capture_Arena").mkdir(parents=True)

        for name, options in cases:
            with self.subTest(case=name):
                registered, _host_app = self._load_controls(**options)
                self.assertFalse(registered)
                self.assertFalse(self.controls.consume_armed_ack_cut())
                harness = self._make_player_harness()
                with _capture_logs() as logs:
                    asyncio.run(harness.submit("player-1", f"request-{name}", "Look north"))
                receipts = harness.receipt_events()
                self.assertEqual(len(receipts), 1)
                self.assertEqual(receipts[0][1]["status"], "accepted")
                self.assertEqual(harness.runtime_queue.qsize(), 1)
                self._assert_no_sensitive_values(harness, logs.getvalue())

    def test_registered_unarmed_copy_delivers_ack(self) -> None:
        registered, _host_app = self._load_controls(enabled=True)
        self.assertTrue(registered)
        self.assertFalse(self.controls.consume_armed_ack_cut())
        harness = self._make_player_harness()

        with _capture_logs() as logs:
            asyncio.run(harness.submit("player-1", "unarmed-request", "Walk north"))

        receipts = harness.receipt_events()
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0][1]["status"], "accepted")
        self.assertEqual(harness.runtime_queue.qsize(), 1)
        self.assertFalse(self.host_state.ledger.cut_armed)
        self._assert_no_sensitive_values(harness, logs.getvalue())

    def test_copy_identity_change_fails_closed_without_consuming_cut(self) -> None:
        registered, _host_app = self._load_controls(enabled=True)
        self.assertTrue(registered)
        assert isinstance(self.host_state, HostControlState)
        with self.host_state.ledger.lock:
            _arm_cut(self.host_state)
        self._write_marker(instance_id="wrong-instance")
        harness = self._make_player_harness()

        with _capture_logs() as logs:
            asyncio.run(
                harness.submit(
                    "player-1",
                    "stale-copy-request",
                    "Keep moving",
                )
            )

        receipts = harness.receipt_events()
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0][1]["status"], "accepted")
        self.assertEqual(harness.runtime_queue.qsize(), 1)
        self.assertTrue(self.host_state.ledger.cut_armed)
        self.assertTrue(self.host_state.ledger.cut_requested)
        self._assert_no_sensitive_values(harness, logs.getvalue())

    def test_armed_cut_drops_one_accepted_ack_and_preserves_receipt_and_action(self) -> None:
        for party_shape in ("1pc", "4pc"):
            with self.subTest(party_shape=party_shape):
                registered, _host_app = self._load_controls(enabled=True)
                self.assertTrue(registered)
                assert isinstance(self.host_state, HostControlState)
                harness = self._make_player_harness(party_shape=party_shape)

                with self.host_state.ledger.lock:
                    _arm_cut(self.host_state)
                with self.assertRaises(ControlError):
                    with self.host_state.ledger.lock:
                        _arm_cut(self.host_state)
                self.assertTrue(self.host_state.ledger.cut_armed)
                self.assertTrue(self.host_state.ledger.cut_requested)

                with _capture_logs() as logs:
                    # A rejected receipt is not the accepted S6 action.
                    asyncio.run(
                        harness.submit(
                            "player-1",
                            f"invalid-{party_shape}",
                            "Rejected input",
                            character_name="NotAMember",
                        )
                    )
                    rejected = harness.receipt_events()
                    self.assertEqual(len(rejected), 1)
                    self.assertEqual(rejected[0][1]["status"], "rejected")
                    self.assertTrue(self.host_state.ledger.cut_armed)
                    self.assertTrue(self.host_state.ledger.cut_requested)

                    # The accepted action consumes the cut only at receipt delivery.
                    asyncio.run(
                        harness.submit(
                            "player-1",
                            f"cut-{party_shape}",
                            "Take cover",
                        )
                    )
                    self.assertEqual(len(harness.receipt_events()), 1)
                    original_receipt = harness.security.limiters.get_receipt(
                        "session-one",
                        f"cut-{party_shape}",
                    )
                    self.assertIsInstance(original_receipt, Mapping)
                    self.assertEqual(original_receipt["status"], "accepted")
                    self.assertFalse(self.host_state.ledger.cut_armed)
                    self.assertFalse(self.host_state.ledger.cut_requested)

                    asyncio.run(
                        harness.submit(
                            "player-1",
                            f"cut-{party_shape}",
                            "Take cover",
                        )
                    )
                    retry_receipts = harness.receipt_events()
                    self.assertEqual(len(retry_receipts), 2)
                    self.assertEqual(retry_receipts[-1][1], original_receipt)
                    self.assertEqual(harness.runtime_queue.qsize(), 1)
                    self.assertEqual(
                        harness.apply_queued_actions(),
                        ["[Acheron]: Take cover"],
                    )

                    asyncio.run(
                        harness.submit(
                            "player-1",
                            f"after-cut-{party_shape}",
                            "Move to the gate",
                        )
                    )
                    self.assertEqual(len(harness.receipt_events()), 3)
                    self.assertEqual(harness.runtime_queue.qsize(), 1)

                applied = harness.apply_queued_actions()
                self.assertEqual(
                    applied,
                    ["[Acheron]: Take cover", "[Acheron]: Move to the gate"],
                )
                self.assertEqual(harness.canonical_state["mutation_count"], 2)
                self.assertEqual(
                    harness.security.limiters.receipt_count("session-one"),
                    3,
                )
                self._assert_no_sensitive_values(harness, logs.getvalue())

    def test_concurrent_clients_drop_only_the_claiming_submission_ack(self) -> None:
        registered, _host_app = self._load_controls(enabled=True)
        self.assertTrue(registered)
        assert isinstance(self.host_state, HostControlState)
        with self.host_state.ledger.lock:
            _arm_cut(self.host_state)

        first_harness = self._make_player_harness(
            party_shape="4pc",
            session_ids=("session-one",),
        )
        second_harness = self._make_player_harness(
            party_shape="4pc",
            session_ids=("session-two",),
            sid_prefix="other-player",
        )
        barrier = threading.Barrier(2)

        async def submit_both() -> None:
            async def start_together(
                harness: _PlayerHarness,
                sid: str,
                request_id: str,
                text: str,
            ) -> None:
                await asyncio.to_thread(barrier.wait, 3)
                await harness.submit(sid, request_id, text)

            await asyncio.gather(
                start_together(
                    first_harness,
                    "player-1",
                    "concurrent-one",
                    "Take cover",
                ),
                start_together(
                    second_harness,
                    "other-player-1",
                    "concurrent-two",
                    "Open the gate",
                ),
            )

        with _capture_logs() as logs:
            asyncio.run(submit_both())

        first_receipts = first_harness.receipt_events()
        second_receipts = second_harness.receipt_events()
        self.assertEqual(
            [
                first_harness.security.limiters.get_receipt(
                    "session-one",
                    "concurrent-one",
                )["status"],
                second_harness.security.limiters.get_receipt(
                    "session-two",
                    "concurrent-two",
                )["status"],
            ],
            ["accepted", "accepted"],
        )
        self.assertEqual(len(first_receipts) + len(second_receipts), 1)
        delivered = first_receipts or second_receipts
        self.assertEqual(delivered[0][1]["status"], "accepted")
        if first_receipts:
            self.assertEqual(first_receipts[0][0], "player-1")
            self.assertEqual(second_receipts, [])
        else:
            self.assertEqual(second_receipts[0][0], "other-player-1")
            self.assertEqual(first_receipts, [])
        self.assertEqual(first_harness.runtime_queue.qsize(), 1)
        self.assertEqual(second_harness.runtime_queue.qsize(), 1)
        self.assertEqual(
            first_harness.security.limiters.receipt_count("session-one"),
            1,
        )
        self.assertEqual(
            second_harness.security.limiters.receipt_count("session-two"),
            1,
        )
        self.assertEqual(
            first_harness.apply_queued_actions(),
            ["[Acheron]: Take cover"],
        )
        self.assertEqual(
            second_harness.apply_queued_actions(),
            ["[Acheron]: Open the gate"],
        )
        self.assertEqual(first_harness.canonical_state["mutation_count"], 1)
        self.assertEqual(second_harness.canonical_state["mutation_count"], 1)
        self.assertFalse(self.host_state.ledger.cut_armed)
        self.assertFalse(self.host_state.ledger.cut_requested)
        self._assert_no_sensitive_values(first_harness, logs.getvalue())
        self._assert_no_sensitive_values(second_harness, logs.getvalue())

    def test_consumer_callback_exception_fails_open_and_delivers_ack(self) -> None:
        registered, _host_app = self._load_controls(enabled=True)
        self.assertTrue(registered)

        def broken_consumer() -> bool:
            raise RuntimeError(f"{MARKER_SENTINEL}:{TEST_TOKEN}")

        harness = self._make_player_harness(consumer=broken_consumer)
        with _capture_logs() as logs:
            asyncio.run(harness.submit("player-1", "callback-error", "Wait here"))
        self.assertEqual(len(harness.receipt_events()), 1)
        self.assertEqual(harness.receipt_events()[0][1]["status"], "accepted")
        self.assertEqual(harness.runtime_queue.qsize(), 1)
        self._assert_no_sensitive_values(harness, logs.getvalue())

    def test_player_app_registrations_have_no_ack_cut_control_surface(self) -> None:
        source_path = PROJECT_ROOT / "web" / "extensions" / "player" / "app.py"
        source = source_path.read_text(encoding="ascii")
        tree = ast.parse(source)
        registered_keys: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value = node.value
            if not isinstance(value, ast.Dict):
                continue
            target_names: list[str] = []
            targets: Iterable[ast.expr]
            if isinstance(node, ast.Assign):
                targets = node.targets
            else:
                targets = (node.target,)
            for target in targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr in {"_route_handlers", "_socket_event_handlers"}
                ):
                    target_names.append(target.attr)
            if target_names:
                registered_keys.extend(
                    key.value
                    for key in value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                )

        self.assertTrue(registered_keys)
        self.assertFalse(any("/api/n4/host" in key for key in registered_keys))
        self.assertFalse(any("cut-ack" in key or "host.cut" in key for key in registered_keys))
        self.assertFalse(
            any(path.startswith("/api/n4/host") for _method, path in PLAYER_HTTP_ALLOWLIST)
        )
        self.assertFalse(any("n4.host" in event for event in PLAYER_SOCKET_EVENT_ALLOWLIST))

    def test_host_factory_injects_the_registered_r2_consumer(self) -> None:
        source_path = PROJECT_ROOT / "web" / "web_interface.py"
        tree = ast.parse(source_path.read_text(encoding="ascii"))
        factory = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "create_player_runtime_gateway"
        )
        gateway_calls = [
            node
            for node in ast.walk(factory)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "PlayerRuntimeGateway"
        ]
        self.assertEqual(len(gateway_calls), 1)
        self.assertTrue(
            any(
                keyword.arg == "ack_cut_consumer"
                and isinstance(keyword.value, ast.Name)
                and keyword.value.id == "consume_armed_ack_cut"
                for keyword in gateway_calls[0].keywords
            )
        )
        imports_consumer = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "web.extensions.n4_host_controls"
            and any(alias.name == "consume_armed_ack_cut" for alias in node.names)
            for node in tree.body
        )
        self.assertTrue(imports_consumer)


if __name__ == "__main__":
    unittest.main()
