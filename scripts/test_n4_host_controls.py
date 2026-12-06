# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free negative and contract tests for guarded N4 host controls."""

from __future__ import annotations

import copy
import hashlib
import importlib
import io
import json
import logging
import os
import queue
import signal
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest import mock

from flask import Flask

from web.extensions.n4_host_controls import (
    PROCESS_START_BINDINGS,
    register_n4_host_controls,
)
from web.extensions.n4_host_controls.guards import (
    HOST_CONTROL_PATHS,
    CopyIdentity,
    MAX_REQUEST_BYTES,
)
from web.extensions.n4_host_controls.ledger import ControlError
from web.extensions.n4_host_controls.types import HostControlServices


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
TEST_TOKEN = "T" * 43
TEST_CREDENTIAL = "n4-player-credential-fixture"
RAW_CHARACTER_STATE = "CANONICAL_RAW_CHARACTER_STATE_DO_NOT_LEAK"
RAW_ENCOUNTER_STATE = "CANONICAL_RAW_ENCOUNTER_STATE_DO_NOT_LEAK"
RAW_ACTION = "RAW_HOST_ACTION_DO_NOT_LEAK"
SOURCE_SHA = "a" * 40
MANIFEST_SHA256 = "b" * 64
BOOKING_ID = "booking-test-1"
RUN_ID = "run-test-1"
INSTANCE_ID = "n4-instance-test-1"


def _write_json_atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".fixture-write")
    temporary.write_text(
        json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


class _FakeSocket:
    def __init__(
        self,
        peer: str = "127.0.0.1",
        local: str = "127.0.0.1",
        port: int = 8360,
    ) -> None:
        self.peer = peer
        self.local = local
        self.port = port

    def getsockname(self) -> tuple[str, int]:
        return self.local, self.port

    def getpeername(self) -> tuple[str, int]:
        return self.peer, 50000


class _StreamingInput:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.bytes_read = 0

    def read(self, count: int) -> bytes:
        result = self.payload[:count]
        self.payload = self.payload[len(result) :]
        self.bytes_read += len(result)
        return result


class HostControlFixture(unittest.TestCase):
    def setUp(self) -> None:
        (REPOSITORY_ROOT / "tmp").mkdir(parents=True, exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="n4-host-controls-",
            dir=str(REPOSITORY_ROOT / "tmp"),
        )
        self.checkout = Path(self.temp_dir.name) / "checkout"
        self.checkout.mkdir()
        (self.checkout / ".git").write_text("fixture git marker", encoding="ascii")
        self.root = self.checkout / "tmp" / "combat_capture"
        (self.root / "modules" / "Capture_Arena").mkdir(parents=True)
        (self.root / "modules" / "Booked_Test_Adventure").mkdir(parents=True)
        (self.root / "characters").mkdir()
        (self.root / "modules" / "encounters").mkdir(parents=True)
        self.party_path = self.root / "party_tracker.json"
        self.character_names: list[str] = []
        self.character_paths: dict[str, Path] = {}
        self.processing = False
        self.runtime_queue: queue.Queue[str] = queue.Queue(maxsize=1)
        self._party_lock = threading.RLock()
        self._seed_canonical_files("1pc")
        self._write_token()
        self._write_marker()
        self.services = self._services()
        self.app = Flask("n4-host-controls-test", static_folder=None)
        self.assertTrue(self._register(self.app, self.services, enabled=True))
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _process_bindings(self) -> dict[str, str]:
        return {
            "booking_id": BOOKING_ID,
            "run_id": RUN_ID,
            "source_sha": SOURCE_SHA,
            "manifest_sha256": MANIFEST_SHA256,
            "instance_id": INSTANCE_ID,
        }

    def _environment(self, *, enabled: bool) -> dict[str, str]:
        return {
            "NEQ_N4_R2_HOST_CONTROLS": "1" if enabled else "0",
            "NEQ_N4_BOOKING_ID": BOOKING_ID,
            "NEQ_N4_RUN_ID": RUN_ID,
            "NEQ_N4_SOURCE_SHA": SOURCE_SHA,
            "NEQ_N4_MANIFEST_SHA256": MANIFEST_SHA256,
            "NEQ_N4_INSTANCE_ID": INSTANCE_ID,
        }

    def _register(
        self,
        app: Flask,
        services: HostControlServices,
        *,
        enabled: bool,
    ) -> bool:
        with mock.patch.dict(os.environ, self._environment(enabled=enabled)):
            module = importlib.reload(
                importlib.import_module("web.extensions.n4_host_controls")
            )
            return module.register_n4_host_controls(app, services)

    def _seed_canonical_files(self, party_shape: str) -> None:
        count = 1 if party_shape == "1pc" else 4
        self.character_names = [f"FixturePC{index}" for index in range(1, count + 1)]
        self.character_paths = {
            name: self.root / "characters" / f"{name}.json"
            for name in self.character_names
        }
        for name, path in self.character_paths.items():
            _write_json_atomic(
                path,
                {
                    "name": name,
                    "hitPoints": 11,
                    "raw_state_sentinel": RAW_CHARACTER_STATE,
                },
            )
        _write_json_atomic(
            self.party_path,
            {
                "module": "Booked Test Adventure",
                "partyMembers": list(self.character_names),
                "active_character": self.character_names[0],
                "active_character_revision": 7,
                "party_revision": 3,
                "active_combat_encounter": "enc-test-1",
                "raw_state_sentinel": RAW_CHARACTER_STATE,
            },
        )
        self.encounter_path = (
            self.root / "modules" / "encounters" / "encounter_enc-test-1.json"
        )
        _write_json_atomic(
            self.encounter_path,
            {"id": "enc-test-1", "raw_state_sentinel": RAW_ENCOUNTER_STATE},
        )

    def _write_token(self, content: str = TEST_TOKEN) -> None:
        path = self.root / ".n4-harness-token"
        if path.is_symlink() or path.exists():
            path.unlink()
        path.write_bytes(content.encode("ascii"))
        os.chmod(path, 0o600)

    def _write_marker(self, *, instance_id: str = INSTANCE_ID) -> None:
        marker = {
            "schema_id": "n4-capture-arena.v1",
            "booking_id": BOOKING_ID,
            "run_id": RUN_ID,
            "source_sha": SOURCE_SHA,
            "manifest_sha256": MANIFEST_SHA256,
            "instance_id": instance_id,
            "fixture_id": "Capture_Arena",
            "resolved_real_path": str(self.root.resolve()),
            "host_port": 8360,
            "player_port": 8370,
        }
        (self.root / ".n4-capture-arena.json").write_text(
            json.dumps(marker, ensure_ascii=True, sort_keys=True),
            encoding="utf-8",
        )

    def _services(self) -> HostControlServices:
        def get_party_tracker() -> dict[str, Any]:
            value = _read_json(self.party_path)
            if not isinstance(value, dict):
                raise ValueError("fixture party tracker unavailable")
            return value

        def read_active_pc_state() -> tuple[str, int]:
            party = get_party_tracker()
            return (
                party["active_character"],
                party["active_character_revision"],
            )

        def get_character_state(name: str) -> dict[str, Any] | None:
            path = self.character_paths.get(name)
            value = _read_json(path) if path is not None else None
            return value if isinstance(value, dict) else None

        def get_party_character_states(
            party: Any,
        ) -> dict[str, dict[str, Any]]:
            return {
                name: state
                for name in party["partyMembers"]
                if (state := get_character_state(name)) is not None
            }

        def update_party_tracker(mutator: Any) -> dict[str, Any]:
            with self._party_lock:
                party = get_party_tracker()
                mutator(party)
                _write_json_atomic(self.party_path, party)
                return get_party_tracker()

        return HostControlServices(
            runtime_root=self.root,
            get_party_tracker=get_party_tracker,
            read_active_pc_state=read_active_pc_state,
            get_party_character_states=get_party_character_states,
            get_character_state=get_character_state,
            update_party_tracker=update_party_tracker,
            runtime_queue=self.runtime_queue,
            busy_probe=lambda: self.processing,
        )

    def _request(
        self,
        client: Any | None = None,
        *,
        path: str = "/api/n4/host/snapshot",
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        host: str = "127.0.0.1:8360",
        remote_addr: str = "127.0.0.1",
        peer: str = "127.0.0.1",
        local: str = "127.0.0.1",
        local_port: int = 8360,
        query_string: str = "",
    ) -> Any:
        selected = client or self.client
        request_headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
        if method == "POST":
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        url = path + (f"?{query_string}" if query_string else "")
        return selected.open(
            url,
            method=method,
            data=body,
            headers=request_headers,
            base_url=f"http://{host}",
            environ_overrides={
                "REMOTE_ADDR": remote_addr,
                "werkzeug.socket": _FakeSocket(peer=peer, local=local, port=local_port),
            },
        )

    def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        request_id: str | None = None,
        headers: dict[str, str] | None = None,
        client: Any | None = None,
    ) -> Any:
        value = dict(payload)
        if request_id is not None:
            value["requestId"] = request_id
        return self._request(
            client=client,
            path=path,
            method="POST",
            body=json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode(
                "ascii"
            ),
            headers=headers,
        )

    def _state_file_bytes(self) -> dict[str, bytes]:
        paths = [self.party_path, self.encounter_path, *self.character_paths.values()]
        return {str(path.relative_to(self.root)): path.read_bytes() for path in paths}

    def _assert_unavailable(self, response: Any) -> None:
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_data(), b'{"error":"unavailable"}')
        self.assertEqual(response.headers.get("Content-Type"), "application/json")
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")

    def _assert_no_secrets(
        self,
        response: Any,
        logs: str,
        *,
        extra: tuple[str, ...] = (),
    ) -> None:
        corpus = (
            response.get_data(as_text=True)
            + "\n"
            + str(dict(response.headers))
            + "\n"
            + logs
        )
        party = _read_json(self.party_path)
        markers: list[str] = []
        if isinstance(party, dict):
            canaries = party.get("n4_host_canaries", {})
            if isinstance(canaries, dict):
                for record in canaries.values():
                    if isinstance(record, dict):
                        values = record.get("markers", [])
                        if isinstance(values, list):
                            markers.extend(
                                value for value in values if isinstance(value, str)
                            )
        forbidden = (
            TEST_TOKEN,
            TEST_CREDENTIAL,
            RAW_CHARACTER_STATE,
            RAW_ENCOUNTER_STATE,
            RAW_ACTION,
            *markers,
            *extra,
        )
        for value in forbidden:
            if value:
                self.assertNotIn(value, corpus)

    def _capture_logs(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root_logger = logging.getLogger()
        prior_level = root_logger.level
        root_logger.setLevel(logging.DEBUG)
        root_logger.addHandler(handler)
        return stream, handler, root_logger, prior_level

    def _stop_log_capture(self, capture: tuple[Any, ...]) -> str:
        stream, handler, root_logger, prior_level = capture
        root_logger.removeHandler(handler)
        root_logger.setLevel(prior_level)
        handler.flush()
        return stream.getvalue()


class N4HostControlTests(HostControlFixture):
    def test_process_start_flag_is_captured_and_unset_registers_no_routes(self) -> None:
        app = Flask("n4-disabled-test", static_folder=None)
        self.assertFalse(self._register(app, self.services, enabled=False))
        self.assertEqual({rule.rule for rule in app.url_map.iter_rules()}, set())
        with mock.patch.dict(os.environ, {"NEQ_N4_R2_HOST_CONTROLS": "1"}):
            response = app.test_client().get("/api/n4/host/snapshot")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_data(), b'{"error":"unavailable"}')
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_process_start_bindings_are_captured_once(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                **self._environment(enabled=True),
                "NEQ_N4_RUN_ID": RUN_ID,
            },
        ):
            module = importlib.reload(
                importlib.import_module("web.extensions.n4_host_controls")
            )
            with mock.patch.dict(os.environ, {"NEQ_N4_RUN_ID": "changed-later"}):
                self.assertEqual(module.PROCESS_START_BINDINGS["run_id"], RUN_ID)

    def test_enabled_registration_has_only_the_five_d16_paths(self) -> None:
        registered = {
            rule.rule
            for rule in self.app.url_map.iter_rules()
            if rule.rule.startswith("/api/n4/host/")
        }
        self.assertEqual(registered, set(HOST_CONTROL_PATHS))
        self.assertEqual(
            {
                path: {
                    method
                    for rule in self.app.url_map.iter_rules()
                    if rule.rule == path
                    for method in rule.methods & {"GET", "POST"}
                }
                for path in registered
            },
            {
                path: {contract[0]}
                for path, contract in HOST_CONTROL_PATHS.items()
            },
        )

    def test_wrong_root_and_installed_campaign_fail_uniformly(self) -> None:
        for bad_root in (
            self.checkout,
            self.checkout / "modules" / "Capture_Arena",
        ):
            with self.subTest(root=str(bad_root)):
                if bad_root.name == "Capture_Arena":
                    bad_root.mkdir(parents=True, exist_ok=True)
                bad_services = copy.copy(self.services)
                object.__setattr__(bad_services, "runtime_root", bad_root)
                app = Flask("n4-bad-root-test", static_folder=None)
                self.assertFalse(self._register(app, bad_services, enabled=True))
                response = self._request(app.test_client())
                self._assert_unavailable(response)
                self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_non_capture_arena_copy_and_symlink_root_fail_uniformly(self) -> None:
        wrong_root = self.checkout / "tmp" / "other"
        wrong_root.mkdir(parents=True)
        (wrong_root / "modules" / "Capture_Arena").mkdir(parents=True)
        wrong_services = copy.copy(self.services)
        object.__setattr__(wrong_services, "runtime_root", wrong_root)
        app = Flask("n4-wrong-copy-test", static_folder=None)
        self.assertFalse(self._register(app, wrong_services, enabled=True))
        self._assert_unavailable(self._request(app.test_client()))

        linked = self.checkout.parent / "other-checkout" / "tmp" / "combat_capture"
        linked.parent.mkdir(parents=True, exist_ok=True)
        linked.symlink_to(self.root, target_is_directory=True)
        linked_services = copy.copy(self.services)
        object.__setattr__(linked_services, "runtime_root", linked)
        linked_app = Flask("n4-symlink-copy-test", static_folder=None)
        self.assertFalse(self._register(linked_app, linked_services, enabled=True))
        self._assert_unavailable(self._request(linked_app.test_client()))

    def test_8357_player_listener_non_loopback_peer_and_host_fail_uniformly(self) -> None:
        cases = (
            {
                "host": "127.0.0.1:8357",
                "local_port": 8357,
            },
            {
                "host": "127.0.0.1:8370",
                "local_port": 8370,
            },
            {
                "host": "127.0.0.1:8360",
                "remote_addr": "192.0.2.10",
                "peer": "192.0.2.10",
            },
            {"host": "localhost:8360"},
            {"host": "127.0.0.1"},
            {"host": "192.0.2.10:8360"},
            {"local": "0.0.0.0"},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                self._assert_unavailable(self._request(**kwargs))
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_forwarded_tunnel_and_proxy_headers_fail_uniformly(self) -> None:
        for header_name in (
            "Forwarded",
            "X-Forwarded-For",
            "X-Forwarded-Proto",
            "X-Real-IP",
            "X-Original-Host",
            "Via",
            "Proxy-Authorization",
            "X-Ngrok-Trace-Id",
            "X-Tunnel-Source",
        ):
            with self.subTest(header=header_name):
                self._assert_unavailable(
                    self._request(headers={header_name: "untrusted"})
                )

    def test_harness_token_and_file_boundaries_fail_uniformly(self) -> None:
        self._assert_unavailable(
            self._request(headers={"Authorization": ""})
        )
        self._assert_unavailable(
            self._request(headers={"Authorization": f"Bearer {'X' * 43}"})
        )
        self._assert_unavailable(
            self._request(headers={"Authorization": f"Bearer {TEST_TOKEN[:8]}"})
        )

        token_path = self.root / ".n4-harness-token"
        os.chmod(token_path, 0o640)
        self._assert_unavailable(self._request())
        os.chmod(token_path, 0o600)

        token_path.unlink()
        outside_token = self.checkout / ".outside-token"
        outside_token.write_text(TEST_TOKEN, encoding="ascii")
        os.chmod(outside_token, 0o600)
        token_path.symlink_to(outside_token)
        self._assert_unavailable(self._request())
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_marker_identity_mismatch_and_installed_campaign_path_refuse(self) -> None:
        marker_path = self.root / ".n4-capture-arena.json"
        original = json.loads(marker_path.read_text(encoding="utf-8"))
        for key, value in (
            ("booking_id", "other-booking"),
            ("run_id", "other-run"),
            ("source_sha", "c" * 40),
            ("manifest_sha256", "d" * 64),
            ("resolved_real_path", str(self.checkout)),
            ("fixture_id", "Installed_Campaign"),
            ("host_port", 8357),
        ):
            altered = dict(original)
            altered[key] = value
            marker_path.write_text(json.dumps(altered), encoding="utf-8")
            with self.subTest(key=key):
                self._assert_unavailable(self._request())
        marker_path.write_text(json.dumps(original), encoding="utf-8")
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_oversized_body_and_bounded_streaming_read(self) -> None:
        oversized = b"{" + b" " * (MAX_REQUEST_BYTES + 10) + b"}"
        before = self._state_file_bytes()
        response = self._request(
            path="/api/n4/host/submit-action",
            method="POST",
            body=oversized,
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.get_json(), {"error": "too_large"})
        self.assertEqual(self.runtime_queue.qsize(), 0)
        self.assertEqual(self._state_file_bytes(), before)

        stream = _StreamingInput(b"x" * (MAX_REQUEST_BYTES * 4))
        with self.app.test_request_context(
            "/api/n4/host/submit-action",
            method="POST",
            headers={"Content-Type": "application/json"},
        ) as context:
            context.request.environ["wsgi.input"] = stream
            context.request.environ["CONTENT_LENGTH"] = ""
            context.request.environ["QUERY_STRING"] = ""
            with self.assertRaises(ControlError) as raised:
                self.app.extensions["n4_host_controls"].guard.parse_request(
                    context.request,
                    "/api/n4/host/submit-action",
                    "POST",
                )
        self.assertEqual(raised.exception.code, "too_large")
        self.assertEqual(stream.bytes_read, MAX_REQUEST_BYTES + 1)

    def test_strict_json_schema_method_get_body_and_query_rejections(self) -> None:
        path = "/api/n4/host/seed-canaries"
        invalid_bodies = (
            b"{",
            b'{"requestId":"one","requestId":"two","partyShape":"1pc"}',
            b'{"requestId":"one","partyShape":"1pc","extra":true}',
            b'{"requestId":"one","partyShape":[]}',
            b'{"requestId":"bad\\n","partyShape":"1pc"}',
            b"\xff",
        )
        for body in invalid_bodies:
            with self.subTest(body=body):
                response = self._request(path=path, method="POST", body=body)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.get_json(), {"error": "bad_request"})

        wrong_content_type = self._request(
            path=path,
            method="POST",
            body=b'{"requestId":"one","partyShape":"1pc"}',
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(wrong_content_type.status_code, 400)
        wrong_method = self._request(
            path="/api/n4/host/snapshot",
            method="POST",
            body=b"{}",
        )
        self.assertEqual(wrong_method.status_code, 400)
        get_body = self._request(
            path="/api/n4/host/snapshot",
            method="GET",
            body=b"not-empty",
        )
        self.assertEqual(get_body.status_code, 400)
        query = self._request(query_string="unexpected=1")
        self.assertEqual(query.status_code, 400)
        unknown = self._request(path="/api/n4/host/guard-probe")
        self._assert_unavailable(unknown)
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_unknown_r2_path_cannot_bypass_guard_through_an_existing_rule(self) -> None:
        self.app.add_url_rule(
            "/api/n4/host/unapproved",
            endpoint="unapproved_n4_host_route",
            view_func=lambda: "unapproved route reached",
            methods=["GET"],
        )
        response = self._request(path="/api/n4/host/unapproved")
        self._assert_unavailable(response)
        self.assertNotIn(b"unapproved route reached", response.get_data())
        self.assertEqual(self.runtime_queue.qsize(), 0)

    def test_all_guard_refusals_have_identical_status_body_and_headers(self) -> None:
        responses = [
            self._request(headers={"Authorization": ""}),
            self._request(host="localhost:8360"),
            self._request(peer="192.0.2.11", remote_addr="192.0.2.11"),
            self._request(headers={"Forwarded": "for=192.0.2.11"}),
        ]
        baseline_headers = dict(responses[0].headers)
        for response in responses:
            self._assert_unavailable(response)
            self.assertEqual(dict(response.headers), baseline_headers)

    def test_guard_order_stops_before_each_later_stage(self) -> None:
        state = self.app.extensions["n4_host_controls"]
        identity = state.guard.validate_copy_identity()
        self.assertIsNotNone(identity)

        with mock.patch.object(
            state.guard, "validate_copy_identity", return_value=None
        ), mock.patch.object(state.guard, "validate_listener") as listener, mock.patch.object(
            state.guard, "authenticate"
        ) as authenticate, mock.patch.object(state.guard, "parse_request") as parse:
            self._assert_unavailable(self._request())
            listener.assert_not_called()
            authenticate.assert_not_called()
            parse.assert_not_called()

        with mock.patch.object(
            state.guard, "validate_copy_identity", return_value=identity
        ), mock.patch.object(
            state.guard, "validate_listener", return_value=False
        ), mock.patch.object(state.guard, "authenticate") as authenticate, mock.patch.object(
            state.guard, "parse_request"
        ) as parse:
            self._assert_unavailable(self._request())
            authenticate.assert_not_called()
            parse.assert_not_called()

        with mock.patch.object(
            state.guard, "validate_copy_identity", return_value=identity
        ), mock.patch.object(
            state.guard, "validate_listener", return_value=True
        ), mock.patch.object(
            state.guard, "authenticate", return_value=False
        ), mock.patch.object(state.guard, "parse_request") as parse:
            self._assert_unavailable(self._request())
            parse.assert_not_called()

        with mock.patch.object(
            state.guard, "parse_request", side_effect=ControlError("bad_request")
        ), mock.patch.object(state.ledger, "execute") as execute:
            response = self._post_json(
                "/api/n4/host/submit-action",
                {"action": "x"},
                request_id="guard-order",
            )
            self.assertEqual(response.status_code, 400)
            execute.assert_not_called()

    def test_snapshot_is_exact_redacted_and_byte_read_only_for_one_and_four_pcs(self) -> None:
        for shape in ("1pc", "4pc"):
            with self.subTest(party_shape=shape):
                if shape == "4pc":
                    self._seed_canonical_files(shape)
                self._write_marker()
                before = self._state_file_bytes()
                capture = self._capture_logs()
                response = self._request()
                logs = self._stop_log_capture(capture)
                self.assertEqual(response.status_code, 200)
                snapshot = response.get_json()
                self.assertEqual(
                    set(snapshot),
                    {
                        "party_sha256",
                        "character_sha256s",
                        "encounter_sha256s",
                        "receipts",
                        "revisions",
                        "instance_id",
                        "session_epoch_hash",
                        "active_character_hash",
                        "processing_state",
                        "event_order_hash",
                        "mutation_count",
                        "roster_count",
                    },
                )
                self.assertEqual(snapshot["roster_count"], 1 if shape == "1pc" else 4)
                self.assertEqual(
                    set(snapshot["character_sha256s"]),
                    {
                        f"character_{index:03d}"
                        for index in range(1, snapshot["roster_count"] + 1)
                    },
                )
                self.assertEqual(
                    set(snapshot["revisions"]),
                    {
                        "active_character_revision",
                        "party_revision",
                        "encounter_revision",
                    },
                )
                for digest in (
                    snapshot["party_sha256"],
                    *snapshot["character_sha256s"].values(),
                    *snapshot["encounter_sha256s"].values(),
                    snapshot["session_epoch_hash"],
                    snapshot["active_character_hash"],
                    snapshot["event_order_hash"],
                ):
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")
                self.assertEqual(snapshot["instance_id"], INSTANCE_ID)
                self.assertEqual(snapshot["processing_state"], "idle")
                self.assertEqual(self._state_file_bytes(), before)
                self._assert_no_secrets(response, logs)

    def test_snapshot_resolves_booked_encounter_from_non_capture_arena_module(self) -> None:
        from utils.file_operations import safe_read_json
        from utils.module_path_manager import ModulePathManager

        resolved_modules: list[tuple[str | None, str]] = []

        class RecordingPathManager:
            def __init__(self, module_name: str | None = None) -> None:
                self._delegate = ModulePathManager(module_name)
                self.module_name = module_name

            def get_encounter_path_from_id(self, encounter_id: str) -> str:
                resolved_modules.append((self.module_name, encounter_id))
                return self._delegate.get_encounter_path_from_id(encounter_id)

        with (
            mock.patch(
                "utils.module_path_manager.ModulePathManager",
                RecordingPathManager,
            ),
            mock.patch(
                "utils.file_operations.safe_read_json",
                wraps=safe_read_json,
            ) as read_json,
        ):
            response = self._request()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            resolved_modules,
            [("Booked_Test_Adventure", "enc-test-1")],
        )
        self.assertIn(
            mock.call(str(self.encounter_path.resolve())),
            read_json.call_args_list,
        )

    def test_snapshot_fails_closed_when_booked_encounter_cannot_be_resolved(self) -> None:
        party = _read_json(self.party_path)
        self.assertIsInstance(party, dict)

        cases = (
            ("unsafe module", {"module": "../outside"}),
            ("missing encounter", {"active_combat_encounter": "missing-encounter"}),
            ("invalid encounter id", {"active_combat_encounter": "../outside"}),
        )
        for label, update in cases:
            with self.subTest(case=label):
                changed_party = dict(party)
                changed_party.update(update)
                _write_json_atomic(self.party_path, changed_party)
                self._assert_unavailable(self._request())

        _write_json_atomic(self.party_path, party)

    def test_seed_canaries_uses_canonical_party_writer_and_replays_once(self) -> None:
        before = self._state_file_bytes()
        payload = {"partyShape": "1pc"}
        first = self._post_json(
            "/api/n4/host/seed-canaries", payload, request_id="seed-one"
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(set(first.get_json()), {"kind", "handle"})
        self.assertEqual(first.get_json()["kind"], "canary-handle")
        self.assertRegex(first.get_json()["handle"], r"^[A-Za-z0-9_-]{1,128}$")
        after_seed = self._state_file_bytes()
        self.assertNotEqual(after_seed, before)

        party = _read_json(self.party_path)
        self.assertIsInstance(party, dict)
        marker_record = party["n4_host_canaries"]["1pc"]
        markers = tuple(marker_record["markers"])
        self.assertEqual(len(markers), 1)
        capture = self._capture_logs()
        replay = self._post_json(
            "/api/n4/host/seed-canaries", payload, request_id="seed-one"
        )
        logs = self._stop_log_capture(capture)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.get_json(), first.get_json())
        self.assertEqual(self._state_file_bytes(), after_seed)
        self._assert_no_secrets(first, logs, extra=markers)
        self._assert_no_secrets(replay, logs, extra=markers)

        changed = self._post_json(
            "/api/n4/host/seed-canaries",
            {"partyShape": "4pc"},
            request_id="seed-one",
        )
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.get_json(), {"error": "replay"})
        second_id_same_shape = self._post_json(
            "/api/n4/host/seed-canaries",
            {"partyShape": "1pc"},
            request_id="seed-two",
        )
        self.assertEqual(second_id_same_shape.status_code, 409)
        self.assertEqual(self._state_file_bytes(), after_seed)

    def test_snapshot_seed_and_submit_support_both_contract_party_shapes(self) -> None:
        for shape in ("1pc", "4pc"):
            with self.subTest(party_shape=shape):
                self._seed_canonical_files(shape)
                self._write_marker()
                snapshot = self._request().get_json()
                self.assertEqual(snapshot["roster_count"], 1 if shape == "1pc" else 4)

                seeded = self._post_json(
                    "/api/n4/host/seed-canaries",
                    {"partyShape": shape},
                    request_id=f"seed-{shape}",
                )
                self.assertEqual(seeded.status_code, 200)
                party = _read_json(self.party_path)
                self.assertEqual(
                    len(party["n4_host_canaries"][shape]["markers"]),
                    1 if shape == "1pc" else 4,
                )
                # Seed and submit are deliberately separate fixture sessions.
                self.runtime_queue = queue.Queue(maxsize=1)
                self.services = self._services()
                self.app = Flask(f"n4-host-controls-{shape}", static_folder=None)
                self.assertTrue(self._register(self.app, self.services, enabled=True))
                self.client = self.app.test_client()
                submitted = self._post_json(
                    "/api/n4/host/submit-action",
                    {"action": f"do-{shape}"},
                    request_id=f"submit-{shape}",
                )
                self.assertEqual(submitted.status_code, 200)
                self.assertEqual(
                    set(submitted.get_json()),
                    {
                        "accepted",
                        "applied",
                        "duplicate",
                        "busy",
                        "revision_after",
                        "mutation_count_after",
                    },
                )

    def test_submit_action_replay_and_changed_body_use_queue_once(self) -> None:
        payload = {"action": RAW_ACTION}
        first = self._post_json(
            "/api/n4/host/submit-action", payload, request_id="action-one"
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()["applied"], True)
        self.assertEqual(self.runtime_queue.qsize(), 1)
        capture = self._capture_logs()
        replay = self._post_json(
            "/api/n4/host/submit-action", payload, request_id="action-one"
        )
        logs = self._stop_log_capture(capture)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.get_json()["duplicate"], True)
        self.assertEqual(replay.get_json()["applied"], False)
        self.assertEqual(replay.get_json()["mutation_count_after"], 1)
        self.assertEqual(self.runtime_queue.qsize(), 1)

        changed = self._post_json(
            "/api/n4/host/submit-action",
            {"action": "different-action"},
            request_id="action-one",
        )
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.get_json(), {"error": "replay"})
        self._assert_no_secrets(first, logs, extra=(RAW_ACTION,))
        self._assert_no_secrets(replay, logs, extra=(RAW_ACTION,))

    def test_concurrent_same_id_coalesces_and_conflicting_body_does_not_enqueue(self) -> None:
        barrier = threading.Barrier(2)

        def submit(action: str) -> tuple[int, dict[str, Any]]:
            client = self.app.test_client()
            barrier.wait()
            response = self._post_json(
                "/api/n4/host/submit-action",
                {"action": action},
                request_id="concurrent-action",
            )
            return response.status_code, response.get_json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            same = list(executor.map(lambda _index: submit("shared-action"), range(2)))
        self.assertEqual([result[0] for result in same], [200, 200])
        self.assertEqual(self.runtime_queue.qsize(), 1)
        self.assertEqual(
            sorted(result[1]["duplicate"] for result in same),
            [False, True],
        )

        self.runtime_queue = queue.Queue(maxsize=1)
        self.services = self._services()
        self.app = Flask("n4-conflicting-action-test", static_folder=None)
        self.assertTrue(self._register(self.app, self.services, enabled=True))
        self.client = self.app.test_client()
        barrier = threading.Barrier(2)

        def conflicting(action: str) -> int:
            client = self.app.test_client()
            barrier.wait()
            return self._post_json(
                "/api/n4/host/submit-action",
                {"action": action},
                request_id="conflicting-action",
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(
                executor.map(conflicting, ("action-alpha", "action-beta"))
            )
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(self.runtime_queue.qsize(), 1)

    def test_cut_ack_is_one_memory_only_one_shot_and_exact_replay(self) -> None:
        before = self._state_file_bytes()
        payload = {}
        first = self._post_json(
            "/api/n4/host/cut-ack-next-submission", payload, request_id="cut-one"
        )
        replay = self._post_json(
            "/api/n4/host/cut-ack-next-submission", payload, request_id="cut-one"
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json(), {"cut": True})
        self.assertEqual(replay.get_json(), {"cut": True})
        self.assertTrue(self.app.extensions["n4_host_controls"].ledger.cut_armed)
        self.assertEqual(self._state_file_bytes(), before)

        conflict = self._post_json(
            "/api/n4/host/cut-ack-next-submission",
            {},
            request_id="cut-two",
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertIn(conflict.get_json(), ({"error": "busy"}, {"error": "conflict"}))
        self.assertEqual(self._state_file_bytes(), before)

    def test_concurrent_conflicting_cut_and_restart_operations_are_serialized(self) -> None:
        barrier = threading.Barrier(2)

        def cut(request_id: str) -> int:
            client = self.app.test_client()
            barrier.wait()
            return self._post_json(
                "/api/n4/host/cut-ack-next-submission",
                {},
                request_id=request_id,
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            cut_statuses = list(executor.map(cut, ("cut-a", "cut-b")))
        self.assertEqual(sorted(cut_statuses), [200, 409])

        self.runtime_queue = queue.Queue(maxsize=1)
        self.services = self._services()
        self.app = Flask("n4-concurrent-restart-test", static_folder=None)
        self.assertTrue(self._register(self.app, self.services, enabled=True))
        self.client = self.app.test_client()
        barrier = threading.Barrier(2)
        with mock.patch("web.extensions.n4_host_controls.types.os.kill") as kill:
            def restart(request_id: str) -> tuple[int, Any]:
                client = self.app.test_client()
                barrier.wait()
                response = self._post_json(
                    "/api/n4/host/restart-owned-server",
                    {"instanceId": INSTANCE_ID},
                    request_id=request_id,
                )
                result = (response.status_code, response.get_json())
                response.close()
                return result

            with ThreadPoolExecutor(max_workers=2) as executor:
                restart_results = list(
                    executor.map(restart, ("restart-a", "restart-b"))
                )
            self.assertEqual(sorted(status for status, _result in restart_results), [200, 409])
            kill.assert_called_once_with(os.getpid(), signal.SIGTERM)

    def test_restart_requires_current_instance_and_never_accepts_a_pid(self) -> None:
        state_files = self._state_file_bytes()
        with mock.patch("web.extensions.n4_host_controls.types.os.kill") as kill:
            wrong_instance = self._post_json(
                "/api/n4/host/restart-owned-server",
                {"instanceId": "different-instance"},
                request_id="restart-wrong-instance",
            )
            self.assertEqual(wrong_instance.status_code, 409)
            with_pid = self._post_json(
                "/api/n4/host/restart-owned-server",
                {"instanceId": INSTANCE_ID, "pid": os.getpid() + 1000},
                request_id="restart-with-pid",
            )
            self.assertEqual(with_pid.status_code, 400)
            self.assertEqual(self._state_file_bytes(), state_files)
            kill.assert_not_called()

            marker = json.loads(
                (self.root / ".n4-capture-arena.json").read_text(encoding="utf-8")
            )
            marker["instance_id"] = "altered-instance"
            (self.root / ".n4-capture-arena.json").write_text(
                json.dumps(marker), encoding="utf-8"
            )
            altered = self._post_json(
                "/api/n4/host/restart-owned-server",
                {"instanceId": INSTANCE_ID},
                request_id="restart-altered-marker",
            )
            self._assert_unavailable(altered)
            kill.assert_not_called()

    def test_restart_refuses_when_the_current_process_is_not_the_owned_process(self) -> None:
        with mock.patch("web.extensions.n4_host_controls.types.os.kill") as kill:
            with mock.patch(
                "web.extensions.n4_host_controls.routes.os.getpid",
                return_value=os.getpid() + 1,
            ):
                response = self._post_json(
                    "/api/n4/host/restart-owned-server",
                    {"instanceId": INSTANCE_ID},
                    request_id="restart-wrong-process",
                )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json(), {"error": "conflict"})
        kill.assert_not_called()

    def test_valid_restart_maps_projection_and_exact_replay_signals_once(self) -> None:
        body = {"instanceId": INSTANCE_ID}
        before_state = self._state_file_bytes()
        with mock.patch("web.extensions.n4_host_controls.types.os.kill") as kill:
            first = self._post_json(
                "/api/n4/host/restart-owned-server",
                body,
                request_id="restart-one",
            )
            self.assertEqual(first.status_code, 200)
            result = first.get_json()
            self.assertEqual(
                set(result),
                {
                    "instance_id_sha256",
                    "running_count",
                    "stopped_count",
                    "restarted",
                },
            )
            self.assertEqual(
                result["instance_id_sha256"],
                hashlib.sha256(INSTANCE_ID.encode("ascii")).hexdigest(),
            )
            self.assertEqual(result["running_count"], 1)
            self.assertEqual(result["stopped_count"], 1)
            self.assertTrue(result["restarted"])
            first.close()

            replay = self._post_json(
                "/api/n4/host/restart-owned-server",
                body,
                request_id="restart-one",
            )
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.get_json(), result)
            replay.close()
            self.assertEqual(self._state_file_bytes(), before_state)
            kill.assert_called_once_with(os.getpid(), signal.SIGTERM)

    def test_guard_failures_and_successful_endpoints_do_not_log_or_return_secrets(self) -> None:
        capture = self._capture_logs()
        unauthorized = self._request(headers={"Authorization": ""})
        logs = self._stop_log_capture(capture)
        self._assert_no_secrets(unauthorized, logs)

        capture = self._capture_logs()
        snapshot = self._request()
        logs = self._stop_log_capture(capture)
        self._assert_no_secrets(snapshot, logs)

        capture = self._capture_logs()
        seeded = self._post_json(
            "/api/n4/host/seed-canaries",
            {"partyShape": "1pc"},
            request_id="secret-scan-seed",
        )
        logs = self._stop_log_capture(capture)
        self._assert_no_secrets(seeded, logs)
        party = _read_json(self.party_path)
        markers = tuple(party["n4_host_canaries"]["1pc"]["markers"])
        self.assertTrue(markers)

        capture = self._capture_logs()
        submitted = self._post_json(
            "/api/n4/host/submit-action",
            {"action": RAW_ACTION},
            request_id="secret-scan-action",
        )
        logs = self._stop_log_capture(capture)
        self._assert_no_secrets(submitted, logs, extra=markers)

    def test_invalid_token_precedes_parse_and_replay_admission(self) -> None:
        state = self.app.extensions["n4_host_controls"]
        with mock.patch.object(
            state.guard, "parse_request", side_effect=AssertionError("parsed")
        ), mock.patch.object(
            state.ledger, "execute", side_effect=AssertionError("admitted")
        ):
            response = self._request(
                path="/api/n4/host/submit-action",
                method="POST",
                body=b"not-json",
                headers={"Authorization": f"Bearer {'X' * 43}"},
            )
        self._assert_unavailable(response)

    def test_wrong_copy_guard_precedes_listener_token_and_body_work(self) -> None:
        state = self.app.extensions["n4_host_controls"]
        with mock.patch.object(
            state.guard, "validate_copy_identity", return_value=None
        ), mock.patch.object(
            state.guard, "validate_listener", side_effect=AssertionError("listener")
        ), mock.patch.object(
            state.guard, "authenticate", side_effect=AssertionError("token")
        ), mock.patch.object(
            state.guard, "parse_request", side_effect=AssertionError("body")
        ):
            response = self._request(
                path="/api/n4/host/submit-action",
                method="POST",
                body=b"not-json",
            )
        self._assert_unavailable(response)


if __name__ == "__main__":
    unittest.main()
