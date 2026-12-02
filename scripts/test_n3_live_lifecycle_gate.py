# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Offline tests for the frozen N3 live lifecycle driver core."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import http.client
import importlib.util
import io
import json
import math
import os
import signal
import shutil
import socket
import shlex
import ssl
import struct
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Mapping
from unittest.mock import patch

import scripts.n3_lifecycle_gate as preflight_gate
import scripts.n3_live_lifecycle_gate as gate
from scripts.short_scratch_support import make_short_scratch
from web.extensions.opentunnel_sharing import identity_bootstrap
import web.extensions.opentunnel_sharing.profile_state as profile_state_module
from web.extensions.opentunnel_sharing.cleanup import (
    OwnedProcessRecord,
    write_owner_record,
)
from web.extensions.opentunnel_sharing.identity_bootstrap import Observation
from web.extensions.opentunnel_sharing.profile_state import (
    ProfileLayout,
    ProfileState,
    prepare_profile,
)
from web.extensions.opentunnel_sharing.service import (
    SharingServiceStatus,
    _initial_snapshot,
)
from web.extensions.player.contracts import make_snapshot_envelope
from web.routes.player_sharing_routes import _status_projection


TEST_SHA = "a" * 40
TEST_RUN_ID = "n3-20261111-test-run"
TEST_BOOKING = "n3-booking-test"
TEST_NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
REAL_SOCKETIO_CLIENT = gate.socketio.Client
ATTEMPT22_PROVIDER_LEDGER_FIXTURE = """\
{"budget":2,"event":"header","run_id":"n3-20261130-attempt22","schema_version":1}
{"budget":2,"event":"activated","pid":50793,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:06:16Z","transport_guard":"httpx-client-single-request"}
{"budget":2,"event":"reservation","host":"[REDACTED]","method":"POST","path":"/api/v1/chat/completions","pid":50793,"reservation_number":1,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:07:04Z"}
{"budget":2,"event":"reservation","host":"[REDACTED]","method":"POST","path":"/api/v1/chat/completions","pid":50793,"reservation_number":2,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:07:07Z"}
{"budget":2,"event":"activated","pid":51778,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:07:11Z","transport_guard":"httpx-client-single-request"}
{"budget":2,"event":"refusal","host":"[REDACTED]","method":"POST","path":"/api/v1/chat/completions","pid":51778,"reason":"budget_exhausted","reservation_number":3,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:07:11Z"}
{"budget":2,"event":"refusal","host":"[REDACTED]","method":"POST","path":"/api/v1/chat/completions","pid":50793,"reason":"budget_exhausted","reservation_number":3,"run_id":"n3-20261130-attempt22","schema_version":1,"timestamp_utc":"2026-11-30T07:07:12Z"}
"""
RECORDED_ATTEMPT11_STARTUP_TELEMETRY_FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "n3_attempt11_startup_telemetry.jsonl"
)


class FakePortInspector:
    def __init__(self) -> None:
        self.host_pid: int | None = None
        self.host_pids: tuple[int, ...] | None = None
        self.busy_ports: set[int] = set()
        self.seen: list[int] = []

    def inspect(self, port: int) -> preflight_gate.PortObservation:
        self.seen.append(port)
        if port in self.busy_ports:
            return preflight_gate.PortObservation(port, "occupied", (999,))
        if port == gate.HOST_PORT and self.host_pids is not None:
            return preflight_gate.PortObservation(port, "occupied", self.host_pids)
        if port == gate.HOST_PORT and self.host_pid is not None:
            return preflight_gate.PortObservation(port, "occupied", (self.host_pid,))
        return preflight_gate.PortObservation(port, "free")


class FakeHost:
    def __init__(self, root: Path, sandbox: Path, state_root: Path, run_id: str, ports: FakePortInspector) -> None:
        self.owner_pid = 444
        self.owned_pids: list[int] = []
        self.listener_pids: list[int] = []
        self.state_root = state_root
        self._state_root_identity: tuple[int, int] | None = None
        self._state_parent_identity: tuple[int, int] | None = None
        self._state_parent_created = False
        self.environment = gate.build_host_environment(sandbox, state_root, run_id)
        self.output = gate.ManagedHostOutputCounters()
        self.ports = ports
        self.started = False
        self.stopped = False
        self.root = root
        self.sandbox = sandbox

    def start(self) -> bool:
        if self._state_root_identity is None:
            self._state_parent_created = gate._create_private_state_tree(
                self.state_root
            )
            self._state_root_identity = gate._private_state_tree_identity(
                self.state_root
            )
            self._state_parent_identity = gate._private_state_parent_identity(
                self.state_root.parent
            )
        self.started = True
        self.ports.host_pid = self.owner_pid
        self.owned_pids.append(self.owner_pid)
        self.listener_pids.append(self.owner_pid)
        ledger = Path(self.environment["NEQ_PROVIDER_ATTEMPT_LEDGER"])
        ledger.parent.mkdir(parents=True, exist_ok=True)
        records = [
            {
                "event": "header",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.environment["NEQ_PROVIDER_ATTEMPT_RUN_ID"],
            },
            {
                "event": "activated",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.environment["NEQ_PROVIDER_ATTEMPT_RUN_ID"],
                "transport_guard": "httpx-client-single-request",
                "pid": self.owner_pid,
            },
        ]
        ledger.write_text(
            "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
            encoding="ascii",
        )
        return True

    def stop(self) -> bool:
        self.stopped = True
        self.ports.host_pid = None
        return True

    def stop_graceful(self) -> str:
        self.stop()
        return "graceful"


class FakeApi:
    def __init__(self, status_values: list[Mapping[str, object]] | None = None) -> None:
        self.status_values = list(status_values or [])
        self.calls: list[tuple[str, object]] = []
        self.last_status: Mapping[str, object] = {
            "ok": True,
            "status": {"companion_launches": 0, "identity_up_invocations": 0},
        }

    def get_status(self, *, timeout_seconds: float | None = None) -> gate.HostApiResponse:
        self.calls.append(("GET", "/api/player-sharing/status"))
        if self.status_values:
            self.last_status = self.status_values.pop(0)
        return gate.HostApiResponse(200, self.last_status)

    def post(
        self,
        action: str,
        payload: Mapping[str, object] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> gate.HostApiResponse:
        self.calls.append(("POST", (action, dict(payload or {}))))
        return gate.HostApiResponse(200, {"ok": True, "reason": "stopped"})


class FakeProcess:
    def __init__(self, pid: int = 101, *, term_exits: bool = False) -> None:
        self.pid = pid
        self.stdout = io.BytesIO(b"stdout-secret-sentinel")
        self.stderr = io.BytesIO(b"stderr-secret-sentinel")
        self.returncode: int | None = None
        self.term_exits = term_exits
        self.wait_calls: list[float | None] = []

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls.append(timeout)
        if self.returncode is None:
            raise subprocess.TimeoutExpired("owned-host", timeout)
        return self.returncode


class PassingExecutor:
    def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
        return gate.RowExecutionResult("PASS", "injected-core-test")


class LifecycleFakeApi:
    def __init__(
        self,
        status: Mapping[str, object] | None = None,
        *,
        status_sequence: list[Mapping[str, object]] | None = None,
        on_status=None,
        post_handlers: Mapping[str, object] | None = None,
    ) -> None:
        self.status = dict(status or {})
        self.status_sequence = list(status_sequence or [])
        self.on_status = on_status
        self.post_handlers = dict(post_handlers or {})
        self.status_calls = 0
        self.calls: list[tuple[str, object]] = []
        self.post_timeouts: list[tuple[str, float | None]] = []

    def get_status(self, *, timeout_seconds: float | None = None) -> gate.HostApiResponse:
        self.calls.append(("GET", "/api/player-sharing/status"))
        if self.status_sequence:
            selected = self.status_sequence.pop(0)
        else:
            selected = self.status
        self.status_calls += 1
        if callable(self.on_status):
            self.on_status(selected, self.status_calls)
        return gate.HostApiResponse(200, {"ok": True, "status": dict(selected)})

    def post(
        self,
        action: str,
        payload: Mapping[str, object] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> gate.HostApiResponse:
        clean_payload = dict(payload or {})
        self.calls.append(("POST", (action, clean_payload)))
        self.post_timeouts.append((action, timeout_seconds))
        handler = self.post_handlers.get(action)
        if callable(handler):
            return handler(clean_payload)
        if action == "copy-invitation":
            return gate.HostApiResponse(
                409, {"ok": False, "reason": "invitation_unavailable"}
            )
        return gate.HostApiResponse(
            200,
            {"ok": True, "reason": "ready", "status": self.status},
        )


class FakeHostSocketClient:
    def __init__(self, on_emit, **options: object) -> None:
        self.on_emit = on_emit
        self.options = options
        self.handlers: dict[str, object] = {}
        self.connected = False
        self.connect_args: tuple[object, ...] = ()
        self.connect_kwargs: dict[str, object] = {}
        self.emitted: list[str] = []
        self.disconnect_calls = 0

    def on(self, event: str, handler) -> None:
        self.handlers[event] = handler

    def connect(self, *args: object, **kwargs: object) -> None:
        self.connect_args = args
        self.connect_kwargs = kwargs
        self.connected = True

    def emit(self, event: str) -> None:
        self.emitted.append(event)
        self.on_emit(event, self)

    def trigger(self, event: str, *args: object) -> None:
        handler = self.handlers.get(event)
        if callable(handler):
            handler(*args)

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        self.connected = False


class MappedPortInspector:
    def __init__(
        self, observations: Mapping[int, preflight_gate.PortObservation]
    ) -> None:
        self.observations = dict(observations)
        self.calls: list[int] = []

    def inspect(self, port: int) -> preflight_gate.PortObservation:
        self.calls.append(port)
        return self.observations.get(
            port, preflight_gate.PortObservation(port, "unknown")
        )


class FakeProcessTable:
    def __init__(self, records: tuple[gate.ProcessRecord, ...]) -> None:
        self.records = records
        self.calls = 0

    def snapshot(self) -> tuple[gate.ProcessRecord, ...]:
        self.calls += 1
        return self.records


class FakeIdentityObserver:
    def __init__(self, state: str = "absent") -> None:
        self.state = state

    def service_manager_entries(self, _profile: str) -> Observation:
        return Observation(self.state, "fake", 0)

    def profile_processes(self, _profile: str) -> Observation:
        return Observation(self.state, "fake", 0)

    def helper_processes(self) -> Observation:
        return Observation(self.state, "fake", 0)


class FakeIdentityCommandRunner:
    def __init__(
        self,
        *,
        absent_after_delete: bool = True,
        delete_returncode: int | None = 0,
        status_output: str | None = None,
    ) -> None:
        self.absent_after_delete = absent_after_delete
        self.delete_returncode = delete_returncode
        self.status_output = status_output
        self.deleted = False
        self.calls: list[tuple[tuple[str, ...], dict[str, str], float]] = []

    def __call__(
        self,
        argv: tuple[str, ...],
        environment: Mapping[str, str],
        timeout: float,
    ) -> gate.RunResult:
        self.calls.append((tuple(argv), dict(environment), timeout))
        if argv[-1] == "status":
            if self.status_output is not None:
                output = self.status_output
            elif self.deleted and self.absent_after_delete:
                output = "No tunnel exists for this profile\nService: Stopped\n"
            else:
                output = (
                    "Hostname: identity-fixture.opentunnel.xyz\n"
                    "Tunnel ID: fixture-tunnel-id\n"
                    "Service: Stopped\n"
                )
            return gate.RunResult(0, output)
        if "delete" in argv:
            if self.delete_returncode == 0 and self.absent_after_delete:
                self.deleted = True
            return gate.RunResult(self.delete_returncode, "")
        return gate.RunResult(2, "")


class FakePublicSocket:
    def __init__(self, server: "FakePublicService") -> None:
        self.server = server
        self.connected = False
        self.handlers: dict[tuple[str, str], object] = {}
        self.eio = SimpleNamespace(state="disconnected")
        self.events_received = 0
        self.connect_args: tuple[object, ...] = ()
        self.connect_kwargs: dict[str, object] = {}

    def on(self, event: str, handler, *, namespace: str) -> None:
        self.handlers[(namespace, event)] = handler

    def connect(self, url: str, **kwargs: object) -> None:
        self.connect_args = (url,)
        self.connect_kwargs = dict(kwargs)
        if not self.server.available:
            raise gate.socketio.exceptions.ConnectionError("transport unavailable")
        if kwargs.get("namespaces") == ["/"]:
            headers = kwargs.get("headers")
            cookie = (
                self.server._cookie_value(
                    headers.get("Cookie", ""), "neq_player_session"
                )
                if isinstance(headers, Mapping)
                else None
            )
            if (
                not isinstance(headers, Mapping)
                or any(
                    isinstance(name, str) and name.casefold() == "origin"
                    for name in headers
                )
                or cookie not in self.server.sessions
            ):
                raise gate.socketio.exceptions.ConnectionError("Connection error")
            self.eio.state = "connected"
            if self.server.allow_host_namespace:
                self.connected = True
                return
            raise gate.socketio.exceptions.ConnectionError(
                "One or more namespaces failed to connect: /"
            )
        headers = kwargs.get("headers")
        auth = kwargs.get("auth")
        has_custom_origin = (
            isinstance(headers, Mapping)
            and any(
                isinstance(name, str) and name.casefold() == "origin"
                for name in headers
            )
        )
        if (
            url != self.server.accepted_origin
            or self.server.player_namespace_refused
            or not isinstance(headers, Mapping)
            or has_custom_origin
            or not self.server._cookie_value(
                headers.get("Cookie", ""), "neq_player_session"
            )
            or not isinstance(auth, Mapping)
            or set(auth) != {"client_build_id", "protocol_version"}
        ):
            raise gate.socketio.exceptions.ConnectionError(
                "namespace /player refused"
            )
        self.connected = True
        self.eio.state = "connected"

    def emit(self, event: str, _payload: object, *, namespace: str) -> None:
        handler = self.handlers.get((namespace, "player.snapshot"))
        if (
            event == "player.snapshot.request"
            and callable(handler)
            and not self.server.suppress_socket_snapshot
        ):
            self.events_received += 1
            handler(self.server.snapshot)

    def push(self, event: str, payload: object) -> None:
        handler = self.handlers.get(("/player", event))
        if self.connected and callable(handler):
            self.events_received += 1
            handler(payload)

    def disconnect(self) -> None:
        self.connected = False
        self.eio.state = "disconnected"


class FakePublicService:
    def __init__(
        self,
        origin: str = "https://neq-share.account.opentunnel.xyz",
        *,
        credential: str = "credential-secret-sentinel",
    ) -> None:
        self.accepted_origin = origin
        self.credential: str | None = credential
        self.available = True
        self.route_reachable = True
        self.challenge_index = 0
        self.session_index = 0
        self.challenges: dict[str, tuple[str, str]] = {}
        self.sessions: set[str] = set()
        self.sockets: list[FakePublicSocket] = []
        self.calls: list[tuple[str, str, str]] = []
        self.overrides: dict[tuple[str, str], gate.PublicHttpResponse] = {}
        self.suppress_socket_snapshot = False
        self.allow_host_namespace = False
        self.player_namespace_refused = False
        self.accept_invalid_credentials = False
        self.accept_forged_origin = False
        self.session_cookie_attributes = "Secure; HttpOnly; SameSite=Strict"
        self.snapshot = make_snapshot_envelope(
            "instance-id-sentinel-000000000000",
            "session-epoch-sentinel-000000000000",
            0,
            0,
            {
                "party": {
                    "members": [],
                    "active_character": None,
                    "active_character_revision": 0,
                    "world": {},
                },
                "busy": False,
            },
        )

    def socket_factory(self) -> FakePublicSocket:
        client = FakePublicSocket(self)
        self.sockets.append(client)
        return client

    def set_available(self, value: bool) -> None:
        self.available = value
        if not value:
            for client in self.sockets:
                client.disconnect()

    def start_sharing(self) -> None:
        self.available = True
        self.route_reachable = True

    def stop_sharing(self) -> None:
        self.route_reachable = False
        self.sessions.clear()
        self.challenges.clear()
        for client in self.sockets:
            client.disconnect()

    def rotate_credential(self, credential: str) -> None:
        self.credential = credential
        self.sessions.clear()
        self.challenges.clear()
        for client in self.sockets:
            client.disconnect()

    def issue_credential(self, credential: str) -> None:
        self.credential = credential
        self.sessions.clear()
        self.challenges.clear()

    def revoke_access(self) -> None:
        self.credential = None
        self.stop_sharing()

    def emit_player_event(self, event: str = "player.update") -> None:
        for client in self.sockets:
            client.push(event, {"event": "bounded-test-event"})

    def request(
        self,
        hostname: str,
        port: int,
        method: str,
        path: str,
        headers: Mapping[str, str],
        body: bytes | None,
        _timeout: float,
    ) -> gate.PublicHttpResponse:
        self.calls.append((method, path, hostname))
        if not self.available:
            raise gate.PublicClientError("public_transport_unavailable")
        if not self.route_reachable:
            return self._json(404, {"error": "not_found"})
        authority = hostname if port == 443 else "%s:%d" % (hostname, port)
        origin = "https://" + authority
        if headers.get("Host") != authority:
            return self._json(403, {"error": "request_rejected"})
        if origin != self.accepted_origin:
            return self._json(404, {"error": "not_found"})
        override = self.overrides.get((method, path))
        if override is not None:
            return override
        request_origin = headers.get("Origin")
        if path == "/" and method == "GET":
            self.challenge_index += 1
            nonce = "n" * 40 + str(self.challenge_index)
            cookie = "p" * 40 + str(self.challenge_index)
            self.challenges[cookie] = (
                nonce,
                request_origin or self.accepted_origin,
            )
            shell = (
                '<html><head><meta name="neq-client-build" content="'
                + "a" * 32
                + '"><meta name="neq-protocol-version" content="1"></head>'
                + '<body><input name="csrf_token" value="'
                + nonce
                + '"></body></html>'
            ).encode("ascii")
            return gate.PublicHttpResponse(
                200,
                (
                    (
                        "Set-Cookie",
                        "neq_player_prelogin=%s; Path=/; Secure; HttpOnly; SameSite=Strict"
                        % cookie,
                    ),
                    ("Content-Type", "text/html; charset=utf-8"),
                ),
                shell,
            )
        if path == "/api/player/login" and method == "POST":
            try:
                payload = json.loads((body or b"").decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                return self._json(400, {"error": "invalid_request"})
            prelogin = self._cookie_value(
                headers.get("Cookie", ""), "neq_player_prelogin"
            )
            challenge = self.challenges.get(prelogin or "")
            if (
                request_origin != self.accepted_origin
                and not self.accept_forged_origin
            ):
                return self._json(403, {"error": "request_rejected"})
            if (
                challenge is None
                or challenge[0] != payload.get("csrf_token")
                or challenge[1] != self.accepted_origin
            ):
                return self._json(403, {"error": "csrf_rejected"})
            if (
                payload.get("password") != self.credential
                and not self.accept_invalid_credentials
            ):
                return self._json(401, {"error": "invalid_credentials"})
            self.session_index += 1
            cookie = "s" * 40 + str(self.session_index)
            self.sessions.add(cookie)
            return gate.PublicHttpResponse(
                200,
                (
                    (
                        "Set-Cookie",
                        "neq_player_session=%s; Path=/; Max-Age=14400; %s"
                        % (cookie, self.session_cookie_attributes),
                    ),
                ),
                json.dumps(
                    {
                        "csrf_token": "c" * 40 + str(self.session_index),
                        "expires_at": 1900000000,
                    }
                ).encode("ascii"),
            )
        if path == "/api/player/snapshot" and method == "GET":
            if request_origin != self.accepted_origin:
                return self._json(403, {"error": "request_rejected"})
            cookie = self._cookie_value(
                headers.get("Cookie", ""), "neq_player_session"
            )
            if cookie is None or cookie not in self.sessions:
                return self._json(404, {"error": "not_found"})
            return self._json(200, self.snapshot)
        if path.startswith("/api/player-sharing/"):
            return self._json(404, {"error": "not_found"})
        return self._json(404, {"error": "not_found"})

    @staticmethod
    def _cookie_value(header: object, name: str) -> str | None:
        if not isinstance(header, str):
            return None
        for item in header.split(";"):
            key, separator, value = item.strip().partition("=")
            if separator and key == name:
                return value
        return None

    @staticmethod
    def _json(status: int, payload: Mapping[str, object]) -> gate.PublicHttpResponse:
        return gate.PublicHttpResponse(
            status,
            (("Content-Type", "application/json"),),
            json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        )


@contextlib.contextmanager
def network_process_tripwires():
    """Fail any accidental real process, socket, or HTTP activity in tests."""
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(subprocess, "run", side_effect=AssertionError("real subprocess.run")))
        stack.enter_context(patch.object(subprocess, "Popen", side_effect=AssertionError("real subprocess.Popen")))
        stack.enter_context(patch.object(socket, "socket", side_effect=AssertionError("real socket")))
        stack.enter_context(patch.object(socket, "create_connection", side_effect=AssertionError("real socket connection")))
        stack.enter_context(patch.object(http.client, "HTTPConnection", side_effect=AssertionError("real HTTP connection")))
        stack.enter_context(patch.object(http.client, "HTTPSConnection", side_effect=AssertionError("real HTTPS connection")))
        stack.enter_context(patch.object(gate.socketio, "Client", side_effect=AssertionError("real Socket.IO client")))
        stack.enter_context(patch.object(os, "kill", side_effect=AssertionError("real process signal")))
        stack.enter_context(patch.object(os, "killpg", side_effect=AssertionError("real process-group signal")))
        stack.enter_context(patch.object(socket, "getaddrinfo", side_effect=AssertionError("real DNS lookup")))
        yield


class N3LiveLifecycleGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tripwires = network_process_tripwires()
        self.tripwires.__enter__()
        self.root = make_short_scratch(self)
        state_socket_suffix = (
            Path("neq-n3g")
            / gate._state_root_id8(TEST_RUN_ID)
            / "neq"
            / "opentunnel"
            / gate.DEFAULT_PROFILE
            / "run"
            / (gate.DEFAULT_PROFILE + ".sock")
        )
        self.state_base = make_short_scratch(
            self, socket_path_suffix=state_socket_suffix
        )
        protected_root = self.root / "profile-state-protected"
        self.profile_root_patch = patch.object(
            profile_state_module, "_REPOSITORY_ROOT", protected_root
        )
        self.install_root_patch = patch.object(
            profile_state_module, "_INSTALL_ROOT", protected_root
        )
        self.profile_root_patch.start()
        self.install_root_patch.start()
        self.addCleanup(self.install_root_patch.stop)
        self.addCleanup(self.profile_root_patch.stop)
        self.run_id = TEST_RUN_ID
        self._owned_context_counter = 0
        self._l03_context_counter = 0
        self.report_argument = (
            gate.EVIDENCE_BASE / self.run_id / "preflight" / "preflight.json"
        ).as_posix()
        self.sha = TEST_SHA
        self.booking_id = TEST_BOOKING
        self.common_dir = self.root / ".git"
        self.common_dir.mkdir()
        self.identity = preflight_gate.WorkspaceIdentity(
            git_sha=self.sha,
            worktree_clean=True,
            platform_key="darwin-arm64",
            git_common_dir=self.common_dir,
            source_files_sha256="1" * 64,
            dependency_lock_sha256="2" * 64,
            route_contract_sha256="3" * 64,
            identity_freeze_sha256="4" * 64,
        )
        self.ports = FakePortInspector()
        self._prepare_python()
        self._prepare_sandbox()
        self._prepare_companion()
        self._prepare_run_root()
        self.write_preflight()
        self.write_lock()
        self.fake_host: FakeHost | None = None
        self.fake_api = FakeApi()
        self.host_factory_calls = 0
        self.pass_registry = {
            row.row_id: PassingExecutor() for row in gate.LIVE_ROWS
        }
        self.dependencies = self.make_dependencies()
        # Fake process-table PIDs cannot be queried by Darwin sysctl; focused
        # Darwin ownership tests below override this boundary explicitly.
        self.darwin_environment_probe_patch = patch.object(
            gate, "_darwin_process_environment_matches", return_value=True
        )
        self.darwin_environment_probe_patch.start()
        self.addCleanup(self.darwin_environment_probe_patch.stop)
        self.arguments = gate.RunArguments(
            run_id=self.run_id,
            sha=self.sha,
            booking_id=self.booking_id,
            preflight_report=self.report_argument,
            party_size=1,
        )

    def tearDown(self) -> None:
        self.tripwires.__exit__(None, None, None)

    def _prepare_python(self) -> None:
        python = self.root / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.symlink_to(Path(sys.executable).resolve(strict=True))

    def _gate_python_image(self, platform_key: str = "macos-arm64") -> str:
        image = gate._expected_gate_python_image(
            SimpleNamespace(root=self.root, platform_key=platform_key)
        )
        if image is None:
            raise AssertionError("fixture gate interpreter image is unavailable")
        return str(image)

    def _prepare_sandbox(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        (sandbox / "web" / "frontend").mkdir(parents=True)
        (sandbox / "web" / "web_interface.py").write_text(
            "# isolated web server\n", encoding="ascii"
        )
        (sandbox / "run_web.py").write_text("# isolated host\n", encoding="ascii")
        (sandbox / "config.py").write_text("WEB_PORT = 8360\n", encoding="ascii")
        (sandbox / "web" / "frontend" / "index.html").write_text("", encoding="ascii")

    def _prepare_companion(self, platform_key: str = "macos-arm64") -> Path:
        return self._write_companion_install(
            self.root / gate.CAPTURE_RELATIVE, platform_key=platform_key
        )

    def _write_companion_install(
        self, install_root: Path, *, platform_key: str = "macos-arm64"
    ) -> Path:
        asset_stems = {
            "macos-arm64": "opentunnel-darwin-arm64",
            "linux-arm64": "opentunnel-linux-arm64",
        }
        asset_stem = asset_stems[platform_key]
        content = b"fake pinned companion"
        companion = (
            install_root
            / "runtime/opentunnel/v0.6.2"
            / asset_stem
            / "opentunnel"
        )
        companion.parent.mkdir(parents=True)
        companion.write_bytes(content)
        companion.chmod(0o700)
        manifest = install_root / "runtime/opentunnel/v0.6.2/manifest.json"
        if manifest.is_file():
            manifest_document = json.loads(manifest.read_text(encoding="ascii"))
            platforms = dict(manifest_document["platforms"])
        else:
            platforms = {}
        manifest_platform = {
            "macos-arm64": "darwin-arm64",
            "linux-arm64": "linux-arm64",
        }[platform_key]
        platforms[manifest_platform] = {
            "asset_stem": asset_stem,
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        manifest.write_text(
            json.dumps(
                {
                    "schema": "neq.opentunnel.runtime_manifest.v1",
                    "version": "0.6.2",
                    "platforms": platforms,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n",
            encoding="ascii",
        )
        manifest.chmod(0o644)
        return companion

    def make_row_context(
        self,
        *,
        run_id: str | None = None,
        api: object | None = None,
        public_service: FakePublicService | None = None,
        ports: MappedPortInspector | None = None,
        process_table: FakeProcessTable | None = None,
        process_identity_probe=None,
        signal_process=None,
        identity_observer_factory=None,
        monotonic=None,
        sleep=None,
        platform_key: str = "macos-arm64",
    ) -> gate.RowContext:
        service = public_service or FakePublicService()
        factory = lambda: gate.PublicUrlClient(
            requester=service.request,
            socket_factory=service.socket_factory,
            timeout_seconds=0.1,
        )

        def unexpected_signal(*_args: object) -> None:
            raise AssertionError("executor attempted an uninjected process signal")

        selected_run_id = self.run_id if run_id is None else run_id
        companion_stem = {
            "macos-arm64": "opentunnel-darwin-arm64",
            "linux-arm64": "opentunnel-linux-arm64",
        }[platform_key]
        run_root = self.root / gate.EVIDENCE_BASE / selected_run_id
        run_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        capture_dir = run_root / "executor-capture"
        capture_dir.mkdir(exist_ok=True)
        port_inspector = ports or MappedPortInspector(
            {
                gate.HOST_PORT: preflight_gate.PortObservation(
                    gate.HOST_PORT, "occupied", (444,)
                ),
                gate.PLAYER_PORT: preflight_gate.PortObservation(
                    gate.PLAYER_PORT, "free"
                ),
            }
        )
        selected_api = api or LifecycleFakeApi()
        return gate.RowContext(
            selected_run_id,
            self.root,
            run_root,
            capture_dir,
            self.root / gate.CAPTURE_RELATIVE,
            selected_api,
            SimpleNamespace(
                owner_pid=444,
                state_root=self.state_root_for(selected_run_id),
            ),
            self.root / gate.CAPTURE_RELATIVE,
            public_client=factory(),
            public_client_factory=factory,
            process_table=process_table or FakeProcessTable(()),
            process_identity_probe=process_identity_probe or (lambda _pid: None),
            signal_process=signal_process or unexpected_signal,
            port_inspector=port_inspector,
            companion_path=(
                self.root
                / gate.CAPTURE_RELATIVE
                / "runtime/opentunnel/v0.6.2"
                / companion_stem
                / "opentunnel"
            ),
            identity_observer_factory=(
                identity_observer_factory
                or (lambda _layout, _path: FakeIdentityObserver())
            ),
            monotonic=monotonic or (lambda: 1000.0),
            sleep=sleep or (lambda _seconds: None),
            platform_key=platform_key,
        )

    def _usage_record(
        self,
        *,
        call_id: str,
        attempt_id: str,
        cost: float,
        model: str = "openai/gpt-6-luna",
        task: str = "dm_main",
        fallback: bool = False,
        cost_complete: bool = True,
        entry_cost_usd: float | None = None,
    ) -> bytes:
        context = {
            "call_id": call_id,
            "attempt_id": attempt_id,
            "task": task,
            "profile": "n3-luna",
            "requested_model": model,
            "resolved_model": model,
            "attempt_number": 1,
            "retry": False,
            "fallback": fallback,
            "error_type": None,
            "cost_usd": cost,
            "cost_provenance": "actual",
            "cost_complete": cost_complete,
            "provider_reported_cost_usd": cost,
        }
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "context": context,
            "cost_usd": cost if entry_cost_usd is None else entry_cost_usd,
            "cost_source": "provider_reported",
            "cost_estimate": False,
        }
        return (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")

    def assert_single_start_game_emission(
        self, client: FakeHostSocketClient
    ) -> None:
        self.assertEqual(client.emitted.count("start_game"), 1)
        self.assertEqual(client.emitted[0], "start_game")
        self.assertTrue(
            all(event == "request_status" for event in client.emitted[1:])
        )

    def real_player_sharing_status_payload(
        self, *, identity_initialized: bool = True
    ) -> dict[str, object]:
        """Production-recorded /api/player-sharing/status projection while
        sharing is OFF, derived from the real service's `_initial_snapshot`
        and the real route serializer, never hand-written to True."""
        profile = ProfileState(state="ready", reason="ready", layout=None)
        snapshot = _initial_snapshot(profile, identity_initialized)
        status = SharingServiceStatus(
            lifecycle=snapshot,
            profile_state="ready",
            identity_initialized=identity_initialized,
            credential_state="absent",
        )
        projection = _status_projection(status)
        assert projection is not None
        return projection

    def real_status_response_payload(
        self,
        *,
        game_started: bool,
        game_starting: bool = False,
        is_processing: bool = False,
        message: str = "Ready",
    ) -> dict[str, object]:
        """The exact Socket.IO `status_response` payload keys emitted by
        web/web_interface.py handle_request_status."""
        return {
            "message": message,
            "is_processing": is_processing,
            "game_started": game_started,
            "game_starting": game_starting,
        }

    def prepare_l03_startup(
        self,
        context: gate.RowContext,
        api: LifecycleFakeApi,
        *,
        receipt_cost: float = 0.01,
        receipt_costs: tuple[float, ...] | None = None,
        receipt_entry_costs: tuple[float | None, ...] | None = None,
        receipt_model: str = "openai/gpt-6-luna",
        receipt_tasks: tuple[str, ...] = gate.STARTUP_TASKS,
        receipt_fallback: bool = False,
        receipt_cost_completes: tuple[bool, ...] | None = None,
        reserve_attempt: bool = True,
        startup_events: bool = True,
        local_runtime_ready: bool = True,
        baseline_cost: float = 0.0,
        reservation_timestamp: str | None = None,
        error_event: bool = False,
        budget_refusal: bool = False,
        refusal_pid: int | None = None,
        refusal_pids: tuple[int, ...] | None = None,
        foreign_activated_pids: tuple[int, ...] = (),
        use_recorded_fixture_receipts: bool = False,
    ) -> list[FakeHostSocketClient]:
        self._l03_context_counter += 1
        context.run_id = "%s-startup-%d" % (
            self.run_id,
            self._l03_context_counter,
        )
        sandbox = context.sandbox_root
        ledger_path = gate._validate_provider_ledger_target(
            sandbox, context.run_id, must_not_exist=True
        )
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_records = [
            {
                "event": "header",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": context.run_id,
            },
            {
                "event": "activated",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": context.run_id,
                "transport_guard": "httpx-client-single-request",
                "pid": context.host.owner_pid,
            },
        ]
        ledger_path.write_text(
            "".join(json.dumps(item, sort_keys=True) + "\n" for item in ledger_records),
            encoding="ascii",
        )
        usage_path = sandbox / "telemetry_log.jsonl"
        if usage_path.exists():
            usage_path.unlink()
        if baseline_cost > 0:
            usage_path.write_bytes(
                self._usage_record(
                    call_id="baseline-call",
                    attempt_id="baseline-attempt",
                    cost=baseline_cost,
                )
            )
        usage_baseline = gate._read_usage_snapshot(sandbox)
        checks = {
            "registry_has_no_unregistered_modules": True,
            "no_active_combat": True,
            "no_history_user_messages": True,
            "provider_free_startup_seed": True,
            "n3_start_location_exitless": True,
        }
        context.startup_input_validator = lambda _root: (checks, usage_baseline)
        # Production-recorded: the real /api/player-sharing/status projection
        # while sharing is OFF never reports local_runtime True (derived from
        # the real service's _initial_snapshot + the real route serializer;
        # the startup readiness wait no longer reads this route at all, see
        # the real status_response payload below).
        real_status_payload = self.real_player_sharing_status_payload()
        self.assertFalse(real_status_payload["checks"]["local_runtime"])
        api.status_sequence = [dict(real_status_payload), dict(real_status_payload)]
        api.status = dict(real_status_payload)
        clients: list[FakeHostSocketClient] = []

        def on_emit(event: str, client: FakeHostSocketClient) -> None:
            if event == "request_status":
                if budget_refusal:
                    refusal_timestamp = (
                        datetime.now(timezone.utc)
                        .isoformat(timespec="seconds")
                        .replace("+00:00", "Z")
                    )
                    with ledger_path.open("a", encoding="ascii") as stream:
                        for activated_pid in foreign_activated_pids:
                            activated = {
                                "event": "activated",
                                "schema_version": 1,
                                "budget": gate.PROVIDER_BUDGET,
                                "run_id": context.run_id,
                                "pid": activated_pid,
                                "timestamp_utc": refusal_timestamp,
                                "transport_guard": (
                                    "httpx-client-single-request"
                                ),
                            }
                            stream.write(
                                json.dumps(activated, sort_keys=True) + "\n"
                            )
                        selected_refusal_pids = (
                            refusal_pids
                            if refusal_pids is not None
                            else (
                                context.host.owner_pid
                                if refusal_pid is None
                                else refusal_pid,
                            )
                        )
                        for selected_pid in selected_refusal_pids:
                            refusal = {
                                "event": "refusal",
                                "schema_version": 1,
                                "budget": gate.PROVIDER_BUDGET,
                                "run_id": context.run_id,
                                "reservation_number": gate.PROVIDER_BUDGET + 1,
                                "pid": selected_pid,
                                "timestamp_utc": refusal_timestamp,
                                "reason": "budget_exhausted",
                                "hostname": "private-hostname-sentinel",
                            }
                            stream.write(
                                json.dumps(refusal, sort_keys=True) + "\n"
                            )
                client.trigger(
                    "status_response",
                    self.real_status_response_payload(
                        game_started=local_runtime_ready
                    ),
                )
                return
            if event != "start_game":
                return
            if reserve_attempt:
                timestamp = reservation_timestamp or datetime.now(
                    timezone.utc
                ).isoformat(timespec="seconds").replace("+00:00", "Z")
                with ledger_path.open("a", encoding="ascii") as stream:
                    for reservation_number in range(1, gate.PROVIDER_BUDGET + 1):
                        reservation = {
                            "event": "reservation",
                            "schema_version": 1,
                            "budget": gate.PROVIDER_BUDGET,
                            "run_id": context.run_id,
                            "reservation_number": reservation_number,
                            "pid": context.host.owner_pid,
                            "timestamp_utc": timestamp,
                        }
                        stream.write(json.dumps(reservation, sort_keys=True) + "\n")
            if use_recorded_fixture_receipts:
                with usage_path.open("ab") as stream:
                    stream.write(RECORDED_ATTEMPT11_STARTUP_TELEMETRY_FIXTURE.read_bytes())
                if startup_events:
                    client.trigger("game_started")
                    client.trigger("game_output", "narration must not be retained")
                if error_event:
                    client.trigger("error", {"message": "runtime start rejected"})
                return
            with usage_path.open("ab") as stream:
                for index, task in enumerate(receipt_tasks):
                    selected_cost = (
                        receipt_costs[index]
                        if receipt_costs is not None and index < len(receipt_costs)
                        else receipt_cost
                    )
                    stream.write(
                        self._usage_record(
                            call_id="startup-call-%d" % index,
                            attempt_id="startup-attempt-%d" % index,
                            cost=selected_cost,
                            model=receipt_model,
                            task=task,
                            fallback=receipt_fallback,
                            cost_complete=(
                                receipt_cost_completes[index]
                                if receipt_cost_completes is not None
                                and index < len(receipt_cost_completes)
                                else True
                            ),
                            entry_cost_usd=(
                                receipt_entry_costs[index]
                                if receipt_entry_costs is not None
                                and index < len(receipt_entry_costs)
                                else None
                            ),
                        )
                    )
            if startup_events:
                client.trigger("game_started")
                client.trigger("game_output", "narration must not be retained")
            if error_event:
                client.trigger("error", {"message": "runtime start rejected"})

        def factory(**options: object) -> FakeHostSocketClient:
            client = FakeHostSocketClient(on_emit, **options)
            clients.append(client)
            return client

        context.host_socket_client_factory = factory
        return clients

    def prepare_public_client(
        self,
        context: gate.RowContext,
        service: FakePublicService,
        *,
        credential: str | None = None,
        connect_socket: bool = False,
    ) -> gate.PublicPlayerSession:
        client = context.public_client
        client.bind_invitation(service.accepted_origin)
        challenge_response, challenge = client.login_challenge()
        if challenge_response.status != 200 or challenge is None:
            raise AssertionError("fake public challenge setup failed")
        selected_credential = service.credential if credential is None else credential
        if not isinstance(selected_credential, str):
            raise AssertionError("fake public credential setup failed")
        login_response, session = client.login(challenge, selected_credential)
        if login_response.status != 200 or session is None:
            raise AssertionError("fake public session setup failed")
        snapshot = gate._decode_player_snapshot(client.authenticated_snapshot(session))
        if snapshot is None:
            raise AssertionError("fake public snapshot setup failed")
        if connect_socket and not client.connect_player_socket(session, snapshot):
            raise AssertionError("fake public socket setup failed")
        for secret in (
            selected_credential,
            challenge.csrf_nonce,
            challenge.prelogin_cookie,
            session.cookie,
            session.csrf_token,
            service.accepted_origin,
        ):
            context.remember_secret(secret)
        return session

    def make_owned_lifecycle_context(
        self,
        service: FakePublicService,
        *,
        initial_status: Mapping[str, object] | None = None,
        companion_runner=None,
    ) -> tuple[gate.RowContext, LifecycleFakeApi, object, object]:
        self._owned_context_counter += 1
        context_run_id = "%s-%d" % (self.run_id, self._owned_context_counter)
        context = self.make_row_context(
            run_id=context_run_id, public_service=service
        )
        companion = context.companion_path
        assert companion is not None
        context.companion_sha256 = hashlib.sha256(companion.read_bytes()).hexdigest()
        state_root = self.state_root_for(context.run_id)
        state_parent_created = gate._create_private_state_tree(state_root)
        install_path = Path(os.path.abspath(os.fspath(context.sandbox_root)))
        install_marker = "neq-" + hashlib.sha256(
            os.fsencode(install_path)
        ).hexdigest()[:32]
        profile_state = prepare_profile(
            state_root,
            install_marker=install_marker,
            profile=gate.DEFAULT_PROFILE,
            create=True,
        )
        if profile_state.layout is None:
            raise AssertionError("fake OpenTunnel profile setup failed")
        layout = profile_state.layout
        context.host = None

        class MutablePorts:
            def __init__(self) -> None:
                self.host_pid: int | None = 445
                self.player_pid: int | None = None
                self.unknown: set[int] = set()

            def inspect(self, port: int) -> preflight_gate.PortObservation:
                if port in self.unknown:
                    return preflight_gate.PortObservation(port, "unknown")
                pid = self.host_pid if port == gate.HOST_PORT else self.player_pid
                if pid is None:
                    return preflight_gate.PortObservation(port, "free")
                return preflight_gate.PortObservation(port, "occupied", (pid,))

        class MutableTable:
            def __init__(self) -> None:
                self.records: tuple[gate.ProcessRecord, ...] = ()

            def snapshot(self) -> tuple[gate.ProcessRecord, ...]:
                return self.records

        class OwnedProcess:
            def __init__(self, pid: int) -> None:
                self.pid = pid
                self.returncode: int | None = None

            def poll(self) -> int | None:
                return self.returncode

        ports = MutablePorts()
        table = MutableTable()
        identity_map: dict[int, object] = {}
        host_started = datetime(2026, 11, 11, 11, 0, 0)

        def host_record(
            pid: int, token: str, started_at: datetime
        ) -> gate.ProcessRecord:
            python = str(self.root / ".venv" / "bin" / "python")
            python_image = self._gate_python_image()
            argv = (python, "-c", "import sys, run_web; sys.exit(run_web.main())")
            command = shlex.join(argv)
            record = gate.ProcessRecord(
                pid, 1, os.getuid(), started_at, token, command
            )
            identity_map[pid] = SimpleNamespace(
                pid=pid,
                creation_token=token,
                executable_path=python_image,
                argv=argv,
                command_line=command,
            )
            return record

        def server_record(
            pid: int, parent_pid: int, token: str, started_at: datetime
        ) -> gate.ProcessRecord:
            python = str(self.root / ".venv" / "bin" / "python")
            python_image = self._gate_python_image()
            script = str(context.sandbox_root / "web" / "web_interface.py")
            argv = (python, script)
            command = shlex.join(argv)
            record = gate.ProcessRecord(
                pid, parent_pid, os.getuid(), started_at, token, command
            )
            identity_map[pid] = SimpleNamespace(
                pid=pid,
                creation_token=token,
                executable_path=python_image,
                argv=argv,
                command_line=command,
            )
            return record

        def companion_record(pid: int, parent_pid: int) -> gate.ProcessRecord:
            token = "child-token-%d" % pid
            started = datetime(2026, 11, 11, 11, 1, 0)
            record = gate.ProcessRecord(
                pid,
                parent_pid,
                os.getuid(),
                started,
                token,
                shlex.join(
                    [str(companion), "serve", "--profile", gate.DEFAULT_PROFILE]
                ),
            )
            identity_map[pid] = SimpleNamespace(
                pid=pid,
                creation_token=token,
                executable_path=str(companion),
                argv=(str(companion), "serve", "--profile", gate.DEFAULT_PROFILE),
                command_line=record.command,
            )
            return record

        class OwnedHost:
            def __init__(self) -> None:
                self.state_root = state_root
                self._state_root_identity = gate._private_state_tree_identity(
                    state_root
                )
                self._state_parent_identity = gate._private_state_parent_identity(
                    state_root.parent
                )
                self._state_parent_created = state_parent_created
                self.environment = gate.build_host_environment(
                    context.sandbox_root, state_root, context.run_id
                )
                self.process_generation = 1
                self.owned_pids = [444, 445]
                self.listener_pids = [445]
                ports.host_pid = 445
                self.process: OwnedProcess | None = OwnedProcess(444)
                self._server_pid: int | None = 445
                self._next_launcher_pid = 446
                self._next_server_pid = 447
                self.on_stop = None
                self.on_restart = None
                self._refresh_processes(False)

            @property
            def owner_pid(self) -> int | None:
                return None if self.process is None else self._server_pid

            @property
            def launcher_pid(self) -> int | None:
                return None if self.process is None else self.process.pid

            def _getpgid(self, pid: int) -> int:
                if pid == self.owner_pid and self.launcher_pid is not None:
                    return self.launcher_pid
                if pid == self.launcher_pid and self.launcher_pid is not None:
                    return self.launcher_pid
                return -1

            def _refresh_processes(self, with_companion: bool) -> None:
                process = self.process
                if process is None:
                    table.records = ()
                    return
                start = host_record(
                    process.pid,
                    "host-token-%d" % process.pid,
                    host_started + timedelta(seconds=self.process_generation),
                )
                server_pid = self._server_pid
                if server_pid is None:
                    raise AssertionError("fake server process is missing")
                server = server_record(
                    server_pid,
                    process.pid,
                    "server-token-%d" % server_pid,
                    host_started + timedelta(seconds=self.process_generation),
                )
                if with_companion:
                    table.records = (start, server, companion_record(555, server_pid))
                    record = OwnedProcessRecord(
                        profile=gate.DEFAULT_PROFILE,
                        uid=os.getuid(),
                        pid=555,
                        creation_token="child-token-555",
                        exe_path=str(companion.resolve()),
                        started_at="2026-11-11T11:01:00Z",
                        generation=self.process_generation,
                        route_id="gate-route",
                    )
                    if not write_owner_record(layout, record):
                        raise AssertionError("fake companion owner record setup failed")
                else:
                    table.records = (start, server)

            def stop(self) -> bool:
                if self.process is not None:
                    self.process.returncode = 0
                self.process = None
                self._server_pid = None
                ports.host_pid = None
                ports.player_pid = None
                self._refresh_processes(False)
                service.stop_sharing()
                owner_record = layout.state_home / "owned_process.json"
                if owner_record.exists():
                    owner_record.unlink()
                if callable(self.on_stop):
                    self.on_stop()
                return True

            def stop_graceful(self) -> str:
                self.stop()
                return "graceful"

            def start(self) -> bool:
                process = OwnedProcess(self._next_launcher_pid)
                self._server_pid = self._next_server_pid
                self._next_launcher_pid += 2
                self._next_server_pid += 2
                self.process = process
                self.process_generation += 1
                self.owned_pids.extend((process.pid, self._server_pid))
                self.listener_pids.append(self._server_pid)
                ports.host_pid = self._server_pid
                ports.player_pid = None
                self._refresh_processes(False)
                if callable(self.on_restart):
                    self.on_restart()
                return True

        host = OwnedHost()
        context.host = host
        context.port_inspector = ports
        context.process_table = table
        context.process_identity_probe = lambda pid: identity_map.get(pid)
        context.host_api = None

        api: LifecycleFakeApi

        def copy_invitation(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            current = dict(api.status)
            if current.get("state") != "ready":
                return gate.HostApiResponse(
                    409, {"ok": False, "reason": "invitation_unavailable"}
                )
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "invitation": service.accepted_origin,
                    "status": current,
                },
            )

        def start_sharing(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            service.start_sharing()
            host_pid = host.owner_pid
            assert host_pid is not None
            ports.player_pid = host_pid
            host._refresh_processes(True)
            api.status = {
                "state": "ready",
                "reason": "ready",
                "identity_initialized": True,
                "identity_up_invocations": 1,
                "companion_launches": int(
                    api.status.get("companion_launches", 0)
                )
                + 1,
                "generation": 1,
            }
            return gate.HostApiResponse(
                200, {"ok": True, "reason": "ready", "status": api.status}
            )

        def issue_access(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            credential = "credential-secret-reissued-sentinel"
            service.issue_credential(credential)
            api.status = {
                **dict(api.status),
                "state": "off",
                "reason": "off",
                "identity_initialized": True,
            }
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "credential_issued",
                    "credential": credential,
                    "status": api.status,
                },
            )

        def stop_sharing(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            if api.status.get("state") == "off":
                return gate.HostApiResponse(
                    200,
                    {"ok": True, "reason": "stopped", "status": api.status},
                )
            service.stop_sharing()
            ports.player_pid = None
            host._refresh_processes(False)
            owner_record = layout.state_home / "owned_process.json"
            if owner_record.exists():
                owner_record.unlink()
            api.status = {
                **dict(api.status),
                "state": "off",
                "reason": "stopped",
            }
            return gate.HostApiResponse(
                200, {"ok": True, "reason": "stopped", "status": api.status}
            )

        def rotate(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            new_credential = "credential-secret-rotated-sentinel"
            service.rotate_credential(new_credential)
            api.status = {
                **dict(api.status),
                "state": "ready",
                "reason": "ready",
            }
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "credential_rotated",
                    "credential": new_credential,
                    "status": api.status,
                },
            )

        def revoke(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            service.revoke_access()
            ports.player_pid = None
            host._refresh_processes(False)
            owner_record = layout.state_home / "owned_process.json"
            if owner_record.exists():
                owner_record.unlink()
            api.status = {
                **dict(api.status),
                "state": "off",
                "reason": "stopped",
            }
            return gate.HostApiResponse(
                200,
                {"ok": True, "reason": "access_revoked", "status": api.status},
            )

        api = LifecycleFakeApi(
            status=initial_status
            or {
                "state": "off",
                "reason": "off",
                "identity_initialized": True,
                "identity_up_invocations": 1,
                "companion_launches": 0,
            },
            post_handlers={
                "issue-access": issue_access,
                "start": start_sharing,
                "stop": stop_sharing,
                "copy-invitation": copy_invitation,
                "rotate": rotate,
                "revoke": revoke,
            },
        )
        host.on_stop = lambda: setattr(
            api,
            "status",
            {
                **dict(api.status),
                "state": "off",
                "reason": "shutting_down",
                "companion_launches": 0,
            },
        )
        host.on_restart = lambda: setattr(
            api,
            "status",
            {
                **dict(api.status),
                "state": "off",
                "reason": "off",
                "identity_initialized": True,
                "identity_up_invocations": 1,
                "companion_launches": 0,
                "generation": 0,
            },
        )
        context.host_api = api
        if companion_runner is not None:
            context.companion_runner = companion_runner
        return context, api, ports, table

    def companion_process_fixture(
        self,
        *,
        mismatch_child_token: bool = False,
        platform_key: str = "macos-arm64",
    ) -> tuple[tuple[gate.ProcessRecord, ...], dict[int, object]]:
        asset_stems = {
            "macos-arm64": "opentunnel-darwin-arm64",
            "linux-arm64": "opentunnel-linux-arm64",
        }
        companion = (
            self.root
            / gate.CAPTURE_RELATIVE
            / "runtime/opentunnel/v0.6.2"
            / asset_stems[platform_key]
            / "opentunnel"
        )
        uid = os.getuid()
        host_started = datetime(2026, 11, 11, 11, 0, 0)
        child_started = datetime(2026, 11, 11, 11, 1, 0)
        host_token = "host-created-20261111-110000"
        child_token = "child-created-20261111-110000"
        launcher_record = gate.ProcessRecord(
            444,
            1,
            uid,
            host_started,
            host_token,
            "python run_web.main()",
        )
        python = str(self.root / ".venv" / "bin" / "python")
        python_image = (
            self._gate_python_image()
            if platform_key == "macos-arm64"
            else str((self.root / ".venv" / "bin" / "python").resolve())
        )
        server_script = str(
            self.root / gate.CAPTURE_RELATIVE / "web" / "web_interface.py"
        )
        server_token = "server-created-20261111-110010"
        server_record = gate.ProcessRecord(
            445,
            444,
            uid,
            host_started + timedelta(seconds=10),
            server_token,
            shlex.join([python, server_script]),
        )
        child_record = gate.ProcessRecord(
            555,
            445,
            uid,
            child_started,
            child_token,
            shlex.join(
                [str(companion), "serve", "--profile", gate.DEFAULT_PROFILE]
            ),
        )
        child_identity_token = "different-child-token" if mismatch_child_token else child_token
        identities = {
            444: SimpleNamespace(
                pid=444,
                creation_token=host_token,
                executable_path=python_image,
                argv=(
                    python,
                    "-c",
                    "import sys, run_web; sys.exit(run_web.main())",
                ),
                command_line="python run_web.main()",
            ),
            445: SimpleNamespace(
                pid=445,
                creation_token=server_token,
                executable_path=python_image,
                argv=(python, server_script),
                command_line=server_record.command,
            ),
            555: SimpleNamespace(
                pid=555,
                creation_token=child_identity_token,
                executable_path=str(companion),
                argv=(
                    str(companion),
                    "serve",
                    "--profile",
                    gate.DEFAULT_PROFILE,
                ),
                command_line=shlex.join(
                    [str(companion), "serve", "--profile", gate.DEFAULT_PROFILE]
                ),
            ),
        }
        return (launcher_record, server_record, child_record), identities

    def make_l05_context(
        self, *, origin_changed: bool = False, mismatch_child_token: bool = False
    ) -> tuple[gate.RowContext, FakePublicService, list[tuple[int, int]]]:
        old_origin = "https://neq-share.account.opentunnel.xyz"
        new_origin = "https://neq-share-next.account.opentunnel.xyz"
        service = FakePublicService(old_origin)
        records, identities = self.companion_process_fixture(
            mismatch_child_token=mismatch_child_token
        )
        context = self.make_row_context(public_service=service)
        context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        self._prepare_owned_profile_state(context)
        signal_calls: list[tuple[int, int]] = []

        def on_status(status: Mapping[str, object], count: int) -> None:
            if count == 3 and status.get("state") == "ready":
                if origin_changed:
                    service.accepted_origin = new_origin
                service.set_available(True)

        api = LifecycleFakeApi(
            status_sequence=[
                {
                    "state": "ready",
                    "reason": "ready",
                    "generation": 1,
                    "companion_launches": 1,
                },
                {
                    "state": "degraded",
                    "reason": "relay_unavailable",
                    "generation": 1,
                    "companion_launches": 1,
                },
                {
                    "state": "ready",
                    "reason": "ready",
                    "generation": 1,
                    "companion_launches": 2,
                },
                {
                    "state": "ready",
                    "reason": "ready",
                    "generation": 1,
                    "companion_launches": 2,
                },
            ],
            on_status=on_status,
            post_handlers={
                "copy-invitation": lambda _payload: (
                    gate.HostApiResponse(
                        409,
                        {"ok": False, "reason": "invitation_unavailable"},
                    )
                    if sum(
                        1
                        for method, request in api.calls
                        if method == "POST"
                        and isinstance(request, tuple)
                        and request[0] == "copy-invitation"
                    )
                    == 1
                    else gate.HostApiResponse(
                        200,
                        {
                            "ok": True,
                            "invitation": service.accepted_origin,
                            "status": {
                                "state": "ready",
                                "reason": "ready",
                                "generation": 1,
                                "companion_launches": 2,
                            },
                        },
                    )
                )
            },
        )
        # The callback closes over the API for the copy-invitation call counter.
        client_factory = lambda: gate.PublicUrlClient(
            requester=service.request,
            socket_factory=service.socket_factory,
            timeout_seconds=0.1,
        )
        client = client_factory()
        client.bind_invitation(old_origin)
        challenge_response, challenge = client.login_challenge()
        if challenge_response.status != 200 or challenge is None:
            raise AssertionError("fake public login challenge invalid")
        login_response, session = client.login(challenge, service.credential)
        if login_response.status != 200 or session is None:
            raise AssertionError("fake public login failed")
        snapshot = gate._decode_player_snapshot(client.authenticated_snapshot(session))
        if snapshot is None or not client.connect_player_socket(session, snapshot):
            raise AssertionError("fake public socket setup failed")

        def signal_process(pid: int, selected_signal: int) -> None:
            signal_calls.append((pid, selected_signal))
            service.set_available(False)

        ports = MappedPortInspector(
            {
                gate.HOST_PORT: preflight_gate.PortObservation(
                    gate.HOST_PORT, "occupied", (445,)
                ),
                gate.PLAYER_PORT: preflight_gate.PortObservation(
                    gate.PLAYER_PORT, "occupied", (445,)
                ),
            }
        )
        context.host_api = api
        context.public_client = client
        context.public_client_factory = client_factory
        context.process_table = FakeProcessTable(records)
        context.process_identity_probe = lambda pid: identities.get(pid)
        context.signal_process = signal_process
        context.port_inspector = ports
        context.remember_secret(service.credential)
        context.remember_secret(session.cookie)
        context.remember_secret(session.csrf_token)
        return context, service, signal_calls

    def _prepare_run_root(self) -> None:
        (self.root / gate.EVIDENCE_BASE / self.run_id / "preflight").mkdir(
            parents=True
        )

    def state_root_for(self, run_id: str) -> Path:
        return self.state_base / "neq-n3g" / gate._state_root_id8(run_id)

    def _prepare_owned_profile_state(
        self, context: gate.RowContext
    ) -> ProfileLayout:
        state_root = self.state_root_for(context.run_id)
        state_exists = state_root.exists() or state_root.is_symlink()
        if not state_exists:
            gate._create_private_state_tree(state_root)
        install_path = Path(os.path.abspath(os.fspath(context.sandbox_root)))
        install_marker = "neq-" + hashlib.sha256(
            os.fsencode(install_path)
        ).hexdigest()[:32]
        profile = prepare_profile(
            state_root,
            install_marker=install_marker,
            profile=gate.DEFAULT_PROFILE,
            create=not state_exists,
        )
        if profile.layout is None:
            raise AssertionError("fake OpenTunnel profile setup failed")
        context.host.state_root = state_root
        return profile.layout

    def _make_l04_companion_context(
        self,
        *,
        records: tuple[gate.ProcessRecord, ...] | None = None,
        identities: Mapping[int, object] | None = None,
        platform_key: str = "macos-arm64",
    ) -> tuple[gate.RowContext, dict[int, object], ProfileLayout]:
        selected_records, selected_identities = self.companion_process_fixture(
            platform_key=platform_key
        )
        if records is not None:
            selected_records = records
        if identities is not None:
            selected_identities = dict(identities)
        ready = {
            "state": "ready",
            "reason": "ready",
            "generation": 1,
            "companion_launches": 1,
        }
        api = LifecycleFakeApi(
            status=ready,
            post_handlers={
                "start": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "reason": "ready", "status": ready}
                )
            },
        )
        ports = MappedPortInspector(
            {
                gate.HOST_PORT: preflight_gate.PortObservation(
                    gate.HOST_PORT, "occupied", (445,)
                ),
                gate.PLAYER_PORT: preflight_gate.PortObservation(
                    gate.PLAYER_PORT, "occupied", (445,)
                ),
            }
        )
        context = self.make_row_context(
            api=api,
            ports=ports,
            process_table=FakeProcessTable(selected_records),
            process_identity_probe=lambda pid: selected_identities.get(pid),
            platform_key=platform_key,
        )
        context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        layout = self._prepare_owned_profile_state(context)
        return context, selected_identities, layout

    def write_preflight(self, document: Mapping[str, object] | None = None) -> Path:
        path = self.root / self.report_argument
        payload = {
            "schema_version": 1,
            "gate": "N3-provider-free-preflight",
            "run_id": self.run_id,
            "preflight_mode": "provider-free",
            "preflight_verdict": "READY_FOR_PRIMARY_REVIEW",
            "gate_verdict": "PENDING",
            "is_gate_pass": False,
            "identity": {
                "git_sha": self.sha,
                "worktree": "clean",
                "platform": self.identity.platform_key,
                "source_files_sha256": self.identity.source_files_sha256,
                "dependency_lock_sha256": self.identity.dependency_lock_sha256,
                "route_contract_sha256": self.identity.route_contract_sha256,
                "identity_freeze_sha256": self.identity.identity_freeze_sha256,
            },
            "invocation": {
                "command": [
                    "/usr/bin/python3",
                    "scripts/n3_lifecycle_gate.py",
                    "preflight",
                    "--run-id",
                    self.run_id,
                ],
                "cwd": str(self.root),
                "pythonpath": ".",
                "expected_sha": self.sha,
            },
            "manifest": {
                "sha256": preflight_gate.SCENARIO_MANIFEST_SHA256,
                "row_ids": [row.row_id for row in preflight_gate.SCENARIO_ROWS],
                "frozen_caps": preflight_gate.asdict(preflight_gate.FROZEN_CAPS),
                "approved_platforms": list(preflight_gate.APPROVED_PLATFORMS),
            },
            "caps_match_manifest": True,
            "effective_caps": preflight_gate.asdict(preflight_gate.FROZEN_CAPS),
            "row_coverage_complete": True,
            "rows": [
                {
                    "row_id": row.row_id,
                    "expected": row.expected,
                    "observed": {"ok": True},
                    "elapsed_seconds": 0.1,
                    "verdict": "PASS",
                }
                for row in preflight_gate.SCENARIO_ROWS
            ],
            "attempts": len(preflight_gate.SCENARIO_ROWS),
            "ports": {"host": gate.HOST_PORT, "player": gate.PLAYER_PORT},
            "teardown": {
                "service_stopped": True,
                "host_stopped": True,
                "capture_copy_removed": True,
                "ports_free": True,
                "lock_released": True,
                "complete": True,
            },
            "fault_checks": {
                key: {"passed": True}
                for key in (
                    "missing_row_fail_fast",
                    "attempt_cap_fail_fast",
                    "time_cap_fail_fast",
                    "teardown_failure_retains_lock",
                )
            },
            "providers_called": 0,
            "relay_connections": 0,
            "provider_attempt_budget_used": 0,
            "relay_attempt_budget_used": 0,
            "infrastructure_failures": [],
            "semantic_failures": [],
        }
        if document is not None:
            payload = dict(document)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def lock_record(self, *, platform: str = "macos-arm64") -> dict[str, object]:
        return {
            "booking_id": self.booking_id,
            "holder": "N agent-run",
            "gate": "N3-live",
            "authorizing_ruling": "approved-n3-booking-ruling",
            "window_start": (TEST_NOW - timedelta(minutes=30)).isoformat(),
            "window_end": (TEST_NOW + timedelta(minutes=30)).isoformat(),
            "run_id": self.run_id,
            "evidence": (gate.EVIDENCE_BASE / self.run_id / "capture").as_posix(),
            "preflight_report": self.report_argument,
            "head": self.sha,
            "frozen_caps": {
                "party_size": 1,
                "platform": platform,
                "provider_dispatch_attempts": gate.PROVIDER_BUDGET,
                "max_tunnel_creations": 2,
                "max_companion_launches": 4,
                "window_hours": 1,
            },
        }

    def write_lock(self, record: Mapping[str, object] | None = None) -> Path:
        lock = self.common_dir / "neq-coordination" / "live-window.lock"
        lock.mkdir(parents=True, exist_ok=True)
        holder = lock / "holder.json"
        holder.write_text(
            json.dumps(dict(record or self.lock_record()), separators=(",", ":"))
            + "\n",
            encoding="utf-8",
        )
        return lock

    def make_dependencies(
        self,
        *,
        identity: preflight_gate.WorkspaceIdentity | None = None,
        ports: FakePortInspector | None = None,
        executors: Mapping[str, gate.RowExecutor] | None = None,
        api: FakeApi | None = None,
        companion_error: str | None = None,
        sandbox_error: str | None = None,
        state_base_provider=None,
        startup_validator=None,
        websocket_available: bool = True,
    ) -> gate.LiveGateDependencies:
        selected_ports = ports or self.ports
        selected_api = api or self.fake_api
        selected_startup_validator = startup_validator or (
            lambda _sandbox: (
                {
                    "registry_has_no_unregistered_modules": True,
                    "no_active_combat": True,
                    "no_history_user_messages": True,
                    "provider_free_startup_seed": True,
                    "n3_start_location_exitless": True,
                },
                gate._UsageSnapshot(
                    None,
                    0,
                    hashlib.sha256(b"").hexdigest(),
                    (),
                    Decimal("0"),
                ),
            )
        )

        def make_host(
            root: Path, sandbox: Path, state_root: Path, run_id: str
        ) -> FakeHost:
            self.host_factory_calls += 1
            self.fake_host = FakeHost(
                root, sandbox, state_root, run_id, selected_ports
            )
            return self.fake_host

        def check_companion(
            companion_install_root: Path, platform_key: str
        ) -> Mapping[str, object]:
            if companion_error:
                raise gate.GateError(companion_error)
            return gate.verify_installed_companion(
                companion_install_root, platform_key
            )

        def check_sandbox(root: Path) -> Path:
            if sandbox_error:
                raise gate.GateError(sandbox_error)
            return gate.validate_prepared_sandbox(root)

        return gate.LiveGateDependencies(
            root=self.root,
            identity_reader=lambda _root: identity or self.identity,
            port_inspector=selected_ports,
            preflight_reader=gate.load_preflight_report,
            companion_verifier=check_companion,
            sandbox_validator=check_sandbox,
            host_factory=make_host,
            api_factory=lambda: selected_api,
            state_base_provider=state_base_provider or (lambda: self.state_base),
            executor_registry=(
                self.pass_registry if executors is None else executors
            ),
            monotonic=lambda: 1000.0,
            utc_now=lambda: TEST_NOW,
            startup_input_validator=selected_startup_validator,
            websocket_transport_available=lambda: websocket_available,
        )

    def test_l01_passes_both_inactive_states_and_fails_on_exposure(self) -> None:
        for state in ("off", "initializing_required"):
            with self.subTest(state=state):
                context = self.make_row_context(
                    api=LifecycleFakeApi(
                        status={
                            "state": state,
                            "reason": state,
                            "identity_initialized": False,
                        }
                    )
                )
                result = gate.L01SharingOffExecutor().execute(context)
                self.assertEqual(result.verdict, "PASS")
                self.assertEqual(result.observed["sharing_state"], state)

        listener_ports = MappedPortInspector(
            {
                gate.PLAYER_PORT: preflight_gate.PortObservation(
                    gate.PLAYER_PORT, "occupied", (999,)
                )
            }
        )
        listener = gate.L01SharingOffExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={"state": "off", "identity_initialized": False}
                ),
                ports=listener_ports,
            )
        )
        self.assertEqual(listener.verdict, "FAIL")
        self.assertEqual(listener.reason, "unexpected_player_listener")

        records, _identities = self.companion_process_fixture()
        companion = gate.L01SharingOffExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={"state": "off", "identity_initialized": False}
                ),
                process_table=FakeProcessTable(records),
            )
        )
        self.assertEqual(companion.verdict, "FAIL")
        self.assertEqual(companion.reason, "unexpected_companion_process")

        companion_record = records[1]
        companion_path = (
            self.root
            / gate.CAPTURE_RELATIVE
            / "runtime/opentunnel/v0.6.2/opentunnel-darwin-arm64/opentunnel"
        )
        other_profile_process = gate.ProcessRecord(
            companion_record.pid,
            companion_record.parent_pid,
            companion_record.uid,
            companion_record.started_at,
            companion_record.creation_token,
            shlex.join(
                [
                    str(companion_path),
                    "serve",
                    "--profile",
                    "unrelated-profile",
                ]
            ),
        )
        other_profile = gate.L01SharingOffExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={"state": "off", "identity_initialized": False}
                ),
                process_table=FakeProcessTable((other_profile_process,)),
            )
        )
        self.assertEqual(other_profile.verdict, "FAIL")
        self.assertEqual(other_profile.reason, "unexpected_companion_process")

        unobservable = gate.L01SharingOffExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={"state": "off", "identity_initialized": False}
                ),
                ports=MappedPortInspector({}),
            )
        )
        self.assertEqual(unobservable.verdict, "BLOCKED")
        self.assertEqual(
            unobservable.reason, "player_listener_observation_unavailable"
        )

        def execute_public_probe(response: gate.HostApiResponse) -> gate.RowExecutionResult:
            context = self.make_row_context(
                api=LifecycleFakeApi(
                    status={"state": "off", "identity_initialized": False},
                    post_handlers={"copy-invitation": lambda _payload: response},
                )
            )
            return gate.L01SharingOffExecutor().execute(context)

        exposed = execute_public_probe(
            gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "invitation": "https://neq-share.account.opentunnel.xyz",
                },
            )
        )
        self.assertEqual(exposed.verdict, "FAIL")
        self.assertEqual(exposed.reason, "unexpected_public_exposure")
        unavailable_public_observation = execute_public_probe(
            gate.HostApiResponse(503, {"ok": False, "reason": "service_unavailable"})
        )
        self.assertEqual(unavailable_public_observation.verdict, "BLOCKED")
        self.assertEqual(
            unavailable_public_observation.reason,
            "public_exposure_observation_unavailable",
        )
        self.assertEqual(
            unavailable_public_observation.observed["failure_diagnostic"][
                "http_status"
            ],
            503,
        )
        self.assertEqual(
            unavailable_public_observation.observed["failure_diagnostic"][
                "reason_code"
            ],
            "service_unavailable",
        )
        secret_reason = execute_public_probe(
            gate.HostApiResponse(
                503,
                {"ok": False, "reason": "row-payload-secret-sentinel"},
            )
        )
        self.assertEqual(
            secret_reason.observed["failure_diagnostic"]["reason_code"],
            "unclassified_reason",
        )
        self.assertNotIn(
            "row-payload-secret-sentinel", repr(secret_reason.observed)
        )

    def test_l01_caught_exception_diagnostic_allowlists_class_and_reason(self) -> None:
        class RaisingApi:
            def get_status(self, *, timeout_seconds: float | None = None):
                raise gate.HostApiError("row-reason-secret-sentinel")

        context = self.make_row_context(api=RaisingApi())
        result = gate.L01SharingOffExecutor().execute(context)

        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "l01_observation_unavailable")
        diagnostic = result.observed["failure_diagnostic"]
        self.assertEqual(diagnostic["category"], "caught_exception")
        self.assertEqual(diagnostic["exception_class"], "HostApiError")
        self.assertEqual(diagnostic["gate_step"], "l01_status_query")
        self.assertIsNone(diagnostic["http_status"])
        self.assertEqual(diagnostic["reason_code"], "unclassified_reason")
        self.assertTrue(diagnostic["raising_frame_available"])
        self.assertRegex(
            diagnostic["raising_frame"],
            r"^scripts/test_n3_live_lifecycle_gate\.py:[1-9][0-9]*$",
        )
        self.assertNotIn("row-reason-secret-sentinel", repr(result.observed))

    def test_transport_class_diagnostic_is_optional_and_closed_labelled(self) -> None:
        diagnostic = gate._make_failure_diagnostic(
            category="caught_exception",
            gate_step="l09_revoke_access",
            exception=gate.PublicClientError(
                "public_transport_unavailable",
                transport_class="remote_disconnected",
            ),
        )

        self.assertEqual(
            diagnostic["transport_class"], "remote_disconnected"
        )
        self.assertTrue(gate._valid_failure_diagnostic(diagnostic))
        self.assertFalse(
            gate._valid_failure_diagnostic(
                {
                    **diagnostic,
                    "transport_class": "/private/pid-4242-secret",
                }
            )
        )

    def test_diagnostic_exception_class_uses_deepest_allowlisted_cause(self) -> None:
        for expected in (
            (
                gate.socketio.exceptions.ConnectionError,
                "SocketIOConnectionError",
            ),
            (
                gate.engineio.exceptions.ConnectionError,
                "EngineIOConnectionError",
            ),
            (
                gate.websocket.WebSocketBadStatusException,
                "WebSocketBadStatusException",
            ),
        ):
            self.assertIn(expected, gate._DIAGNOSTIC_EXCEPTION_CLASSES)

        class FakeSocketIOError(Exception):
            pass

        class FakeEngineIOError(Exception):
            pass

        class FakeWebSocketBadStatusError(Exception):
            pass

        fake_types = (
            (FakeSocketIOError, "SocketIOConnectionError"),
            (FakeEngineIOError, "EngineIOConnectionError"),
            (FakeWebSocketBadStatusError, "WebSocketBadStatusException"),
        )
        with patch.object(
            gate,
            "_DIAGNOSTIC_EXCEPTION_CLASSES",
            gate._DIAGNOSTIC_EXCEPTION_CLASSES + fake_types,
        ):
            for fake_type, expected_label in fake_types:
                with self.subTest(expected_label=expected_label):
                    self.assertEqual(
                        gate._diagnostic_exception_class(fake_type()),
                        expected_label,
                    )

            outer = ValueError("outer")
            middle = FakeSocketIOError("middle")
            deepest = FakeWebSocketBadStatusError("deepest")
            outer.__cause__ = middle
            middle.__context__ = deepest
            self.assertEqual(
                gate._diagnostic_exception_class(outer),
                "WebSocketBadStatusException",
            )
            self.assertEqual(
                gate._diagnostic_exception_class(Exception("unknown")),
                "OtherException",
            )

            beyond_limit: BaseException = FakeEngineIOError("too deep")
            for _ in range(7):
                wrapper = Exception("wrapper")
                wrapper.__cause__ = beyond_limit
                beyond_limit = wrapper
            self.assertEqual(
                gate._diagnostic_exception_class(beyond_limit),
                "OtherException",
            )

    def test_l01_caught_exception_propagates_each_host_api_error_reason(self) -> None:
        for reason in (
            "host_api_action_invalid",
            "host_api_payload_invalid",
            "host_api_payload_too_large",
            "host_api_timeout_invalid",
            "managed_host_ownership_failed",
        ):
            with self.subTest(reason=reason):
                class RaisingApi:
                    def get_status(self, *, timeout_seconds: float | None = None):
                        raise gate.HostApiError(reason)

                context = self.make_row_context(api=RaisingApi())
                result = gate.L01SharingOffExecutor().execute(context)
                diagnostic = result.observed["failure_diagnostic"]
                self.assertEqual(diagnostic["reason_code"], reason)

    def test_companion_process_identification_uses_capture_copy_path(self) -> None:
        context = self.make_row_context()
        records, _identities = self.companion_process_fixture()
        capture_companion = gate._companion_path(context)
        repository_companion = self._write_companion_install(self.root)
        repository_record = gate.ProcessRecord(
            556,
            444,
            os.getuid(),
            datetime(2026, 11, 11, 11, 2, 0),
            "repository-copy-child",
            shlex.join(
                [
                    str(repository_companion),
                    "serve",
                    "--profile",
                    gate.DEFAULT_PROFILE,
                ]
            ),
        )

        matches = gate._matching_companion_processes(
            (*records, repository_record),
            capture_companion,
            gate.DEFAULT_PROFILE,
        )

        expected_capture_path = (
            context.companion_install_root
            / "runtime/opentunnel/v0.6.2/opentunnel-darwin-arm64/opentunnel"
        )
        self.assertEqual(capture_companion, expected_capture_path)
        self.assertEqual(matches, (records[2],))

    def test_l02_initializes_once_checks_projection_and_cleanup(self) -> None:
        initial = {
            "state": "initializing_required",
            "reason": "initializing_required",
            "identity_initialized": False,
            "identity_up_invocations": 0,
        }
        initialized = {
            "state": "off",
            "reason": "off",
            "identity_initialized": True,
            "identity_up_invocations": 1,
        }
        init_calls = 0

        def initialize(payload: Mapping[str, object]) -> gate.HostApiResponse:
            nonlocal init_calls
            init_calls += 1
            self.assertEqual(dict(payload), {"confirm": True})
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "identity_initialized",
                    "status": initialized,
                },
            )

        context_for_profile = self.make_row_context(api=LifecycleFakeApi(status=initial))
        profile_calls: list[tuple[Path, Mapping[str, object]]] = []

        def fake_prepare_profile(path: Path, **kwargs: object) -> object:
            profile_calls.append((path, kwargs))
            return SimpleNamespace(state="ready", layout=object())

        with patch.object(gate, "prepare_profile", side_effect=fake_prepare_profile):
            self.assertIsNotNone(gate._gate_profile_layout(context_for_profile))
        self.assertEqual(
            profile_calls[0][0],
            context_for_profile.host.state_root,
        )

        def execute(observer: FakeIdentityObserver) -> gate.RowExecutionResult:
            context = self.make_row_context(
                api=LifecycleFakeApi(
                    status=initial,
                    post_handlers={"initialize-identity": initialize},
                ),
                identity_observer_factory=lambda _layout, _path: observer,
            )
            with patch.object(
                gate,
                "prepare_profile",
                return_value=SimpleNamespace(state="ready", layout=object()),
            ):
                return gate.L02IdentityInitExecutor().execute(context)

        result = execute(FakeIdentityObserver())
        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(init_calls, 2)
        self.assertEqual(result.observed["identity_up_invocations"], 1)
        self.assertTrue(
            all(item["state"] == "absent" for item in result.observed["postchecks"])
        )
        residual = execute(FakeIdentityObserver("present"))
        self.assertEqual(residual.verdict, "FAIL")
        self.assertEqual(residual.reason, "identity_residual_resource_found")
        unknown = execute(FakeIdentityObserver("unknown"))
        self.assertEqual(unknown.verdict, "BLOCKED")
        self.assertEqual(unknown.reason, "identity_postcheck_unavailable")

        invalid_counter = gate.L02IdentityInitExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={**initial, "identity_up_invocations": True}
                )
            )
        )
        self.assertEqual(invalid_counter.verdict, "FAIL")

    def test_l02_contract_failure_records_bounded_host_response_without_secrets(self) -> None:
        initial = {
            "state": "off",
            "reason": "off",
            "identity_initialized": False,
            "identity_up_invocations": 0,
        }
        secret = "credential-secret-sentinel"
        failure = gate.HostApiResponse(
            503,
            {
                "ok": False,
                "reason": "identity_bootstrap_failed",
                "bootstrap_state": "uncertain",
                "credential": secret,
                "access_token": secret,
                "status": {
                    "state": "failed",
                    "identity_initialized": False,
                    "identity_up_invocations": 0,
                    "private_value": secret,
                },
            },
        )
        context = self.make_row_context(
            api=LifecycleFakeApi(
                status=initial,
                post_handlers={"initialize-identity": lambda _payload: failure},
            )
        )

        result = gate.L02IdentityInitExecutor().execute(context)

        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "identity_initialization_contract_failed")
        self.assertEqual(result.observed["http_status"], 503)
        self.assertIs(result.observed["ok"], False)
        self.assertEqual(result.observed["reason"], "identity_bootstrap_failed")
        self.assertEqual(result.observed["bootstrap_state"], "uncertain")
        self.assertEqual(result.observed["status_state"], "failed")
        self.assertEqual(
            set(result.observed),
            {
                "http_status",
                "ok",
                "reason",
                "bootstrap_state",
                "status_state",
                "identity_initialized",
                "identity_up_invocations",
                "failure_diagnostic",
            },
        )
        self.assertEqual(
            result.observed["failure_diagnostic"]["reason_code"],
            "identity_bootstrap_failed",
        )
        self.assertEqual(
            result.observed["failure_diagnostic"]["http_status"], 503
        )
        self.assertNotIn(secret, repr(result.observed))

    def test_l02_second_contract_failure_and_precondition_keep_host_observation(self) -> None:
        initial = {
            "state": "initializing_required",
            "reason": "initializing_required",
            "identity_initialized": False,
            "identity_up_invocations": 0,
        }
        initialized = {
            "state": "off",
            "reason": "off",
            "identity_initialized": True,
            "identity_up_invocations": 1,
        }
        calls = 0

        def initialize(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "reason": "identity_initialized",
                        "status": initialized,
                    },
                )
            return gate.HostApiResponse(
                409,
                {
                    "ok": False,
                    "reason": "identity_already_initialized",
                    "bootstrap_state": "already_initialized",
                    "status": initialized,
                },
            )

        context = self.make_row_context(
            api=LifecycleFakeApi(
                status=initial,
                post_handlers={"initialize-identity": initialize},
            ),
            identity_observer_factory=lambda _layout, _path: FakeIdentityObserver(),
        )
        with patch.object(
            gate,
            "prepare_profile",
            return_value=SimpleNamespace(state="ready", layout=object()),
        ):
            second_failure = gate.L02IdentityInitExecutor().execute(context)
        self.assertEqual(
            second_failure.reason, "identity_initialization_not_idempotent"
        )
        self.assertEqual(second_failure.observed["http_status"], 409)
        self.assertEqual(
            second_failure.observed["reason"], "identity_already_initialized"
        )
        self.assertEqual(
            second_failure.observed["bootstrap_state"], "already_initialized"
        )

        precondition = gate.L02IdentityInitExecutor().execute(
            self.make_row_context(
                api=LifecycleFakeApi(
                    status={
                        **initial,
                        "state": "ready",
                        "identity_initialized": True,
                    }
                )
            )
        )
        self.assertEqual(precondition.reason, "sharing_not_off")
        self.assertEqual(precondition.observed["http_status"], 200)
        self.assertEqual(precondition.observed["status_state"], "ready")

    def test_l03_public_access_boundary_uses_only_injected_fakes(self) -> None:
        service = FakePublicService()
        ready = {
            "state": "ready",
            "reason": "ready",
            "generation": 1,
            "companion_launches": 1,
        }
        api = LifecycleFakeApi(
            status={"state": "off", "reason": "off"},
            post_handlers={
                "issue-access": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "credential": service.credential}
                ),
                "start": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "reason": "ready", "status": ready}
                ),
                "copy-invitation": lambda _payload: gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "invitation": service.accepted_origin,
                        "status": ready,
                    },
                ),
            },
        )
        context = self.make_row_context(api=api, public_service=service)
        clients = self.prepare_l03_startup(context, api)
        result = gate.L03PublicAccessExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertTrue(result.observed["unauthenticated_snapshot_data_free"])
        self.assertEqual(result.observed["unauthenticated_snapshot_status"], 404)
        self.assertEqual(result.observed["authenticated_snapshot_status"], 200)
        self.assertIsNone(
            result.observed["authenticated_snapshot_error_code"]
        )
        self.assertTrue(result.observed["authenticated_socket_snapshot_valid"])
        self.assertTrue(result.observed["host_socket_namespace_refused"])
        self.assertNotIn(service.credential, repr(result))
        self.assertNotIn(service.accepted_origin, repr(result))
        self.assertIn(service.credential, context.secrets)
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].connect_args, ("http://127.0.0.1:8360",))
        self.assertEqual(
            clients[0].connect_kwargs["headers"],
            {"Origin": "http://127.0.0.1:8360"},
        )
        self.assertEqual(clients[0].connect_kwargs["transports"], ["polling"])
        self.assertFalse(clients[0].options["reconnection"])
        self.assertFalse(clients[0].connect_kwargs["retry"])
        self.assert_single_start_game_emission(clients[0])
        self.assertEqual(clients[0].disconnect_calls, 1)
        self.assertEqual(result.observed["provider_attempts_in_startup_window"], 2)
        self.assertEqual(result.observed["startup_task_receipt_count"], 2)
        self.assertEqual(
            result.observed["startup_task_receipt_order"],
            ["action_prediction", "dm_main"],
        )
        self.assertEqual(result.observed["startup_narration_receipt_count"], 1)
        self.assertEqual(result.observed["startup_provider_cost_usd"], 0.02)
        self.assertEqual(
            result.observed["startup_narration_requested_model"],
            "openai/gpt-6-luna",
        )
        self.assertEqual(
            result.observed["startup_narration_cost_provenance"], "actual"
        )
        self.assertEqual(result.observed["startup_narration_cost_complete"], True)
        self.assertEqual(result.observed["startup_narration_retry"], False)
        self.assertEqual(result.observed["startup_narration_fallback"], False)
        self.assertNotIn("narration must not be retained", repr(result))

        exposed_service = FakePublicService()
        exposed_service.overrides[("POST", "/api/player-sharing/start")] = (
            FakePublicService._json(200, {"state": "ready"})
        )
        exposed_api = LifecycleFakeApi(
                    status={"state": "off"},
                    post_handlers={
                        "issue-access": lambda _payload: gate.HostApiResponse(
                            200,
                            {"ok": True, "credential": exposed_service.credential},
                        ),
                        "start": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "reason": "ready", "status": ready}
                        ),
                        "copy-invitation": lambda _payload: gate.HostApiResponse(
                            200,
                            {
                                "ok": True,
                                "invitation": exposed_service.accepted_origin,
                            },
                        ),
                    },
                )
        exposed_context = self.make_row_context(
            api=exposed_api, public_service=exposed_service
        )
        self.prepare_l03_startup(exposed_context, exposed_api)
        exposed = gate.L03PublicAccessExecutor().execute(exposed_context)
        self.assertEqual(exposed.verdict, "FAIL")
        self.assertEqual(exposed.reason, "public_host_route_exposed")

        data_service = FakePublicService()
        data_service.overrides[("GET", "/api/player/snapshot")] = (
            FakePublicService._json(403, {"error": "not_found", "party": {"name": "secret"}})
        )
        data_api = LifecycleFakeApi(
                    status={"state": "off"},
                    post_handlers={
                        "issue-access": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "credential": data_service.credential}
                        ),
                        "start": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "reason": "ready", "status": ready}
                        ),
                        "copy-invitation": lambda _payload: gate.HostApiResponse(
                            200,
                            {"ok": True, "invitation": data_service.accepted_origin},
                        ),
                    },
                )
        data_context = self.make_row_context(api=data_api, public_service=data_service)
        self.prepare_l03_startup(data_context, data_api)
        data_exposure = gate.L03PublicAccessExecutor().execute(data_context)
        self.assertEqual(data_exposure.verdict, "FAIL")
        self.assertEqual(
            data_exposure.reason, "unauthenticated_snapshot_boundary_failed"
        )

        unavailable_service = FakePublicService()
        unavailable_service.set_available(False)
        unavailable_api = LifecycleFakeApi(
                    status={"state": "off"},
                    post_handlers={
                        "issue-access": lambda _payload: gate.HostApiResponse(
                            200,
                            {"ok": True, "credential": unavailable_service.credential},
                        ),
                        "start": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "reason": "ready", "status": ready}
                        ),
                        "copy-invitation": lambda _payload: gate.HostApiResponse(
                            200,
                            {
                                "ok": True,
                                "invitation": unavailable_service.accepted_origin,
                            },
                        ),
                    },
                )
        unavailable_context = self.make_row_context(
            api=unavailable_api, public_service=unavailable_service
        )
        self.prepare_l03_startup(unavailable_context, unavailable_api)
        unavailable = gate.L03PublicAccessExecutor().execute(unavailable_context)
        self.assertEqual(unavailable.verdict, "BLOCKED")

        def execute_l03_variant(
            variant_service: FakePublicService,
        ) -> gate.RowExecutionResult:
            variant_api = LifecycleFakeApi(
                status={"state": "off", "reason": "off"},
                post_handlers={
                    "issue-access": lambda _payload: gate.HostApiResponse(
                        200,
                        {"ok": True, "credential": variant_service.credential},
                    ),
                    "start": lambda _payload: gate.HostApiResponse(
                        200, {"ok": True, "reason": "ready", "status": ready}
                    ),
                    "copy-invitation": lambda _payload: gate.HostApiResponse(
                        200,
                        {
                            "ok": True,
                            "invitation": variant_service.accepted_origin,
                        },
                    ),
                },
            )
            variant_context = self.make_row_context(
                api=variant_api, public_service=variant_service
            )
            self.prepare_l03_startup(variant_context, variant_api)
            return gate.L03PublicAccessExecutor().execute(variant_context)

        unauthenticated_200_service = FakePublicService()
        unauthenticated_200_service.overrides[("GET", "/api/player/snapshot")] = (
            FakePublicService._json(200, unauthenticated_200_service.snapshot)
        )
        unauthenticated_200 = execute_l03_variant(unauthenticated_200_service)
        self.assertEqual(unauthenticated_200.verdict, "FAIL")
        self.assertEqual(
            unauthenticated_200.reason,
            "unauthenticated_snapshot_boundary_failed",
        )

        exposed_socket_service = FakePublicService()
        exposed_socket_service.allow_host_namespace = True
        exposed_socket = execute_l03_variant(exposed_socket_service)
        self.assertEqual(exposed_socket.verdict, "FAIL")
        self.assertEqual(
            exposed_socket.reason, "public_host_socket_namespace_exposed"
        )
        self.assertEqual(
            {
                "authenticated_snapshot_status": 200,
                "authenticated_snapshot_error_code": None,
            },
            exposed_socket.observed,
        )

        accepted_wrong_password_service = FakePublicService()
        accepted_wrong_password_service.accept_invalid_credentials = True
        accepted_wrong_password = execute_l03_variant(
            accepted_wrong_password_service
        )
        self.assertEqual(accepted_wrong_password.verdict, "FAIL")
        self.assertEqual(accepted_wrong_password.reason, "invalid_credential_accepted")
        self.assertEqual(
            {
                "authenticated_snapshot_status": 200,
                "authenticated_snapshot_error_code": None,
            },
            accepted_wrong_password.observed,
        )

        accepted_forged_origin_service = FakePublicService()
        accepted_forged_origin_service.accept_forged_origin = True
        accepted_forged_origin = execute_l03_variant(accepted_forged_origin_service)
        self.assertEqual(accepted_forged_origin.verdict, "FAIL")
        self.assertEqual(accepted_forged_origin.reason, "forged_origin_accepted")
        self.assertEqual(
            {
                "authenticated_snapshot_status": 200,
                "authenticated_snapshot_error_code": None,
            },
            accepted_forged_origin.observed,
        )

        refused_socket_service = FakePublicService()
        refused_socket_service.player_namespace_refused = True
        refused_socket = execute_l03_variant(refused_socket_service)
        self.assertEqual(refused_socket.verdict, "BLOCKED")
        self.assertEqual(
            refused_socket.reason, "l03_public_observation_unavailable"
        )
        refused_socket_diagnostic = refused_socket.observed["failure_diagnostic"]
        self.assertEqual(
            refused_socket_diagnostic["reason_code"], "public_socket_unavailable"
        )
        self.assertEqual(
            refused_socket_diagnostic["exception_class"],
            "SocketIOConnectionError",
        )

        fixture_value = "fixture-value"
        fixture_detail = (
            "fixture detail at https://socket.fixture.invalid " + fixture_value
        )
        service_fixture = FakePublicService(
            "https://socket.fixture.invalid", credential=fixture_value
        )
        with patch.object(
            FakePublicSocket,
            "connect",
            side_effect=RuntimeError(fixture_detail),
        ):
            result_fixture = execute_l03_variant(service_fixture)
        self.assertEqual(result_fixture.verdict, "BLOCKED")
        self.assertEqual(
            result_fixture.observed["failure_diagnostic"]["reason_code"],
            "public_socket_unavailable",
        )
        self.assertEqual(
            result_fixture.observed["failure_diagnostic"]["exception_class"],
            "RuntimeError",
        )
        fixture_result_repr = repr(result_fixture)
        self.assertNotIn(fixture_detail, fixture_result_repr)
        self.assertNotIn(service_fixture.accepted_origin, fixture_result_repr)
        self.assertNotIn(fixture_value, fixture_result_repr)

        insecure_cookie_service = FakePublicService()
        insecure_cookie_service.session_cookie_attributes = "HttpOnly; SameSite=Lax"
        insecure_cookie = execute_l03_variant(insecure_cookie_service)
        self.assertEqual(insecure_cookie.verdict, "FAIL")
        self.assertEqual(insecure_cookie.reason, "public_response_contract_invalid")

        missing_socket_snapshot_service = FakePublicService()
        missing_socket_snapshot_service.suppress_socket_snapshot = True
        missing_socket_snapshot = execute_l03_variant(
            missing_socket_snapshot_service
        )
        self.assertEqual(missing_socket_snapshot.verdict, "FAIL")
        self.assertEqual(
            missing_socket_snapshot.reason, "public_response_contract_invalid"
        )

    def test_l03_public_shell_failure_records_bounded_status_and_error(self) -> None:
        service = FakePublicService()
        service.overrides[("GET", "/")] = FakePublicService._json(
            403,
            {
                "error": "request_rejected",
                "detail": "sharing-player.example",
                "location": "https://sharing-player.example/",
            },
        )
        ready = {
            "state": "ready",
            "reason": "ready",
            "generation": 1,
            "companion_launches": 1,
        }
        api = LifecycleFakeApi(
            status={"state": "off", "reason": "off"},
            post_handlers={
                "issue-access": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "credential": service.credential}
                ),
                "start": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "reason": "ready", "status": ready}
                ),
                "copy-invitation": lambda _payload: gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "invitation": service.accepted_origin,
                        "status": ready,
                    },
                ),
            },
        )
        context = self.make_row_context(api=api, public_service=service)
        self.prepare_l03_startup(context, api)

        result = gate.L03PublicAccessExecutor().execute(context)

        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "public_player_shell_unavailable")
        self.assertEqual(
            result.observed,
            {
                "public_shell_status": 403,
                "public_shell_error": "request_rejected",
            },
        )
        self.assertNotIn(service.accepted_origin, repr(result.observed))
        self.assertNotIn("sharing-player.example", repr(result.observed))

    def test_l03_authenticated_snapshot_failure_records_only_bounded_observation(
        self,
    ) -> None:
        secret = "authenticated-snapshot-private-sentinel"
        cases = (
            (
                "snapshot-unavailable",
                gate.PublicHttpResponse(
                    503,
                    (("X-Diagnostic-Secret", secret),),
                    json.dumps(
                        {"error": "snapshot_unavailable", "detail": secret}
                    ).encode("ascii"),
                ),
                503,
                "snapshot_unavailable",
            ),
            (
                "rate-limited",
                gate.PublicHttpResponse(
                    429,
                    (("Content-Type", "application/json"),),
                    b'{"error":"rate_limited"}',
                ),
                429,
                "rate_limited",
            ),
            (
                "malicious-reason",
                gate.PublicHttpResponse(
                    503,
                    (("X-Diagnostic-Secret", secret),),
                    json.dumps({"error": secret, "token": secret}).encode("ascii"),
                ),
                503,
                "unclassified",
            ),
            (
                "malformed-body",
                gate.PublicHttpResponse(
                    503,
                    (("Content-Type", "application/json"),),
                    ('{"error":"snapshot_unavailable","detail":"%s"' % secret).encode(
                        "ascii"
                    ),
                ),
                503,
                "unclassified",
            ),
        )
        for case, response, expected_status, expected_error in cases:
            with self.subTest(case=case):
                service = FakePublicService()
                ready = {
                    "state": "ready",
                    "reason": "ready",
                    "generation": 1,
                    "companion_launches": 1,
                }
                api = LifecycleFakeApi(
                    status={"state": "off", "reason": "off"},
                    post_handlers={
                        "issue-access": lambda _payload, current=service: (
                            gate.HostApiResponse(
                                200,
                                {"ok": True, "credential": current.credential},
                            )
                        ),
                        "start": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "reason": "ready", "status": ready}
                        ),
                        "copy-invitation": lambda _payload, current=service: (
                            gate.HostApiResponse(
                                200,
                                {
                                    "ok": True,
                                    "invitation": current.accepted_origin,
                                },
                            )
                        ),
                    },
                )
                context = self.make_row_context(api=api, public_service=service)
                self.prepare_l03_startup(context, api)
                original_request = context.public_client._requester
                snapshot_reads = 0

                def requester(
                    hostname,
                    port,
                    method,
                    path,
                    headers,
                    body,
                    timeout,
                ):
                    nonlocal snapshot_reads
                    if method == "GET" and path == "/api/player/snapshot":
                        snapshot_reads += 1
                        if snapshot_reads == 2:
                            return response
                    return original_request(
                        hostname, port, method, path, headers, body, timeout
                    )

                context.public_client._requester = requester
                result = gate.L03PublicAccessExecutor().execute(context)

                self.assertEqual("FAIL", result.verdict)
                self.assertEqual("authenticated_snapshot_unavailable", result.reason)
                self.assertEqual(
                    {
                        "authenticated_snapshot_status": expected_status,
                        "authenticated_snapshot_error_code": expected_error,
                    },
                    result.observed,
                )
                emitted = json.dumps(result.observed, ensure_ascii=True)
                self.assertNotIn(secret, emitted)
                self.assertNotIn(secret, repr(result))

    def test_l03_startup_prechecks_fail_before_socket_connection(self) -> None:
        context = self.make_row_context()
        api = context.host_api
        assert isinstance(api, LifecycleFakeApi)
        clients = self.prepare_l03_startup(context, api)

        def reject_seed(_sandbox: Path):
            raise gate.GateError("startup_seed_precheck_failed")

        context.startup_input_validator = reject_seed
        result = gate.L03PublicAccessExecutor().execute(context)
        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "startup_seed_precheck_failed")
        self.assertEqual(clients, [])
        self.assertEqual(api.calls, [])

        existing_runtime_context = self.make_row_context(
            api=LifecycleFakeApi(
                status={
                    "checks": {"local_runtime": True},
                }
            )
        )
        existing_runtime_api = existing_runtime_context.host_api
        assert isinstance(existing_runtime_api, LifecycleFakeApi)
        runtime_clients = self.prepare_l03_startup(
            existing_runtime_context, existing_runtime_api
        )
        existing_runtime_api.status_sequence[0] = {
            "checks": {"local_runtime": True}
        }
        result = gate.L03PublicAccessExecutor().execute(existing_runtime_context)
        self.assertEqual(result.reason, "startup_runtime_already_running")
        self.assertEqual(runtime_clients, [])

    def test_l03_startup_requires_exact_ordered_task_receipts_without_fallback(self) -> None:
        missing_api = LifecycleFakeApi()
        missing_clock = [1000.0]
        missing_context = self.make_row_context(
            api=missing_api,
            monotonic=lambda: missing_clock[0],
            sleep=lambda seconds: missing_clock.__setitem__(
                0, missing_clock[0] + seconds
            ),
        )
        missing_clients = self.prepare_l03_startup(
            missing_context,
            missing_api,
            receipt_tasks=("action_prediction",),
        )
        with patch.object(gate, "HOST_RUNTIME_STARTUP_TIMEOUT_SECONDS", 1.0):
            missing = gate.L03PublicAccessExecutor().execute(missing_context)
        self.assertEqual(missing.verdict, "FAIL")
        self.assertEqual(
            missing.reason, "startup_provider_task_receipt_missing"
        )
        self.assert_single_start_game_emission(missing_clients[0])

        invalid_cases = (
            (
                "duplicate",
                ("action_prediction", "action_prediction"),
                False,
                "startup_provider_task_sequence_invalid",
            ),
            (
                "extra",
                ("action_prediction", "dm_main", "dm_main"),
                False,
                "startup_provider_receipt_count_invalid",
            ),
            (
                "reversed",
                ("dm_main", "action_prediction"),
                False,
                "startup_provider_task_sequence_invalid",
            ),
            (
                "outside-list",
                ("unapproved_task",),
                False,
                "startup_provider_task_sequence_invalid",
            ),
            (
                "fallback",
                gate.STARTUP_TASKS,
                True,
                "startup_narration_receipt_invalid",
            ),
        )
        for label, tasks, fallback, expected_reason in invalid_cases:
            with self.subTest(case=label):
                api = LifecycleFakeApi()
                context = self.make_row_context(api=api)
                clients = self.prepare_l03_startup(
                    context,
                    api,
                    receipt_tasks=tasks,
                    receipt_fallback=fallback,
                )
                result = gate.L03PublicAccessExecutor().execute(context)
                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(result.reason, expected_reason)
                self.assert_single_start_game_emission(clients[0])

        for label, receipt_options in (
            ("incomplete-cost", {"receipt_cost_completes": (False, True)}),
            ("inconsistent-priced-cost", {"receipt_entry_costs": (0.02, 0.01)}),
        ):
            with self.subTest(case=label):
                api = LifecycleFakeApi()
                context = self.make_row_context(api=api)
                clients = self.prepare_l03_startup(
                    context, api, **receipt_options
                )
                result = gate.L03PublicAccessExecutor().execute(context)
                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(
                    result.reason, "startup_narration_receipt_invalid"
                )
                self.assert_single_start_game_emission(clients[0])

        outside_window_api = LifecycleFakeApi()
        outside_window_context = self.make_row_context(api=outside_window_api)
        outside_window_clients = self.prepare_l03_startup(
            outside_window_context,
            outside_window_api,
            reservation_timestamp="2000-01-01T00:00:00Z",
        )
        outside_window = gate.L03PublicAccessExecutor().execute(
            outside_window_context
        )
        self.assertEqual(outside_window.verdict, "FAIL")
        self.assertEqual(
            outside_window.reason, "provider_attempt_outside_startup_window"
        )
        self.assert_single_start_game_emission(outside_window_clients[0])

    def test_l03_budget_refusal_fails_promptly_with_safe_owner_labels(
        self,
    ) -> None:
        for refusal_pid, expected_label in (
            (444, "host_process"),
            (445, "child_process"),
        ):
            with self.subTest(owner=expected_label):
                api = LifecycleFakeApi()
                context = self.make_row_context(api=api)
                if refusal_pid != context.host.owner_pid:
                    context.host.owned_pids = [context.host.owner_pid, refusal_pid]
                    context.host.listener_pids = [context.host.owner_pid]
                clients = self.prepare_l03_startup(
                    context,
                    api,
                    budget_refusal=True,
                    refusal_pid=refusal_pid,
                )

                result = gate.L03PublicAccessExecutor().execute(context)

                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(
                    result.reason, "startup_extra_provider_call_refused"
                )
                self.assertEqual(result.verdict, gate.L03_PROVIDER_REFUSAL_VERDICT)
                self.assertIn(
                    "startup_extra_provider_call_refused",
                    gate._DIAGNOSTIC_REASON_CODES,
                )
                self.assertEqual(
                    result.observed["provider_refusal_count"], 1
                )
                self.assertEqual(
                    result.observed["provider_refusal_ownership_labels"],
                    [expected_label],
                )
                self.assertEqual(result.observed["receipt_count"], 2)
                self.assert_single_start_game_emission(clients[0])
                self.assertFalse(
                    any(
                        method == "POST"
                        for method, _action in api.calls
                    )
                )
                serialized = json.dumps(result.observed, sort_keys=True)
                self.assertNotIn(str(refusal_pid), serialized)
                self.assertNotIn(str(context.host.owner_pid), serialized)
                self.assertNotIn("private-hostname-sentinel", serialized)
                self.assertNotIn("hostname", result.observed)
                self.assertNotIn("pid", result.observed)
                self.assertTrue(serialized.isascii())

        clock = [1000.0]
        sleeps: list[float] = []
        api = LifecycleFakeApi()
        context = self.make_row_context(
            api=api,
            monotonic=lambda: clock[0],
            sleep=lambda seconds: (
                sleeps.append(seconds),
                clock.__setitem__(0, clock[0] + seconds),
            ),
        )
        clients = self.prepare_l03_startup(
            context,
            api,
            budget_refusal=True,
            refusal_pids=(51778, context.host.owner_pid),
            foreign_activated_pids=(51778,),
            startup_events=False,
        )

        result = gate.L03PublicAccessExecutor().execute(context)

        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(
            result.reason, "startup_extra_provider_call_refused"
        )
        self.assertEqual(
            result.observed["provider_refusal_ownership_labels"],
            ["host_process", "unknown"],
        )
        self.assertEqual(result.observed["provider_refusal_count"], 2)
        self.assertEqual(sleeps, [])
        self.assert_single_start_game_emission(clients[0])
        serialized = json.dumps(result.observed, sort_keys=True)
        self.assertNotIn("51778", serialized)
        self.assertNotIn(str(context.host.owner_pid), serialized)
        self.assertNotIn("private-hostname-sentinel", serialized)

    def test_l03_startup_cost_failures_preserve_runtime_observations(self) -> None:
        high_cost_api = LifecycleFakeApi()
        high_cost_context = self.make_row_context(api=high_cost_api)
        self.prepare_l03_startup(
            high_cost_context,
            high_cost_api,
            receipt_costs=(0.04, 0.02),
        )
        high_cost = gate.L03PublicAccessExecutor().execute(high_cost_context)
        self.assertEqual(high_cost.verdict, "FAIL")
        self.assertEqual(high_cost.reason, "startup_provider_cost_cap_exceeded")
        self.assertTrue(high_cost.observed["game_started_event_observed"])
        self.assertTrue(high_cost.observed["local_runtime_ready"])
        self.assertEqual(high_cost.observed["startup_provider_cost_usd"], 0.06)
        self.assertEqual(high_cost.observed["startup_narration_cost_usd"], 0.02)

        cumulative_api = LifecycleFakeApi()
        cumulative_context = self.make_row_context(api=cumulative_api)
        self.prepare_l03_startup(
            cumulative_context,
            cumulative_api,
            receipt_costs=(0.02, 0.02),
            baseline_cost=0.99,
        )
        cumulative = gate.L03PublicAccessExecutor().execute(cumulative_context)
        self.assertEqual(cumulative.verdict, "FAIL")
        self.assertEqual(
            cumulative.reason, "cumulative_narration_cost_cap_exceeded"
        )
        self.assertTrue(cumulative.observed["local_runtime_ready"])
        self.assertEqual(
            cumulative.observed["cumulative_narration_cost_usd"], 1.01
        )

        wrong_model_api = LifecycleFakeApi()
        wrong_model_context = self.make_row_context(api=wrong_model_api)
        wrong_model_clients = self.prepare_l03_startup(
            wrong_model_context,
            wrong_model_api,
            receipt_model="openai/other-model",
        )
        wrong_model = gate.L03PublicAccessExecutor().execute(wrong_model_context)
        self.assertEqual(wrong_model.reason, "startup_narration_receipt_invalid")
        self.assert_single_start_game_emission(wrong_model_clients[0])

        extra_receipt_api = LifecycleFakeApi()
        extra_receipt_context = self.make_row_context(api=extra_receipt_api)
        extra_receipt_clients = self.prepare_l03_startup(
            extra_receipt_context,
            extra_receipt_api,
            receipt_tasks=("action_prediction", "dm_main", "dm_main"),
        )
        extra_receipt = gate.L03PublicAccessExecutor().execute(
            extra_receipt_context
        )
        self.assertEqual(extra_receipt.verdict, "FAIL")
        self.assertEqual(
            extra_receipt.reason, "startup_provider_receipt_count_invalid"
        )
        self.assert_single_start_game_emission(extra_receipt_clients[0])

    def test_l03_startup_readiness_wait_is_bounded(self) -> None:
        clock = [0.0]
        api = LifecycleFakeApi()
        context = self.make_row_context(
            api=api,
            monotonic=lambda: clock[0],
            sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        clients = self.prepare_l03_startup(
            context, api, local_runtime_ready=False
        )
        with patch.object(gate, "HOST_RUNTIME_STARTUP_TIMEOUT_SECONDS", 1.0):
            result = gate.L03PublicAccessExecutor().execute(context)

        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "startup_runtime_timeout")
        self.assert_single_start_game_emission(clients[0])
        self.assertEqual(clients[0].disconnect_calls, 1)
        self.assertGreaterEqual(clock[0], 1.0)
        self.assertEqual(
            result.observed,
            {
                "game_started_event": True,
                "game_output_count": 1,
                "runtime_alive": False,
                "receipt_count": 2,
            },
        )
        serialized = json.dumps(result.observed)
        self.assertTrue(
            all(isinstance(v, (bool, int)) for v in result.observed.values())
        )
        self.assertNotIn("http://", serialized)
        self.assertNotIn("Bearer", serialized)

    def test_l03_startup_succeeds_while_sharing_status_reports_local_runtime_false(
        self,
    ) -> None:
        api = LifecycleFakeApi()
        context = self.make_row_context(api=api)
        clients = self.prepare_l03_startup(context, api)
        self.assertEqual(api.status["checks"]["local_runtime"], False)
        startup_observed, startup_failure = gate._start_local_game_runtime(context)
        self.assertIsNone(startup_failure)
        assert startup_observed is not None
        self.assertTrue(startup_observed["local_runtime_ready"])
        self.assert_single_start_game_emission(clients[0])

    def test_l03_startup_completes_via_real_status_response_though_old_local_runtime_rule_would_time_out(
        self,
    ) -> None:
        """Provider-free, no-companion reproduction of the N3 attempt-11
        defect: the real /api/player-sharing/status projection (built from
        the real PlayerSharingService._initial_snapshot plus the real route
        serializer, never a hand-written True) and the real Socket.IO
        status_response payload keys from handle_request_status. The startup
        wait completes using only the status_response `game_started` signal;
        the retired `checks.local_runtime` source never turns True across the
        whole window, so the old rule would have blocked on
        startup_runtime_timeout even though the runtime is alive."""
        api = LifecycleFakeApi()
        context = self.make_row_context(api=api)
        clients = self.prepare_l03_startup(context, api)

        startup_observed, startup_failure = gate._start_local_game_runtime(context)
        self.assertIsNone(startup_failure)
        assert startup_observed is not None
        self.assertTrue(startup_observed["local_runtime_ready"])
        self.assert_single_start_game_emission(clients[0])

        for _ in range(5):
            retired_status = gate._host_status(context.host_api.get_status())
            retired_checks = (
                retired_status.get("checks")
                if isinstance(retired_status, Mapping)
                else None
            )
            self.assertIsNotNone(retired_checks)
            self.assertIsNot(retired_checks.get("local_runtime"), True)

    def test_recorded_attempt11_startup_telemetry_matches_driver_receipt_contract(
        self,
    ) -> None:
        """The telemetry preserved verbatim from live N3 attempt 11 (real
        provider-reported costs for n3-luna) decodes through the driver's
        real _read_usage_snapshot/_usage_receipts_after/_startup_receipt_is_valid
        path into exactly the two ordered, valid, bounded-cost receipts the
        startup wait requires."""
        context = self.make_row_context()
        sandbox = context.sandbox_root
        usage_path = sandbox / "telemetry_log.jsonl"
        if usage_path.exists():
            usage_path.unlink()
        baseline = gate._read_usage_snapshot(sandbox)
        usage_path.write_bytes(
            RECORDED_ATTEMPT11_STARTUP_TELEMETRY_FIXTURE.read_bytes()
        )
        current = gate._read_usage_snapshot(sandbox)
        receipts = gate._usage_receipts_after(baseline, current)

        self.assertEqual(len(receipts), 2)
        self.assertEqual(
            tuple(receipt.task for receipt in receipts), gate.STARTUP_TASKS
        )
        self.assertTrue(
            all(
                gate._startup_receipt_is_valid(receipt, expected_task)
                for expected_task, receipt in zip(gate.STARTUP_TASKS, receipts)
            )
        )
        total_cost = sum(
            (receipt.cost_usd for receipt in receipts), Decimal("0")
        )
        self.assertLessEqual(total_cost, Decimal("0.05"))
        dm_main_receipt = receipts[1]
        self.assertEqual(dm_main_receipt.task, "dm_main")
        self.assertEqual(dm_main_receipt.cost_provenance, "actual")
        self.assertEqual(dm_main_receipt.cost_source, "provider_reported")

    def test_l03_startup_succeeds_with_recorded_attempt11_receipts_fixture(
        self,
    ) -> None:
        """Same startup-wait success path as the other L03 tests, but the
        receipts come verbatim from the recorded attempt-11 telemetry fixture
        instead of synthetic per-test _usage_record entries."""
        api = LifecycleFakeApi()
        context = self.make_row_context(api=api)
        clients = self.prepare_l03_startup(
            context, api, use_recorded_fixture_receipts=True
        )
        startup_observed, startup_failure = gate._start_local_game_runtime(context)
        self.assertIsNone(startup_failure)
        assert startup_observed is not None
        self.assertTrue(startup_observed["local_runtime_ready"])
        self.assert_single_start_game_emission(clients[0])

    def test_l03_startup_error_event_rejects_runtime_start(self) -> None:
        api = LifecycleFakeApi()
        context = self.make_row_context(api=api)
        clients = self.prepare_l03_startup(context, api, error_event=True)
        result = gate.L03PublicAccessExecutor().execute(context)
        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "game_runtime_start_rejected")
        self.assertEqual(clients[0].emitted, ["start_game"])

    def test_startup_profile_and_usage_receipt_parsers_fail_closed(self) -> None:
        profile_source = b'''MODEL_PROFILES["n3-luna"] = {
    "complex": {"model": "openai/gpt-6-luna", "provider": {"allow_fallbacks": False}},
    "simple": {"model": "openai/gpt-6-luna", "provider": {"allow_fallbacks": False}},
}
ACTIVE_PROFILE = "n3-luna"
'''
        self.assertTrue(gate._literal_profile_assignment(profile_source))
        self.assertFalse(
            gate._literal_profile_assignment(
                profile_source.replace(
                    b'ACTIVE_PROFILE = "n3-luna"',
                    b'ACTIVE_PROFILE = get_profile()',
                )
            )
        )
        self.assertFalse(
            gate._literal_profile_assignment(
                profile_source.replace(
                    b'"openai/gpt-6-luna"', b'"openai/other-model"', 1
                )
            )
        )
        self.assertFalse(
            gate._literal_profile_assignment(
                profile_source.replace(
                    b'"allow_fallbacks": False',
                    b'"allow_fallbacks": True',
                    1,
                )
            )
        )

        sandbox = self.root / gate.CAPTURE_RELATIVE
        model_path = sandbox / "model_config.py"
        model_path.write_bytes(profile_source)
        checks = {
            "registry_has_no_unregistered_modules": True,
            "no_active_combat": True,
            "no_history_user_messages": True,
            "provider_free_startup_seed": True,
            "n3_start_location_exitless": True,
        }
        with patch(
            "scripts.n3_start_game_offline_proof.check_capture_seed_provider_free",
            return_value=checks,
        ):
            validated_checks, usage = gate._validate_capture_startup_inputs(
                sandbox
            )
        self.assertEqual(validated_checks, checks)
        self.assertEqual(usage.cumulative_narration_cost_usd, Decimal("0"))

        bad_checks = dict(checks)
        bad_checks["provider_free_startup_seed"] = False
        with patch(
            "scripts.n3_start_game_offline_proof.check_capture_seed_provider_free",
            return_value=bad_checks,
        ):
            with self.assertRaisesRegex(gate.GateError, "startup_seed_precheck_failed"):
                gate._validate_capture_startup_inputs(sandbox)

        malformed_receipt = self._usage_record(
            call_id="unpriced-call",
            attempt_id="unpriced-attempt",
            cost=0.01,
        ).replace(b'"cost_complete": true', b'"cost_complete": false')
        with self.assertRaisesRegex(gate.GateError, "narration_receipt_unpriced"):
            gate._usage_receipts(malformed_receipt)

    def test_public_url_client_rejects_unsafe_inputs_and_bounds_failures(self) -> None:
        service = FakePublicService()
        client = gate.PublicUrlClient(
            requester=service.request,
            socket_factory=service.socket_factory,
            timeout_seconds=0.1,
        )
        client.bind_invitation(service.accepted_origin)
        for unsafe in (
            "http://neq-share.account.opentunnel.xyz",
            "https://user@neq-share.account.opentunnel.xyz",
            "https://neq-share.account.opentunnel.xyz/path",
            "https://neq-share.account.opentunnel.xyz?query=1",
            "https://neq-share.account.opentunnel.xyz#fragment",
            "https://*.account.opentunnel.xyz",
            "https://NEQ-share.account.opentunnel.xyz",
        ):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(gate.PublicClientError):
                    client.bind_invitation(unsafe)
        with self.assertRaisesRegex(gate.PublicClientError, "public_request_invalid"):
            client.request("DELETE", "/api/player/snapshot")
        with self.assertRaisesRegex(gate.PublicClientError, "public_request_invalid"):
            client.request("GET", "/not-allowlisted")
        with self.assertRaisesRegex(
            gate.PublicClientError, "public_host_override_refused"
        ):
            client.request("GET", "/", headers={"Host": "attacker.invalid"})
        with self.assertRaisesRegex(ValueError, "public_client_timeout_invalid"):
            gate.PublicUrlClient(timeout_seconds=31)

        def timeout_requester(*_args: object) -> gate.PublicHttpResponse:
            raise TimeoutError("credential-secret-sentinel")

        timed = gate.PublicUrlClient(requester=timeout_requester, timeout_seconds=0.1)
        timed.bind_invitation(service.accepted_origin)
        with self.assertRaises(gate.PublicClientError) as raised:
            timed.request("GET", "/")
        self.assertEqual(raised.exception.reason, "public_transport_unavailable")
        self.assertNotIn("credential-secret-sentinel", str(raised.exception))

        delayed_service = FakePublicService()
        delayed_service.suppress_socket_snapshot = True
        delayed_client = gate.PublicUrlClient(
            requester=delayed_service.request,
            socket_factory=delayed_service.socket_factory,
            timeout_seconds=0.01,
        )
        delayed_client.bind_invitation(delayed_service.accepted_origin)
        _response, challenge = delayed_client.login_challenge()
        self.assertIsNotNone(challenge)
        assert challenge is not None
        _login_response, session = delayed_client.login(
            challenge, delayed_service.credential
        )
        self.assertIsNotNone(session)
        assert session is not None
        snapshot = gate._decode_player_snapshot(
            delayed_client.authenticated_snapshot(session)
        )
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        with self.assertRaisesRegex(
            gate.PublicClientError, "public_socket_snapshot_timeout"
        ):
            delayed_client.connect_player_socket(session, snapshot)
        connect_headers = delayed_service.sockets[0].connect_kwargs["headers"]
        self.assertIsInstance(connect_headers, Mapping)
        self.assertFalse(
            any(
                isinstance(name, str) and name.casefold() == "origin"
                for name in connect_headers
            )
        )
        self.assertEqual(
            connect_headers["Cookie"],
            "neq_player_session=" + session.cookie,
        )

    def test_public_https_transport_failures_project_closed_classes(self) -> None:
        cases = (
            (ConnectionRefusedError("refused-host-secret"), "connection_refused"),
            (ConnectionResetError("reset-message-secret"), "connection_reset"),
            (BrokenPipeError("broken-pipe-secret"), "connection_reset"),
            (ConnectionAbortedError("aborted-message-secret"), "connection_reset"),
            (
                http.client.RemoteDisconnected("remote-host-secret"),
                "remote_disconnected",
            ),
            (ssl.SSLEOFError("tls-message-secret"), "tls_eof_or_ssl_error"),
            (
                ssl.SSLZeroReturnError("tls-zero-secret"),
                "tls_eof_or_ssl_error",
            ),
            (
                socket.gaierror("dns-host-secret", "dns-message-secret"),
                "dns_failure",
            ),
            (TimeoutError("timeout-message-secret"), "timeout"),
            (OSError("generic-os-error-secret"), "other"),
            (ValueError("invalid-value-secret"), "other"),
        )

        class RaisingConnection:
            def __init__(self, exception: BaseException) -> None:
                self.exception = exception

            def request(self, *_args: object, **_kwargs: object) -> None:
                raise self.exception

            def close(self) -> None:
                return None

        service = FakePublicService()
        for underlying, expected_class in cases:
            with self.subTest(exception_class=type(underlying).__name__):
                connection = RaisingConnection(underlying)
                client = gate.PublicUrlClient(
                    connection_factory=lambda *_args, **_kwargs: connection,
                    timeout_seconds=0.1,
                )
                client.bind_invitation(service.accepted_origin)
                with self.assertRaises(gate.PublicClientError) as raised:
                    client.request("GET", "/")

                self.assertEqual(
                    raised.exception.reason, "public_transport_unavailable"
                )
                self.assertEqual(raised.exception.transport_class, expected_class)
                self.assertIsNone(raised.exception._original_exception_class)
                self.assertEqual(
                    raised.exception.args, ("public_transport_unavailable",)
                )
                self.assertIsNone(raised.exception.__cause__)
                self.assertIsNone(raised.exception.__context__)
                safe_error = repr(raised.exception)
                self.assertNotIn(str(underlying), safe_error)
                self.assertNotIn(repr(underlying.args), safe_error)
                for argument in underlying.args:
                    if isinstance(argument, str):
                        self.assertNotIn(argument, safe_error)

        self.assertIsNone(
            gate.PublicClientError(
                "public_transport_unavailable",
                transport_class="secret-hostname",
            ).transport_class
        )
        nested = TypeError("outer-secret")
        nested.__cause__ = ValueError("middle-secret")
        nested.__cause__.__cause__ = ConnectionRefusedError("inner-secret")
        self.assertEqual(
            gate._public_transport_class(nested), "connection_refused"
        )
        too_deep = ConnectionRefusedError("too-deep-secret")
        for exception_type in (
            ValueError,
            TypeError,
            ValueError,
            TypeError,
            ValueError,
        ):
            outer = exception_type("outer-secret")
            outer.__cause__ = too_deep
            too_deep = outer
        self.assertEqual(gate._public_transport_class(too_deep), "other")

    def test_public_host_namespace_probe_requires_session_and_explicit_refusal(
        self,
    ) -> None:
        service = FakePublicService()
        client = gate.PublicUrlClient(
            requester=service.request,
            socket_factory=service.socket_factory,
            timeout_seconds=0.1,
        )
        client.bind_invitation(service.accepted_origin)
        with self.assertRaises(gate.PublicClientError) as no_session:
            client.probe_host_socket_namespace()
        self.assertEqual(no_session.exception.reason, "public_session_unavailable")
        self.assertEqual(service.sockets, [])

        challenge_response, challenge = client.login_challenge()
        self.assertEqual(challenge_response.status, 200)
        self.assertIsNotNone(challenge)
        assert challenge is not None
        self.assertIsNotNone(service.credential)
        login_response, session = client.login(challenge, service.credential)
        self.assertEqual(login_response.status, 200)
        self.assertIsNotNone(session)
        assert session is not None

        self.assertTrue(client.probe_host_socket_namespace())
        host_socket = service.sockets[-1]
        connect_headers = host_socket.connect_kwargs["headers"]
        self.assertIsInstance(connect_headers, Mapping)
        self.assertFalse(
            any(
                isinstance(name, str) and name.casefold() == "origin"
                for name in connect_headers
            )
        )
        self.assertEqual(
            connect_headers["Cookie"],
            "neq_player_session=" + session.cookie,
        )

        with patch.object(
            FakePublicSocket,
            "connect",
            side_effect=gate.socketio.exceptions.ConnectionError(
                "Connection error"
            ),
        ):
            with self.assertRaises(gate.PublicClientError) as plain_error:
                client.probe_host_socket_namespace()
        self.assertEqual(
            plain_error.exception.reason,
            "public_socket_observation_unavailable",
        )

    def test_expected_darwin_python_image_requires_the_running_venv(self) -> None:
        context = self.make_row_context()
        native_image_path = self.root / "native-python-image"
        native_image_path.write_text("native image fixture", encoding="ascii")
        native_image = str(native_image_path)
        with patch.object(
            gate.platform, "system", return_value="Darwin"
        ), patch.object(
            gate.process_info,
            "lookup",
            return_value=SimpleNamespace(executable=native_image),
        ):
            self.assertEqual(
                gate._expected_gate_python_image(context),
                Path(native_image),
            )

            unrelated_root = self.root / "unrelated-interpreter"
            unrelated_python = unrelated_root / ".venv" / "bin" / "python"
            unrelated_python.parent.mkdir(parents=True)
            unrelated_target = self.root / "not-the-running-interpreter"
            unrelated_target.write_text("not python", encoding="ascii")
            unrelated_python.symlink_to(unrelated_target)
            context.root = unrelated_root
            self.assertIsNone(gate._expected_gate_python_image(context))

            context.root = self.root
            with patch.object(gate.process_info, "lookup", return_value=None):
                self.assertIsNone(gate._expected_gate_python_image(context))
            with patch.object(
                gate.process_info,
                "lookup",
                side_effect=gate.process_info.ProcessInfoUnavailable(
                    "process_info_unavailable"
                ),
            ):
                self.assertIsNone(gate._expected_gate_python_image(context))

    def test_expected_linux_python_image_requires_native_venv_evidence(self) -> None:
        context = self.make_row_context(platform_key="linux-arm64")
        expected_image = (
            self.root / ".venv" / "bin" / "python"
        ).resolve(strict=True)
        native_image = str(expected_image)
        with patch.object(
            gate.process_info,
            "lookup",
            return_value=SimpleNamespace(executable=native_image),
        ):
            self.assertEqual(
                gate._expected_gate_python_image(context),
                expected_image,
            )

            unrelated_root = self.root / "unrelated-linux-interpreter"
            unrelated_python = unrelated_root / ".venv" / "bin" / "python"
            unrelated_python.parent.mkdir(parents=True)
            unrelated_target = self.root / "unrelated-linux-python-image"
            unrelated_target.write_text("not the running interpreter", encoding="ascii")
            unrelated_python.symlink_to(unrelated_target)
            context.root = unrelated_root
            self.assertIsNone(gate._expected_gate_python_image(context))

            context.root = self.root
            with patch.object(
                gate.process_info,
                "lookup",
                return_value=SimpleNamespace(
                    executable=str(unrelated_target)
                ),
            ):
                self.assertIsNone(gate._expected_gate_python_image(context))

            with patch.object(gate.process_info, "lookup", return_value=None):
                self.assertIsNone(gate._expected_gate_python_image(context))

    def test_darwin_procargs_environment_compares_only_exact_allowlisted_values(self) -> None:
        expected = {
            "HOME": "/state/neq/opentunnel/neq-share/data",
            "XDG_CONFIG_HOME": "/state/neq/opentunnel/neq-share/config",
            "XDG_DATA_HOME": "/state/neq/opentunnel/neq-share/data",
            "XDG_STATE_HOME": "/state/neq/opentunnel/neq-share/state",
            "XDG_RUNTIME_DIR": "/state/neq/opentunnel/neq-share/run",
        }
        argv = (
            b"/capture/opentunnel",
            b"serve",
            b"--profile",
            gate.DEFAULT_PROFILE.encode("ascii"),
        )
        environment = [
            os.fsencode(key) + b"=" + os.fsencode(value)
            for key, value in expected.items()
        ]
        environment.append(b"UNRELATED_SECRET=private-sentinel")
        raw = (
            struct.pack("@i", len(argv))
            + b"/capture/opentunnel\0\0"
            + b"\0".join(argv)
            + b"\0"
            + b"\0".join(environment)
            + b"\0"
        )

        self.assertIs(
            gate._parse_darwin_procargs_environment_matches(raw, expected), True
        )
        foreign_environment = list(environment)
        foreign_environment[0] = b"HOME=/foreign/home"
        foreign_raw = (
            struct.pack("@i", len(argv))
            + b"/capture/opentunnel\0\0"
            + b"\0".join(argv)
            + b"\0"
            + b"\0".join(foreign_environment)
            + b"\0"
        )
        self.assertIs(
            gate._parse_darwin_procargs_environment_matches(
                foreign_raw, expected
            ),
            False,
        )
        missing_raw = raw.replace(
            b"XDG_RUNTIME_DIR=/state/neq/opentunnel/neq-share/run\0", b""
        )
        self.assertIs(
            gate._parse_darwin_procargs_environment_matches(
                missing_raw, expected
            ),
            False,
        )
        self.assertIsNone(
            gate._parse_darwin_procargs_environment_matches(
                raw[: struct.calcsize("@i")], expected
            )
        )

    def _linux_expected_environment(self) -> dict[str, str]:
        return {
            "HOME": "/state/neq/opentunnel/neq-share/data",
            "XDG_CONFIG_HOME": "/state/neq/opentunnel/neq-share/config",
            "XDG_DATA_HOME": "/state/neq/opentunnel/neq-share/data",
            "XDG_STATE_HOME": "/state/neq/opentunnel/neq-share/state",
            "XDG_RUNTIME_DIR": "/state/neq/opentunnel/neq-share/run",
        }

    def _write_linux_proc_fixture(
        self,
        expected: Mapping[str, str],
        *,
        pid: int = 555,
        uid_values: tuple[int, int, int, int] | None = None,
        start_ticks: int = 123,
    ) -> tuple[Path, Path]:
        selected_uid_values = uid_values or (os.getuid(),) * 4
        proc_root = self.root / "proc-fixture"
        process_dir = proc_root / str(pid)
        process_dir.mkdir(parents=True, exist_ok=True)
        stat_fields = ["S", "1", "1"] + ["0"] * 16 + [str(start_ticks)]
        (process_dir / "stat").write_text(
            f"{pid} (opentunnel) {' '.join(stat_fields)}\n",
            encoding="ascii",
        )
        uid_text = " ".join(str(value) for value in selected_uid_values)
        (process_dir / "status").write_text(
            f"Name:\topentunnel\nPid:\t{pid}\nUid:\t{uid_text}\n",
            encoding="ascii",
        )
        entries = [
            os.fsencode(key) + b"=" + os.fsencode(value)
            for key, value in expected.items()
        ]
        entries.append(b"UNRELATED_SECRET=private-sentinel")
        (process_dir / "environ").write_bytes(b"\0".join(entries) + b"\0")
        return proc_root, process_dir

    def test_linux_environment_parser_is_bounded_exact_and_secret_free(self) -> None:
        expected = self._linux_expected_environment()
        entries = [
            os.fsencode(key) + b"=" + os.fsencode(value)
            for key, value in expected.items()
        ]
        entries.append(b"UNRELATED_SECRET=private-sentinel")
        raw = b"\0".join(entries) + b"\0"

        self.assertIs(
            gate._parse_linux_process_environment_matches(raw, expected), True
        )
        self.assertIsNone(
            gate._parse_linux_process_environment_matches(
                raw + entries[0] + b"\0", expected
            )
        )
        self.assertIsNone(
            gate._parse_linux_process_environment_matches(
                raw.replace(entries[0] + b"\0", b"", 1)
                .replace(b"XDG_CONFIG_HOME=", b"XDG_CONFIG_HOME", 1),
                expected,
            )
        )
        self.assertIsNone(
            gate._parse_linux_process_environment_matches(raw[:-1], expected)
        )
        self.assertIsNone(
            gate._parse_linux_process_environment_matches(
                b"x" * (gate.MAX_LINUX_PROC_ENVIRON_BYTES + 1), expected
            )
        )
        self.assertIs(
            gate._parse_linux_process_environment_matches(
                b"HOME=/foreign/home\0", expected
            ),
            False,
        )
        observation = gate._parse_linux_process_environment_matches(raw, expected)
        self.assertNotIn("private-sentinel", repr(observation))

    def test_linux_proc_environment_requires_current_uid_and_stable_process(self) -> None:
        expected = self._linux_expected_environment()
        proc_root, process_dir = self._write_linux_proc_fixture(expected)

        self.assertIs(
            gate._linux_process_environment_matches(
                555,
                expected,
                platform_key="linux-arm64",
                proc_root=proc_root,
            ),
            True,
        )
        self.assertIsNone(
            gate._linux_process_environment_matches(
                555,
                expected,
                platform_key="macos-arm64",
                proc_root=proc_root,
            )
        )

        other_uid = os.getuid() + 1
        (process_dir / "status").write_text(
            f"Name:\topentunnel\nPid:\t555\n"
            f"Uid:\t{other_uid} {other_uid} {other_uid} {other_uid}\n",
            encoding="ascii",
        )
        self.assertIs(
            gate._linux_process_environment_matches(
                555,
                expected,
                platform_key="linux-arm64",
                proc_root=proc_root,
            ),
            False,
        )

        (process_dir / "status").write_text(
            f"Name:\topentunnel\nPid:\t555\n"
            f"Uid:\t{os.getuid()} {os.getuid()} {os.getuid()} {os.getuid()}\n",
            encoding="ascii",
        )
        (process_dir / "environ").write_bytes(
            b"HOME=/only-one-required-value\0"
        )
        self.assertIs(
            gate._linux_process_environment_matches(
                555,
                expected,
                platform_key="linux-arm64",
                proc_root=proc_root,
            ),
            False,
        )

        self._write_linux_proc_fixture(expected)
        original_read = gate._read_linux_proc_bytes
        (process_dir / "environ").write_bytes(
            b"X=" * (gate.MAX_LINUX_PROC_ENVIRON_BYTES // 2 + 1)
        )
        self.assertIsNone(
            gate._linux_process_environment_matches(
                555,
                expected,
                platform_key="linux-arm64",
                proc_root=proc_root,
            )
        )
        self._write_linux_proc_fixture(expected)

        def unreadable_environment(path: Path, maximum: int) -> bytes | None:
            if Path(path).name == "environ":
                return None
            return original_read(path, maximum)

        with patch.object(
            gate, "_read_linux_proc_bytes", side_effect=unreadable_environment
        ):
            self.assertIsNone(
                gate._linux_process_environment_matches(
                    555,
                    expected,
                    platform_key="linux-arm64",
                    proc_root=proc_root,
                )
            )

        race_calls = 0

        def process_exit_race(path: Path, maximum: int) -> bytes | None:
            nonlocal race_calls
            if Path(path).name == "stat":
                race_calls += 1
                if race_calls == 2:
                    fields = ["S", "1", "1"] + ["0"] * 16 + ["124"]
                    return f"555 (opentunnel) {' '.join(fields)}\n".encode(
                        "ascii"
                    )
            return original_read(path, maximum)

        with patch.object(
            gate, "_read_linux_proc_bytes", side_effect=process_exit_race
        ):
            self.assertIsNone(
                gate._linux_process_environment_matches(
                    555,
                    expected,
                    platform_key="linux-arm64",
                    proc_root=proc_root,
                )
            )

    def test_darwin_owned_companion_requires_exact_environment_and_lineage(self) -> None:
        records, identities = self.companion_process_fixture()
        context, identities, layout = self._make_l04_companion_context(
            records=records, identities=identities
        )
        fixture_image = Path(self._gate_python_image())
        expected_environment = gate.companion_environment(layout)
        environment_calls: list[tuple[int, Mapping[str, str]]] = []

        def exact_environment(
            pid: int, environment: Mapping[str, str]
        ) -> bool:
            environment_calls.append((pid, dict(environment)))
            return pid == 555 and dict(environment) == expected_environment

        with patch.object(
            gate.platform, "system", return_value="Darwin"
        ), patch.object(
            gate,
            "_expected_gate_python_image",
            return_value=fixture_image,
        ), patch.object(
            gate, "_darwin_process_environment_matches", side_effect=exact_environment
        ):
            accepted = gate._owned_profile_companions(context)
        self.assertIsNotNone(accepted)
        self.assertEqual(len(accepted or ()), 1)
        self.assertEqual(environment_calls, [(555, expected_environment)])

        launcher_record, host_record, candidate_record = records
        companion = context.companion_path
        assert companion is not None
        for verb, profile in (
            ("serve", "foreign-profile"),
            ("status", gate.DEFAULT_PROFILE),
            ("up", gate.DEFAULT_PROFILE),
        ):
            with self.subTest(verb=verb, profile=profile):
                argv = (str(companion), verb, "--profile", profile)
                variant = gate.ProcessRecord(
                    candidate_record.pid,
                    candidate_record.parent_pid,
                    candidate_record.uid,
                    candidate_record.started_at,
                    candidate_record.creation_token,
                    shlex.join(argv),
                )
                context.process_table = FakeProcessTable(
                    (launcher_record, host_record, variant)
                )
                with patch.object(
                    gate.platform, "system", return_value="Darwin"
                ), patch.object(
                    gate,
                    "_expected_gate_python_image",
                    return_value=fixture_image,
                ), patch.object(
                    gate,
                    "_darwin_process_environment_matches",
                    return_value=True,
                ):
                    self.assertEqual(gate._owned_profile_companions(context), ())

        unrelated_parent = gate.ProcessRecord(
            candidate_record.pid,
            999,
            candidate_record.uid,
            candidate_record.started_at,
            candidate_record.creation_token,
            candidate_record.command,
        )
        context.process_table = FakeProcessTable(
            (launcher_record, host_record, unrelated_parent)
        )
        failure: list[str] = []
        with patch.object(
            gate.platform, "system", return_value="Darwin"
        ), patch.object(
            gate,
            "_expected_gate_python_image",
            return_value=fixture_image,
        ), patch.object(
            gate,
            "_darwin_process_environment_matches",
            return_value=True,
        ):
            self.assertIsNone(
                gate._owned_profile_companions(
                    context, failure_recorder=failure
                )
            )
        self.assertEqual(failure, ["companion_ownership_ancestry"])

        context.process_table = FakeProcessTable(records)
        for unavailable in (False, None):
            with self.subTest(environment_evidence=unavailable):
                failure = []
                with patch.object(
                    gate.platform, "system", return_value="Darwin"
                ), patch.object(
                    gate,
                    "_expected_gate_python_image",
                    return_value=fixture_image,
                ), patch.object(
                    gate,
                    "_darwin_process_environment_matches",
                    return_value=unavailable,
                ):
                    self.assertIsNone(
                        gate._owned_profile_companions(
                            context, failure_recorder=failure
                        )
                    )
                self.assertEqual(
                    failure, ["companion_ownership_environment"]
                )

    def test_linux_owned_companion_uses_linux_environment_ownership_probe(self) -> None:
        self._prepare_companion("linux-arm64")
        records, identities = self.companion_process_fixture(
            platform_key="linux-arm64"
        )
        context, _identities, layout = self._make_l04_companion_context(
            records=records,
            identities=identities,
            platform_key="linux-arm64",
        )
        expected_environment = gate.companion_environment(layout)
        fixture_image = (
            self.root / ".venv" / "bin" / "python"
        ).resolve(strict=True)
        environment_calls: list[tuple[int, Mapping[str, str], str]] = []

        def exact_environment(
            pid: int,
            environment: Mapping[str, str],
            *,
            platform_key: str,
        ) -> bool:
            environment_calls.append(
                (pid, dict(environment), platform_key)
            )
            return (
                pid == 555
                and dict(environment) == expected_environment
                and platform_key == "linux-arm64"
            )

        with patch.object(
            gate, "_expected_gate_python_image", return_value=fixture_image
        ), patch.object(
            gate,
            "_linux_process_environment_matches",
            side_effect=exact_environment,
        ), patch.object(
            gate,
            "_darwin_process_environment_matches",
            side_effect=AssertionError("Darwin environment probe must not run"),
        ):
            accepted = gate._owned_profile_companions(context)

        self.assertIsNotNone(accepted)
        self.assertEqual(len(accepted or ()), 1)
        self.assertEqual(
            environment_calls,
            [(555, expected_environment, "linux-arm64")],
        )

        failure: list[str] = []
        with patch.object(
            gate, "_expected_gate_python_image", return_value=fixture_image
        ), patch.object(
            gate, "_linux_process_environment_matches", return_value=None
        ):
            self.assertIsNone(
                gate._owned_profile_companions(
                    context, failure_recorder=failure
                )
            )
        self.assertEqual(failure, ["companion_ownership_environment"])

    def test_l04_observation_failure_labels_are_closed_and_redacted(self) -> None:
        records, identities = self.companion_process_fixture()
        context, identities, layout = self._make_l04_companion_context(
            records=records, identities=identities
        )
        fixture_image = Path(self._gate_python_image())
        unrelated_python = self.root / "unrelated-python-image"
        unrelated_python.write_text("not the gate interpreter", encoding="ascii")
        original = identities[445]
        identities[445] = SimpleNamespace(
            pid=445,
            creation_token=original.creation_token,
            executable_path=str(unrelated_python),
            argv=original.argv,
            command_line=original.command_line,
        )
        with patch.object(
            gate.platform, "system", return_value="Darwin"
        ), patch.object(
            gate,
            "_expected_gate_python_image",
            return_value=fixture_image,
        ), patch.object(
            gate, "_darwin_process_environment_matches", return_value=True
        ):
            image_result = gate.L04DuplicateStartExecutor().execute(context)
        self.assertEqual(image_result.verdict, "BLOCKED")
        self.assertEqual(
            image_result.reason, "companion_process_observation_unavailable"
        )
        self.assertEqual(
            image_result.observed,
            {
                "companion_observation_failed_check":
                    "companion_ownership_interpreter_image"
            },
        )

        context, identities, layout = self._make_l04_companion_context(
            records=records, identities=self.companion_process_fixture()[1]
        )
        fixture_image = Path(self._gate_python_image())
        with patch.object(
            gate.platform, "system", return_value="Darwin"
        ), patch.object(
            gate,
            "_expected_gate_python_image",
            return_value=fixture_image,
        ), patch.object(
            gate, "_darwin_process_environment_matches", return_value=False
        ):
            environment_result = gate.L04DuplicateStartExecutor().execute(context)
        self.assertEqual(environment_result.verdict, "BLOCKED")
        self.assertEqual(
            environment_result.reason,
            "companion_process_observation_unavailable",
        )
        self.assertEqual(
            environment_result.observed,
            {
                "companion_observation_failed_check":
                    "companion_ownership_environment"
            },
        )
        serialized_observation = repr(environment_result.observed)
        for forbidden in (
            str(layout.data_home),
            str(context.companion_path),
            "555",
            "serve",
            "private-sentinel",
        ):
            self.assertNotIn(forbidden, serialized_observation)

    def test_l04_duplicate_start_checks_generation_listener_and_owned_process(self) -> None:
        ready = {
            "state": "ready",
            "reason": "ready",
            "generation": 3,
            "companion_launches": 1,
        }
        records, identities = self.companion_process_fixture()
        ports = MappedPortInspector(
            {
                gate.HOST_PORT: preflight_gate.PortObservation(
                    gate.HOST_PORT, "occupied", (445,)
                ),
                gate.PLAYER_PORT: preflight_gate.PortObservation(
                    gate.PLAYER_PORT, "occupied", (445,)
                )
            }
        )
        api = LifecycleFakeApi(
            status=ready,
            post_handlers={
                "start": lambda _payload: gate.HostApiResponse(
                    200, {"ok": True, "reason": "ready", "status": ready}
                )
            },
        )
        context = self.make_row_context(
            api=api,
            ports=ports,
            process_table=FakeProcessTable(records),
            process_identity_probe=lambda pid: identities.get(pid),
        )
        context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        self._prepare_owned_profile_state(context)
        result = gate.L04DuplicateStartExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(result.observed["companion_process_count"], 1)
        self.assertEqual(
            ports.calls,
            [gate.PLAYER_PORT, gate.HOST_PORT, gate.PLAYER_PORT, gate.HOST_PORT],
        )

        changed_api = LifecycleFakeApi(
            status=ready,
            post_handlers={
                "start": lambda _payload: gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "reason": "ready",
                        "status": {**ready, "generation": 4},
                    },
                )
            },
        )
        changed_context = self.make_row_context(
                api=changed_api,
                ports=ports,
                process_table=FakeProcessTable(records),
                process_identity_probe=lambda pid: identities.get(pid),
            )
        changed_context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        self._prepare_owned_profile_state(changed_context)
        changed = gate.L04DuplicateStartExecutor().execute(changed_context)
        self.assertEqual(changed.verdict, "FAIL")
        self.assertEqual(changed.reason, "duplicate_start_changed_generation")

        launcher_record, server_record, child_record = records
        replacement_record = gate.ProcessRecord(
            child_record.pid,
            child_record.parent_pid,
            child_record.uid,
            child_record.started_at + timedelta(seconds=5),
            "replacement-process-creation-token",
            child_record.command,
        )
        replacement_identity = dict(identities)
        replacement_identity[555] = SimpleNamespace(
            pid=555,
            creation_token=replacement_record.creation_token,
            executable_path=identities[555].executable_path,
            argv=identities[555].argv,
            command_line=identities[555].command_line,
        )

        class RestartedProcessTable:
            def __init__(self) -> None:
                self.calls = 0

            def snapshot(self) -> tuple[gate.ProcessRecord, ...]:
                self.calls += 1
                child = child_record if self.calls == 1 else replacement_record
                return launcher_record, server_record, child

        process_table = RestartedProcessTable()

        def restarted_process_probe(pid: int) -> object | None:
            if pid == 555 and process_table.calls > 1:
                return replacement_identity.get(pid)
            return identities.get(pid)

        restarted_context = self.make_row_context(
                api=LifecycleFakeApi(
                    status=ready,
                    post_handlers={
                        "start": lambda _payload: gate.HostApiResponse(
                            200, {"ok": True, "reason": "ready", "status": ready}
                        )
                    },
                ),
                ports=ports,
                process_table=process_table,
                process_identity_probe=restarted_process_probe,
            )
        restarted_context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        self._prepare_owned_profile_state(restarted_context)
        restarted = gate.L04DuplicateStartExecutor().execute(restarted_context)
        self.assertEqual(restarted.verdict, "FAIL")
        self.assertEqual(restarted.reason, "duplicate_companion_created")

        _other_records, mismatched_identities = self.companion_process_fixture(
            mismatch_child_token=True
        )
        blocked_api = LifecycleFakeApi(status=ready)
        blocked_context = self.make_row_context(
                api=blocked_api,
                ports=ports,
                process_table=FakeProcessTable(records),
                process_identity_probe=lambda pid: mismatched_identities.get(pid),
            )
        blocked_context.host = SimpleNamespace(
            owner_pid=445,
            launcher_pid=444,
            owned_pids=[444, 445],
            _getpgid=lambda _pid: 444,
        )
        self._prepare_owned_profile_state(blocked_context)
        blocked = gate.L04DuplicateStartExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertFalse(
            any(
                method == "POST"
                and isinstance(request, tuple)
                and request[0] == "start"
                for method, request in blocked_api.calls
            )
        )

    def test_l05_uses_owned_sigkill_and_accepts_recovery_with_same_or_fresh_origin(self) -> None:
        for origin_changed in (False, True):
            with self.subTest(origin_changed=origin_changed):
                context, _service, signal_calls = self.make_l05_context(
                    origin_changed=origin_changed
                )
                result = gate.L05RelayLossRecoveryExecutor().execute(context)
                self.assertEqual(result.verdict, "PASS")
                self.assertEqual(signal_calls, [(555, signal.SIGKILL)])
                self.assertEqual(result.recovery_attempts, 1)
                self.assertTrue(result.observed["host_health_preserved"])
                self.assertGreaterEqual(result.observed["host_health_observations"], 4)
                self.assertTrue(result.observed["player_listener_preserved"])
                self.assertGreaterEqual(
                    result.observed["player_listener_observations"], 4
                )
                self.assertTrue(result.observed["fresh_session_snapshot_valid"])
                self.assertTrue(result.observed["unauthenticated_snapshot_data_free"])
                self.assertEqual(
                    result.observed["public_origin_changed"], origin_changed
                )
                self.assertEqual(
                    result.observed["stale_origin_accepted"], not origin_changed
                )
                self.assertNotIn("credential-secret-sentinel", repr(result))
                self.assertNotIn("neq-share.account.opentunnel.xyz", repr(result))

    def test_l05_blocks_before_signal_when_child_identity_is_unproven(self) -> None:
        context, _service, signal_calls = self.make_l05_context(
            mismatch_child_token=True
        )
        result = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "owned_companion_target_unproven")
        self.assertEqual(signal_calls, [])

    def test_l05_rejects_launcher_pid_as_listener_pid(self) -> None:
        context, _service, signal_calls = self.make_l05_context()
        context.host.launcher_pid = context.host.owner_pid

        result = gate.L05RelayLossRecoveryExecutor().execute(context)

        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "owned_companion_target_unproven")
        self.assertEqual(signal_calls, [])

    def test_l05_revalidates_process_creation_identity_before_signal(self) -> None:
        context, _service, signal_calls = self.make_l05_context()
        records, identities = self.companion_process_fixture()
        child_observations = 0

        def changing_probe(pid: int) -> object | None:
            nonlocal child_observations
            identity = identities.get(pid)
            if pid != 555 or identity is None:
                return identity
            child_observations += 1
            if child_observations == 1:
                return identity
            return SimpleNamespace(
                pid=555,
                creation_token="reused-pid-different-creation",
                executable_path=identity.executable_path,
                argv=identity.argv,
                command_line=identity.command_line,
            )

        context.process_table = FakeProcessTable(records)
        context.process_identity_probe = changing_probe
        result = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "owned_companion_target_changed")
        self.assertEqual(child_observations, 2)
        self.assertEqual(signal_calls, [])

    def test_l05_fails_exhausted_recovery_and_host_health_loss(self) -> None:
        context, _service, signal_calls = self.make_l05_context()
        context.host_api.status_sequence = [
            {
                "state": "ready",
                "reason": "ready",
                "generation": 1,
                "companion_launches": 1,
            },
            {
                "state": "degraded",
                "reason": "relay_unavailable",
                "generation": 1,
                "companion_launches": 1,
            },
            {
                "state": "failed",
                "reason": "recovery_exhausted",
                "generation": 1,
                "companion_launches": 2,
            },
        ]
        failed_recovery = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(failed_recovery.verdict, "FAIL")
        self.assertEqual(failed_recovery.reason, "bounded_recovery_failed")
        self.assertEqual(signal_calls, [(555, signal.SIGKILL)])

        context, _service, signal_calls = self.make_l05_context()
        context.port_inspector = MappedPortInspector(
            {
                gate.HOST_PORT: preflight_gate.PortObservation(
                    gate.HOST_PORT, "free"
                )
            }
        )
        lost_host = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(lost_host.verdict, "FAIL")
        self.assertEqual(
            lost_host.reason, "host_health_lost_before_relay_loss"
        )
        self.assertEqual(signal_calls, [])

    def test_l05_fails_if_generation_changes_or_player_listener_is_lost(self) -> None:
        context, _service, _signal_calls = self.make_l05_context()
        context.host_api.status_sequence = [
            {
                "state": "ready",
                "reason": "ready",
                "generation": 1,
                "companion_launches": 1,
            },
            {
                "state": "degraded",
                "reason": "relay_unavailable",
                "generation": 1,
                "companion_launches": 1,
            },
            {
                "state": "ready",
                "reason": "ready",
                "generation": 2,
                "companion_launches": 2,
            },
        ]
        changed_generation = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(changed_generation.verdict, "FAIL")
        self.assertEqual(
            changed_generation.reason, "sharing_generation_changed_during_recovery"
        )

        context, _service, signal_calls = self.make_l05_context()
        original_signal = context.signal_process

        def lose_player_listener(pid: int, selected_signal: int) -> None:
            original_signal(pid, selected_signal)
            assert isinstance(context.port_inspector, MappedPortInspector)
            context.port_inspector.observations[gate.PLAYER_PORT] = (
                preflight_gate.PortObservation(gate.PLAYER_PORT, "free")
            )

        context.signal_process = lose_player_listener
        lost_listener = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(lost_listener.verdict, "FAIL")
        self.assertEqual(
            lost_listener.reason, "player_listener_lost_during_relay_loss"
        )
        self.assertEqual(signal_calls, [(555, signal.SIGKILL)])

    def test_l05_polling_remains_bounded_with_a_stalled_injected_clock(self) -> None:
        context, _service, signal_calls = self.make_l05_context()
        still_ready = {
            "state": "ready",
            "reason": "ready",
            "generation": 1,
            "companion_launches": 1,
        }
        context.host_api.status = still_ready
        context.host_api.status_sequence = [still_ready]
        result = gate.L05RelayLossRecoveryExecutor().execute(context)
        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "degraded_transition_not_observed")
        expected_max = (
            math.ceil(
                gate.RecoveryPolicy(
                    max_attempts=1, backoff_schedule=(1.0,)
                ).health_check_interval
                / gate.PUBLIC_POLL_INTERVAL_SECONDS
            )
            + 2
        )
        self.assertEqual(context.host_api.status_calls, expected_max)
        self.assertEqual(signal_calls, [(555, signal.SIGKILL)])

    def test_l06_rotation_revokes_cookie_credential_and_connected_socket(self) -> None:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        self.assertEqual(api.post("start", {}).payload["status"]["state"], "ready")
        session = self.prepare_public_client(
            context, service, connect_socket=True
        )
        old_socket = service.sockets[-1]
        events_before_rotation = old_socket.events_received

        result = gate.L06CredentialRotationExecutor().execute(context)
        service.emit_player_event()

        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(result.observed["old_session_status"], 404)
        self.assertEqual(result.observed["old_credential_status"], 401)
        self.assertEqual(result.observed["new_login_status"], 200)
        self.assertFalse(old_socket.connected)
        self.assertEqual(old_socket.events_received, events_before_rotation)
        self.assertEqual(context.public_client.session.credential, service.credential)
        recorded = json.dumps(result.observed, sort_keys=True)
        for secret in context.secrets:
            self.assertNotIn(secret, recorded)
        self.assertNotIn(session.cookie, recorded)

        blocked_context, _blocked_api, _ports, _table = (
            self.make_owned_lifecycle_context(FakePublicService())
        )
        blocked = gate.L06CredentialRotationExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")

        failed_service = FakePublicService()
        failed_context, failed_api, _ports, _table = (
            self.make_owned_lifecycle_context(failed_service)
        )
        failed_api.post("start", {})
        self.prepare_public_client(failed_context, failed_service, connect_socket=True)

        def rotate_without_session_revocation(
            _payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            replacement = "credential-secret-rotated-sentinel"
            failed_service.credential = replacement
            for connected in failed_service.sockets:
                connected.disconnect()
            failed_api.status = {**failed_api.status, "state": "ready"}
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "credential_rotated",
                    "credential": replacement,
                    "status": failed_api.status,
                },
            )

        failed_api.post_handlers["rotate"] = rotate_without_session_revocation
        failed = gate.L06CredentialRotationExecutor().execute(failed_context)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertEqual(failed.reason, "old_session_accepted_after_rotation")

    def _install_l07_fixture_clock(
        self, context: gate.RowContext
    ) -> list[float]:
        clock = [1000.0]
        context.monotonic = lambda: clock[0]
        context.sleep = lambda seconds: clock.__setitem__(
            0, clock[0] + seconds
        )
        context.row_deadline_at = clock[0] + 600.0
        return clock

    def _set_l10_root_observations(
        self,
        context: gate.RowContext,
        observations: list[object],
    ) -> list[float]:
        original_request = context.public_client.request
        remaining = list(observations)
        observation_times: list[float] = []

        def request(
            method: str,
            path: str,
            *,
            headers: Mapping[str, str] | None = None,
            body: bytes | None = None,
        ) -> gate.PublicHttpResponse:
            if method == "GET" and path == "/":
                observation_times.append(context.monotonic())
                if remaining:
                    selected = remaining.pop(0)
                    if isinstance(selected, BaseException):
                        raise selected
                    if not isinstance(selected, gate.PublicHttpResponse):
                        raise AssertionError("invalid L10 public response fixture")
                    return selected
            return original_request(
                method, path, headers=headers, body=body
            )

        context.public_client.request = request
        return observation_times

    def _prepare_l10_context(
        self,
        observations: list[object],
    ) -> tuple[gate.RowContext, FakePublicService, FakeIdentityCommandRunner, list[float]]:
        service = FakePublicService()
        runner = FakeIdentityCommandRunner()
        context, _api, _ports, _table = self.make_owned_lifecycle_context(
            service, companion_runner=runner
        )
        context.public_client.bind_invitation(service.accepted_origin)
        self._install_l07_fixture_clock(context)
        observation_times = self._set_l10_root_observations(
            context, observations
        )
        return context, service, runner, observation_times

    def _prepare_l07_context(
        self,
    ) -> tuple[gate.RowContext, LifecycleFakeApi, FakePublicService, list[float]]:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        api.post("start", {})
        self.prepare_public_client(context, service)
        clock = self._install_l07_fixture_clock(context)
        return context, api, service, clock

    def _prepare_l09_context(
        self,
    ) -> tuple[gate.RowContext, LifecycleFakeApi, FakePublicService, list[float]]:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        self.prepare_public_client(context, service)
        clock = self._install_l07_fixture_clock(context)
        return context, api, service, clock

    def _set_l09_authenticated_observations(
        self,
        context: gate.RowContext,
        service: FakePublicService,
        observations: list[object],
    ) -> list[float]:
        original_requester = context.public_client._requester
        remaining_observations = iter(observations)
        observation_times: list[float] = []

        def deliver(value: object) -> gate.PublicHttpResponse:
            if isinstance(value, BaseException):
                raise value
            if not isinstance(value, gate.PublicHttpResponse):
                raise AssertionError("invalid L09 public response fixture")
            return value

        def requester(
            hostname: str,
            port: int,
            method: str,
            path: str,
            headers: Mapping[str, str],
            body: bytes | None,
            timeout: float,
        ) -> gate.PublicHttpResponse:
            if (
                not service.route_reachable
                and method == "GET"
                and path == "/api/player/snapshot"
                and "Cookie" in headers
            ):
                observation_times.append(context.monotonic())
                try:
                    selected = next(remaining_observations)
                except StopIteration:
                    pass
                else:
                    return deliver(selected)
            return original_requester(
                hostname, port, method, path, headers, body, timeout
            )

        context.public_client._requester = requester
        return observation_times

    def _keep_l09_public_route_after_revoke(
        self,
        api: LifecycleFakeApi,
        service: FakePublicService,
        *,
        accept_invalid_credentials: bool,
    ) -> None:
        revoke_handler = api.post_handlers["revoke"]
        if not callable(revoke_handler):
            raise AssertionError("fake L09 revoke handler is missing")

        def revoke_but_keep_route(
            payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            response = revoke_handler(payload)
            service.route_reachable = True
            service.accept_invalid_credentials = accept_invalid_credentials
            return response

        api.post_handlers["revoke"] = revoke_but_keep_route

    def _set_l07_observations(
        self,
        context: gate.RowContext,
        service: FakePublicService,
        root_observations: list[object],
        *,
        session_observation: object | None = None,
    ) -> list[float]:
        original_requester = context.public_client._requester
        remaining_root_observations = iter(root_observations)
        root_observation_times: list[float] = []

        def deliver(value: object) -> gate.PublicHttpResponse:
            if isinstance(value, BaseException):
                raise value
            if not isinstance(value, gate.PublicHttpResponse):
                raise AssertionError("invalid L07 public response fixture")
            return value

        def requester(
            hostname: str,
            port: int,
            method: str,
            path: str,
            headers: Mapping[str, str],
            body: bytes | None,
            timeout: float,
        ) -> gate.PublicHttpResponse:
            if not service.route_reachable:
                if method == "GET" and path == "/":
                    root_observation_times.append(context.monotonic())
                    try:
                        selected = next(remaining_root_observations)
                    except StopIteration:
                        pass
                    else:
                        return deliver(selected)
                elif (
                    method == "GET"
                    and path == "/api/player/snapshot"
                    and session_observation is not None
                ):
                    return deliver(session_observation)
            return original_requester(
                hostname, port, method, path, headers, body, timeout
            )

        context.public_client._requester = requester
        return root_observation_times

    def test_l07_stop_checks_public_listener_session_and_host(self) -> None:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        api.post("start", {})
        self.prepare_public_client(context, service)
        clock = self._install_l07_fixture_clock(context)
        observed_at = self._set_l07_observations(context, service, [])
        stopped = gate.L07StopSharingExecutor().execute(context)
        self.assertEqual(stopped.verdict, "PASS")
        self.assertTrue(stopped.observed["host_healthy"])
        self.assertEqual(stopped.observed["public_unreachable_observations"], 2)
        self.assertEqual(
            stopped.observed["public_unreachable_classes"],
            ["http_404_not_found", "http_404_not_found"],
        )
        self.assertEqual(stopped.observed["public_status"], 404)
        self.assertEqual(len(observed_at), 2)
        self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)
        self.assertGreaterEqual(clock[0], 1003.0)

        failed_service = FakePublicService()
        failed_context, failed_api, _ports, _table = (
            self.make_owned_lifecycle_context(failed_service)
        )
        failed_api.post("start", {})
        self.prepare_public_client(failed_context, failed_service)
        self._install_l07_fixture_clock(failed_context)

        def stop_without_withdrawing_route(
            _payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            failed_api.status = {**failed_api.status, "state": "off"}
            return gate.HostApiResponse(
                200,
                {"ok": True, "reason": "stopped", "status": failed_api.status},
            )

        failed_api.post_handlers["stop"] = stop_without_withdrawing_route
        failed = gate.L07StopSharingExecutor().execute(failed_context)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertEqual(failed.reason, "public_player_reachable_after_stop")

        blocked_service = FakePublicService()
        blocked_context, blocked_api, blocked_ports, _table = (
            self.make_owned_lifecycle_context(blocked_service)
        )
        blocked_api.post("start", {})
        self.prepare_public_client(blocked_context, blocked_service)
        self._install_l07_fixture_clock(blocked_context)
        stop_handler = blocked_api.post_handlers["stop"]

        def stop_with_unknown_player_port(
            payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            response = stop_handler(payload)
            blocked_ports.unknown.add(gate.PLAYER_PORT)
            return response

        blocked_api.post_handlers["stop"] = stop_with_unknown_player_port
        blocked = gate.L07StopSharingExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertEqual(blocked.reason, "player_listener_observation_unavailable")

    def test_l07_accepts_two_closed_transport_unreachable_observations(self) -> None:
        for transport_class in sorted(
            gate._PUBLIC_UNREACHABLE_TRANSPORT_CLASS_LABELS
        ):
            with self.subTest(transport_class=transport_class):
                context, _api, service, _clock = self._prepare_l07_context()
                transport_failure = gate.PublicClientError(
                    "public_transport_unavailable",
                    transport_class=transport_class,
                )
                observed_at = self._set_l07_observations(
                    context,
                    service,
                    [transport_failure, transport_failure],
                )

                result = gate.L07StopSharingExecutor().execute(context)

                self.assertEqual(result.verdict, "PASS")
                self.assertTrue(result.observed["public_player_unreachable"])
                self.assertEqual(
                    result.observed["public_unreachable_observations"], 2
                )
                self.assertEqual(
                    result.observed["public_unreachable_classes"],
                    [transport_class, transport_class],
                )
                self.assertNotIn("public_status", result.observed)
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)
                observed_text = repr(result.observed)
                self.assertNotIn(service.accepted_origin, observed_text)
                self.assertNotIn("secret-host-sentinel", observed_text)
                self.assertNotIn("secret-message-sentinel", observed_text)
                for secret in context.secrets:
                    self.assertNotIn(secret, observed_text)

    def test_l07_accepts_mixed_404_and_transport_unreachable_observations(self) -> None:
        context, _api, service, _clock = self._prepare_l07_context()
        not_found = FakePublicService._json(404, {"error": "not_found"})
        transport_failure = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        observed_at = self._set_l07_observations(
            context, service, [not_found, transport_failure]
        )

        result = gate.L07StopSharingExecutor().execute(context)

        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(
            result.observed["public_unreachable_classes"],
            ["http_404_not_found", "remote_disconnected"],
        )
        self.assertEqual(result.observed["public_status"], 404)
        self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)

    def test_l07_reachable_response_wins_over_transport_observation(self) -> None:
        reachable = gate.PublicHttpResponse(
            200,
            (("content-type", "text/html"),),
            b"<html>player shell</html>",
        )
        transport_failure = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="connection_reset",
        )
        for observations in (
            [transport_failure, reachable],
            [reachable, transport_failure],
        ):
            with self.subTest(first_type=type(observations[0]).__name__):
                context, _api, service, _clock = self._prepare_l07_context()
                observed_at = self._set_l07_observations(
                    context, service, observations
                )
                result = gate.L07StopSharingExecutor().execute(context)
                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(
                    result.reason, "public_player_reachable_after_stop"
                )
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)

    def test_l07_blocks_unknown_or_mixed_transport_observations(self) -> None:
        not_found = FakePublicService._json(404, {"error": "not_found"})
        accepted = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="connection_refused",
        )
        blocked_cases = (
            (
                "timeout",
                [
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="timeout",
                    ),
                    not_found,
                ],
            ),
            (
                "other",
                [
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="other",
                    ),
                    not_found,
                ],
            ),
            (
                "other_public_error",
                [
                    gate.PublicClientError(
                        "public_socket_observation_unavailable"
                    ),
                    not_found,
                ],
            ),
            (
                "accepted_then_timeout",
                [
                    accepted,
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="timeout",
                    ),
                ],
            ),
        )
        for case_name, observations in blocked_cases:
            with self.subTest(case=case_name):
                context, _api, service, _clock = self._prepare_l07_context()
                observed_at = self._set_l07_observations(
                    context, service, observations
                )
                result = gate.L07StopSharingExecutor().execute(context)
                self.assertEqual(result.verdict, "BLOCKED")
                self.assertEqual(
                    result.reason, "public_stop_observation_unavailable"
                )
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)

    def test_l07_old_session_transport_and_http_outcomes(self) -> None:
        accepted_transport = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        context, _api, service, _clock = self._prepare_l07_context()
        observed_at = self._set_l07_observations(
            context,
            service,
            [accepted_transport, accepted_transport],
            session_observation=accepted_transport,
        )
        result = gate.L07StopSharingExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(len(observed_at), 2)

        reachable_context, _api, reachable_service, _clock = (
            self._prepare_l07_context()
        )
        reachable_snapshot = gate.PublicHttpResponse(
            200, (("content-type", "application/json"),), b'{"player":true}'
        )
        self._set_l07_observations(
            reachable_context,
            reachable_service,
            [
                FakePublicService._json(404, {"error": "not_found"}),
                FakePublicService._json(404, {"error": "not_found"}),
            ],
            session_observation=reachable_snapshot,
        )
        reachable = gate.L07StopSharingExecutor().execute(reachable_context)
        self.assertEqual(reachable.verdict, "FAIL")
        self.assertEqual(reachable.reason, "session_remains_valid_after_stop")

        blocked_context, _api, blocked_service, _clock = (
            self._prepare_l07_context()
        )
        session_timeout = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="timeout",
        )
        self._set_l07_observations(
            blocked_context,
            blocked_service,
            [accepted_transport, accepted_transport],
            session_observation=session_timeout,
        )
        blocked = gate.L07StopSharingExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertEqual(
            blocked.reason, "public_stop_observation_unavailable"
        )

    def test_l07_session_transport_requires_two_transport_root_observations(
        self,
    ) -> None:
        context, _api, service, _clock = self._prepare_l07_context()
        transport = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        self._set_l07_observations(
            context,
            service,
            [FakePublicService._json(404, {"error": "not_found"}), transport],
            session_observation=transport,
        )

        result = gate.L07StopSharingExecutor().execute(context)

        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.reason, "public_stop_observation_unavailable")

    def test_l08_host_exit_restart_reconciles_without_autostart(self) -> None:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        api.post("start", {})
        self.prepare_public_client(context, service)
        result = gate.L08HostExitRestartExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(result.observed["sharing_state_after_restart"], "off")
        self.assertEqual(result.observed["l08_step"], "restarted_owner_record")
        self.assertEqual(result.observed["host_stop_mode"], "graceful")
        self.assertEqual(context.host.process_generation, 2)

        failed_service = FakePublicService()
        failed_context, failed_api, failed_ports, failed_table = (
            self.make_owned_lifecycle_context(failed_service)
        )
        failed_api.post("start", {})
        self.prepare_public_client(failed_context, failed_service)
        original_graceful_stop = failed_context.host.stop_graceful

        def stop_with_orphaned_owner_record() -> str:
            process = failed_context.host.process
            if process is not None:
                process.returncode = 0
            failed_context.host.process = None
            failed_ports.host_pid = None
            failed_ports.player_pid = None
            failed_service.stop_sharing()
            failed_table.records = ()
            return "graceful"

        failed_context.host.stop_graceful = stop_with_orphaned_owner_record
        failed = gate.L08HostExitRestartExecutor().execute(failed_context)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertEqual(failed.reason, "owner_record_remains_after_host_exit")
        self.assertEqual(
            failed.observed["l08_step"], "owner_record_after_exit"
        )
        self.assertEqual(failed.observed["host_stop_mode"], "graceful")
        self.assertIsNotNone(original_graceful_stop)

        blocked_service = FakePublicService()
        blocked_context, blocked_api, _ports, _table = (
            self.make_owned_lifecycle_context(blocked_service)
        )
        blocked_api.post("start", {})
        self.prepare_public_client(blocked_context, blocked_service)
        blocked_context.host.process = None
        blocked = gate.L08HostExitRestartExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertEqual(blocked.reason, "host_process_ownership_unavailable")
        self.assertEqual(blocked.observed["l08_step"], "pre_stop")

        forced_service = FakePublicService()
        forced_context, forced_api, _ports, _table = (
            self.make_owned_lifecycle_context(forced_service)
        )
        forced_api.post("start", {})
        self.prepare_public_client(forced_context, forced_service)

        def forced_stop() -> str:
            forced_context.host.stop()
            return "forced"

        forced_context.host.stop_graceful = forced_stop
        forced = gate.L08HostExitRestartExecutor().execute(forced_context)
        self.assertEqual(forced.verdict, "FAIL")
        self.assertEqual(forced.reason, "host_did_not_exit_gracefully")
        self.assertEqual(forced.observed["l08_step"], "stop")
        self.assertEqual(forced.observed["host_stop_mode"], "forced")
        self.assertEqual(forced_context.host.process_generation, 1)

    def test_l08_reissues_access_and_starts_existing_identity_after_revoke(self) -> None:
        service = FakePublicService(credential=None)
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        socket_factory_calls: list[object] = []
        context.host_socket_client_factory = lambda **options: socket_factory_calls.append(
            options
        )

        result = gate.L08HostExitRestartExecutor().execute(context)

        self.assertEqual(result.verdict, "PASS")
        self.assertTrue(result.observed["access_reissued"])
        self.assertEqual(result.observed["identity_up_invocations_before_setup"], 1)
        self.assertEqual(result.observed["identity_up_invocations_after_setup"], 1)
        self.assertEqual(
            result.observed["companion_counters_before_host_exit"],
            {"companion_launches": 1, "identity_up_invocations": 1},
        )
        self.assertEqual(
            [
                value[1][0]
                for value in api.calls
                if value[0] == "POST" and isinstance(value[1], tuple)
            ],
            ["issue-access", "start", "copy-invitation"],
        )
        self.assertEqual(socket_factory_calls, [])
        self.assertNotIn(
            "credential-secret-reissued-sentinel", repr(result.observed)
        )

        failed_issue_service = FakePublicService(credential=None)
        failed_issue_context, failed_issue_api, _ports, _table = (
            self.make_owned_lifecycle_context(failed_issue_service)
        )
        failed_issue_api.post_handlers["issue-access"] = lambda _payload: (
            gate.HostApiResponse(
                409, {"ok": False, "reason": "credential_store_failed"}
            )
        )
        failed_issue = gate.L08HostExitRestartExecutor().execute(
            failed_issue_context
        )
        self.assertEqual(failed_issue.verdict, "FAIL")
        self.assertEqual(failed_issue.observed["l08_step"], "issue_access")

        failed_start_service = FakePublicService(credential=None)
        failed_start_context, failed_start_api, _ports, _table = (
            self.make_owned_lifecycle_context(failed_start_service)
        )
        failed_start_api.post_handlers["start"] = lambda _payload: (
            gate.HostApiResponse(409, {"ok": False, "reason": "start_failed"})
        )
        failed_start = gate.L08HostExitRestartExecutor().execute(failed_start_context)
        self.assertEqual(failed_start.verdict, "FAIL")
        self.assertEqual(failed_start.observed["l08_step"], "start_sharing")

    def test_l08_failure_step_labels_cover_each_observation_boundary(self) -> None:
        cases = (
            ("pre_stop", "host_process_ownership_unavailable"),
            ("stop", "owned_host_stop_unconfirmed"),
            ("ports_after_exit", "ports_occupied_after_host_exit"),
            ("owner_record_after_exit", "owner_record_remains_after_host_exit"),
            ("run_process_after_exit", "run_process_observation_unavailable"),
            ("restart", "owned_host_restart_failed"),
            ("restart_identity", "restarted_host_identity_unavailable"),
            ("restart_ports", "restarted_host_port_ownership_invalid"),
            ("restarted_state", "sharing_auto_started_after_host_restart"),
            ("restarted_processes", "orphan_process_after_host_restart"),
            ("restarted_listener", "restart_player_port_observation_unavailable"),
            ("restarted_owner_record", "owner_record_reappeared_after_restart"),
        )
        for expected_step, expected_reason in cases:
            with self.subTest(l08_step=expected_step):
                service = FakePublicService()
                context, api, _ports, _table = self.make_owned_lifecycle_context(
                    service
                )
                api.post("start", {})
                self.prepare_public_client(context, service)
                host = context.host
                self.assertIsNotNone(host)
                stack = contextlib.ExitStack()
                self.addCleanup(stack.close)

                if expected_step == "pre_stop":
                    host.process = None
                elif expected_step == "stop":
                    host.stop_graceful = lambda: "invalid"
                elif expected_step == "ports_after_exit":
                    stack.enter_context(
                        patch.object(
                            gate, "_ports_are_free_for_context", return_value=False
                        )
                    )
                elif expected_step == "owner_record_after_exit":
                    stack.enter_context(
                        patch.object(
                            gate, "_owner_record_absent", return_value=False
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            gate, "_owner_record_state", return_value="present"
                        )
                    )
                elif expected_step == "run_process_after_exit":
                    stack.enter_context(
                        patch.object(
                            gate, "_run_processes_absent", return_value=None
                        )
                    )
                elif expected_step == "restart":
                    host.start = lambda: False
                elif expected_step == "restart_identity":
                    initial_record = gate._observe_owned_host(context)
                    stack.enter_context(
                        patch.object(
                            gate,
                            "_observe_owned_host",
                            side_effect=(initial_record, None),
                        )
                    )
                elif expected_step == "restart_ports":
                    stack.enter_context(
                        patch.object(
                            gate, "_host_ports_owned_or_free", return_value=False
                        )
                    )
                elif expected_step == "restarted_state":
                    host.on_restart = lambda: setattr(
                        api,
                        "status",
                        {**api.status, "state": "ready"},
                    )
                elif expected_step == "restarted_processes":
                    stack.enter_context(
                        patch.object(
                            gate, "_run_processes_absent", side_effect=(True, False)
                        )
                    )
                elif expected_step == "restarted_listener":
                    original_inspect = gate._inspect_port
                    player_inspections = 0

                    def inspect_port(
                        selected_context: gate.RowContext, port: int
                    ) -> preflight_gate.PortObservation | None:
                        nonlocal player_inspections
                        if port == gate.PLAYER_PORT:
                            player_inspections += 1
                            if player_inspections == 3:
                                return preflight_gate.PortObservation(
                                    port, "unknown"
                                )
                        return original_inspect(selected_context, port)

                    stack.enter_context(
                        patch.object(gate, "_inspect_port", side_effect=inspect_port)
                    )
                elif expected_step == "restarted_owner_record":
                    stack.enter_context(
                        patch.object(
                            gate,
                            "_owner_record_absent",
                            side_effect=(True, False),
                        )
                    )

                result = gate.L08HostExitRestartExecutor().execute(context)

                self.assertEqual(result.reason, expected_reason)
                self.assertNotEqual(result.verdict, "PASS")
                self.assertEqual(result.observed["l08_step"], expected_step)
                self.assertIs(type(result.observed["l08_step"]), str)
                self.assertNotIn("/", result.observed["l08_step"])
                self.assertNotIn("pid", result.observed["l08_step"])
                self.assertNotIn("secret", result.observed["l08_step"])
                stack.close()

    def test_l09_revoke_rejects_login_without_identity_rebootstrap(self) -> None:
        service = FakePublicService()
        context, _api, _ports, _table = self.make_owned_lifecycle_context(service)
        self.prepare_public_client(context, service)
        result = gate.L09RevokeAccessExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(result.observed["identity_up_invocations_before"], 1)
        self.assertEqual(result.observed["identity_up_invocations_after_revoke"], 1)

        failed_service = FakePublicService()
        failed_context, failed_api, _ports, _table = (
            self.make_owned_lifecycle_context(failed_service)
        )
        self.prepare_public_client(failed_context, failed_service)
        revoke_handler = failed_api.post_handlers["revoke"]

        def revoke_without_invalidating(
            payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            failed_api.status = {**failed_api.status, "state": "off"}
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "access_revoked",
                    "status": failed_api.status,
                },
            )

        failed_api.post_handlers["revoke"] = revoke_without_invalidating
        failed = gate.L09RevokeAccessExecutor().execute(failed_context)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertEqual(failed.reason, "session_accepted_after_revoke")
        self.assertIsNotNone(revoke_handler)

        blocked_context, _api, _ports, _table = self.make_owned_lifecycle_context(
            FakePublicService(),
            initial_status={
                "state": "off",
                "identity_initialized": True,
                "companion_launches": 0,
            },
        )
        blocked = gate.L09RevokeAccessExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertEqual(blocked.reason, "identity_up_counter_unavailable")

    def test_l09_accepts_two_closed_transport_unreachable_observations(self) -> None:
        for transport_class in sorted(
            gate._PUBLIC_UNREACHABLE_TRANSPORT_CLASS_LABELS
        ):
            with self.subTest(transport_class=transport_class):
                context, _api, service, _clock = self._prepare_l09_context()
                transport_failure = gate.PublicClientError(
                    "public_transport_unavailable",
                    transport_class=transport_class,
                )
                observed_at = self._set_l09_authenticated_observations(
                    context,
                    service,
                    [transport_failure, transport_failure],
                )

                result = gate.L09RevokeAccessExecutor().execute(context)

                self.assertEqual(result.verdict, "PASS")
                self.assertEqual(
                    result.reason, "access_revoked_without_identity_rebootstrap"
                )
                self.assertTrue(
                    result.observed["public_unreachable_after_revoke"]
                )
                self.assertEqual(
                    result.observed["public_unreachable_classes"],
                    [transport_class, transport_class],
                )
                self.assertEqual(
                    result.observed["public_unreachable_observations"], 2
                )
                self.assertNotIn("revoked_session_status", result.observed)
                self.assertNotIn("revoked_login_status", result.observed)
                self.assertNotIn("unauthenticated_status", result.observed)
                self.assertEqual(
                    result.observed["identity_up_invocations_after_revoke_status"],
                    result.observed["identity_up_invocations_after_revoke"],
                )
                self.assertEqual(
                    result.observed["state_after_revoke_status"], "off"
                )
                self.assertTrue(
                    result.observed["identity_initialized_after_revoke_status"]
                )
                self.assertTrue(result.observed["invitation_unavailable"])
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(
                    observed_at[1] - observed_at[0], 3.0
                )

    def test_l09_blocks_unknown_or_mixed_transport_observations(self) -> None:
        accepted = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        blocked_cases = (
            (
                "accepted_then_timeout",
                [
                    accepted,
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="timeout",
                    ),
                ],
                "timeout",
            ),
            (
                "accepted_then_other",
                [
                    accepted,
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="other",
                    ),
                ],
                "other",
            ),
            (
                "other_class",
                [
                    gate.PublicClientError(
                        "public_transport_unavailable",
                        transport_class="other",
                    )
                ],
                "other",
            ),
            (
                "other_reason",
                [gate.PublicClientError("public_socket_observation_unavailable")],
                None,
            ),
        )
        for case_name, observations, expected_class in blocked_cases:
            with self.subTest(case=case_name):
                context, _api, service, _clock = self._prepare_l09_context()
                observed_at = self._set_l09_authenticated_observations(
                    context, service, observations
                )

                result = gate.L09RevokeAccessExecutor().execute(context)

                self.assertEqual(result.verdict, "BLOCKED")
                self.assertEqual(
                    result.reason, "l09_public_observation_unavailable"
                )
                diagnostic = result.observed["failure_diagnostic"]
                self.assertEqual(
                    diagnostic.get("transport_class"), expected_class
                )
                self.assertTrue(gate._valid_failure_diagnostic(diagnostic))
                if len(observations) == 2:
                    self.assertEqual(len(observed_at), 2)
                    self.assertGreaterEqual(
                        observed_at[1] - observed_at[0], 3.0
                    )

    def test_l09_unreachable_pass_requires_current_host_and_invitation_state(
        self,
    ) -> None:
        unreachable = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="tls_eof_or_ssl_error",
        )
        for field_name, changed_value, expected_reason in (
            ("state", "ready", "access_revocation_state_changed"),
            (
                "identity_initialized",
                False,
                "identity_not_initialized_after_revoke",
            ),
            (
                "identity_up_invocations",
                2,
                "identity_reinitialized_during_revoke",
            ),
        ):
            with self.subTest(field=field_name):
                context, api, service, _clock = self._prepare_l09_context()
                self._set_l09_authenticated_observations(
                    context, service, [unreachable, unreachable]
                )

                def change_final_status(
                    selected: Mapping[str, object], call_number: int
                ) -> None:
                    if call_number == 2 and isinstance(selected, dict):
                        selected[field_name] = changed_value

                api.on_status = change_final_status
                result = gate.L09RevokeAccessExecutor().execute(context)

                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(result.reason, expected_reason)

        context, api, service, _clock = self._prepare_l09_context()
        self._set_l09_authenticated_observations(
            context, service, [unreachable, unreachable]
        )
        copy_handler = api.post_handlers["copy-invitation"]
        if not callable(copy_handler):
            raise AssertionError("fake invitation handler is missing")
        invitation_calls = 0

        def leave_invitation_available(
            payload: Mapping[str, object],
        ) -> gate.HostApiResponse:
            nonlocal invitation_calls
            invitation_calls += 1
            if invitation_calls == 1:
                return copy_handler(payload)
            return gate.HostApiResponse(
                200, {"ok": True, "reason": "invitation_created"}
            )

        api.post_handlers["copy-invitation"] = leave_invitation_available
        invitation_result = gate.L09RevokeAccessExecutor().execute(context)
        self.assertEqual(invitation_result.verdict, "FAIL")
        self.assertEqual(
            invitation_result.reason, "invitation_available_after_revoke"
        )

    def test_l09_reachable_login_success_fails_and_401_still_passes(self) -> None:
        successful_service = FakePublicService()
        successful_context, successful_api, _ports, _table = (
            self.make_owned_lifecycle_context(successful_service)
        )
        self.prepare_public_client(successful_context, successful_service)
        self._keep_l09_public_route_after_revoke(
            successful_api,
            successful_service,
            accept_invalid_credentials=True,
        )
        accepted = gate.L09RevokeAccessExecutor().execute(successful_context)
        self.assertEqual(accepted.verdict, "FAIL")
        self.assertEqual(accepted.reason, "revoked_credential_accepted")

        refused_context, refused_api, refused_service, _clock = (
            self._prepare_l09_context()
        )
        self._keep_l09_public_route_after_revoke(
            refused_api, refused_service, accept_invalid_credentials=False
        )
        refused = gate.L09RevokeAccessExecutor().execute(refused_context)
        self.assertEqual(refused.verdict, "PASS")
        self.assertEqual(refused.observed["revoked_login_status"], 401)
        self.assertEqual(refused.observed["revoked_session_status"], 404)
        self.assertEqual(refused.observed["unauthenticated_status"], 404)
        self.assertNotIn("public_unreachable_after_revoke", refused.observed)

    def test_l09_later_unreachable_probe_preserves_observed_refusals(self) -> None:
        context, api, service, _clock = self._prepare_l09_context()
        self._keep_l09_public_route_after_revoke(
            api, service, accept_invalid_credentials=False
        )
        unreachable = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        unauthenticated_times: list[float] = []
        remaining = iter([unreachable, unreachable])

        def unavailable_unauthenticated_snapshot() -> gate.PublicHttpResponse:
            unauthenticated_times.append(context.monotonic())
            selected = next(remaining)
            if isinstance(selected, BaseException):
                raise selected
            return selected

        context.public_client.unauthenticated_snapshot = (
            unavailable_unauthenticated_snapshot
        )

        result = gate.L09RevokeAccessExecutor().execute(context)

        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(
            result.reason, "access_revoked_without_identity_rebootstrap"
        )
        self.assertEqual(result.observed["revoked_session_status"], 404)
        self.assertEqual(result.observed["revoked_login_status"], 401)
        self.assertNotIn("unauthenticated_status", result.observed)
        self.assertTrue(
            result.observed["unauthenticated_service_unavailable"]
        )
        self.assertTrue(result.observed["public_unreachable_after_revoke"])
        self.assertEqual(
            result.observed["public_unreachable_classes"],
            ["remote_disconnected", "remote_disconnected"],
        )
        self.assertEqual(result.observed["public_unreachable_observations"], 2)
        self.assertEqual(len(unauthenticated_times), 2)
        self.assertGreaterEqual(
            unauthenticated_times[1] - unauthenticated_times[0], 3.0
        )

    def test_l10_teardown_deletes_only_verified_gate_identity(self) -> None:
        service = FakePublicService()
        runner = FakeIdentityCommandRunner()
        context, _api, _ports, _table = self.make_owned_lifecycle_context(
            service, companion_runner=runner
        )
        context.public_client.bind_invitation(service.accepted_origin)
        self._install_l07_fixture_clock(context)
        result = gate.L10CleanTeardownExecutor().execute(context)
        self.assertEqual(result.verdict, "PASS")
        self.assertTrue(result.observed["gate_state_root_removed"])
        self.assertTrue(result.observed["public_url_unreachable"])
        self.assertEqual(result.observed["public_unreachable_observations"], 2)
        self.assertEqual(
            result.observed["public_unreachable_classes"],
            ["http_404_not_found", "http_404_not_found"],
        )
        self.assertEqual(result.observed["public_status"], 404)
        self.assertTrue(result.observed["gate_state_parent_removed_if_empty"])
        self.assertEqual(
            result.observed["gate_state_root_id8"],
            gate._state_root_id8(context.run_id),
        )
        self.assertEqual(
            result.observed["gate_state_path_sha256"],
            gate._state_path_sha256(context.host.state_root),
        )
        self.assertTrue(runner.deleted)
        self.assertFalse(context.host.state_root.exists())
        self.assertFalse(context.host.state_root.parent.exists())
        self.assertTrue(context.companion_path.is_file())
        self.assertEqual(len(runner.calls), 3)
        delete_argv, environment, timeout = runner.calls[1]
        self.assertEqual(delete_argv[1:3], ("--profile", gate.DEFAULT_PROFILE))
        self.assertEqual(delete_argv[-2:], ("delete", "--yes"))
        self.assertEqual(set(environment), {
            "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"
        })
        self.assertEqual(timeout, 30.0)

        sibling_service = FakePublicService()
        sibling_runner = FakeIdentityCommandRunner()
        sibling_context, _api, _ports, _table = self.make_owned_lifecycle_context(
            sibling_service, companion_runner=sibling_runner
        )
        sibling_parent = sibling_context.host.state_root.parent
        sibling_cache = sibling_parent / "unrelated-cache-entry"
        sibling_cache.mkdir(mode=0o700)
        sibling_marker = sibling_cache / "keep.txt"
        sibling_marker.write_text("unrelated-cache-sentinel", encoding="ascii")
        sibling_context.public_client.bind_invitation(
            sibling_service.accepted_origin
        )
        self._install_l07_fixture_clock(sibling_context)
        sibling_result = gate.L10CleanTeardownExecutor().execute(sibling_context)
        self.assertEqual(sibling_result.verdict, "PASS")
        self.assertFalse(
            sibling_result.observed["gate_state_parent_removed_if_empty"]
        )
        self.assertTrue(sibling_marker.is_file())
        self.assertEqual(sibling_marker.read_text(encoding="ascii"), "unrelated-cache-sentinel")

        failed_runner = FakeIdentityCommandRunner(absent_after_delete=False)
        failed_service = FakePublicService()
        failed_context, _api, _ports, _table = self.make_owned_lifecycle_context(
            failed_service, companion_runner=failed_runner
        )
        failed_context.public_client.bind_invitation(failed_service.accepted_origin)
        failed = gate.L10CleanTeardownExecutor().execute(failed_context)
        self.assertEqual(failed.verdict, "FAIL")
        self.assertEqual(failed.reason, "gate_remote_identity_remains")
        self.assertTrue(failed_context.host.state_root.exists())

        blocked_runner = FakeIdentityCommandRunner(
            status_output="Hostname: identity-fixture.opentunnel.xyz\n"
        )
        blocked_service = FakePublicService()
        blocked_context, _api, _ports, _table = self.make_owned_lifecycle_context(
            blocked_service, companion_runner=blocked_runner
        )
        blocked_context.public_client.bind_invitation(blocked_service.accepted_origin)
        blocked = gate.L10CleanTeardownExecutor().execute(blocked_context)
        self.assertEqual(blocked.verdict, "BLOCKED")
        self.assertEqual(blocked.reason, "identity_status_before_delete_invalid")

    def test_l10_accepts_two_closed_transport_unreachable_observations(self) -> None:
        transport = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="tls_eof_or_ssl_error",
        )
        context, service, _runner, observed_at = self._prepare_l10_context(
            [transport, transport]
        )

        result = gate.L10CleanTeardownExecutor().execute(context)

        self.assertEqual(result.verdict, "PASS")
        self.assertTrue(result.observed["public_url_unreachable"])
        self.assertEqual(
            result.observed["public_unreachable_classes"],
            ["tls_eof_or_ssl_error", "tls_eof_or_ssl_error"],
        )
        self.assertEqual(result.observed["public_unreachable_observations"], 2)
        self.assertNotIn("public_status", result.observed)
        self.assertEqual(len(observed_at), 2)
        self.assertGreaterEqual(observed_at[1] - observed_at[0], 3.0)
        self.assertNotIn(service.accepted_origin, repr(result.observed))

    def test_l10_accepts_data_free_404_and_mixed_404_transport_observations(
        self,
    ) -> None:
        not_found = FakePublicService._json(404, {"error": "not_found"})
        transport = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        for observations, expected_classes in (
            (
                [not_found, not_found],
                ["http_404_not_found", "http_404_not_found"],
            ),
            ([not_found, transport], ["http_404_not_found", "remote_disconnected"]),
        ):
            with self.subTest(expected_classes=expected_classes):
                context, _service, _runner, observed_at = (
                    self._prepare_l10_context(observations)
                )

                result = gate.L10CleanTeardownExecutor().execute(context)

                self.assertEqual(result.verdict, "PASS")
                self.assertEqual(
                    result.observed["public_unreachable_classes"],
                    expected_classes,
                )
                self.assertEqual(
                    result.observed["public_unreachable_observations"], 2
                )
                self.assertEqual(result.observed["public_status"], 404)
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(
                    observed_at[1] - observed_at[0], 3.0
                )

    def test_l10_blocks_mixed_unreachable_and_nonclosed_transport_errors(self) -> None:
        closed = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        for unavailable in (
            gate.PublicClientError(
                "public_transport_unavailable",
                transport_class="timeout",
            ),
            gate.PublicClientError(
                "public_transport_unavailable",
                transport_class="other",
            ),
        ):
            with self.subTest(transport_class=unavailable.transport_class):
                context, _service, _runner, observed_at = (
                    self._prepare_l10_context([closed, unavailable])
                )

                result = gate.L10CleanTeardownExecutor().execute(context)

                self.assertEqual(result.verdict, "BLOCKED")
                self.assertEqual(
                    result.reason, "public_teardown_observation_unavailable"
                )
                self.assertEqual(
                    result.observed["failure_diagnostic"]["transport_class"],
                    unavailable.transport_class,
                )
                self.assertEqual(len(observed_at), 2)
                self.assertGreaterEqual(
                    observed_at[1] - observed_at[0], 3.0
                )

    def test_l10_fails_reachable_non404_or_data_bearing_404(self) -> None:
        reachable = gate.PublicHttpResponse(
            200,
            (("content-type", "text/html"),),
            b"<html>player shell</html>",
        )
        data_bearing_404 = FakePublicService._json(
            404, {"error": "not_found", "player": True}
        )
        for response in (reachable, data_bearing_404):
            with self.subTest(status=response.status, body=response.body):
                context, _service, _runner, observed_at = (
                    self._prepare_l10_context([response, response])
                )

                result = gate.L10CleanTeardownExecutor().execute(context)

                self.assertEqual(result.verdict, "FAIL")
                self.assertEqual(
                    result.reason, "public_player_reachable_after_teardown"
                )
                self.assertEqual(len(observed_at), 2)

    def test_l10_blocks_when_public_stop_observation_wait_cannot_complete(self) -> None:
        closed = gate.PublicClientError(
            "public_transport_unavailable",
            transport_class="remote_disconnected",
        )
        context, _service, _runner, observed_at = self._prepare_l10_context(
            [closed, closed]
        )
        with patch.object(
            gate, "_wait_for_public_stop_observation", return_value=False
        ) as wait:
            result = gate.L10CleanTeardownExecutor().execute(context)

        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(
            result.reason, "public_teardown_observation_unavailable"
        )
        wait.assert_called_once_with(context)
        self.assertEqual(len(observed_at), 1)

    def test_lifecycle_rows_l06_through_l10_complete_in_one_offline_simulation(self) -> None:
        service = FakePublicService()
        runner = FakeIdentityCommandRunner()
        context, api, ports, _table = self.make_owned_lifecycle_context(
            service, companion_runner=runner
        )
        started = api.post("start", {})
        self.assertEqual(started.payload["status"]["state"], "ready")
        self.prepare_public_client(context, service, connect_socket=True)
        self._install_l07_fixture_clock(context)

        results = [
            gate.L06CredentialRotationExecutor().execute(context),
            gate.L07StopSharingExecutor().execute(context),
            gate.L09RevokeAccessExecutor().execute(context),
            gate.L08HostExitRestartExecutor().execute(context),
            gate.L10CleanTeardownExecutor().execute(context),
        ]

        self.assertEqual([item.verdict for item in results], ["PASS"] * 5)
        self.assertTrue(results[-1].observed["sharing_stop_noop"])
        self.assertTrue(all(gate._bounded_json(dict(item.observed)) for item in results))
        timeouts_by_action = {
            action: [timeout for selected, timeout in api.post_timeouts if selected == action]
            for action in ("rotate", "revoke", "stop", "copy-invitation")
        }
        self.assertEqual(timeouts_by_action["rotate"], [180.0])
        self.assertEqual(timeouts_by_action["revoke"], [180.0])
        self.assertEqual(timeouts_by_action["stop"], [180.0, 180.0])
        self.assertTrue(all(timeout is None for timeout in timeouts_by_action["copy-invitation"]))
        self.assertEqual(ports.inspect(gate.HOST_PORT).state, "free")
        self.assertEqual(ports.inspect(gate.PLAYER_PORT).state, "free")
        self.assertTrue(runner.deleted)
        self.assertTrue(context.companion_path.is_file())

    def test_process_table_is_bounded_and_parses_fixed_system_output(self) -> None:
        output = (
            b"123 1 501 Wed Nov 11 11:00:00 2026 "
            b"/runtime/opentunnel serve --profile neq\n"
        )

        def runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess([], 0, output, b"")

        records = gate.SystemProcessTable(runner=runner).snapshot()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].pid, 123)
        self.assertEqual(records[0].parent_pid, 1)
        self.assertEqual(records[0].uid, 501)
        self.assertEqual(
            records[0].command, "/runtime/opentunnel serve --profile neq"
        )

        oversized = gate.SystemProcessTable(
            runner=lambda *_args, **_kwargs: subprocess.CompletedProcess(
                [], 0, b"x" * (gate.MAX_PROCESS_TABLE_BYTES + 1), b""
            )
        )
        with self.assertRaises(gate.ProcessTableError):
            oversized.snapshot()

        def timeout_runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            raise subprocess.TimeoutExpired("ps", 3)

        with self.assertRaises(gate.ProcessTableError):
            gate.SystemProcessTable(runner=timeout_runner).snapshot()

    def test_default_process_table_uses_native_snapshot_without_ps(self) -> None:
        info = gate.process_info.ProcessInfo(
            pid=123,
            ppid=1,
            pgid=123,
            uid=os.getuid(),
            start_time=1_700_000_000.125,
            executable="/bin/echo",
            argv=("/bin/echo", "native-process-info-marker"),
        )
        with (
            patch.object(
                gate.process_info, "snapshot_current_user", return_value=(info,)
            ) as native,
            patch.object(
                gate.subprocess,
                "run",
                side_effect=AssertionError("default process table spawned /bin/ps"),
            ),
        ):
            record = gate.SystemProcessTable().snapshot()[0]
        self.assertEqual(record.pid, info.pid)
        self.assertEqual(record.parent_pid, info.ppid)
        self.assertEqual(record.uid, info.uid)
        self.assertEqual(record.command, "/bin/echo native-process-info-marker")
        self.assertEqual(record.creation_token, gate.process_info.creation_token(info))
        native.assert_called_once_with()
        with patch.object(
            gate.process_info,
            "snapshot_current_user",
            side_effect=gate.process_info.ProcessInfoUnavailable(
                "process_list_incomplete"
            ),
        ):
            with self.assertRaises(gate.ProcessTableError) as raised:
                gate.SystemProcessTable().snapshot()
        self.assertEqual(raised.exception.reason, "process_list_incomplete")

    def test_mixed_native_process_census_blocks_unknown_companion_absence(self) -> None:
        context = self.make_row_context()
        companion_path = gate._companion_path(context)
        unrelated = gate.process_info.ProcessInfo(
            pid=101,
            ppid=1,
            pgid=101,
            uid=os.getuid(),
            start_time=1_700_000_000.0,
            executable="/bin/echo",
            argv=("/bin/echo", "worker"),
            comm="echo",
        )
        unknown_candidate = gate.process_info.ProcessInfo(
            pid=102,
            ppid=1,
            pgid=102,
            uid=os.getuid(),
            start_time=1_700_000_001.0,
            executable=None,
            argv=(str(companion_path), "serve", "--profile", gate.DEFAULT_PROFILE),
            comm="opentunnel",
        )
        with patch.object(
            gate.process_info,
            "snapshot_current_user",
            return_value=(unrelated, unknown_candidate),
        ):
            observed = gate.SystemProcessTable().snapshot()
        self.assertEqual(len(observed), 2)
        self.assertIsNone(
            gate._matching_companion_processes(
                observed, companion_path, gate.DEFAULT_PROFILE
            )
        )

        exact = gate.process_info.ProcessInfo(
            pid=103,
            ppid=1,
            pgid=103,
            uid=os.getuid(),
            start_time=1_700_000_002.0,
            executable=str(companion_path),
            argv=(str(companion_path), "serve", "--profile", gate.DEFAULT_PROFILE),
            comm="opentunnel",
        )
        with patch.object(
            gate.process_info, "snapshot_current_user", return_value=(exact,)
        ):
            exact_record = gate.SystemProcessTable().snapshot()[0]
        self.assertEqual(
            gate._matching_companion_processes(
                (exact_record,), companion_path, gate.DEFAULT_PROFILE
            ),
            (exact_record,),
        )

    def test_frozen_manifest_digest_and_contract_rows(self) -> None:
        self.assertTrue(gate.verify_frozen_manifest())
        self.assertEqual(gate.calculate_manifest_digest(), gate.FROZEN_MANIFEST_SHA256)
        self.assertEqual(gate.calculate_manifest_digest(), gate.calculate_manifest_digest())
        self.assertEqual(
            [(row.row_id, row.name) for row in gate.LIVE_ROWS],
            [
                ("L01", "sharing-off-local-play"),
                ("L02", "identity-init-once"),
                ("L03", "issue-access-start-auth-entry"),
                ("L04", "duplicate-start-idempotent"),
                ("L05", "relay-loss-bounded-recovery"),
                ("L06", "credential-rotation-revocation"),
                ("L07", "stop-sharing"),
                ("L09", "revoke-access"),
                ("L08", "host-exit-restart"),
                ("L10", "clean-teardown"),
            ],
        )
        self.assertEqual(gate.LIVE_ROWS[4].timeout_seconds, 420)
        self.assertEqual(gate.FROZEN_CAPS["driver_wall_clock_seconds"], 3600)
        self.assertEqual(gate.FROZEN_CAPS["companion_serve_launches"], 4)
        self.assertEqual(gate.FROZEN_CAPS["companion_up_invocations"], 1)
        self.assertEqual(gate.FROZEN_CAPS["relay_tunnel_creations"], 2)
        self.assertEqual(gate.FROZEN_CAPS["provider_attempts"], 2)
        self.assertEqual(gate.FROZEN_CAPS["automatic_retries"], 0)
        manifest = gate.live_manifest()
        self.assertTrue(
            all("precondition" in row and "expected" in row for row in manifest["rows"])
        )
        self.assertEqual(
            manifest["verdict_policy"]["platform_run"]["selection"],
            "verified-workspace-identity",
        )
        self.assertEqual(
            manifest["verdict_policy"]["platform_run"]["platforms_per_run"], 1
        )
        self.assertEqual(
            manifest["verdict_policy"]["platform_run"]["other_platform"],
            {
                "verdict": "BLOCKED",
                "reason": "separate-platform-run-required",
            },
        )
        self.assertEqual(
            manifest["verdict_policy"]["platform_run"]["single_run_gate_verdict"],
            (
                "FAIL-if-selected-platform-FAIL-"
                "BLOCKED-if-selected-platform-BLOCKED-otherwise-PENDING"
            ),
        )
        self.assertFalse(
            manifest["verdict_policy"]["platform_run"]["single_run_is_gate_pass"]
        )
        self.assertEqual(
            manifest["verdict_policy"]["overall_n3_pass"]["requires_platform_runs"],
            ["macos-arm64", "linux-arm64"],
        )
        self.assertEqual(
            manifest["verdict_policy"]["gate_verdict"],
            "PENDING-until-both-platform-runs-are-independently-reviewed",
        )
        self.assertFalse(
            manifest["verdict_policy"]["overall_n3_pass"]["automated_roll_up"]
        )
        self.assertEqual(manifest["provider_budget_ceiling"], 2)
        self.assertEqual(manifest["manifest_id"], "n3-live-lifecycle-v6")
        self.assertEqual(
            gate.FROZEN_MANIFEST_SHA256,
            "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9",
        )
        self.assertEqual(
            preflight_gate.SCENARIO_MANIFEST_SHA256,
            "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648",
        )
        self.assertEqual(
            preflight_gate.calculate_manifest_sha256(),
            "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648",
        )
        with patch.object(
            gate,
            "FROZEN_MANIFEST_SHA256",
            "be40e93f63e05b9a0dc211c7cf46905740478a4e6312133d2c08339a97b05bde",
        ):
            self.assertFalse(gate.verify_frozen_manifest())
        self.assertIn("emit start_game once", manifest["rows"][2]["action"])
        self.assertIn(
            "no up, start_game, or provider call", manifest["rows"][8]["action"]
        )
        self.assertEqual(
            [row["id"] for row in manifest["rows"]],
            ["L01", "L02", "L03", "L04", "L05", "L06", "L07", "L09", "L08", "L10"],
        )
        self.assertEqual(manifest["startup_narration"]["max_event_emissions"], 1)
        self.assertEqual(manifest["startup_narration"]["resolved_model"], "openai/gpt-6-luna")
        self.assertEqual(
            [task["task"] for task in manifest["startup_tasks"]],
            ["action_prediction", "dm_main"],
        )
        self.assertTrue(
            all(
                task["requested_model"] == task["resolved_model"]
                == "openai/gpt-6-luna"
                for task in manifest["startup_tasks"]
            )
        )
        self.assertTrue(
            all(task["fallbacks_allowed"] is False for task in manifest["startup_tasks"])
        )
        self.assertEqual(manifest["startup_narration"]["max_task_receipts"], 2)
        self.assertEqual(manifest["startup_narration"]["max_provider_attempts"], 2)
        self.assertEqual(manifest["startup_narration"]["max_combined_cost_usd"], 0.05)
        self.assertEqual(manifest["caps"]["provider_cost_cap_usd"], 0.05)
        self.assertEqual(manifest["caps"]["cumulative_narration_cost_cap_usd"], 1.0)

    def test_plan_and_help_have_no_side_effects(self) -> None:
        before = sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob("*"))
        stdout = io.StringIO()
        with patch("sys.stdout", stdout), patch.object(
            gate, "_default_dependencies", side_effect=AssertionError("plan dependencies")
        ):
            self.assertEqual(gate.main(["plan"]), 0)
        plan = json.loads(stdout.getvalue())
        self.assertTrue(plan["plan_only"])
        self.assertFalse(plan["side_effects"])
        self.assertEqual(plan["gate_verdict"], "PENDING")
        self.assertFalse(plan["is_gate_pass"])
        self.assertEqual(plan["companion_install_root"], "tmp/combat_capture")
        self.assertEqual(
            plan["companion_missing_refusal"],
            "companion_not_installed_in_capture_root",
        )
        self.assertEqual(
            plan["manifest"]["manifest_id"], "n3-live-lifecycle-v6"
        )
        self.assertEqual(
            plan["manifest_sha256"],
            "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9",
        )
        self.assertTrue(
            {
                "manifest",
                "manifest_sha256",
                "companion_install_root",
                "companion_installation",
                "companion_missing_refusal",
                "plan_only",
                "side_effects",
                "gate_verdict",
                "is_gate_pass",
            }.issubset(plan)
        )
        after = sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob("*"))
        self.assertEqual(before, after)
        help_output = io.StringIO()
        with patch("sys.stdout", help_output):
            with self.assertRaises(SystemExit) as raised:
                gate.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("usage:", help_output.getvalue())

    def test_websocket_transport_precheck_uses_engineio_sync_client_import(self) -> None:
        client = REAL_SOCKETIO_CLIENT(
            reconnection=False,
            logger=False,
            engineio_logger=False,
            ssl_verify=True,
            request_timeout=gate.PUBLIC_CLIENT_TIMEOUT_SECONDS,
            handle_sigint=False,
        )
        connect_websocket = client.eio._connect_websocket
        method = getattr(connect_websocket, "__func__", connect_websocket)
        method_globals = method.__globals__

        with patch.object(gate.socketio, "Client", REAL_SOCKETIO_CLIENT):
            with patch.dict(method_globals, {"websocket": None}):
                self.assertFalse(gate.websocket_client_transport_available())
            with patch.dict(method_globals, {"websocket": object()}):
                self.assertTrue(gate.websocket_client_transport_available())

    def test_websocket_precheck_cli_reports_missing_dependency_fail_closed(self) -> None:
        for available, expected_status in ((True, 0), (False, 2)):
            with self.subTest(available=available):
                stdout = io.StringIO()
                with patch.object(
                    gate,
                    "websocket_client_transport_available",
                    return_value=available,
                ), patch("sys.stdout", stdout):
                    status = gate.main(["precheck-websocket"])
                self.assertEqual(status, expected_status)
                self.assertEqual(
                    json.loads(stdout.getvalue()),
                    {
                        "available": available,
                        "check": "python-engineio-sync-client-websocket",
                        "dependency": "websocket-client",
                        "side_effects": False,
                    },
                )

    def test_websocket_precheck_blocks_before_live_gate_side_effects(self) -> None:
        dependencies = self.make_dependencies(websocket_available=False)
        result = gate.run_live_gate(dependencies, self.arguments)

        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertEqual(
            result["infrastructure_failures"], ["websocket_client_unavailable"]
        )
        self.assertEqual(self.host_factory_calls, 0)
        self.assertIsNone(self.fake_host)
        self.assertEqual(self.ports.seen, [])
        self.assertFalse(
            (self.root / gate.EVIDENCE_BASE / self.run_id / "capture").exists()
        )
        self.assertFalse(self.state_root_for(self.run_id).exists())

        def reject_startup(_sandbox: Path):
            raise gate.GateError("startup_profile_precheck_failed")

        available_dependencies = self.make_dependencies(
            websocket_available=True, startup_validator=reject_startup
        )
        available_result = gate.run_live_gate(
            available_dependencies, self.arguments
        )
        self.assertEqual(available_result["gate_verdict"], "BLOCKED")
        self.assertEqual(
            available_result["infrastructure_failures"],
            ["startup_profile_precheck_failed"],
        )
        self.assertNotIn(
            "websocket_client_unavailable",
            available_result["infrastructure_failures"],
        )

    def test_diagnostic_stop_parser_only_accepts_l01(self) -> None:
        run_args = [
            "run",
            "--run-id",
            self.run_id,
            "--sha",
            self.sha,
            "--booking-id",
            self.booking_id,
            "--preflight-report",
            self.report_argument,
        ]
        parser = gate._build_parser()

        parsed_default = parser.parse_args(run_args)
        self.assertIsNone(parsed_default.diagnostic_stop_after_row)

        parsed_diagnostic = parser.parse_args(
            run_args + ["--diagnostic-stop-after-row", "L01"]
        )
        self.assertEqual(parsed_diagnostic.diagnostic_stop_after_row, "L01")

        with patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                parser.parse_args(
                    run_args + ["--diagnostic-stop-after-row", "L02"]
                )
        self.assertEqual(raised.exception.code, 2)

    def test_invalid_diagnostic_stop_row_refuses_before_host_start(self) -> None:
        arguments = gate.RunArguments(
            run_id=self.run_id,
            sha=self.sha,
            booking_id=self.booking_id,
            preflight_report=self.report_argument,
            party_size=1,
            diagnostic_stop_after_row="L02",
        )

        result = gate.run_live_gate(self.dependencies, arguments)

        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertFalse(result["is_gate_pass"])
        self.assertIn(
            "diagnostic_stop_row_invalid", result["infrastructure_failures"]
        )
        self.assertEqual(self.host_factory_calls, 0)

    def test_capture_creation_failure_returns_blocked_without_launch(self) -> None:
        original_mkdir = Path.mkdir
        capture = self.root / gate.EVIDENCE_BASE / self.run_id / "capture"

        def refuse_capture(path: Path, *args: object, **kwargs: object) -> None:
            if path == capture:
                raise PermissionError("capture create refused")
            original_mkdir(path, *args, **kwargs)

        with patch.object(Path, "mkdir", refuse_capture):
            result = gate.run_live_gate(self.dependencies, self.arguments)
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertIn(
            "capture_directory_create_failed", result["infrastructure_failures"]
        )
        self.assertIsNone(result["evidence_path"])
        self.assertEqual(self.host_factory_calls, 0)

    def test_seed_profile_precheck_blocks_before_owned_host_start(self) -> None:
        def reject_startup(_sandbox: Path):
            raise gate.GateError("startup_profile_precheck_failed")

        dependencies = self.make_dependencies(startup_validator=reject_startup)
        result = gate.run_live_gate(dependencies, self.arguments)

        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertIn(
            "startup_profile_precheck_failed", result["infrastructure_failures"]
        )
        self.assertEqual(self.host_factory_calls, 0)
        self.assertIsNone(self.fake_host)

    def test_partial_private_state_tree_creation_is_cleaned_up(self) -> None:
        original_mkdir = Path.mkdir
        state_root = self.state_root_for(self.run_id)

        def refuse_config(path: Path, *args: object, **kwargs: object) -> None:
            if path == state_root / "config":
                raise PermissionError("state child create refused")
            original_mkdir(path, *args, **kwargs)

        with patch.object(Path, "mkdir", refuse_config):
            with self.assertRaises(PermissionError):
                gate._create_private_state_tree(state_root)
        self.assertFalse(state_root.exists())

    def test_failed_host_start_teardown_removes_only_driver_owned_state(self) -> None:
        original_start = FakeHost.start

        def fail_after_state_creation(host: FakeHost) -> bool:
            self.assertTrue(original_start(host))
            return False

        with patch.object(FakeHost, "start", fail_after_state_creation):
            result = gate.run_live_gate(self.dependencies, self.arguments)

        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertIsNotNone(self.fake_host)
        assert self.fake_host is not None
        self.assertTrue(self.fake_host.stopped)
        self.assertFalse(self.fake_host.state_root.exists())
        self.assertFalse(self.fake_host.state_root.parent.exists())
        self.assertIsNotNone(result["evidence_path"])
        run_record = json.loads(
            (
                self.root
                / str(result["evidence_path"])
                / "run.json"
            ).read_text(encoding="utf-8")
        )
        self.assertTrue(run_record["teardown"]["gate_state_root_removed"])
        self.assertTrue(
            run_record["teardown"]["gate_state_parent_removed_if_empty"]
        )
        summary_record = json.loads(
            (
                self.root
                / str(result["evidence_path"])
                / "summary.json"
            ).read_text(encoding="utf-8")
        )
        self.assertTrue(summary_record["teardown_complete"])

    def test_state_cleanup_refuses_a_replaced_run_root(self) -> None:
        state_root = self.state_root_for(self.run_id)
        host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            state_root,
            self.run_id,
            self.ports,
        )
        self.assertTrue(host.start())
        original_root = state_root.with_name(state_root.name + "-owned")
        state_root.rename(original_root)
        gate._create_private_state_tree(state_root)

        cleanup = gate._cleanup_driver_state_root(
            host, run_id=self.run_id, repository_root=self.root
        )

        self.assertIsNone(cleanup)
        self.assertTrue(state_root.is_dir())
        self.assertTrue(original_root.is_dir())

    def test_preflight_report_requires_frozen_n3_manifest_shape(self) -> None:
        n3_path = self.write_preflight()
        self.assertEqual(
            gate.load_preflight_report(self.root, self.report_argument, self.sha)["gate"],
            "N3-provider-free-preflight",
        )
        compact_receipt = {"head": self.sha, "infrastructure_failures": []}
        n3_path.write_text(json.dumps(compact_receipt), encoding="ascii")
        with self.assertRaisesRegex(gate.GateError, "preflight_report_invalid"):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)

        result = gate.run_live_gate(self.dependencies, self.arguments)
        self.assertIn("preflight_report_invalid", result["infrastructure_failures"])
        self.assertIsNone(result["evidence_path"])
        self.assertEqual(self.host_factory_calls, 0)

    def test_compact_n2_preflight_binds_sha_and_rejects_infrastructure_failures(self) -> None:
        path = self.write_preflight(
            {"head": "b" * 40, "infrastructure_failures": []}
        )
        with self.assertRaisesRegex(gate.GateError, "preflight_report_invalid"):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)
        path = self.write_preflight(
            {"head": self.sha, "infrastructure_failures": ["preflight-fault"]}
        )
        with self.assertRaisesRegex(
            gate.GateError, "preflight_infrastructure_failures"
        ):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)

    def test_preflight_refuses_incomplete_rows_faults_semantic_failures_and_attempts(self) -> None:
        mutations = (
            lambda document: document.update({"run_id": "n3-other-run"}),
            lambda document: document.update({"head": "b" * 40}),
            lambda document: document["invocation"].update({"cwd": "/outside"}),
            lambda document: document["invocation"].update({"pythonpath": ""}),
            lambda document: document.update({"row_coverage_complete": False}),
            lambda document: document["rows"][0].update({"verdict": "BLOCKED"}),
            lambda document: document["rows"][0].update({"expected": "different"}),
            lambda document: document["fault_checks"].pop("attempt_cap_fail_fast"),
            lambda document: document["fault_checks"]["time_cap_fail_fast"].update(
                {"passed": False}
            ),
            lambda document: document.update({"semantic_failures": ["semantic-failure"]}),
            lambda document: document.update({"providers_called": 1}),
            lambda document: document.update({"attempts": 0}),
            lambda document: document["teardown"].update({"complete": False}),
            lambda document: document["teardown"].update({"lock_released": False}),
        )
        for mutate in mutations:
            document = json.loads(self.write_preflight().read_text(encoding="utf-8"))
            mutate(document)
            self.write_preflight(document)
            with self.subTest(document=document), self.assertRaisesRegex(
                gate.GateError, "preflight_report_invalid"
            ):
                gate.load_preflight_report(
                    self.root, self.report_argument, self.sha
                )

    def test_preflight_report_path_must_be_bound_to_its_run_id(self) -> None:
        source = self.write_preflight()
        other_run = self.root / gate.EVIDENCE_BASE / "n3-other-run" / "preflight"
        other_run.mkdir(parents=True)
        other_path = other_run / "preflight.json"
        other_path.write_bytes(source.read_bytes())
        with self.assertRaisesRegex(gate.GateError, "preflight_report_invalid"):
            gate.load_preflight_report(
                self.root,
                other_path.relative_to(self.root).as_posix(),
                self.sha,
            )

    def test_preflight_refuses_missing_invalid_infrastructure_and_identity_mismatch(self) -> None:
        with self.assertRaisesRegex(gate.GateError, "preflight_report_missing"):
            gate.load_preflight_report(self.root, "tmp/missing.json", self.sha)
        path = self.write_preflight()
        path.write_text("not-json", encoding="ascii")
        with self.assertRaisesRegex(gate.GateError, "preflight_report_invalid"):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)
        dirty = json.loads(self.write_preflight().read_text(encoding="utf-8"))
        dirty["infrastructure_failures"] = ["fault"]
        path.write_text(json.dumps(dirty), encoding="utf-8")
        with self.assertRaisesRegex(gate.GateError, "preflight_infrastructure_failures"):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)
        mismatched = json.loads(self.write_preflight().read_text(encoding="utf-8"))
        mismatched["identity"]["git_sha"] = "b" * 40
        path.write_text(json.dumps(mismatched), encoding="utf-8")
        with self.assertRaisesRegex(gate.GateError, "preflight_report_invalid"):
            gate.load_preflight_report(self.root, self.report_argument, self.sha)

    def test_workspace_dirty_sha_and_unsupported_platform_refuse_before_side_effects(self) -> None:
        cases = (
            (False, self.sha, "darwin-arm64", "worktree_dirty"),
            (True, "b" * 40, "darwin-arm64", "sha_mismatch"),
            (True, self.sha, "linux-x86_64", "live_platform_not_supported"),
            (True, self.sha, "windows-arm64", "live_platform_not_supported"),
        )
        for clean, sha, platform_key, expected in cases:
            identity = preflight_gate.WorkspaceIdentity(
                git_sha=sha,
                worktree_clean=clean,
                platform_key=platform_key,
                git_common_dir=self.common_dir,
                source_files_sha256="1" * 64,
                dependency_lock_sha256="2" * 64,
                route_contract_sha256="3" * 64,
                identity_freeze_sha256="4" * 64,
            )
            dependencies = self.make_dependencies(identity=identity)
            result = gate.run_live_gate(dependencies, self.arguments)
            self.assertEqual(result["gate_verdict"], "BLOCKED")
            self.assertIn(expected, result["infrastructure_failures"])
            self.assertIsNone(result["evidence_path"])
            self.assertEqual(self.host_factory_calls, 0)
            if platform_key in {"linux-x86_64", "windows-arm64"}:
                self.assertIsNone(result["platform"])
                self.assertTrue(
                    all(
                        outcome["reason"] == "live_platform_not_supported"
                        for outcome in result["platform_verdicts"].values()
                    )
                )
        invalid_party = gate.RunArguments(
            run_id=self.run_id,
            sha=self.sha,
            booking_id=self.booking_id,
            preflight_report=self.report_argument,
            party_size=True,
        )
        result = gate.run_live_gate(self.dependencies, invalid_party)
        self.assertIn("party_size_unsupported", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)

    def test_linux_run_accepts_matching_preflight_lock_and_companion(self) -> None:
        linux_identity = dataclasses.replace(
            self.identity, platform_key="linux-arm64"
        )
        self.identity = linux_identity
        linux_companion = self._prepare_companion("linux-arm64")
        self.write_preflight()
        self.write_lock(self.lock_record(platform="linux-arm64"))

        installed = gate.verify_installed_companion(
            self.root / gate.CAPTURE_RELATIVE, "linux-arm64"
        )
        self.assertEqual(installed["platform"], "linux-arm64")
        self.assertEqual(Path(installed["path"]), linux_companion.resolve())
        self.assertEqual(
            installed["sha256"],
            hashlib.sha256(b"fake pinned companion").hexdigest(),
        )

        result = gate.run_live_gate(
            self.make_dependencies(identity=linux_identity), self.arguments
        )

        self.assertEqual(result["platform"], "linux-arm64")
        self.assertEqual(result["gate_verdict"], "PENDING")
        self.assertFalse(result["is_gate_pass"])
        self.assertEqual(
            result["platform_verdicts"]["linux-arm64"]["verdict"], "PASS"
        )
        self.assertEqual(
            result["platform_verdicts"]["macos-arm64"],
            {
                "verdict": "BLOCKED",
                "reason": "separate-platform-run-required",
            },
        )
        self.assertEqual(self.host_factory_calls, 1)
        assert self.fake_host is not None
        self.assertTrue(self.fake_host.stopped)

    def test_linux_run_rejects_macos_preflight_before_side_effects(self) -> None:
        linux_identity = dataclasses.replace(
            self.identity, platform_key="linux-arm64"
        )
        # The current fixture report remains Darwin-bound.
        result = gate.run_live_gate(
            self.make_dependencies(identity=linux_identity), self.arguments
        )

        self.assertEqual(result["platform"], "linux-arm64")
        self.assertEqual(
            result["infrastructure_failures"], ["preflight_identity_mismatch"]
        )
        self.assertEqual(
            result["platform_verdicts"]["linux-arm64"],
            {"verdict": "BLOCKED", "reason": "preflight_identity_mismatch"},
        )
        self.assertEqual(
            result["platform_verdicts"]["macos-arm64"],
            {
                "verdict": "BLOCKED",
                "reason": "separate-platform-run-required",
            },
        )
        self.assertEqual(self.host_factory_calls, 0)

    def test_preflight_identity_hashes_must_match_live_workspace(self) -> None:
        preflight = self.write_preflight()
        document = json.loads(preflight.read_text(encoding="utf-8"))
        document["identity"]["route_contract_sha256"] = "9" * 64
        self.write_preflight(document)
        result = gate.run_live_gate(self.dependencies, self.arguments)
        self.assertIn("preflight_identity_mismatch", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)

    def test_lock_record_verifies_and_each_required_field_is_bound(self) -> None:
        lock = self.write_lock()
        valid = gate.verify_lock_record(
            lock,
            root=self.root,
            arguments=self.arguments,
            platform_key="macos-arm64",
            now=TEST_NOW,
        )
        self.assertEqual(valid["booking_id"], self.booking_id)
        mutations = {
            "booking_id": "other-booking",
            "holder": "other-holder",
            "gate": "N2-live",
            "authorizing_ruling": "",
            "window_start": "not-a-date",
            "window_end": "not-a-date",
            "run_id": "other-run",
            "evidence": "tmp/other/capture",
            "preflight_report": "other-report.json",
            "head": "b" * 40,
        }
        for key, value in mutations.items():
            invalid = dict(self.lock_record())
            invalid[key] = value
            self.write_lock(invalid)
            with self.subTest(field=key), self.assertRaises(gate.GateError):
                gate.verify_lock_record(
                    lock,
                    root=self.root,
                    arguments=self.arguments,
                    platform_key="macos-arm64",
                    now=TEST_NOW,
                )
        for key, value in {
            "party_size": 4,
            "platform": "linux-arm64",
            "provider_dispatch_attempts": 0,
            "max_tunnel_creations": 3,
            "max_companion_launches": 5,
            "window_hours": 4,
        }.items():
            invalid = dict(self.lock_record())
            invalid["frozen_caps"] = dict(invalid["frozen_caps"])
            invalid["frozen_caps"][key] = value
            self.write_lock(invalid)
            with self.subTest(cap=key), self.assertRaisesRegex(
                gate.GateError, "lock_caps_mismatch"
            ):
                gate.verify_lock_record(
                    lock,
                    root=self.root,
                    arguments=self.arguments,
                    platform_key="macos-arm64",
                    now=TEST_NOW,
                )

    def test_lock_platform_is_approved_and_bound_to_the_run(self) -> None:
        lock = self.write_lock()
        for platform_key in gate.APPROVED_PLATFORMS:
            record = self.lock_record(platform=platform_key)
            self.write_lock(record)
            accepted = gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key=platform_key,
                now=TEST_NOW,
            )
            self.assertEqual(accepted["frozen_caps"]["platform"], platform_key)

            other_platform = next(
                candidate
                for candidate in gate.APPROVED_PLATFORMS
                if candidate != platform_key
            )
            mismatched = self.lock_record(platform=other_platform)
            self.write_lock(mismatched)
            with self.subTest(run_platform=platform_key, lock_platform=other_platform):
                with self.assertRaisesRegex(gate.GateError, "lock_caps_mismatch"):
                    gate.verify_lock_record(
                        lock,
                        root=self.root,
                        arguments=self.arguments,
                        platform_key=platform_key,
                        now=TEST_NOW,
                    )

        invalid_platform = self.lock_record(platform="windows-x64")
        self.write_lock(invalid_platform)
        with self.assertRaisesRegex(gate.GateError, "lock_caps_mismatch"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="windows-x64",
                now=TEST_NOW,
            )

        self.write_lock(self.lock_record(platform="linux-arm64"))
        result = gate.run_live_gate(self.dependencies, self.arguments)
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertIn("lock_caps_mismatch", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)
        self.assertIsNone(result["evidence_path"])

    def test_lock_window_expired_and_over_three_hours_refuse(self) -> None:
        lock = self.write_lock()
        expired = self.lock_record()
        expired["window_start"] = (TEST_NOW - timedelta(hours=5)).isoformat()
        expired["window_end"] = (TEST_NOW - timedelta(seconds=1)).isoformat()
        self.write_lock(expired)
        with self.assertRaisesRegex(gate.GateError, "lock_window_expired"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )
        boundary = self.lock_record()
        boundary["window_end"] = TEST_NOW.isoformat()
        self.write_lock(boundary)
        with self.assertRaisesRegex(gate.GateError, "lock_window_expired"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )
        too_long = self.lock_record()
        too_long["window_start"] = (TEST_NOW - timedelta(hours=2)).isoformat()
        too_long["window_end"] = (TEST_NOW + timedelta(hours=2)).isoformat()
        too_long["frozen_caps"] = dict(too_long["frozen_caps"])
        too_long["frozen_caps"]["window_hours"] = 3
        self.write_lock(too_long)
        with self.assertRaisesRegex(gate.GateError, "lock_window_expired"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )

    def test_lock_requires_single_line_json_and_existing_directory(self) -> None:
        lock = self.write_lock()
        holder = lock / "holder.json"
        holder.write_text("{}\n{}\n", encoding="ascii")
        with self.assertRaisesRegex(gate.GateError, "lock_record_invalid"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )
        with self.assertRaisesRegex(gate.GateError, "lock_unavailable"):
            gate.verify_lock_record(
                self.root / "absent-lock",
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )

    def test_lock_rejects_symlinked_directory_and_holder(self) -> None:
        lock = self.write_lock()
        coordination = lock.parent
        lock_link = coordination / "linked-lock"
        lock_link.symlink_to(lock, target_is_directory=True)
        with self.assertRaisesRegex(gate.GateError, "lock_record_invalid"):
            gate.verify_lock_record(
                lock_link,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )
        holder = lock / "holder.json"
        target = coordination / "holder-copy.json"
        target.write_bytes(holder.read_bytes())
        holder.unlink()
        holder.symlink_to(target)
        with self.assertRaisesRegex(gate.GateError, "lock_record_invalid"):
            gate.verify_lock_record(
                lock,
                root=self.root,
                arguments=self.arguments,
                platform_key="macos-arm64",
                now=TEST_NOW,
            )

    def test_capture_destination_ports_and_companion_refusals(self) -> None:
        capture = self.root / gate.EVIDENCE_BASE / self.run_id / "capture"
        capture.mkdir()
        result = gate.run_live_gate(self.make_dependencies(), self.arguments)
        self.assertIn("capture_destination_exists", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)
        capture.rmdir()

        busy = FakePortInspector()
        busy.busy_ports.add(gate.PLAYER_PORT)
        result = gate.run_live_gate(self.make_dependencies(ports=busy), self.arguments)
        self.assertIn("gate_port_not_free", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)
        self.assertNotIn(8357, busy.seen)

        result = gate.run_live_gate(
            self.make_dependencies(companion_error="companion_digest_invalid"), self.arguments
        )
        self.assertIn("companion_digest_invalid", result["infrastructure_failures"])
        self.assertEqual(self.host_factory_calls, 0)

    def test_repo_root_only_companion_is_refused_before_host_start(self) -> None:
        capture_runtime = self.root / gate.CAPTURE_RELATIVE / "runtime"
        shutil.rmtree(capture_runtime)
        repository_companion = self._write_companion_install(self.root)
        self.assertTrue(repository_companion.is_file())

        result = gate.run_live_gate(self.make_dependencies(), self.arguments)

        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertFalse(result["is_gate_pass"])
        self.assertEqual(
            result["platform_verdicts"]["macos-arm64"]["reason"],
            "companion_not_installed_in_capture_root",
        )
        self.assertIn(
            "companion_not_installed_in_capture_root",
            result["infrastructure_failures"],
        )
        self.assertEqual(self.host_factory_calls, 0)
        self.assertFalse(
            (self.root / gate.EVIDENCE_BASE / self.run_id / "capture").exists()
        )

    def test_gate_state_cache_path_policy_and_pre_side_effect_refusals(self) -> None:
        home = Path("/Users/facilitator")
        self.assertEqual(
            gate._default_state_cache_base(
                platform="darwin",
                environ={"XDG_CACHE_HOME": "/ignored/cache"},
                home=home,
            ),
            home / "Library" / "Caches",
        )
        self.assertEqual(
            gate._default_state_cache_base(
                platform="linux", environ={"XDG_CACHE_HOME": "/cache/xdg"}, home=home
            ),
            Path("/cache/xdg"),
        )
        self.assertEqual(
            gate._default_state_cache_base(platform="linux", environ={}, home=home),
            home / ".cache",
        )
        with self.assertRaisesRegex(gate.GateError, "gate_state_root_invalid"):
            gate._default_state_cache_base(
                platform="linux", environ={"XDG_CACHE_HOME": "relative-cache"}, home=home
            )

        state_root = self.state_root_for(self.run_id)
        socket_path = (
            state_root
            / "neq"
            / "opentunnel"
            / gate.DEFAULT_PROFILE
            / "run"
            / (gate.DEFAULT_PROFILE + ".sock")
        )
        self.assertLess(len(os.fsencode(socket_path)), gate.MAX_UNIX_SOCKET_PATH)
        self.assertEqual(state_root.name, gate._state_root_id8(self.run_id))
        self.assertEqual(
            gate._validate_run_paths(self.root, self.arguments, self.state_base)[2],
            state_root,
        )

        too_long_base = self.state_base / ("long" * 20)
        result = gate.run_live_gate(
            self.make_dependencies(state_base_provider=lambda: too_long_base),
            self.arguments,
        )
        self.assertIn("state_root_too_long", result["infrastructure_failures"])
        self.assertFalse(
            (self.root / gate.EVIDENCE_BASE / self.run_id / "capture").exists()
        )
        self.assertEqual(self.host_factory_calls, 0)

        namespace = self.state_base / "neq-n3g"
        namespace.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(gate.GateError, "gate_state_root_invalid"):
            gate._validate_run_paths(self.root, self.arguments, self.state_base)
        namespace.unlink()

        namespace.mkdir(mode=0o700)
        state_root.mkdir(mode=0o700)
        with self.assertRaisesRegex(gate.GateError, "gate_state_root_exists"):
            gate._validate_run_paths(self.root, self.arguments, self.state_base)
        shutil.rmtree(state_root)
        namespace.rmdir()

        with patch.object(gate.os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(gate.GateError, "gate_state_root_invalid"):
                gate._validate_run_paths(self.root, self.arguments, self.state_base)

    def test_l06_failure_stops_later_rows_and_still_tears_down(self) -> None:
        class FailRotation:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult("FAIL", "old_access_still_valid")

        registry = {
            row.row_id: PassingExecutor() for row in gate.LIVE_ROWS
        }
        registry["L06"] = FailRotation()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )
        self.assertEqual(result["gate_verdict"], "FAIL")
        self.assertEqual(result["platform_verdicts"]["macos-arm64"]["verdict"], "FAIL")
        self.assertEqual([row["verdict"] for row in result["rows"][:5]], ["PASS"] * 5)
        self.assertEqual(result["rows"][5]["verdict"], "FAIL")
        self.assertEqual(
            [row["reason"] for row in result["rows"][6:]], ["fail-fast"] * 4
        )
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)
        assert self.fake_host is not None
        self.assertFalse(self.fake_host.state_root.exists())
        self.assertFalse(self.fake_host.state_root.parent.exists())
        self.assertIn(("POST", ("stop", {})), self.fake_api.calls)
        run_record = json.loads(
            (
                self.root
                / str(result["evidence_path"])
                / "run.json"
            ).read_text(encoding="utf-8")
        )
        summary_record = json.loads(
            (
                self.root
                / str(result["evidence_path"])
                / "summary.json"
            ).read_text(encoding="utf-8")
        )
        self.assertTrue(run_record["teardown"]["gate_state_root_removed"])
        self.assertTrue(summary_record["teardown_complete"])

    def test_l09_failure_blocks_l08_and_preserves_manifest_evidence_order(self) -> None:
        executed: list[str] = []

        class RecordingExecutor:
            def __init__(
                self, row_id: str, result: gate.RowExecutionResult | None = None
            ) -> None:
                self.row_id = row_id
                self.result = result or gate.RowExecutionResult(
                    "PASS", "injected-order-pass"
                )

            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                executed.append(self.row_id)
                return self.result

        registry = {
            row.row_id: RecordingExecutor(row.row_id) for row in gate.LIVE_ROWS
        }
        registry["L09"] = RecordingExecutor(
            "L09", gate.RowExecutionResult("FAIL", "revoke_assertion_failed")
        )
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )

        expected_ids = [
            "L01",
            "L02",
            "L03",
            "L04",
            "L05",
            "L06",
            "L07",
            "L09",
            "L08",
            "L10",
        ]
        self.assertEqual(executed, expected_ids[:8])
        self.assertEqual([row["row_id"] for row in result["rows"]], expected_ids)
        self.assertEqual(result["rows"][7]["verdict"], "FAIL")
        self.assertEqual(result["rows"][8]["verdict"], "BLOCKED")
        self.assertEqual(result["rows"][8]["reason"], "fail-fast")
        self.assertEqual(result["rows"][9]["verdict"], "BLOCKED")
        self.assertEqual(result["rows"][9]["reason"], "fail-fast")
        evidence = self.root / str(result["evidence_path"])
        rows_jsonl = [
            json.loads(line)
            for line in (evidence / "rows.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual([row["row_id"] for row in rows_jsonl], expected_ids)

    def test_diagnostic_stop_after_l01_blocks_remaining_rows_and_tears_down(self) -> None:
        executed: list[str] = []

        class RecordingExecutor:
            def __init__(self, row_id: str) -> None:
                self.row_id = row_id

            def execute(
                self, _context: gate.RowContext
            ) -> gate.RowExecutionResult:
                executed.append(self.row_id)
                return gate.RowExecutionResult("PASS", "diagnostic-row-pass")

        registry = {
            row.row_id: RecordingExecutor(row.row_id) for row in gate.LIVE_ROWS
        }
        arguments = gate.RunArguments(
            run_id=self.run_id,
            sha=self.sha,
            booking_id=self.booking_id,
            preflight_report=self.report_argument,
            party_size=1,
            diagnostic_stop_after_row="L01",
        )

        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), arguments
        )

        self.assertEqual(executed, ["L01"])
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertFalse(result["is_gate_pass"])
        self.assertEqual(result["diagnostic_stop_after_row"], "L01")
        self.assertEqual(result["rows"][0]["verdict"], "PASS")
        self.assertEqual(
            [row["verdict"] for row in result["rows"][1:]],
            ["BLOCKED"] * (len(gate.LIVE_ROWS) - 1),
        )
        self.assertEqual(
            [row["reason"] for row in result["rows"][1:]],
            ["diagnostic-stop-after-row"] * (len(gate.LIVE_ROWS) - 1),
        )
        self.assertEqual(result["infrastructure_failures"], [])
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)
        evidence = self.root / str(result["evidence_path"])
        run_record = json.loads((evidence / "run.json").read_text(encoding="utf-8"))
        summary_record = json.loads(
            (evidence / "summary.json").read_text(encoding="utf-8")
        )
        self.assertEqual(run_record["diagnostic_stop_after_row"], "L01")
        self.assertEqual(summary_record["diagnostic_stop_after_row"], "L01")
        self.assertEqual(run_record["gate_verdict"], "BLOCKED")
        self.assertFalse(run_record["is_gate_pass"])
        self.assertEqual(summary_record["gate_verdict"], "BLOCKED")
        self.assertFalse(summary_record["is_gate_pass"])
        self.assertEqual(
            summary_record["platform_verdicts"]["macos-arm64"]["verdict"],
            "BLOCKED",
        )
        self.assertTrue(summary_record["row_coverage_complete"])
        self.assertTrue(summary_record["teardown_complete"])

    def test_diagnostic_stop_preserves_l01_failure(self) -> None:
        executed: list[str] = []

        class RecordingExecutor:
            def __init__(self, row_id: str) -> None:
                self.row_id = row_id

            def execute(
                self, _context: gate.RowContext
            ) -> gate.RowExecutionResult:
                executed.append(self.row_id)
                verdict = "FAIL" if self.row_id == "L01" else "PASS"
                return gate.RowExecutionResult(verdict, "diagnostic-row-result")

        registry = {
            row.row_id: RecordingExecutor(row.row_id) for row in gate.LIVE_ROWS
        }
        arguments = gate.RunArguments(
            run_id=self.run_id,
            sha=self.sha,
            booking_id=self.booking_id,
            preflight_report=self.report_argument,
            party_size=1,
            diagnostic_stop_after_row="L01",
        )

        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), arguments
        )

        self.assertEqual(executed, ["L01"])
        self.assertEqual(result["gate_verdict"], "FAIL")
        self.assertEqual(result["platform_verdicts"]["macos-arm64"]["verdict"], "FAIL")
        self.assertFalse(result["is_gate_pass"])
        self.assertEqual(result["diagnostic_stop_after_row"], "L01")
        self.assertEqual(result["rows"][0]["verdict"], "FAIL")
        self.assertTrue(
            all(
                row["reason"] == "diagnostic-stop-after-row"
                for row in result["rows"][1:]
            )
        )
        evidence = self.root / str(result["evidence_path"])
        summary_record = json.loads(
            (evidence / "summary.json").read_text(encoding="utf-8")
        )
        self.assertEqual(summary_record["gate_verdict"], "FAIL")
        self.assertEqual(
            summary_record["platform_verdicts"]["macos-arm64"]["verdict"],
            "FAIL",
        )

    def test_full_simulated_run_passes_rows_but_stays_pending_and_redacts(self) -> None:
        secrets = [
            "credential-secret-%s-sentinel" % row.row_id
            for row in gate.LIVE_ROWS
        ]

        class PassingExecutor:
            def __init__(self, secret: str, row_id: str) -> None:
                self.secret = secret
                self.row_id = row_id

            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.remember_secret(self.secret)
                return gate.RowExecutionResult(
                    "PASS",
                    "offline-simulated-pass",
                    {
                        "credential": self.secret,
                        "invitation": "https://%s.invalid/private-path" % self.row_id,
                        "row_observed": self.row_id,
                    },
                )

        registry = {
            row.row_id: PassingExecutor(secret, row.row_id)
            for row, secret in zip(gate.LIVE_ROWS, secrets)
        }
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )

        self.assertEqual(result["gate_verdict"], "PENDING")
        self.assertFalse(result["is_gate_pass"])
        self.assertNotIn("diagnostic_stop_after_row", result)
        self.assertEqual(
            result["platform_verdicts"]["macos-arm64"]["verdict"], "PASS"
        )
        self.assertEqual(
            result["platform_verdicts"]["linux-arm64"]["reason"],
            "separate-platform-run-required",
        )
        self.assertEqual(
            [row["row_id"] for row in result["rows"]],
            [row.row_id for row in gate.LIVE_ROWS],
        )
        self.assertEqual([row["verdict"] for row in result["rows"]], ["PASS"] * 10)
        evidence = self.root / result["evidence_path"]
        run_record = json.loads((evidence / "run.json").read_text(encoding="utf-8"))
        summary_record = json.loads(
            (evidence / "summary.json").read_text(encoding="utf-8")
        )
        self.assertEqual(result["platform"], "macos-arm64")
        self.assertEqual(run_record["platform"], "macos-arm64")
        self.assertEqual(summary_record["platform"], "macos-arm64")
        self.assertEqual(
            run_record["preflight_manifest_sha256"],
            preflight_gate.SCENARIO_MANIFEST_SHA256,
        )
        self.assertEqual(
            summary_record["preflight_manifest_sha256"],
            preflight_gate.SCENARIO_MANIFEST_SHA256,
        )
        self.assertEqual(run_record["gate_verdict"], "PENDING")
        self.assertEqual(summary_record["gate_verdict"], "PENDING")
        self.assertFalse(run_record["is_gate_pass"])
        self.assertFalse(summary_record["is_gate_pass"])
        self.assertNotIn("diagnostic_stop_after_row", run_record)
        self.assertNotIn("diagnostic_stop_after_row", summary_record)
        for artifact in evidence.iterdir():
            if not artifact.is_file():
                continue
            content = artifact.read_text(encoding="utf-8")
            for secret in secrets:
                self.assertNotIn(secret, content)
            for row in gate.LIVE_ROWS:
                self.assertNotIn(
                    "https://%s.invalid" % row.row_id, content
                )
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)

    def test_prepared_sandbox_config_is_parsed_without_execution(self) -> None:
        config = self.root / gate.CAPTURE_RELATIVE / "config.py"
        config.write_text("WEB_PORT = 8360\nprint('config-executed-sentinel')\n", encoding="ascii")
        stdout = io.StringIO()
        with patch("sys.stdout", stdout):
            selected = gate.validate_prepared_sandbox(self.root)
        self.assertEqual(selected, self.root / gate.CAPTURE_RELATIVE)
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(gate._config_has_exact_web_port(b"WEB_PORT = 8360\n"))
        for source in (
            b"WEB_PORT = 8357\n",
            b"WEB_PORT = 8360; OTHER = 1\n",
            b"WEB_PORT = int('8360')\n",
            b"WEB_PORT = 8360\nWEB_PORT = 8360\n",
            b"def f(WEB_PORT):\n    pass\nWEB_PORT = 8360\n",
        ):
            with self.subTest(source=source):
                self.assertFalse(gate._config_has_exact_web_port(source))

    def test_environment_allowlist_is_exact_and_contract_overrides_parent(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.root / gate.EVIDENCE_BASE / self.run_id / "state"
        overrides = {
            "NEQ_OPEN_BROWSER": "1",
            "NEQ_N3_GATE_MAX_RECOVERY_ATTEMPTS": "3",
            "NEQ_N3_GATE_RUN_ID": "wrong-run",
            "NEQ_PROVIDER_ATTEMPT_BUDGET": "30",
            "NEQ_PROVIDER_ATTEMPT_LEDGER": "/outside/ledger",
            "OPENAI_API_KEY": "secret-env-sentinel",
            "AWS_SECRET_ACCESS_KEY": "secret-env-sentinel",
        }
        with patch.dict(os.environ, overrides, clear=False):
            environment = gate.build_host_environment(sandbox, state, self.run_id)
        expected = {
            "PATH",
            "PYTHONPATH",
            "PYTHONUNBUFFERED",
            "PYTHONDONTWRITEBYTECODE",
            "NEQ_OPEN_BROWSER",
            "NEQ_N3_GATE_MAX_RECOVERY_ATTEMPTS",
            "NEQ_N3_GATE_RUN_ID",
            "NEQ_PROVIDER_ATTEMPT_BUDGET",
            "NEQ_PROVIDER_ATTEMPT_LEDGER",
            "NEQ_PROVIDER_ATTEMPT_RUN_ID",
            "HOME",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
            "XDG_RUNTIME_DIR",
            "TMPDIR",
        }
        self.assertEqual(set(environment), expected)
        self.assertEqual(environment["NEQ_OPEN_BROWSER"], "0")
        self.assertEqual(environment["NEQ_N3_GATE_MAX_RECOVERY_ATTEMPTS"], "1")
        self.assertEqual(environment["NEQ_N3_GATE_RUN_ID"], self.run_id)
        self.assertEqual(
            environment["NEQ_PROVIDER_ATTEMPT_BUDGET"],
            str(gate.PROVIDER_BUDGET),
        )
        self.assertEqual(environment["NEQ_PROVIDER_ATTEMPT_RUN_ID"], self.run_id)
        self.assertEqual(environment["PYTHONPATH"], str(sandbox))
        self.assertTrue(environment["XDG_STATE_HOME"].startswith(str(state)))
        self.assertNotIn("OPENAI_API_KEY", environment)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", environment)
        self.assertNotIn("NEQ_PLAYER_PASSWORD_VERIFIER", environment)
        self.assertNotIn("NEQ_PLAYER_DEV_LISTENER", environment)

    def test_host_api_uses_loopback_host_origin_and_json_headers_without_logging(self) -> None:
        class Response:
            status = 200

            def read(self, _limit: int) -> bytes:
                return b'{"ok":true,"credential":"credential-sentinel","invitation":"https://relay.invalid/path"}'

        class Connection:
            def __init__(self, host: str, port: int, *, timeout: float) -> None:
                self.target = (host, port, timeout)
                self.calls: list[tuple[object, ...]] = []

            def request(self, *args: object, **kwargs: object) -> None:
                self.calls.append((args, kwargs))

            def getresponse(self) -> Response:
                return Response()

            def close(self) -> None:
                return

        connections: list[Connection] = []

        def factory(host: str, port: int, *, timeout: float) -> Connection:
            connection = Connection(host, port, timeout=timeout)
            connections.append(connection)
            return connection

        client = gate.HostApiClient(connection_factory=factory)
        status = client.get_status()
        post = client.post("initialize-identity", {"confirm": True})
        self.assertEqual(status.status, 200)
        self.assertEqual(post.payload["credential"], "credential-sentinel")
        get_args, get_kwargs = connections[0].calls[0]
        self.assertEqual(get_args, ("GET", "/api/player-sharing/status"))
        self.assertEqual(get_kwargs["headers"]["Host"], "127.0.0.1:8360")
        post_args, post_kwargs = connections[1].calls[0]
        self.assertEqual(post_args, ("POST", "/api/player-sharing/initialize-identity"))
        self.assertEqual(post_kwargs["headers"]["Host"], "127.0.0.1:8360")
        self.assertEqual(post_kwargs["headers"]["Origin"], "http://127.0.0.1:8360")
        self.assertEqual(post_kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(post_kwargs["body"], b'{"confirm":true}')
        self.assertNotIn("credential-sentinel", repr(post))
        self.assertNotIn("relay.invalid", repr(post))

    def test_host_api_accepts_and_projects_only_closed_precheck_attribution(self) -> None:
        payload = {
            "ok": False,
            "reason": "precheck_unproven",
            "precheck_unproven_kind": "profile_process",
            "precheck_unproven_basis": "native_process_info_complete",
        }

        class Response:
            status = 409

            def read(self, _limit: int) -> bytes:
                return json.dumps(payload, sort_keys=True).encode("ascii")

        class Connection:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                return

            def request(self, *_args: object, **_kwargs: object) -> None:
                return

            def getresponse(self) -> Response:
                return Response()

            def close(self) -> None:
                return

        response = gate.HostApiClient(
            connection_factory=Connection
        ).post("initialize-identity", {"confirm": True})
        self.assertEqual(response.status, 409)
        self.assertEqual(dict(response.payload), payload)
        self.assertEqual(
            gate._host_api_observation(response)["precheck_unproven_kind"],
            "profile_process",
        )
        self.assertEqual(
            gate._host_api_observation(response)["precheck_unproven_basis"],
            "native_process_info_complete",
        )

        invalid_kind = gate._host_api_observation(
            gate.HostApiResponse(
                409,
                {
                    **payload,
                    "precheck_unproven_kind": "/private/profile/pid-4242",
                    "precheck_unproven_basis": "raw-observer-output-sentinel",
                },
            )
        )
        self.assertNotIn("precheck_unproven_kind", invalid_kind)
        self.assertNotIn("precheck_unproven_basis", invalid_kind)
        self.assertNotIn("pid-4242", repr(invalid_kind))
        self.assertNotIn("raw-observer-output-sentinel", repr(invalid_kind))

        other_reason = gate._host_api_observation(
            gate.HostApiResponse(
                409,
                {
                    **payload,
                    "reason": "status_unproven",
                },
            )
        )
        self.assertNotIn("precheck_unproven_kind", other_reason)
        self.assertNotIn("precheck_unproven_basis", other_reason)

    def test_companion_start_posts_use_long_row_scoped_timeout_without_waiting(self) -> None:
        virtual_clock = [0.0]
        timeouts: list[float] = []
        requests: list[tuple[str, str]] = []

        class Response:
            status = 200

            def __init__(self, payload: Mapping[str, object]) -> None:
                self.payload = payload

            def read(self, _limit: int) -> bytes:
                return json.dumps(self.payload).encode("ascii")

        class Connection:
            def __init__(self, _host: str, _port: int, *, timeout: float) -> None:
                self.timeout = timeout
                timeouts.append(timeout)
                self.response = Response({"ok": True})

            def request(
                self,
                method: str,
                path: str,
                *,
                body: bytes | None,
                headers: Mapping[str, str],
            ) -> None:
                del body, headers
                requests.append((method, path))
                action = path.rsplit("/", 1)[-1]
                long_actions = (
                    gate.COMPANION_STARTING_POST_ACTIONS
                    | gate.COMPANION_LONG_POST_ACTIONS
                )
                if method == "POST" and action in long_actions:
                    if self.timeout <= gate.HOST_API_TIMEOUT_SECONDS:
                        raise TimeoutError("fake slow host")
                    virtual_clock[0] += 5.5
                    if action == "initialize-identity":
                        status = {
                            "state": "off",
                            "reason": "off",
                            "identity_initialized": True,
                            "identity_up_invocations": 1,
                            "companion_launches": 0,
                        }
                        payload = {
                            "ok": True,
                            "reason": "identity_initialized",
                            "status": status,
                        }
                    elif action == "start":
                        payload = {
                            "ok": True,
                            "status": {
                                "state": "ready",
                                "reason": "ready",
                                "identity_initialized": True,
                                "identity_up_invocations": 1,
                                "companion_launches": 1,
                            },
                        }
                    else:
                        payload = {
                            "ok": True,
                            "reason": "stopped" if action == "stop" else action,
                            "status": {"state": "off"},
                        }
                    self.response = Response(payload)
                elif method == "GET":
                    self.response = Response(
                        {
                            "ok": True,
                            "status": {
                                "state": "off",
                                "identity_initialized": False,
                                "identity_up_invocations": 0,
                                "companion_launches": 0,
                            },
                        }
                    )

            def getresponse(self) -> Response:
                return self.response

            def close(self) -> None:
                return

        client = gate.HostApiClient(connection_factory=Connection)
        context = self.make_row_context(api=client, monotonic=lambda: virtual_clock[0])

        client.get_status()
        client.post("issue-access", {})
        client.post("copy-invitation", {})
        for action in ("initialize-identity", "start"):
            response, recovery, failure = gate._post_companion_starting_action(
                context,
                action,
                {"confirm": True} if action == "initialize-identity" else {},
            )
            self.assertIsNotNone(response)
            self.assertIsNone(recovery)
            self.assertIsNone(failure)

        for action in ("rotate", "revoke", "stop"):
            response = gate._post_long_timeout(context, action, {})
            self.assertEqual(response.status, 200)
            self.assertIs(response.payload["ok"], True)

        self.assertEqual(gate.COMPANION_STARTING_POST_ACTIONS, {"initialize-identity", "start"})
        self.assertEqual(
            gate.COMPANION_LONG_POST_ACTIONS, {"rotate", "revoke", "stop"}
        )
        self.assertEqual(timeouts, [5.0, 5.0, 5.0, 180.0, 180.0, 180.0, 180.0, 180.0])
        self.assertEqual(virtual_clock[0], 27.5)
        self.assertEqual(
            requests,
            [
                ("GET", "/api/player-sharing/status"),
                ("POST", "/api/player-sharing/issue-access"),
                ("POST", "/api/player-sharing/copy-invitation"),
                ("POST", "/api/player-sharing/initialize-identity"),
                ("POST", "/api/player-sharing/start"),
                ("POST", "/api/player-sharing/rotate"),
                ("POST", "/api/player-sharing/revoke"),
                ("POST", "/api/player-sharing/stop"),
            ],
        )

        capped_client = gate.HostApiClient(connection_factory=Connection)
        capped_context = self.make_row_context(
            api=capped_client, monotonic=lambda: virtual_clock[0]
        )
        capped_context.row_deadline_at = virtual_clock[0] + 37.0
        capped_context.companion_start_post_unconfirmed = True
        capped_context.companion_start_post_action = "start"
        response = gate._post_long_timeout(capped_context, "stop", {})
        self.assertEqual(response.status, 200)
        self.assertEqual(timeouts[-1], 37.0)
        self.assertTrue(capped_context.companion_start_post_unconfirmed)
        self.assertEqual(capped_context.companion_start_post_action, "start")

        for invalid in (0, -1, 301, float("inf"), float("nan"), True):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(gate.HostApiError, "host_api_timeout_invalid"):
                    client.post("start", {}, timeout_seconds=invalid)

    def test_l02_timeout_records_status_and_never_retries_the_post(self) -> None:
        initial = {
            "state": "off",
            "reason": "off",
            "identity_initialized": False,
            "identity_up_invocations": 0,
            "companion_launches": 0,
        }
        secret = "timeout-response-secret-sentinel"

        class TimeoutApi:
            def __init__(self, *, unreadable: bool = False) -> None:
                self.unreadable = unreadable
                self.status_calls = 0
                self.post_calls = 0

            def get_status(self, *, timeout_seconds: float | None = None) -> gate.HostApiResponse:
                del timeout_seconds
                self.status_calls += 1
                if self.status_calls == 1:
                    status = initial
                elif self.unreadable:
                    raise gate.HostApiError("host_api_transport_error")
                else:
                    status = {**initial, "credential": secret, "private_value": secret}
                return gate.HostApiResponse(200, {"ok": True, "status": status})

            def post(
                self,
                _action: str,
                _payload: Mapping[str, object] | None = None,
                *,
                timeout_seconds: float | None = None,
            ) -> gate.HostApiResponse:
                self.post_calls += 1
                self.assert_long_timeout = timeout_seconds
                raise gate.HostApiError("host_api_timeout")

        api = TimeoutApi()
        sleeps: list[float] = []
        context = self.make_row_context(
            api=api,
            sleep=lambda seconds: sleeps.append(seconds),
        )
        result = gate.L02IdentityInitExecutor().execute(context)

        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.reason, "identity_request_timeout")
        self.assertEqual(api.post_calls, 1)
        self.assertEqual(api.assert_long_timeout, 180.0)
        self.assertEqual(result.observed["request_outcome"], "request_timeout")
        self.assertIs(result.observed["status_read"], True)
        self.assertEqual(result.observed["http_status"], 200)
        self.assertIs(result.observed["ok"], True)
        self.assertEqual(result.observed["status_state"], "off")
        self.assertIs(result.observed["identity_initialized"], False)
        self.assertEqual(result.observed["identity_up_invocations"], 0)
        self.assertEqual(
            result.observed["companion_counters"],
            {"companion_launches": 0, "identity_up_invocations": 0},
        )
        self.assertEqual(len(sleeps), 2)
        self.assertNotIn(secret, repr(result.observed))

        unreadable_api = TimeoutApi(unreadable=True)
        unreadable = gate.L02IdentityInitExecutor().execute(
            self.make_row_context(api=unreadable_api)
        )
        self.assertEqual(unreadable.verdict, "BLOCKED")
        self.assertEqual(unreadable.observed["request_outcome"], "request_timeout")
        self.assertIs(unreadable.observed["status_read"], False)
        self.assertEqual(unreadable_api.post_calls, 1)
        self.assertNotEqual(unreadable.observed, {})

    def test_l02_timeout_with_confirmed_status_continues_idempotency_check(self) -> None:
        initial = {
            "state": "initializing_required",
            "reason": "initializing_required",
            "identity_initialized": False,
            "identity_up_invocations": 0,
            "companion_launches": 0,
        }
        initialized = {
            "state": "off",
            "reason": "off",
            "identity_initialized": True,
            "identity_up_invocations": 1,
            "companion_launches": 0,
        }
        post_calls = 0

        def initialize(_payload: Mapping[str, object]) -> gate.HostApiResponse:
            nonlocal post_calls
            post_calls += 1
            if post_calls == 1:
                raise gate.HostApiError("host_api_timeout")
            return gate.HostApiResponse(
                200,
                {
                    "ok": True,
                    "reason": "identity_initialized",
                    "status": initialized,
                },
            )

        context = self.make_row_context(
            api=LifecycleFakeApi(
                status_sequence=[initial, initialized],
                post_handlers={"initialize-identity": initialize},
            ),
            identity_observer_factory=lambda _layout, _path: FakeIdentityObserver(),
        )
        with patch.object(
            gate,
            "prepare_profile",
            return_value=SimpleNamespace(state="ready", layout=object()),
        ):
            result = gate.L02IdentityInitExecutor().execute(context)

        self.assertEqual(result.verdict, "PASS")
        self.assertEqual(post_calls, 2)
        self.assertEqual(result.observed["request_outcome"], "request_timeout")
        self.assertIs(result.observed["status_read"], True)
        self.assertEqual(
            result.observed["companion_counters"],
            {"companion_launches": 0, "identity_up_invocations": 1},
        )

    def test_host_api_bounds_response_and_rejects_unknown_action(self) -> None:
        class LargeResponse:
            status = 200

            def read(self, limit: int) -> bytes:
                return b" " * limit

        class Connection:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                return

            def request(self, *_args: object, **_kwargs: object) -> None:
                return

            def getresponse(self) -> LargeResponse:
                return LargeResponse()

            def close(self) -> None:
                return

        client = gate.HostApiClient(connection_factory=Connection)
        with self.assertRaisesRegex(gate.HostApiError, "host_api_response_too_large"):
            client.get_status()
        with self.assertRaisesRegex(gate.HostApiError, "host_api_action_invalid"):
            client.post("delete-identity")

    def test_host_api_refuses_when_owned_port_guard_fails(self) -> None:
        connection_calls: list[object] = []

        def factory(*args: object, **kwargs: object) -> object:
            connection_calls.append((args, kwargs))
            raise AssertionError("must not connect without ownership")

        client = gate.HostApiClient(connection_factory=factory)
        client.bind_ownership_guard(lambda: False)
        with self.assertRaisesRegex(
            gate.HostApiError, "managed_host_ownership_failed"
        ):
            client.get_status()
        self.assertEqual(connection_calls, [])
        with self.assertRaisesRegex(
            gate.HostApiError, "host_api_ownership_guard_invalid"
        ):
            client.bind_ownership_guard(lambda: True)

    def test_verdict_derivation_attributes_only_the_selected_platform(self) -> None:
        all_pass = [{"row_id": row.row_id, "verdict": "PASS"} for row in gate.LIVE_ROWS]
        for platform_key, other_platform in (
            ("macos-arm64", "linux-arm64"),
            ("linux-arm64", "macos-arm64"),
        ):
            with self.subTest(platform=platform_key):
                result = gate.derive_verdicts(
                    all_pass, platform_key=platform_key
                )
                self.assertEqual(
                    result["platform_verdicts"][platform_key]["verdict"], "PASS"
                )
                self.assertEqual(
                    result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )
                self.assertEqual(result["gate_verdict"], "PENDING")
                self.assertFalse(result["is_gate_pass"])

                blocked = list(all_pass)
                blocked[0] = {"row_id": "L01", "verdict": "BLOCKED"}
                blocked_result = gate.derive_verdicts(
                    blocked, platform_key=platform_key
                )
                self.assertEqual(
                    blocked_result["platform_verdicts"][platform_key]["verdict"],
                    "BLOCKED",
                )
                self.assertEqual(blocked_result["gate_verdict"], "BLOCKED")
                self.assertFalse(blocked_result["is_gate_pass"])
                self.assertEqual(
                    blocked_result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )

                failed = list(all_pass)
                failed[0] = {"row_id": "L01", "verdict": "FAIL"}
                failed_result = gate.derive_verdicts(
                    failed, platform_key=platform_key
                )
                self.assertEqual(
                    failed_result["platform_verdicts"][platform_key]["verdict"],
                    "FAIL",
                )
                self.assertEqual(failed_result["gate_verdict"], "FAIL")
                self.assertFalse(failed_result["is_gate_pass"])
                self.assertEqual(
                    failed_result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )

                infrastructure_result = gate.derive_verdicts(
                    all_pass,
                    platform_key=platform_key,
                    infrastructure_failures=["evidence_write_failed"],
                )
                self.assertEqual(
                    infrastructure_result["platform_verdicts"][platform_key][
                        "verdict"
                    ],
                    "BLOCKED",
                )
                self.assertEqual(infrastructure_result["gate_verdict"], "BLOCKED")
                self.assertFalse(infrastructure_result["is_gate_pass"])
                self.assertEqual(
                    infrastructure_result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )

                semantic_result = gate.derive_verdicts(
                    all_pass,
                    platform_key=platform_key,
                    semantic_failures=["row_assertion_failed:L01"],
                )
                self.assertEqual(
                    semantic_result["platform_verdicts"][platform_key]["verdict"],
                    "FAIL",
                )
                self.assertEqual(semantic_result["gate_verdict"], "FAIL")
                self.assertFalse(semantic_result["is_gate_pass"])
                self.assertEqual(
                    semantic_result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )

                duplicate_failure = list(all_pass)
                duplicate_failure[0] = {"row_id": "L01", "verdict": "PASS"}
                duplicate_failure.append({"row_id": "L01", "verdict": "FAIL"})
                duplicate_result = gate.derive_verdicts(
                    duplicate_failure, platform_key=platform_key
                )
                self.assertEqual(
                    duplicate_result["platform_verdicts"][platform_key]["verdict"],
                    "FAIL",
                )
                self.assertEqual(duplicate_result["gate_verdict"], "FAIL")
                self.assertFalse(duplicate_result["is_gate_pass"])
                self.assertEqual(
                    duplicate_result["platform_verdicts"][other_platform],
                    {
                        "verdict": "BLOCKED",
                        "reason": "separate-platform-run-required",
                    },
                )

        self.assertFalse(gate._bounded_json({"number": float("inf")}))

    def test_all_rows_have_concrete_executors_and_driver_summary_is_not_pass(self) -> None:
        self.assertEqual(set(gate.ROW_EXECUTORS), {row.row_id for row in gate.LIVE_ROWS})
        for row_id, executor in gate.ROW_EXECUTORS.items():
            with self.subTest(row_id=row_id):
                self.assertNotEqual(type(executor).__name__, "PlaceholderRowExecutor")

        class BlockedExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult("BLOCKED", "injected-observation-gap")

        registry = {row.row_id: BlockedExecutor() for row in gate.LIVE_ROWS}
        dependencies = self.make_dependencies(executors=registry)
        result = gate.run_live_gate(dependencies, self.arguments)
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertFalse(result["is_gate_pass"])
        self.assertEqual(result["rows"][0]["row_id"], "L01")
        self.assertEqual(result["rows"][0]["verdict"], "BLOCKED")
        self.assertEqual(result["rows"][0]["reason"], "injected-observation-gap")
        self.assertTrue(all(row["verdict"] == "BLOCKED" for row in result["rows"][1:]))
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)
        self.assertIn(("POST", ("stop", {})), self.fake_api.calls)
        self.assertTrue(result["evidence_written"])
        capture = self.root / result["evidence_path"]
        self.assertTrue((capture / "run.json").is_file())
        self.assertTrue((capture / "rows.jsonl").is_file())
        self.assertTrue((capture / "summary.json").is_file())
        self.assertTrue((capture / "managed-host-output.json").is_file())
        self.assertTrue((capture / "provider-attempt-ledger.jsonl").is_file())
        self.assertTrue((capture / "SHA256SUMS").is_file())
        run_record = json.loads((capture / "run.json").read_text(encoding="utf-8"))
        summary_record = json.loads(
            (capture / "summary.json").read_text(encoding="utf-8")
        )
        self.assertEqual(run_record["platform"], "macos-arm64")
        self.assertEqual(summary_record["platform"], "macos-arm64")
        self.assertTrue(
            {
                "schema_version",
                "manifest_id",
                "manifest_sha256",
                "preflight_manifest_sha256",
                "run_id",
                "platform",
                "gate_state_root_id8",
                "gate_state_path_sha256",
                "row_coverage_complete",
                "rows",
                "infrastructure_failures",
                "semantic_failures",
                "provider_attempts",
                "teardown_complete",
                "platform_verdicts",
                "gate_verdict",
                "is_gate_pass",
            }.issubset(summary_record)
        )
        self.assertEqual(summary_record["manifest_id"], "n3-live-lifecycle-v6")
        self.assertEqual(summary_record["manifest_sha256"], gate.FROZEN_MANIFEST_SHA256)
        self.assertEqual(
            run_record["preflight_manifest_sha256"],
            preflight_gate.SCENARIO_MANIFEST_SHA256,
        )
        self.assertEqual(
            summary_record["preflight_manifest_sha256"],
            preflight_gate.SCENARIO_MANIFEST_SHA256,
        )
        self.assertEqual(
            run_record["gate_state_root_id8"], gate._state_root_id8(self.run_id)
        )
        self.assertEqual(
            run_record["gate_state_path_sha256"],
            gate._state_path_sha256(self.state_root_for(self.run_id)),
        )
        for artifact in capture.iterdir():
            if artifact.is_file():
                self.assertNotIn(
                    str(self.state_base), artifact.read_text(encoding="utf-8")
                )

    def test_evidence_checksum_failure_forces_persisted_platform_block(self) -> None:
        class PassingExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult("PASS", "observed")

        registry = {row.row_id: PassingExecutor() for row in gate.LIVE_ROWS}
        with patch.object(gate, "_write_sha256sums", return_value=False):
            result = gate.run_live_gate(
                self.make_dependencies(executors=registry), self.arguments
            )
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertEqual(
            result["platform_verdicts"]["macos-arm64"]["verdict"], "BLOCKED"
        )
        self.assertFalse(result["evidence_written"])
        summary = json.loads(
            (self.root / result["evidence_path"] / "summary.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(summary["gate_verdict"], "BLOCKED")
        self.assertEqual(
            summary["platform_verdicts"]["macos-arm64"]["verdict"], "BLOCKED"
        )
        rows = [
            json.loads(line)
            for line in (self.root / result["evidence_path"] / "rows.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual(len(rows), len(gate.LIVE_ROWS))
        self.assertTrue(all(row["observed"] for row in rows))
        self.assertTrue(
            all(
                row["observed"]["failure_diagnostic"]["category"] == "no_failure"
                for row in rows
            )
        )

    def test_l02_through_l10_catches_preserve_bounded_exception_diagnostics(self) -> None:
        class RaisingLifecycleApi:
            def get_status(self) -> gate.HostApiResponse:
                raise gate.HostApiError("host_api_transport_error")

        cases = (
            ("L02", gate.L02IdentityInitExecutor(), "l02_identity_init",
             "l02_observation_unavailable"),
            ("L03", gate.L03PublicAccessExecutor(), "l03_public_access",
             "l03_public_observation_unavailable"),
            ("L04", gate.L04DuplicateStartExecutor(), "l04_duplicate_start",
             "l04_observation_unavailable"),
            ("L05", gate.L05RelayLossRecoveryExecutor(), "l05_relay_recovery",
             "l05_lifecycle_observation_unavailable"),
            ("L06", gate.L06CredentialRotationExecutor(),
             "l06_credential_rotation", "l06_lifecycle_observation_unavailable"),
            ("L07", gate.L07StopSharingExecutor(), "l07_stop_sharing",
             "l07_lifecycle_observation_unavailable"),
            ("L08", gate.L08HostExitRestartExecutor(), "l08_host_exit_restart",
             "l08_lifecycle_observation_unavailable"),
            ("L09", gate.L09RevokeAccessExecutor(), "l09_revoke_access",
             "l09_lifecycle_observation_unavailable"),
            ("L10", gate.L10CleanTeardownExecutor(), "l10_clean_teardown",
             "l10_lifecycle_observation_unavailable"),
        )
        for row_id, executor, expected_step, expected_reason in cases:
            with self.subTest(row_id=row_id):
                context = self.make_row_context(api=RaisingLifecycleApi())
                if row_id in {"L06", "L07", "L10"}:
                    context.public_client.bind_invitation(
                        FakePublicService().accepted_origin
                    )
                if row_id in {"L06", "L07"}:
                    context.public_client._session = gate.PublicPlayerSession(
                        "cookie", "csrf", "credential", "build", 1
                    )
                if row_id == "L03":
                    with patch.object(
                        gate,
                        "_start_local_game_runtime",
                        side_effect=gate.PublicClientError(
                            "public_transport_unavailable"
                        ),
                    ):
                        result = executor.execute(context)
                elif row_id == "L10":
                    with patch.object(
                        gate,
                        "_companion_path",
                        side_effect=gate.HostApiError(
                            "host_api_transport_error"
                        ),
                    ):
                        result = executor.execute(context)
                else:
                    result = executor.execute(context)

                self.assertEqual(result.verdict, "BLOCKED")
                self.assertEqual(result.reason, expected_reason)
                diagnostic = result.observed["failure_diagnostic"]
                self.assertEqual(diagnostic["category"], "caught_exception")
                self.assertEqual(diagnostic["exception_class"], (
                    "PublicClientError" if row_id == "L03" else "HostApiError"
                ))
                self.assertEqual(diagnostic["gate_step"], expected_step)
                self.assertTrue(diagnostic["raising_frame_available"])
                self.assertRegex(
                    diagnostic["raising_frame"],
                    r"^scripts/(?:n3_live_lifecycle_gate|test_n3_live_lifecycle_gate)\.py:[1-9][0-9]*$",
                )

    def test_l02_409_response_diagnostic_reaches_persisted_observation(self) -> None:
        message_secret = "precheck-message-secret-sentinel"
        payload_secret = "/private/profile/pid-4242 raw-observer-output-sentinel"

        class PrecheckUnprovenApi:
            def get_status(
                self, *, timeout_seconds: float | None = None
            ) -> gate.HostApiResponse:
                return gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "status": {
                            "state": "off",
                            "identity_initialized": False,
                            "identity_up_invocations": 0,
                            "companion_launches": 0,
                        },
                    },
                )

            def post(
                self,
                action: str,
                payload: Mapping[str, object] | None = None,
                *,
                timeout_seconds: float | None = None,
            ) -> gate.HostApiResponse:
                if action == "initialize-identity":
                    return gate.HostApiResponse(
                        409,
                        {
                            "ok": False,
                            "reason": "precheck_unproven",
                            "precheck_unproven_kind": "profile_process",
                            "precheck_unproven_basis": "native_process_info_complete",
                            "message": message_secret,
                            "payload": {"private_detail": payload_secret},
                        },
                    )
                return gate.HostApiResponse(
                    200, {"ok": True, "reason": "stopped"}
                )

        registry = dict(self.pass_registry)
        registry["L02"] = gate.L02IdentityInitExecutor()
        dependencies = self.make_dependencies(
            executors=registry,
            api=PrecheckUnprovenApi(),
        )
        # This regression covers L02 diagnostics and persistence, not recovery
        # of an unconfirmed native companion request.
        with (
            patch.object(
                gate.LiveGateRunner,
                "_wait_for_unconfirmed_companion_post",
                return_value=True,
            ),
            patch.object(
                gate.LiveGateRunner,
                "_clean_unconfirmed_companion_identity",
                return_value=True,
            ),
        ):
            result = gate.run_live_gate(dependencies, self.arguments)

        self.assertEqual(result["gate_verdict"], "FAIL")
        self.assertEqual(result["platform_verdicts"]["macos-arm64"]["verdict"], "FAIL")
        l02_result = result["rows"][1]
        self.assertEqual(l02_result["row_id"], "L02")
        self.assertEqual(l02_result["verdict"], "FAIL")
        self.assertEqual(
            l02_result["reason"], "identity_initialization_contract_failed"
        )

        evidence = self.root / result["evidence_path"]
        persisted_rows = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        persisted_l02 = persisted_rows[1]
        self.assertEqual(persisted_l02["row_id"], "L02")
        self.assertEqual(persisted_l02["verdict"], "FAIL")
        self.assertEqual(
            persisted_l02["reason"], "identity_initialization_contract_failed"
        )
        observed = persisted_l02["observed"]
        self.assertEqual(observed["http_status"], 409)
        self.assertEqual(observed["reason"], "precheck_unproven")
        self.assertEqual(
            observed["precheck_unproven_kind"], "profile_process"
        )
        self.assertEqual(
            observed["precheck_unproven_basis"], "native_process_info_complete"
        )
        diagnostic = observed["failure_diagnostic"]
        self.assertEqual(diagnostic["reason_code"], "precheck_unproven")
        self.assertEqual(diagnostic["http_status"], 409)
        self.assertEqual(diagnostic["category"], "row_assertion")
        self.assertEqual(
            set(diagnostic),
            {
                "category",
                "exception_class",
                "gate_step",
                "http_status",
                "reason_code",
                "raising_frame",
                "raising_frame_available",
            },
        )
        for artifact in evidence.iterdir():
            if artifact.is_file():
                content = artifact.read_text(encoding="utf-8")
                self.assertNotIn(message_secret, content)
                self.assertNotIn(payload_secret, content)

    def test_row_helper_exception_diagnostic_reaches_persisted_observation(self) -> None:
        class FailingPortInspector:
            def inspect(self, _port: int) -> preflight_gate.PortObservation:
                raise RuntimeError("helper-message-secret-sentinel")

        class HelperFailureExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.port_inspector = FailingPortInspector()
                gate._inspect_port(context, gate.PLAYER_PORT)
                return gate._blocked("player_listener_observation_unavailable")

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = HelperFailureExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )
        evidence = self.root / result["evidence_path"]
        row_records = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        diagnostic = row_records[0]["observed"]["failure_diagnostic"]
        self.assertEqual(diagnostic["category"], "caught_exception")
        self.assertEqual(diagnostic["exception_class"], "RuntimeError")
        self.assertEqual(diagnostic["gate_step"], "port_inspection")
        self.assertTrue(diagnostic["raising_frame_available"])
        self.assertRegex(
            diagnostic["raising_frame"],
            r"^scripts/test_n3_live_lifecycle_gate\.py:[1-9][0-9]*$",
        )
        for path in evidence.iterdir():
            if path.is_file():
                self.assertNotIn(
                    "helper-message-secret-sentinel",
                    path.read_text(encoding="utf-8"),
                )

    def test_l03_startup_helper_catch_preserves_real_exception_diagnostic(self) -> None:
        class StartupInputFailure(ValueError):
            pass

        context = self.make_row_context()

        def fail_startup_input(_sandbox: Path):
            raise StartupInputFailure("startup-helper-message-secret-sentinel")

        context.startup_input_validator = fail_startup_input
        result = gate.L03PublicAccessExecutor().execute(context)
        diagnostic = result.observed["failure_diagnostic"]
        self.assertEqual(result.reason, "startup_precheck_unavailable")
        self.assertEqual(diagnostic["category"], "caught_exception")
        self.assertEqual(diagnostic["exception_class"], "OtherException")
        self.assertEqual(diagnostic["gate_step"], "startup_precheck")
        self.assertTrue(diagnostic["raising_frame_available"])
        self.assertRegex(
            diagnostic["raising_frame"],
            r"^scripts/test_n3_live_lifecycle_gate\.py:[1-9][0-9]*$",
        )
        self.assertNotIn(
            "startup-helper-message-secret-sentinel", repr(result.observed)
        )

    def test_executor_exception_fails_fast_and_teardown_is_always_invoked(self) -> None:
        class ExceptionNameSecretSentinel(RuntimeError):
            pass

        hostile_module_path = self.root / "ROW-DIAG-PATH-SENTINEL.py"
        hostile_module_path.write_text(
            "class ExceptionNameSecretSentinel(RuntimeError):\n"
            "    pass\n"
            "\n"
            "def raise_secret_exception():\n"
            "    raise ExceptionNameSecretSentinel("
            "'exception-message-secret-sentinel')\n",
            encoding="ascii",
        )
        spec = importlib.util.spec_from_file_location(
            "n3_hostile_row_diagnostic", hostile_module_path
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        hostile_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hostile_module)

        class ExplodingExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                hostile_module.raise_secret_exception()

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = ExplodingExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        self.assertIn("executor_exception:L01", result["infrastructure_failures"])
        self.assertEqual(result["rows"][0]["reason"], "executor_exception")
        self.assertTrue(all(row["reason"] == "fail-fast" for row in result["rows"][1:]))
        evidence = self.root / result["evidence_path"]
        row_records = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        self.assertTrue(all(row["observed"] for row in row_records))
        diagnostic = row_records[0]["observed"]["failure_diagnostic"]
        self.assertEqual(diagnostic["category"], "caught_exception")
        self.assertEqual(diagnostic["exception_class"], "OtherException")
        self.assertEqual(diagnostic["gate_step"], "row_executor")
        self.assertEqual(diagnostic["reason_code"], "executor_exception")
        self.assertTrue(diagnostic["raising_frame_available"])
        self.assertRegex(
            diagnostic["raising_frame"],
            r"^scripts/test_n3_live_lifecycle_gate\.py:[1-9][0-9]*$",
        )
        for row in row_records[1:]:
            self.assertEqual(
                row["observed"]["failure_diagnostic"]["category"], "fail_fast"
            )
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)
        self.assertIn(("POST", ("stop", {})), self.fake_api.calls)
        for path in evidence.iterdir():
            if path.is_file():
                content = path.read_text(encoding="utf-8")
                for sentinel in (
                    "exception-message-secret-sentinel",
                    "ExceptionNameSecretSentinel",
                    "ROW-DIAG-PATH-SENTINEL",
                ):
                    self.assertNotIn(sentinel, content)

    def test_gate_error_reason_sentinel_is_not_persisted(self) -> None:
        class ExplodingExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                raise gate.GateError("gate-reason-secret-sentinel")

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = ExplodingExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )

        self.assertEqual(result["rows"][0]["reason"], "executor_exception")
        self.assertNotIn(
            "gate-reason-secret-sentinel", result["infrastructure_failures"]
        )
        evidence = self.root / result["evidence_path"]
        rows = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        self.assertEqual(
            rows[0]["observed"]["failure_diagnostic"]["exception_class"],
            "GateError",
        )
        self.assertEqual(
            rows[0]["observed"]["failure_diagnostic"]["reason_code"],
            "unclassified_reason",
        )
        for path in evidence.iterdir():
            if path.is_file():
                self.assertNotIn(
                    "gate-reason-secret-sentinel",
                    path.read_text(encoding="utf-8"),
                )

    def test_counter_cap_breach_stops_after_one_row(self) -> None:
        class PassingExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult("PASS", "observed")

        statuses = [
            {"ok": True, "status": {"companion_launches": 0, "identity_up_invocations": 0}},
            {"ok": True, "status": {"companion_launches": 0, "identity_up_invocations": 0}},
            {"ok": True, "status": {"companion_launches": 5, "identity_up_invocations": 0}},
        ]
        api = FakeApi(statuses)
        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = PassingExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry, api=api), self.arguments
        )
        self.assertIn("companion_launch_cap_breached", result["infrastructure_failures"])
        self.assertEqual(result["rows"][0]["verdict"], "FAIL")
        self.assertTrue(all(row["verdict"] == "BLOCKED" for row in result["rows"][1:]))
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)

    def test_initial_companion_activity_fails_l01_without_row_dispatch(self) -> None:
        class NeverCalledExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                raise AssertionError("initial companion activity must fail before row")

        api = FakeApi(
            [
                {
                    "ok": True,
                    "status": {
                        "companion_launches": 1,
                        "identity_up_invocations": 0,
                    },
                }
            ]
        )
        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = NeverCalledExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry, api=api), self.arguments
        )
        self.assertEqual(result["gate_verdict"], "FAIL")
        self.assertEqual(result["platform_verdicts"]["macos-arm64"]["verdict"], "FAIL")
        self.assertEqual(result["rows"][0]["row_id"], "L01")
        self.assertEqual(result["rows"][0]["verdict"], "FAIL")
        self.assertEqual(result["rows"][0]["reason"], "unexpected_initial_companion_counters")
        self.assertTrue(all(row["verdict"] == "BLOCKED" for row in result["rows"][1:]))
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)

    def _run_single_row_for_counter_test(
        self,
        row_id: str,
        executor: gate.RowExecutor,
        *,
        api: object | None = None,
        context: gate.RowContext | None = None,
    ) -> tuple[gate.LiveGateRunner, object]:
        selected_api = api or LifecycleFakeApi(
            status={
                "state": "ready",
                "identity_initialized": True,
                "companion_launches": 0,
                "identity_up_invocations": 0,
            }
        )
        row = next(row for row in gate.LIVE_ROWS if row.row_id == row_id)
        dependencies = dataclasses.replace(
            self.make_dependencies(executors={row_id: executor}),
            getloadavg=lambda: (0.0, 0.0, 0.0),
        )
        runner = gate.LiveGateRunner(dependencies, self.arguments)
        if context is None:
            context = self.make_row_context(api=selected_api)
            host = FakeHost(
                self.root,
                self.root / gate.CAPTURE_RELATIVE,
                self.state_root_for(self.run_id),
                self.run_id,
                self.ports,
            )
            context.host = host
        else:
            host = context.host
        context.host_api = selected_api
        runner.host = host
        runner.api = selected_api
        runner.context = context
        runner._reverify_lock = lambda: None
        runner._check_provider_ledger_during_run = lambda _row_id: None
        with patch.object(gate, "LIVE_ROWS", (row,)):
            runner._execute_rows()
        return runner, selected_api

    def test_l08_runner_preserves_failure_when_executor_stops_host(self) -> None:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        api.post("start", {})
        self.prepare_public_client(context, service)

        class RecordingL08Executor:
            result: gate.RowExecutionResult | None = None

            def execute(self, selected_context: gate.RowContext) -> gate.RowExecutionResult:
                self.result = gate.L08HostExitRestartExecutor().execute(
                    selected_context
                )
                return self.result

        executor = RecordingL08Executor()
        with patch.object(
            gate, "_ports_are_free_for_context", return_value=False
        ):
            runner, _api = self._run_single_row_for_counter_test(
                "L08", executor, api=api, context=context
            )

        self.assertIsNotNone(executor.result)
        self.assertEqual(executor.result.verdict, "FAIL")
        self.assertEqual(executor.result.reason, "ports_occupied_after_host_exit")
        self.assertEqual(
            executor.result.observed["l08_step"], "ports_after_exit"
        )
        row = runner.rows[0]
        self.assertEqual(row["verdict"], executor.result.verdict)
        self.assertEqual(row["reason"], executor.result.reason)
        self.assertEqual(
            row["observed"]["row_counter_observation"],
            "reused_pre_row_host_stopped",
        )
        self.assertEqual(row["observed"]["l08_step"], "ports_after_exit")
        self.assertNotIn("host_counters_unavailable", runner.infrastructure_failures)
        self.assertNotEqual(row["reason"], "host_counters_unavailable")

    def test_l08_runner_rejects_pass_when_host_is_stopped(self) -> None:
        class StopAndPassExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.host.owner_pid = None
                return gate.RowExecutionResult(
                    "PASS",
                    "executor_pass",
                    {"l08_step": "restarted_owner_record", "kept": True},
                )

        runner, _api = self._run_single_row_for_counter_test(
            "L08", StopAndPassExecutor()
        )

        row = runner.rows[0]
        self.assertEqual(row["verdict"], "FAIL")
        self.assertEqual(row["reason"], "host_stopped_at_row_end")
        self.assertEqual(row["observed"]["l08_step"], "restarted_owner_record")
        self.assertTrue(row["observed"]["kept"])
        self.assertEqual(
            row["observed"]["row_counter_observation"],
            "reused_pre_row_host_stopped",
        )

    def test_l08_runner_pass_with_restarted_host_reads_post_row_status(self) -> None:
        service = FakePublicService()
        context, api, _ports, _table = self.make_owned_lifecycle_context(service)
        api.post("start", {})
        self.prepare_public_client(context, service)
        context.host.on_restart = lambda: setattr(
            api,
            "status",
            {
                **api.status,
                "state": "off",
                "companion_launches": 0,
                "identity_up_invocations": 0,
            },
        )

        runner, runner_api = self._run_single_row_for_counter_test(
            "L08", gate.L08HostExitRestartExecutor(), api=api, context=context
        )

        self.assertEqual(runner.rows[0]["verdict"], "PASS")
        self.assertEqual(
            runner.rows[0]["observed"]["row_counter_observation"], "observed"
        )
        self.assertEqual(runner_api.status_calls, 4)
        self.assertIsNotNone(context.host.owner_pid)
        self.assertNotIn("host_counters_unavailable", runner.infrastructure_failures)

    def test_l10_stopped_host_pass_still_reuses_pre_row_counters(self) -> None:
        class StopAndPassExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.host.owner_pid = None
                return gate.RowExecutionResult("PASS", "l10_teardown_verified")

        runner, api = self._run_single_row_for_counter_test(
            "L10", StopAndPassExecutor()
        )

        self.assertEqual(runner.rows[0]["verdict"], "PASS")
        self.assertEqual(
            runner.rows[0]["observed"]["row_counter_observation"],
            "reused_pre_row_host_stopped",
        )
        self.assertEqual(api.status_calls, 1)
        self.assertNotIn("host_counters_unavailable", runner.infrastructure_failures)

    def test_counter_read_failure_keeps_executor_result_and_records_infrastructure(
        self,
    ) -> None:
        class FailingPostRowApi:
            def __init__(self) -> None:
                self.status_calls = 0

            def get_status(self, *, timeout_seconds: float | None = None):
                del timeout_seconds
                self.status_calls += 1
                if self.status_calls == 1:
                    return gate.HostApiResponse(
                        200,
                        {
                            "ok": True,
                            "status": {
                                "companion_launches": 0,
                                "identity_up_invocations": 0,
                            },
                        },
                    )
                raise gate.HostApiError("managed_host_ownership_failed")

        class FailingExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult(
                    "FAIL", "executor_failure_reason", {"executor_observation": True}
                )

        api = FailingPostRowApi()
        runner, _api = self._run_single_row_for_counter_test(
            "L08", FailingExecutor(), api=api
        )

        row = runner.rows[0]
        self.assertEqual(row["verdict"], "FAIL")
        self.assertEqual(row["reason"], "executor_failure_reason")
        self.assertTrue(row["observed"]["executor_observation"])
        self.assertEqual(row["observed"]["row_counter_observation"], "unavailable")
        self.assertIn("host_counters_unavailable", runner.infrastructure_failures)
        self.assertEqual(api.status_calls, 2)

    def test_counter_cap_is_checked_before_the_next_executor(self) -> None:
        class CountingPassExecutor:
            def __init__(self) -> None:
                self.calls = 0

            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                self.calls += 1
                return gate.RowExecutionResult("PASS", "observed")

        statuses = [
            {"ok": True, "status": {"companion_launches": 0, "identity_up_invocations": 0}},
            {"ok": True, "status": {"companion_launches": 0, "identity_up_invocations": 0}},
            {"ok": True, "status": {"companion_launches": 0, "identity_up_invocations": 0}},
            {"ok": True, "status": {"companion_launches": 5, "identity_up_invocations": 0}},
        ]
        api = FakeApi(statuses)
        first = CountingPassExecutor()
        later = CountingPassExecutor()
        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = first
        registry["L02"] = later
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry, api=api), self.arguments
        )
        self.assertEqual(first.calls, 1)
        self.assertEqual(later.calls, 0)
        self.assertEqual(result["rows"][1]["reason"], "companion_launch_cap_breached")
        self.assertEqual(result["rows"][1]["verdict"], "FAIL")
        self.assertTrue(self.fake_host is not None and self.fake_host.stopped)

    def test_teardown_never_posts_stop_to_unowned_host_port(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.root / gate.EVIDENCE_BASE / self.run_id / "state",
            self.run_id,
            self.ports,
        )
        runner.api = self.fake_api
        runner.host_attempted = True
        runner.host_started = True
        self.ports.busy_ports.add(gate.HOST_PORT)
        runner._teardown()
        self.assertFalse(runner.teardown["sharing_stop_attempted"])
        self.assertFalse(any(call[0] == "POST" for call in self.fake_api.calls))
        self.assertIn("sharing_teardown_failed", runner.infrastructure_failures)

    def test_unconfirmed_post_teardown_settles_downs_then_removes_state(self) -> None:
        events: list[str] = []
        secret = "teardown-status-secret-sentinel"

        class TeardownApi:
            def __init__(self) -> None:
                self.statuses = [
                    {
                        "state": "starting",
                        "reason": "startup_in_progress",
                        "identity_initialized": True,
                        "identity_up_invocations": 1,
                        "companion_launches": 1,
                        "credential": secret,
                    },
                    {
                        "state": "ready",
                        "reason": "ready",
                        "identity_initialized": True,
                        "identity_up_invocations": 1,
                        "companion_launches": 1,
                        "credential": secret,
                    },
                ]

            def get_status(self, *, timeout_seconds: float | None = None) -> gate.HostApiResponse:
                del timeout_seconds
                events.append("settle-poll")
                selected = self.statuses.pop(0) if self.statuses else {
                    "state": "ready",
                    "identity_initialized": True,
                    "identity_up_invocations": 1,
                    "companion_launches": 1,
                }
                return gate.HostApiResponse(200, {"ok": True, "status": selected})

            def post(
                self,
                action: str,
                _payload: Mapping[str, object] | None = None,
                *,
                timeout_seconds: float | None = None,
            ) -> gate.HostApiResponse:
                self.assert_action = action
                self.stop_timeout_seconds = timeout_seconds
                events.append("sharing-stop")
                return gate.HostApiResponse(200, {"ok": True, "reason": "stopped"})

        api = TeardownApi()
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.state_root_for(self.run_id),
            self.run_id,
            self.ports,
        )
        runner.host = host
        runner.api = api
        runner.host_started = True
        runner.state_root = host.state_root
        self.ports.host_pid = host.owner_pid
        context = self.make_row_context(api=api)
        context.host = host
        context.companion_start_post_attempted = True
        context.companion_start_post_unconfirmed = True
        context.companion_start_post_action = "start"
        runner.context = context

        status_outputs = iter(("running", "stopped", "absent"))

        def companion_status(*_args: object) -> gate.RunResult:
            events.append("identity-status")
            return gate.RunResult(0, next(status_outputs))

        def companion_command(
            _context: gate.RowContext,
            argv: tuple[str, ...],
            _environment: Mapping[str, str],
        ) -> gate.RunResult:
            action = argv[-1]
            events.append("identity-down" if action == "down" else "identity-delete")
            return gate.RunResult(0, "")

        def identity_evidence(output: str) -> tuple[bool, bool, bool] | None:
            return {
                "running": (True, True, False),
                "stopped": (True, False, True),
                "absent": (False, False, True),
            }.get(output)

        def identity_absent(output: str) -> bool | None:
            return {"running": False, "stopped": False, "absent": True}.get(output)

        def identity_postchecks(*_args: object) -> list[dict[str, object]]:
            events.append("identity-postcheck")
            return [
                {"kind": kind, "state": "absent", "count": 0}
                for kind in ("service_manager", "profile_processes", "helper_processes")
            ]

        def stop_host() -> bool:
            events.append("host-stop")
            self.ports.host_pid = None
            host.stopped = True
            return True

        host.stop = stop_host
        with (
            patch.object(gate, "_installed_companion_matches", return_value=True),
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(
                    state="ready",
                    layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                ),
            ),
            patch.object(gate, "_identity_owner_record_matches", return_value=True),
            patch.object(
                gate,
                "companion_environment",
                return_value={
                    "HOME": "gate-home",
                    "XDG_CONFIG_HOME": "gate-config",
                    "XDG_DATA_HOME": "gate-data",
                    "XDG_STATE_HOME": "gate-state",
                    "XDG_RUNTIME_DIR": "gate-runtime",
                },
            ),
            patch.object(gate, "_run_companion_status", side_effect=companion_status),
            patch.object(gate, "_run_companion_command", side_effect=companion_command),
            patch.object(gate, "_identity_status_evidence", side_effect=identity_evidence),
            patch.object(gate, "_identity_absent_status", side_effect=identity_absent),
            patch.object(
                gate,
                "_identity_cleanup_observations",
                side_effect=identity_postchecks,
            ),
        ):
            with patch.object(
                gate,
                "_cleanup_driver_state_root",
                side_effect=lambda *_args, **_kwargs: (
                    events.append("state-root-remove") or (True, True)
                ),
            ):
                runner._teardown()

        self.assertEqual(
            events,
            [
                "settle-poll",
                "settle-poll",
                "sharing-stop",
                "identity-status",
                "identity-down",
                "identity-status",
                "identity-delete",
                "identity-status",
                "identity-postcheck",
                "host-stop",
                "state-root-remove",
            ],
        )
        self.assertTrue(runner.teardown["bootstrap_settled"])
        self.assertTrue(runner.teardown["identity_down_attempted"])
        self.assertEqual(runner.teardown["identity_down_result"], "succeeded")
        self.assertEqual(
            api.stop_timeout_seconds,
            gate.COMPANION_START_POST_TIMEOUT_SECONDS,
        )
        self.assertTrue(runner.teardown["gate_state_root_removed"])
        self.assertNotIn(secret, repr(runner.teardown))

    def _build_unresponsive_host_teardown_runner(self) -> gate.LiveGateRunner:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.state_root_for(self.run_id),
            self.run_id,
            self.ports,
        )
        runner.host = host
        runner.api = self.fake_api
        runner.host_started = True
        runner.state_root = host.state_root
        self.ports.host_pid = None
        context = self.make_row_context(api=self.fake_api)
        context.host = host
        runner.context = context
        host.stop = lambda: True
        return runner

    def test_teardown_cleans_identity_when_host_unresponsive_and_ownership_matches(
        self,
    ) -> None:
        events: list[str] = []
        runner = self._build_unresponsive_host_teardown_runner()

        status_outputs = iter(("running", "stopped", "absent"))

        def companion_status(*_args: object) -> gate.RunResult:
            events.append("identity-status")
            return gate.RunResult(0, next(status_outputs))

        def companion_command(
            _context: gate.RowContext,
            argv: tuple[str, ...],
            _environment: Mapping[str, str],
        ) -> gate.RunResult:
            action = argv[-1]
            events.append("identity-down" if action == "down" else "identity-delete")
            return gate.RunResult(0, "")

        def identity_evidence(output: str) -> tuple[bool, bool, bool] | None:
            return {
                "running": (True, True, False),
                "stopped": (True, False, True),
                "absent": (False, False, True),
            }.get(output)

        def identity_absent(output: str) -> bool | None:
            return {"running": False, "stopped": False, "absent": True}.get(output)

        def identity_postchecks(*_args: object) -> list[dict[str, object]]:
            events.append("identity-postcheck")
            return [
                {"kind": kind, "state": "absent", "count": 0}
                for kind in ("service_manager", "profile_processes", "helper_processes")
            ]

        with (
            patch.object(gate, "_installed_companion_matches", return_value=True),
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(
                    state="ready",
                    layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                ),
            ),
            patch.object(gate, "_identity_owner_record_matches", return_value=True),
            patch.object(
                gate,
                "companion_environment",
                return_value={
                    "HOME": "gate-home",
                    "XDG_CONFIG_HOME": "gate-config",
                    "XDG_DATA_HOME": "gate-data",
                    "XDG_STATE_HOME": "gate-state",
                    "XDG_RUNTIME_DIR": "gate-runtime",
                },
            ),
            patch.object(gate, "_run_companion_status", side_effect=companion_status),
            patch.object(gate, "_run_companion_command", side_effect=companion_command),
            patch.object(gate, "_identity_status_evidence", side_effect=identity_evidence),
            patch.object(gate, "_identity_absent_status", side_effect=identity_absent),
            patch.object(
                gate,
                "_identity_cleanup_observations",
                side_effect=identity_postchecks,
            ),
            patch.object(
                gate,
                "_cleanup_driver_state_root",
                side_effect=lambda *_args, **_kwargs: (
                    events.append("state-root-remove") or (True, True)
                ),
            ),
        ):
            runner._teardown()

        self.assertEqual(
            events,
            [
                "identity-status",
                "identity-down",
                "identity-status",
                "identity-delete",
                "identity-status",
                "identity-postcheck",
                "state-root-remove",
            ],
        )
        self.assertEqual(runner.teardown["identity_cleanup_result"], "verified_absent")
        self.assertNotIn(
            "unconfirmed_identity_cleanup_failed", runner.infrastructure_failures
        )

    def test_teardown_identity_cleanup_refuses_on_ownership_mismatches(self) -> None:
        scenarios = {
            "foreign_profile": dict(
                layout=SimpleNamespace(profile="other-profile"),
                installed=True,
                owner_matches=True,
            ),
            "missing_owner_record": dict(
                layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                installed=True,
                owner_matches=False,
            ),
            "owner_record_for_different_run": dict(
                layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                installed=True,
                owner_matches=False,
            ),
            "missing_layout_or_path_mismatch": dict(
                layout=None,
                installed=True,
                owner_matches=True,
            ),
            "installed_companion_mismatch": dict(
                layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                installed=False,
                owner_matches=True,
            ),
        }
        for name, scenario in scenarios.items():
            with self.subTest(scenario=name):
                runner = self._build_unresponsive_host_teardown_runner()
                profile_state = SimpleNamespace(
                    state="ready" if scenario["layout"] is not None else "foreign",
                    layout=scenario["layout"],
                )
                with (
                    patch.object(
                        gate,
                        "_installed_companion_matches",
                        return_value=scenario["installed"],
                    ),
                    patch.object(
                        gate, "_gate_profile_state", return_value=profile_state
                    ),
                    patch.object(
                        gate,
                        "_identity_owner_record_matches",
                        return_value=scenario["owner_matches"],
                    ),
                    patch.object(gate, "_run_companion_status") as status_mock,
                    patch.object(gate, "_run_companion_command") as command_mock,
                ):
                    runner._teardown()
                self.assertFalse(status_mock.called)
                self.assertFalse(command_mock.called)
                self.assertEqual(
                    runner.teardown["identity_cleanup_result"], "ownership_unavailable"
                )
                self.assertIn(
                    "unconfirmed_identity_cleanup_failed", runner.infrastructure_failures
                )

    def test_teardown_identity_cleanup_refuses_on_environment_key_mismatch(self) -> None:
        runner = self._build_unresponsive_host_teardown_runner()
        with (
            patch.object(gate, "_installed_companion_matches", return_value=True),
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(
                    state="ready",
                    layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                ),
            ),
            patch.object(gate, "_identity_owner_record_matches", return_value=True),
            patch.object(
                gate, "companion_environment", return_value={"HOME": "incomplete"}
            ),
            patch.object(gate, "_run_companion_status") as status_mock,
            patch.object(gate, "_run_companion_command") as command_mock,
        ):
            runner._teardown()
        self.assertFalse(status_mock.called)
        self.assertFalse(command_mock.called)
        self.assertEqual(
            runner.teardown["identity_cleanup_result"], "environment_invalid"
        )
        self.assertIn(
            "unconfirmed_identity_cleanup_failed", runner.infrastructure_failures
        )

    def test_teardown_skips_new_cleanup_path_when_l10_already_passed(self) -> None:
        runner = self._build_unresponsive_host_teardown_runner()
        runner.rows.append({"row_id": "L10", "verdict": "PASS"})
        with (
            patch.object(gate, "_installed_companion_matches", return_value=True),
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(
                    state="ready",
                    layout=SimpleNamespace(profile=gate.DEFAULT_PROFILE),
                ),
            ),
            patch.object(gate, "_identity_owner_record_matches", return_value=True),
            patch.object(gate, "_run_companion_status") as status_mock,
            patch.object(gate, "_run_companion_command") as command_mock,
        ):
            runner._teardown()
        self.assertFalse(status_mock.called)
        self.assertFalse(command_mock.called)
        self.assertEqual(runner.teardown["identity_cleanup_result"], "not_needed")
        self.assertNotIn(
            "unconfirmed_identity_cleanup_failed", runner.infrastructure_failures
        )

    def test_teardown_no_profile_artifacts_is_clean_noop(self) -> None:
        runner = self._build_unresponsive_host_teardown_runner()
        with (
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(state="absent", layout=None),
            ),
            patch.object(gate, "_run_companion_status") as status_mock,
            patch.object(gate, "_run_companion_command") as command_mock,
            patch.object(
                gate,
                "_cleanup_driver_state_root",
                return_value=(True, True),
            ),
        ):
            runner._teardown()
        self.assertFalse(status_mock.called)
        self.assertFalse(command_mock.called)
        self.assertEqual(runner.teardown["identity_cleanup_result"], "not_needed")
        self.assertNotIn(
            "unconfirmed_identity_cleanup_failed", runner.infrastructure_failures
        )
        self.assertTrue(runner.teardown["gate_state_root_removed"])

    def test_teardown_early_row_failure_host_never_started_no_profile(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.state_root_for(self.run_id),
            self.run_id,
            self.ports,
        )
        runner.host = host
        runner.api = self.fake_api
        runner.host_started = False
        runner.state_root = host.state_root
        self.ports.host_pid = None
        context = self.make_row_context(api=self.fake_api)
        context.host = host
        runner.context = context
        host.stop = lambda: True
        with (
            patch.object(
                gate,
                "_gate_profile_state",
                return_value=SimpleNamespace(state="absent", layout=None),
            ),
            patch.object(gate, "_run_companion_status") as status_mock,
            patch.object(gate, "_run_companion_command") as command_mock,
            patch.object(
                gate,
                "_cleanup_driver_state_root",
                return_value=(True, True),
            ),
        ):
            runner._teardown()
        self.assertFalse(status_mock.called)
        self.assertFalse(command_mock.called)
        self.assertEqual(runner.teardown["identity_cleanup_result"], "not_needed")
        self.assertEqual(runner.infrastructure_failures, [])
        self.assertTrue(runner.teardown["sharing_stopped"])
        self.assertTrue(runner.teardown["gate_state_root_removed"])

    def test_unconfirmed_teardown_uses_launchctl_parser_and_fails_closed(self) -> None:
        unrelated_lines = (
            "unrelated section line\n"
            * (identity_bootstrap.MAX_LAUNCHCTL_PRINT_LINES + 1)
        )
        oversized_unrelated_output = (
            "gui = {\n"
            "\tservices = {\n"
            "\t\t   64868      1 \tcom.apple.example\n"
            "\t}\n"
            "\tdisabled services = {\n"
            "\t}\n"
            "}\n"
            + unrelated_lines
        )
        self.assertGreater(
            len(oversized_unrelated_output),
            identity_bootstrap.MAX_COMMAND_OUTPUT_CHARS,
        )
        self.assertGreater(
            len(oversized_unrelated_output.splitlines()),
            identity_bootstrap.MAX_LAUNCHCTL_PRINT_LINES,
        )
        self.assertLess(
            len(oversized_unrelated_output.encode("utf-8")),
            identity_bootstrap.MAX_LAUNCHCTL_PRINT_OUTPUT_BYTES,
        )

        class LaunchctlOutputRunner:
            def __init__(self, output: str) -> None:
                self.output = output
                self.calls: list[
                    tuple[tuple[str, ...], dict[str, str], float]
                ] = []

            def __call__(
                self,
                argv: tuple[str, ...],
                environment: Mapping[str, str],
                timeout: float,
            ) -> gate.RunResult:
                self.calls.append((tuple(argv), dict(environment), timeout))
                return gate.RunResult(0, self.output)

        def run_teardown(output: str):
            service = FakePublicService()
            companion_runner = FakeIdentityCommandRunner()
            context, api, _ports, _table = self.make_owned_lifecycle_context(
                service, companion_runner=companion_runner
            )
            context.public_client.bind_invitation(service.accepted_origin)
            # Keep the production default factory to exercise actual wiring.
            context.identity_observer_factory = (
                self.dependencies.identity_observer_factory
            )
            context.companion_start_post_attempted = True
            context.companion_start_post_unconfirmed = True
            context.companion_start_post_action = "start"
            api.status = {
                "state": "ready",
                "identity_initialized": True,
                "identity_up_invocations": 1,
                "companion_launches": 1,
            }

            host = context.host
            original_stop = host.stop

            def stop_host() -> bool:
                stopped = original_stop()
                self.ports.host_pid = None
                return stopped

            host.stop = stop_host
            self.ports.host_pid = host.owner_pid

            arguments = gate.RunArguments(
                run_id=context.run_id,
                sha=self.sha,
                booking_id=self.booking_id,
                preflight_report=self.report_argument,
            )
            runner = gate.LiveGateRunner(self.dependencies, arguments)
            runner.host = host
            runner.api = api
            runner.context = context
            runner.host_started = True
            runner.state_root = host.state_root

            launchctl_runner = LaunchctlOutputRunner(output)
            original_is_file = Path.is_file

            def is_file(path: Path, *args: object, **kwargs: object) -> bool:
                if path == Path("/bin/launchctl"):
                    return True
                return original_is_file(path, *args, **kwargs)

            fixture_image = Path(self._gate_python_image())
            with (
                patch.object(
                    identity_bootstrap, "DefaultCommandRunner",
                    return_value=launchctl_runner,
                ),
                patch.object(
                    gate,
                    "_expected_gate_python_image",
                    return_value=fixture_image,
                ),
                patch.object(
                    identity_bootstrap.process_info,
                    "snapshot_current_user",
                    return_value=(),
                ),
                patch.object(
                    identity_bootstrap.platform, "system", return_value="Darwin"
                ),
                patch.object(Path, "is_file", new=is_file),
            ):
                runner._teardown()
            return runner, context, launchctl_runner

        safe, safe_context, safe_runner = run_teardown(oversized_unrelated_output)
        self.assertEqual(safe.teardown["identity_cleanup_result"], "verified_absent")
        self.assertEqual(
            safe.teardown["identity_cleanup_observations"][0]["state"], "absent"
        )
        self.assertTrue(safe.teardown["gate_state_root_removed"])
        self.assertFalse(safe_context.host.state_root.exists())
        self.assertEqual(
            safe_runner.calls,
            [
                (
                    ("/bin/launchctl", "print", "gui/%d" % os.getuid()),
                    {
                        "PATH": "",
                        "HOME": str(
                            safe_context.host.state_root
                            / "neq"
                            / "opentunnel"
                            / gate.DEFAULT_PROFILE
                            / "data"
                        ),
                        "LANG": "C",
                        "LC_ALL": "C",
                    },
                    10.0,
                )
            ],
        )

        malformed_output = (
            "gui = {\n"
            "\tservices = {\n"
            "\t\t malformed row\n"
            "\t}\n"
            "}\n"
        )
        blocked, blocked_context, blocked_runner = run_teardown(malformed_output)
        self.assertEqual(
            blocked.teardown["identity_cleanup_result"], "postcheck_unavailable"
        )
        self.assertEqual(
            blocked.teardown["identity_cleanup_observations"][0]["state"],
            "unknown",
        )
        self.assertFalse(blocked.teardown["gate_state_root_removed"])
        self.assertTrue(blocked_context.host.state_root.exists())
        self.assertIn(
            "unconfirmed_identity_cleanup_failed",
            blocked.infrastructure_failures,
        )
        self.assertEqual(len(blocked_runner.calls), 1)

    def test_unsettled_unconfirmed_post_preserves_state_root_evidence(self) -> None:
        events: list[str] = []

        class NeverSettledApi:
            def get_status(self, *, timeout_seconds: float | None = None) -> gate.HostApiResponse:
                del timeout_seconds
                events.append("settle-poll")
                return gate.HostApiResponse(
                    200,
                    {
                        "ok": True,
                        "status": {
                            "state": "starting",
                            "reason": "startup_in_progress",
                            "identity_initialized": False,
                            "identity_up_invocations": 0,
                            "companion_launches": 0,
                        },
                    },
                )

            def post(
                self,
                _action: str,
                _payload: Mapping[str, object] | None = None,
                *,
                timeout_seconds: float | None = None,
            ) -> gate.HostApiResponse:
                del timeout_seconds
                events.append("sharing-stop")
                return gate.HostApiResponse(200, {"ok": True})

        api = NeverSettledApi()
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.state_root_for(self.run_id),
            self.run_id,
            self.ports,
        )
        runner.host = host
        runner.api = api
        runner.host_started = True
        runner.state_root = host.state_root
        self.ports.host_pid = host.owner_pid
        context = self.make_row_context(api=api)
        context.host = host
        context.companion_start_post_attempted = True
        context.companion_start_post_unconfirmed = True
        context.companion_start_post_action = "start"
        runner.context = context

        def clean_identity(_owned: bool) -> bool:
            events.append("identity-cleanup")
            runner.teardown["identity_down_attempted"] = True
            runner.teardown["identity_down_result"] = "unavailable"
            runner.teardown["identity_cleanup_result"] = "status_unproven"
            return False

        def stop_host() -> bool:
            events.append("host-stop")
            self.ports.host_pid = None
            host.stopped = True
            return True

        host.stop = stop_host
        with patch.object(runner, "_clean_unconfirmed_companion_identity", side_effect=clean_identity):
            with patch.object(gate, "_cleanup_driver_state_root") as remove_state:
                runner._teardown()

        self.assertEqual(events[0], "settle-poll")
        self.assertLess(events.index("settle-poll"), events.index("sharing-stop"))
        self.assertLess(events.index("sharing-stop"), events.index("host-stop"))
        self.assertFalse(runner.teardown["bootstrap_settled"])
        self.assertFalse(runner.teardown["gate_state_root_removed"])
        self.assertLess(events.index("sharing-stop"), events.index("identity-cleanup"))
        self.assertLess(events.index("identity-cleanup"), events.index("host-stop"))
        self.assertEqual(runner.teardown["identity_cleanup_result"], "status_unproven")
        self.assertIn("unconfirmed_identity_cleanup_failed", runner.infrastructure_failures)
        remove_state.assert_not_called()

    def test_teardown_stops_sharing_when_failed_start_left_owned_listener(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.root / gate.EVIDENCE_BASE / self.run_id / "state",
            self.run_id,
            self.ports,
        )
        runner.api = self.fake_api
        self.ports.host_pid = runner.host.owner_pid
        runner.host_started = False
        runner._teardown()
        self.assertTrue(runner.teardown["sharing_stop_attempted"])
        self.assertIn(("POST", ("stop", {})), self.fake_api.calls)

    def test_counter_totals_include_restarted_host_epochs(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.root / gate.EVIDENCE_BASE / self.run_id / "state",
            self.run_id,
            self.ports,
        )
        runner._observe_counter_sample(
            {"companion_launches": 4, "identity_up_invocations": 1}
        )
        runner._observe_counter_sample(
            {"companion_launches": 5, "identity_up_invocations": 1}
        )
        runner.host.owner_pid = 555
        runner._observe_counter_sample(
            {"companion_launches": 0, "identity_up_invocations": 0}
        )
        runner._observe_counter_sample(
            {"companion_launches": 1, "identity_up_invocations": 0}
        )
        self.assertEqual(
            runner.cumulative_counters,
            {"companion_launches": 6, "identity_up_invocations": 1},
        )
        with self.assertRaisesRegex(gate.GateError, "host_counters_regressed"):
            runner._observe_counter_sample(
                {"companion_launches": 0, "identity_up_invocations": 0}
            )

    def test_approved_lifecycle_sequence_stays_within_frozen_counter_caps(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.host = FakeHost(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.root / gate.EVIDENCE_BASE / self.run_id / "state",
            self.run_id,
            self.ports,
        )
        runner._observe_counter_sample(
            {"companion_launches": 0, "identity_up_invocations": 0}
        )
        # L02 bootstrap, L03 start, L05 recovery, L09 restart, then L08 setup.
        runner._observe_counter_sample(
            {"companion_launches": 0, "identity_up_invocations": 1}
        )
        runner._observe_counter_sample(
            {"companion_launches": 1, "identity_up_invocations": 1}
        )
        runner._observe_counter_sample(
            {"companion_launches": 2, "identity_up_invocations": 1}
        )
        runner._observe_counter_sample(
            {"companion_launches": 3, "identity_up_invocations": 1}
        )
        old_owner_pid = runner.host.owner_pid
        old_owner_generation = getattr(
            runner.host, "process_generation", old_owner_pid
        )
        runner._observe_counter_sample(
            {"companion_launches": 4, "identity_up_invocations": 1},
            owner_pid=old_owner_pid,
            owner_generation=old_owner_generation,
        )
        runner.recovery_attempts = 1

        runner.host.owner_pid = 555
        runner._observe_counter_sample(
            {"companion_launches": 0, "identity_up_invocations": 0}
        )

        self.assertEqual(
            runner.cumulative_counters,
            {"companion_launches": 4, "identity_up_invocations": 1},
        )
        self.assertIsNone(
            gate._counter_cap_error(runner.cumulative_counters, runner.recovery_attempts)
        )
        self.assertEqual(
            runner.cumulative_counters["identity_up_invocations"]
            + runner.recovery_attempts,
            gate.FROZEN_CAPS["relay_tunnel_creations"],
        )
        self.assertEqual(gate.FROZEN_CAPS["provider_attempts"], 2)
        self.assertEqual(
            [task["task"] for task in gate.live_manifest()["startup_tasks"]],
            ["action_prediction", "dm_main"],
        )

    def test_provider_attempt_outside_l03_startup_window_is_fail(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.root / gate.EVIDENCE_BASE / self.run_id / "state"
        ledger = Path(
            gate.build_host_environment(sandbox, state, self.run_id)[
                "NEQ_PROVIDER_ATTEMPT_LEDGER"
            ]
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            json.dumps({"event": "header", "schema_version": 1, "budget": gate.PROVIDER_BUDGET, "run_id": self.run_id})
            + "\n"
            + json.dumps({"event": "activated", "schema_version": 1, "budget": gate.PROVIDER_BUDGET, "run_id": self.run_id, "transport_guard": "httpx-client-single-request", "pid": 444})
            + "\n"
            + json.dumps({"event": "reservation", "schema_version": 1, "budget": gate.PROVIDER_BUDGET, "run_id": self.run_id, "reservation_number": 1, "pid": 444, "timestamp_utc": TEST_NOW.isoformat(), "host": "provider-secret.example"})
            + "\n",
            encoding="ascii",
        )
        result = gate._validate_provider_ledger(
            ledger, self.run_id, expected_pids=[444]
        )
        self.assertEqual(result["verdict"], "FAIL")
        self.assertEqual(result["reservation_count"], 1)

    def test_provider_ledger_accepts_exactly_two_attempts_in_startup_window(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.root / gate.EVIDENCE_BASE / self.run_id / "state"
        ledger = Path(
            gate.build_host_environment(sandbox, state, self.run_id)[
                "NEQ_PROVIDER_ATTEMPT_LEDGER"
            ]
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        records = [
            {
                "event": "header",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.run_id,
            },
            {
                "event": "activated",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.run_id,
                "transport_guard": "httpx-client-single-request",
                "pid": 444,
            },
            {
                "event": "reservation",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.run_id,
                "reservation_number": 1,
                "pid": 444,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=2)).isoformat(),
            },
            {
                "event": "reservation",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.run_id,
                "reservation_number": 2,
                "pid": 444,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=3)).isoformat(),
            },
        ]
        ledger.write_text(
            "".join(json.dumps(item, sort_keys=True) + "\n" for item in records),
            encoding="ascii",
        )
        accepted = gate._validate_provider_ledger(
            ledger,
            self.run_id,
            expected_pids=[444],
            allowed_reservation_window=(
                TEST_NOW,
                TEST_NOW + timedelta(seconds=5),
            ),
        )
        self.assertEqual(accepted["verdict"], "PASS")
        self.assertTrue(accepted["startup_window_verified"])
        self.assertEqual(accepted["attempt_count"], 2)

        records[-1]["timestamp_utc"] = (
            TEST_NOW - timedelta(seconds=1)
        ).isoformat()
        ledger.write_text(
            "".join(json.dumps(item, sort_keys=True) + "\n" for item in records),
            encoding="ascii",
        )
        rejected = gate._validate_provider_ledger(
            ledger,
            self.run_id,
            expected_pids=[444],
            allowed_reservation_window=(
                TEST_NOW,
                TEST_NOW + timedelta(seconds=5),
            ),
        )
        self.assertEqual(rejected["verdict"], "FAIL")
        self.assertFalse(rejected["startup_window_verified"])

        records[-1]["timestamp_utc"] = (
            TEST_NOW + timedelta(seconds=2)
        ).isoformat()
        records.append(
            {
                "event": "refusal",
                "schema_version": 1,
                "budget": gate.PROVIDER_BUDGET,
                "run_id": self.run_id,
                "reservation_number": gate.PROVIDER_BUDGET + 1,
                "pid": 444,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=3)).isoformat(),
                "reason": "budget_exhausted",
            }
        )
        ledger.write_text(
            "".join(json.dumps(item, sort_keys=True) + "\n" for item in records),
            encoding="ascii",
        )
        repeated_attempt = gate._validate_provider_ledger(
            ledger,
            self.run_id,
            expected_pids=[444],
            allowed_reservation_window=(
                TEST_NOW,
                TEST_NOW + timedelta(seconds=5),
            ),
        )
        self.assertEqual(repeated_attempt["attempt_count"], 3)
        self.assertEqual(repeated_attempt["verdict"], "FAIL")
        self.assertFalse(repeated_attempt["startup_window_verified"])
        self.assertEqual(repeated_attempt["refusal_count"], 1)
        self.assertEqual(
            repeated_attempt["refusal_ownership_labels"], ["unknown"]
        )

        owned_refusal = gate._validate_provider_ledger(
            ledger,
            self.run_id,
            expected_pids=[444],
            owned_pids=[444],
            host_pid=444,
            allowed_reservation_window=(
                TEST_NOW,
                TEST_NOW + timedelta(seconds=5),
            ),
        )
        self.assertEqual(
            owned_refusal["refusal_ownership_labels"], ["host_process"]
        )

    def test_late_provider_refusal_downgrades_l03_pass_row(self) -> None:
        context = self.make_row_context()
        context.host = SimpleNamespace(
            owner_pid=444,
            owned_pids=[444, 445],
            listener_pids=[444],
        )
        context.provider_attempt_window = (
            TEST_NOW,
            TEST_NOW + timedelta(seconds=5),
        )
        ledger = gate._validate_provider_ledger_target(
            context.sandbox_root, context.run_id, must_not_exist=True
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        base = {
            "schema_version": 1,
            "budget": gate.PROVIDER_BUDGET,
            "run_id": context.run_id,
        }
        records = [
            {"event": "header", **base},
            {
                "event": "activated",
                **base,
                "pid": 444,
                "transport_guard": "httpx-client-single-request",
            },
            {
                "event": "reservation",
                **base,
                "reservation_number": 1,
                "pid": 444,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=2)).isoformat(),
            },
            {
                "event": "reservation",
                **base,
                "reservation_number": 2,
                "pid": 444,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=3)).isoformat(),
            },
            {
                "event": "refusal",
                **base,
                "reservation_number": gate.PROVIDER_BUDGET + 1,
                "pid": 445,
                "timestamp_utc": (TEST_NOW + timedelta(seconds=4)).isoformat(),
                "reason": "budget_exhausted",
                "hostname": "late-private-hostname-sentinel",
            },
        ]
        ledger.write_text(
            "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
            encoding="ascii",
        )

        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.context = context
        runner.companion_install_root = context.sandbox_root
        runner.rows.append(
            {
                "row_id": "L03",
                "verdict": "PASS",
                "reason": "row_passed_before_final_ledger_check",
                "observed": {"startup_task_receipt_count": 2},
            }
        )

        runner._check_provider_ledger_during_run("L03")

        self.assertEqual(runner.rows[0]["verdict"], "FAIL")
        self.assertEqual(
            runner.rows[0]["reason"], "startup_extra_provider_call_refused"
        )
        observed = runner.rows[0]["observed"]
        self.assertEqual(
            observed["failure_diagnostic"]["reason_code"],
            "startup_extra_provider_call_refused",
        )
        self.assertEqual(
            observed["provider_refusal_ownership_labels"], ["child_process"]
        )
        self.assertEqual(observed["startup_task_receipt_count"], 2)
        self.assertEqual(runner.infrastructure_failures, [])
        self.assertEqual(
            runner.semantic_failures, ["row_assertion_failed:L03"]
        )
        serialized = json.dumps(runner.rows[0], sort_keys=True)
        self.assertNotIn("444", serialized)
        self.assertNotIn("445", serialized)
        self.assertNotIn("late-private-hostname-sentinel", serialized)
        self.assertNotIn("hostname", observed)
        self.assertNotIn("pid", observed)
        self.assertTrue(serialized.isascii())

    def test_provider_ledger_activations_follow_listener_pid_sequence(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.root / gate.EVIDENCE_BASE / self.run_id / "state"
        ledger = Path(
            gate.build_host_environment(sandbox, state, self.run_id)[
                "NEQ_PROVIDER_ATTEMPT_LEDGER"
            ]
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        record_base = {
            "schema_version": 1,
            "budget": gate.PROVIDER_BUDGET,
            "run_id": self.run_id,
        }
        records = [
            {"event": "header", **record_base},
            {
                "event": "activated",
                **record_base,
                "pid": 445,
                "transport_guard": "httpx-client-single-request",
            },
            {
                "event": "activated",
                **record_base,
                "pid": 447,
                "transport_guard": "httpx-client-single-request",
            },
        ]
        ledger.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="ascii",
        )
        result = gate._validate_provider_ledger(
            ledger, self.run_id, expected_pids=[445, 447]
        )
        self.assertEqual(result["activation_count"], 2)
        with self.assertRaisesRegex(gate.GateError, "provider_ledger_invalid"):
            gate._validate_provider_ledger(
                ledger, self.run_id, expected_pids=[444, 445]
            )
        reused_pid_records = records[:2] + [dict(records[1])]
        ledger.write_text(
            "".join(
                json.dumps(record) + "\n" for record in reused_pid_records
            ),
            encoding="ascii",
        )
        reused = gate._validate_provider_ledger(
            ledger, self.run_id, expected_pids=[445, 445]
        )
        self.assertEqual(reused["activation_count"], 2)

    def test_attempt22_foreign_refusal_context_is_fail_closed(self) -> None:
        run_id = "n3-20261130-attempt22"
        ledger = self.root / "attempt22-provider-ledger.jsonl"
        ledger.write_text(
            ATTEMPT22_PROVIDER_LEDGER_FIXTURE, encoding="ascii"
        )
        refusal_window = gate._validate_provider_ledger(
            ledger,
            run_id,
            expected_pids=[50793],
            owned_pids=[50792, 50793],
            host_pid=50793,
        )
        refusal = gate._l03_provider_refusal_result(refusal_window)
        self.assertEqual(refusal_window["verdict"], "FAIL")
        self.assertEqual(refusal_window["reservation_count"], 2)
        self.assertEqual(refusal_window["refusal_count"], 2)
        self.assertEqual(refusal.verdict, "FAIL")
        self.assertEqual(
            refusal.reason, "startup_extra_provider_call_refused"
        )
        self.assertEqual(
            refusal.observed["provider_refusal_ownership_labels"],
            ["host_process", "unknown"],
        )
        refusal_row = {
            "row_id": "L03",
            "verdict": refusal.verdict,
            "reason": refusal.reason,
            "observed": refusal.observed,
        }
        serialized_row = json.dumps(
            gate.redact_live_evidence(refusal_row), sort_keys=True
        )
        for pid in ("50792", "50793", "51778"):
            self.assertNotIn(pid, serialized_row)
        self.assertNotIn("[REDACTED]", serialized_row)

        records = ATTEMPT22_PROVIDER_LEDGER_FIXTURE.splitlines()
        without_foreign_refusal = [
            record
            for record in records
            if not (
                '"event":"refusal"' in record and '"pid":51778' in record
            )
        ]
        ledger.write_text(
            "\n".join(without_foreign_refusal) + "\n", encoding="ascii"
        )
        with self.assertRaisesRegex(gate.GateError, "provider_ledger_invalid"):
            gate._validate_provider_ledger(
                ledger,
                run_id,
                expected_pids=[50793],
                owned_pids=[50792, 50793],
                host_pid=50793,
            )

        records = [
            json.loads(record)
            for record in ATTEMPT22_PROVIDER_LEDGER_FIXTURE.splitlines()
        ]
        foreign_activation_index = next(
            index
            for index, record in enumerate(records)
            if record.get("event") == "activated"
            and record.get("pid") == 51778
        )
        records.insert(
            foreign_activation_index + 1,
            {
                "budget": gate.PROVIDER_BUDGET,
                "event": "reservation",
                "pid": 51778,
                "reservation_number": gate.PROVIDER_BUDGET + 1,
                "run_id": run_id,
                "schema_version": 1,
                "timestamp_utc": "2026-11-30T07:07:11Z",
            },
        )
        ledger.write_text(
            "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
            encoding="ascii",
        )
        with self.assertRaisesRegex(gate.GateError, "provider_ledger_invalid"):
            gate._validate_provider_ledger(
                ledger,
                run_id,
                expected_pids=[50793],
                owned_pids=[50792, 50793],
                host_pid=50793,
            )

    def test_attempt22_runner_refusal_row_and_evidence_redact_identity(self) -> None:
        run_id = "n3-20261130-attempt22"
        context = self.make_row_context(run_id=run_id)
        context.sandbox_root.mkdir(parents=True, exist_ok=True)
        state_root = self.state_root_for(run_id)
        context.host = SimpleNamespace(
            owner_pid=50793,
            owned_pids=[50792, 50793],
            listener_pids=[50793],
            state_root=state_root,
            environment=gate.build_host_environment(
                context.sandbox_root, state_root, run_id
            ),
        )
        context.provider_attempt_window = (
            datetime(2026, 11, 30, 7, 0, tzinfo=timezone.utc),
            datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc),
        )
        ledger = gate._validate_provider_ledger_target(
            context.sandbox_root, run_id, must_not_exist=True
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            ATTEMPT22_PROVIDER_LEDGER_FIXTURE, encoding="ascii"
        )

        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner.arguments = SimpleNamespace(run_id=run_id)
        runner.context = context
        runner.host = context.host
        runner.companion_install_root = context.sandbox_root
        runner.rows.append(
            {
                "row_id": "L03",
                "verdict": "PASS",
                "reason": "startup_completed",
                "observed": {"startup_task_receipt_count": 2},
            }
        )

        runner._check_provider_ledger_during_run("L03")
        runner._inspect_provider_ledger()

        row = runner.rows[0]
        self.assertEqual(row["verdict"], "FAIL")
        self.assertEqual(
            row["reason"], "startup_extra_provider_call_refused"
        )
        self.assertEqual(
            row["observed"]["provider_refusal_ownership_labels"],
            ["host_process", "unknown"],
        )
        self.assertEqual(runner.infrastructure_failures, [])
        self.assertEqual(
            runner.semantic_failures, ["row_assertion_failed:L03"]
        )

        capture = self.root / "attempt22-evidence"
        capture.mkdir()
        runner.capture_dir = capture
        runner.secrets = []
        self.assertTrue(runner._copy_provider_ledger())
        self.assertTrue(
            gate._write_rows_jsonl(capture / "rows.jsonl", runner.rows, [])
        )
        self.assertTrue(
            gate._write_json_evidence(
                capture / "run.json",
                {"provider_ledger": runner.provider_ledger},
                [],
            )
        )
        self.assertTrue(
            gate._write_json_evidence(
                capture / "summary.json",
                {
                    "rows": [
                        {
                            "row_id": row.get("row_id"),
                            "verdict": row.get("verdict"),
                            "reason": row.get("reason"),
                        }
                    ],
                    "semantic_failures": runner.semantic_failures,
                },
                [],
            )
        )
        for artifact in capture.iterdir():
            serialized = artifact.read_text(encoding="ascii")
            for pid in ("50792", "50793", "51778"):
                self.assertNotIn(pid, serialized)
        copied_records = [
            json.loads(line)
            for line in (
                capture / gate.PROVIDER_LEDGER_NAME
            ).read_text(encoding="ascii").splitlines()
        ]
        self.assertEqual(copied_records[1]["pid"], "[REDACTED]")
        self.assertEqual(copied_records[2]["host"], "[REDACTED]")

    def test_provider_ledger_rejects_boolean_counts_and_symlinks(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.root / gate.EVIDENCE_BASE / self.run_id / "state"
        ledger = Path(
            gate.build_host_environment(sandbox, state, self.run_id)[
                "NEQ_PROVIDER_ATTEMPT_LEDGER"
            ]
        )
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            json.dumps({"event": "header", "schema_version": True, "budget": gate.PROVIDER_BUDGET, "run_id": self.run_id})
            + "\n"
            + json.dumps({"event": "activated", "schema_version": 1, "budget": gate.PROVIDER_BUDGET, "run_id": self.run_id, "transport_guard": "httpx-client-single-request", "pid": 444})
            + "\n",
            encoding="ascii",
        )
        with self.assertRaisesRegex(gate.GateError, "provider_ledger_preexisting"):
            gate._validate_provider_ledger_target(
                sandbox, self.run_id, must_not_exist=True
            )
        with self.assertRaisesRegex(gate.GateError, "provider_ledger_identity_mismatch"):
            gate._validate_provider_ledger(
                ledger, self.run_id, expected_pids=[444]
            )
        ledger.unlink()
        outside = self.root / "tmp" / "provider-ledger-outside.jsonl"
        outside.write_text("{}\n", encoding="ascii")
        ledger.symlink_to(outside)
        with self.assertRaises(gate.GateError):
            gate._validate_provider_ledger(
                ledger, self.run_id, expected_pids=[444]
            )

    def test_evidence_redacts_urls_credentials_cookies_and_tunnel_ids(self) -> None:
        evidence = {
            "invitation_url": "https://public-secret.invalid/invite",
            "tunnel_id": "tunnel-id-secret-sentinel",
            "credential": "credential-secret-sentinel",
            "cookie": "cookie-secret-sentinel",
            "note": "credential=inline-secret-sentinel",
            "pid": 51778,
            "listener_pids": [50792, 50793],
            "hostname": "host-secret-sentinel.invalid",
        }
        redacted = gate.redact_live_evidence(
            evidence,
            [
                "https://public-secret.invalid/invite",
                "tunnel-id-secret-sentinel",
                "credential-secret-sentinel",
                "cookie-secret-sentinel",
                "inline-secret-sentinel",
            ],
        )
        serialized = json.dumps(redacted)
        for sentinel in (
            "public-secret.invalid",
            "tunnel-id-secret-sentinel",
            "credential-secret-sentinel",
            "cookie-secret-sentinel",
            "inline-secret-sentinel",
            "51778",
            "50792",
            "50793",
            "host-secret-sentinel.invalid",
        ):
            self.assertNotIn(sentinel, serialized)

    def test_host_harness_start_readiness_stop_escalation_and_port_discipline(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess()
        server_pid = 202
        factory_calls: list[tuple[list[str], dict[str, object]]] = []
        clock = [10.0]
        readiness = [False, True]

        def process_factory(command: list[str], **kwargs: object) -> FakeProcess:
            factory_calls.append((command, kwargs))
            ports.host_pid = server_pid
            return process

        def ready() -> bool:
            return readiness.pop(0) if readiness else True

        def sleep(seconds: float) -> None:
            clock[0] += seconds

        signalled: list[int] = []

        def signal_group(pgid: int, selected_signal: int) -> None:
            signalled.append(selected_signal)
            if selected_signal == signal.SIGKILL:
                process.returncode = -signal.SIGKILL
                ports.host_pid = None

        getpgid_calls: list[int] = []

        def getpgid(pid: int) -> int:
            getpgid_calls.append(pid)
            return process.pid

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=ready,
            signal_group=signal_group,
            getpgid=getpgid,
            monotonic=lambda: clock[0],
            sleep=sleep,
            start_timeout=1,
            stop_timeout=0.3,
            poll_interval=0.1,
        )
        self.assertTrue(host.start())
        self.assertEqual(host.owner_pid, server_pid)
        self.assertEqual(host.launcher_pid, process.pid)
        self.assertEqual(host.owned_pids, [process.pid, server_pid])
        command, options = factory_calls[0]
        self.assertEqual(
            command,
            [
                str(self.root / ".venv" / "bin" / "python"),
                "-c",
                "import sys, run_web; sys.exit(run_web.main())",
            ],
        )
        self.assertEqual(options["cwd"], str(sandbox))
        self.assertTrue(options["start_new_session"])
        self.assertFalse(options["shell"])
        self.assertEqual(options["env"], host.environment)
        self.assertEqual(options["env"]["NEQ_OPEN_BROWSER"], "0")
        self.assertEqual(options["env"]["NEQ_N3_GATE_MAX_RECOVERY_ATTEMPTS"], "1")
        self.assertTrue(host.stop())
        self.assertEqual(host.owner_pid, None)
        self.assertEqual(host.launcher_pid, None)
        self.assertEqual(host.owned_pids, [process.pid, server_pid])
        self.assertEqual(getpgid_calls, [server_pid])
        self.assertEqual(signalled, [signal.SIGTERM, signal.SIGKILL])
        self.assertTrue(all(port in {8360, 8370} for port in ports.seen))
        snapshot = host.output.snapshot()
        self.assertFalse(snapshot["raw_output_retained"])
        output = json.dumps(snapshot)
        self.assertNotIn("stdout-secret-sentinel", output)
        self.assertNotIn("stderr-secret-sentinel", output)
        self.assertGreater(snapshot["processes"][0]["stdout"]["bytes_observed"], 0)

    def test_host_harness_rejects_listener_outside_launcher_process_group(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess(pid=501, term_exits=True)
        server_pid = 502

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            ports.host_pid = server_pid
            return process

        def signal_group(_pgid: int, _signal: int) -> None:
            process.returncode = 0
            ports.host_pid = None

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            getpgid=lambda _pid: 777,
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            stop_timeout=0.1,
            poll_interval=0.05,
        )
        with self.assertRaisesRegex(
            gate.GateError, "managed_host_port_ownership_failed"
        ):
            host.start()
        self.assertEqual(host.launcher_pid, None)
        self.assertEqual(host.owner_pid, None)
        self.assertEqual(host.owned_pids, [process.pid])
        self.assertIsNotNone(process.returncode)

    def test_host_harness_term_success_avoids_sigkill(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess(term_exits=True)
        server_pid = 401

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            ports.host_pid = server_pid
            return process

        def signal_group(_pgid: int, selected_signal: int) -> None:
            if selected_signal == signal.SIGTERM:
                process.returncode = 0
                ports.host_pid = None

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            getpgid=lambda pid: process.pid if pid == server_pid else -1,
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            stop_timeout=0.1,
            poll_interval=0.05,
        )
        self.assertTrue(host.start())
        self.assertTrue(host.stop())

    def test_host_harness_graceful_stop_signals_verified_server_first(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess(pid=601)
        server_pid = 602
        pid_signals: list[tuple[int, int]] = []
        group_signals: list[tuple[int, int]] = []

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            ports.host_pid = server_pid
            return process

        def signal_process(pid: int, selected_signal: int) -> None:
            pid_signals.append((pid, selected_signal))
            if pid == server_pid and selected_signal == signal.SIGTERM:
                process.returncode = 91
                ports.host_pid = None

        def signal_group(pgid: int, selected_signal: int) -> None:
            group_signals.append((pgid, selected_signal))

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            signal_process=signal_process,
            getpgid=lambda _pid: process.pid,
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            start_timeout=1,
            stop_timeout=0.3,
            poll_interval=0.1,
        )

        self.assertTrue(host.start())
        self.assertEqual(host.stop_graceful(), "graceful")
        self.assertEqual(pid_signals, [(server_pid, signal.SIGTERM)])
        self.assertEqual(group_signals, [])
        self.assertEqual(process.returncode, 91)
        self.assertIsNone(host.owner_pid)
        self.assertIsNone(host.launcher_pid)

    def test_host_harness_forced_fallback_does_not_signal_uncertain_pid(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess(pid=701)
        server_pid = 702
        pid_signals: list[tuple[int, int]] = []
        group_signals: list[tuple[int, int]] = []

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            ports.host_pid = server_pid
            return process

        def signal_group(pgid: int, selected_signal: int) -> None:
            group_signals.append((pgid, selected_signal))
            if selected_signal == signal.SIGTERM:
                process.returncode = -signal.SIGTERM
                ports.host_pid = None

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            signal_process=lambda pid, selected_signal: pid_signals.append(
                (pid, selected_signal)
            ),
            getpgid=lambda _pid: process.pid,
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            start_timeout=1,
            stop_timeout=0.1,
            poll_interval=0.05,
        )

        self.assertTrue(host.start())
        ports.host_pid = 999
        self.assertEqual(host.stop_graceful(), "forced")
        self.assertEqual(pid_signals, [])
        self.assertEqual(group_signals, [(process.pid, signal.SIGTERM)])
        self.assertNotIn((999, signal.SIGTERM), pid_signals)
        self.assertIsNone(host.owner_pid)

    def test_host_harness_restarts_owned_process_with_same_private_state_tree(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        processes = [
            FakeProcess(pid=201, term_exits=True),
            FakeProcess(pid=202, term_exits=True),
        ]
        server_pids = [301, 302]
        by_pid = {process.pid: process for process in processes}
        server_to_launcher = dict(zip(server_pids, (201, 202)))
        factory_calls = 0

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            nonlocal factory_calls
            process = processes[factory_calls]
            ports.host_pid = server_pids[factory_calls]
            factory_calls += 1
            return process

        def signal_group(pgid: int, selected_signal: int) -> None:
            if selected_signal == signal.SIGTERM:
                by_pid[pgid].returncode = 0
                ports.host_pid = None

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            getpgid=lambda pid: server_to_launcher.get(pid, -1),
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            stop_timeout=0.1,
            poll_interval=0.05,
        )
        self.assertTrue(host.start())
        self.assertTrue(host.stop())
        state_identity = (state.stat().st_dev, state.stat().st_ino)
        self.assertTrue(host.start())
        self.assertTrue(host.stop())
        self.assertEqual(host.process_generation, 2)
        self.assertEqual(host.owned_pids, [201, 301, 202, 302])
        self.assertEqual(host.listener_pids, [301, 302])
        self.assertEqual(host.owner_pid, None)
        self.assertEqual((state.stat().st_dev, state.stat().st_ino), state_identity)
        self.assertEqual(factory_calls, 2)

    def test_host_harness_refuses_replaced_private_state_tree_on_restart(self) -> None:
        sandbox = self.root / gate.CAPTURE_RELATIVE
        state = self.state_root_for(self.run_id)
        ports = FakePortInspector()
        process = FakeProcess(pid=301, term_exits=True)
        server_pid = 401

        def process_factory(_command: list[str], **_kwargs: object) -> FakeProcess:
            ports.host_pid = server_pid
            return process

        def signal_group(_pgid: int, selected_signal: int) -> None:
            if selected_signal == signal.SIGTERM:
                process.returncode = 0
                ports.host_pid = None

        host = gate.ManagedHostHarness(
            self.root,
            sandbox,
            state,
            self.run_id,
            process_factory=process_factory,
            port_inspector=ports,
            readiness_probe=lambda: True,
            signal_group=signal_group,
            getpgid=lambda pid: process.pid if pid == server_pid else -1,
            monotonic=lambda: 100.0,
            sleep=lambda _seconds: None,
            stop_timeout=0.1,
            poll_interval=0.05,
        )
        self.assertTrue(host.start())
        self.assertTrue(host.stop())
        original_root = state.rename(state.with_name("gate-state-original"))
        state.mkdir(mode=0o700)
        with self.assertRaisesRegex(gate.GateError, "gate_state_root_invalid"):
            host.start()
        self.assertTrue(original_root.is_dir())
        self.assertTrue(host.process is None)

    def test_step_timings_from_checkpoints_bounded_and_rounded(self) -> None:
        checkpoints = [("startup_precheck", 1000.0), ("startup_connect", 1000.5)]
        entries = gate._step_timings_from_checkpoints(checkpoints, 1001.25)
        self.assertEqual(
            entries,
            [
                {"step": "startup_precheck", "elapsed_seconds": 0.5},
                {"step": "startup_connect", "elapsed_seconds": 0.75},
            ],
        )

    def test_step_timings_cap_enforced(self) -> None:
        checkpoints = [("startup_precheck", float(i)) for i in range(50)]
        entries = gate._step_timings_from_checkpoints(checkpoints, 100.0)
        self.assertLessEqual(len(entries), gate.MAX_STEP_TIMING_ENTRIES)

    def test_mark_step_rejects_unknown_step_name(self) -> None:
        context = SimpleNamespace(step_checkpoints=[], monotonic=lambda: 5.0)
        gate._mark_step(context, "not-a-real-step")
        self.assertEqual(context.step_checkpoints, [])

    def test_mark_step_bounded(self) -> None:
        context = SimpleNamespace(step_checkpoints=[], monotonic=lambda: 5.0)
        for _ in range(gate.MAX_STEP_TIMING_ENTRIES + 5):
            gate._mark_step(context, "startup_precheck")
        self.assertEqual(len(context.step_checkpoints), gate.MAX_STEP_TIMING_ENTRIES)

    def test_load_sampler_records_unavailable_on_oserror(self) -> None:
        def failing_getloadavg() -> tuple[float, float, float]:
            raise OSError("unavailable")

        sampler = gate._LoadSampler(
            getloadavg=failing_getloadavg,
            monotonic=lambda: 0.0,
            row_start_monotonic=0.0,
        )
        sampler.record_sample()
        self.assertEqual(
            sampler.samples(),
            [[0.0, "unavailable", "unavailable", "unavailable"]],
        )
        self.assertIsNone(sampler.abort_samples())

    def test_load_sampler_caps_entries_at_bound(self) -> None:
        sampler = gate._LoadSampler(
            getloadavg=lambda: (1.0, 1.0, 1.0),
            monotonic=lambda: 0.0,
            row_start_monotonic=0.0,
            max_samples=3,
        )
        for _ in range(10):
            sampler.record_sample()
        self.assertEqual(len(sampler.samples()), 3)

    def test_load_sampler_does_not_abort_on_single_spike_then_calm_sample(self) -> None:
        values = iter([60.0, 5.0])

        def getloadavg() -> tuple[float, float, float]:
            return (next(values), 1.0, 1.0)

        sampler = gate._LoadSampler(
            getloadavg=getloadavg,
            monotonic=lambda: 0.0,
            row_start_monotonic=0.0,
        )
        sampler.record_sample()
        sampler.record_sample()
        self.assertIsNone(sampler.abort_samples())

    def test_load_sampler_aborts_after_two_consecutive_high_samples(self) -> None:
        values = iter([60.0, 70.0])

        def getloadavg() -> tuple[float, float, float]:
            return (next(values), 1.0, 1.0)

        sampler = gate._LoadSampler(
            getloadavg=getloadavg,
            monotonic=lambda: 0.0,
            row_start_monotonic=0.0,
        )
        sampler.record_sample()
        self.assertIsNone(sampler.abort_samples())
        sampler.record_sample()
        abort_samples = sampler.abort_samples()
        self.assertIsNotNone(abort_samples)
        self.assertEqual(len(abort_samples), 2)
        self.assertEqual(abort_samples[0][1], 60.0)
        self.assertEqual(abort_samples[1][1], 70.0)

    def test_load_abort_constants_match_contract(self) -> None:
        self.assertEqual(gate.LOAD_ABORT_ONE_MINUTE_THRESHOLD, 50.0)
        self.assertEqual(gate.LOAD_ABORT_CONSECUTIVE_SAMPLES, 2)
        self.assertEqual(gate.LOAD_SAMPLE_INTERVAL_SECONDS, 30.0)

    def test_check_environment_load_raises_blocked_when_sampler_aborted(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        values = iter([60.0, 70.0])

        def getloadavg() -> tuple[float, float, float]:
            return (next(values), 1.0, 1.0)

        sampler = gate._LoadSampler(
            getloadavg=getloadavg,
            monotonic=lambda: 0.0,
            row_start_monotonic=0.0,
        )
        sampler.record_sample()
        sampler.record_sample()
        runner._active_load_sampler = sampler
        with self.assertRaises(gate.GateError) as caught:
            runner._check_environment_load()
        self.assertEqual(caught.exception.reason, "environment_load")
        self.assertEqual(caught.exception.verdict, "BLOCKED")

    def test_check_environment_load_is_noop_without_active_sampler(self) -> None:
        runner = gate.LiveGateRunner(self.dependencies, self.arguments)
        runner._active_load_sampler = None
        runner._check_environment_load()

    def test_row_record_carries_bounded_step_timings_and_load_samples(self) -> None:
        class ObservingExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                gate._mark_step(context, "startup_precheck")
                gate._mark_step(context, "startup_connect")
                return gate._blocked("diagnostic_only_stop")

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = ObservingExecutor()
        result = gate.run_live_gate(
            self.make_dependencies(executors=registry), self.arguments
        )
        evidence = self.root / result["evidence_path"]
        row_records = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        first_row = row_records[0]
        self.assertIn("step_timings", first_row["observed"])
        self.assertIn("load_samples", first_row["observed"])
        step_timings = first_row["observed"]["step_timings"]
        self.assertLessEqual(len(step_timings), gate.MAX_STEP_TIMING_ENTRIES)
        self.assertEqual(
            [entry["step"] for entry in step_timings][:2],
            ["startup_precheck", "startup_connect"],
        )
        self.assertTrue(
            all(
                isinstance(entry.get("elapsed_seconds"), float)
                for entry in step_timings
            )
        )
        load_samples = first_row["observed"]["load_samples"]
        self.assertLessEqual(len(load_samples), gate.MAX_LOAD_SAMPLES_PER_ROW)
        run_record = json.loads(
            (evidence / "run.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            set(run_record["environment_load_summary"]),
            {"max_one_minute_load_observed", "sample_count"},
        )

    def test_environment_load_abort_blocks_row_and_fails_fast_later_rows(self) -> None:
        class SleepyExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.sleep(0.01)
                context.sleep(0.01)
                context.sleep(0.01)
                return gate.RowExecutionResult("PASS", "sleepy_pass")

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = SleepyExecutor()
        deps = dataclasses.replace(
            self.make_dependencies(executors=registry),
            getloadavg=lambda: (60.0, 1.0, 1.0),
            sleep=lambda _seconds: None,
        )
        result = gate.run_live_gate(deps, self.arguments)
        self.assertEqual(result["gate_verdict"], "BLOCKED")
        first_row = result["rows"][0]
        self.assertEqual(first_row["verdict"], "BLOCKED")
        self.assertEqual(first_row["reason"], "environment_load")
        self.assertTrue(
            all(row["reason"] == "fail-fast" for row in result["rows"][1:])
        )
        evidence = self.root / result["evidence_path"]
        row_records = [
            json.loads(line)
            for line in (evidence / "rows.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        load_samples = row_records[0]["observed"]["load_samples"]
        self.assertLessEqual(len(load_samples), gate.MAX_LOAD_SAMPLES_PER_ROW)
        self.assertGreaterEqual(len(load_samples), 2)
        self.assertTrue(all(entry[1] == 60.0 for entry in load_samples))
        self.assertTrue(self.fake_host.stopped)

    def test_environment_load_single_spike_then_calm_does_not_abort(self) -> None:
        class SleepyExecutor:
            def execute(self, context: gate.RowContext) -> gate.RowExecutionResult:
                context.sleep(0.01)
                return gate.RowExecutionResult("PASS", "sleepy_pass")

        readings = iter([(60.0, 1.0, 1.0), (5.0, 1.0, 1.0)])

        def getloadavg() -> tuple[float, float, float]:
            return next(readings, (5.0, 1.0, 1.0))

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = SleepyExecutor()
        deps = dataclasses.replace(
            self.make_dependencies(executors=registry),
            getloadavg=getloadavg,
            sleep=lambda _seconds: None,
        )
        result = gate.run_live_gate(deps, self.arguments)
        first_row = result["rows"][0]
        self.assertEqual(first_row["verdict"], "PASS")
        self.assertEqual(first_row["reason"], "sleepy_pass")

    def test_environment_load_abort_honored_by_post_row_check_without_sleeps(
        self,
    ) -> None:
        class SilentExecutor:
            def execute(self, _context: gate.RowContext) -> gate.RowExecutionResult:
                return gate.RowExecutionResult("PASS", "silent_pass")

        registry = dict(gate.ROW_EXECUTORS)
        registry["L01"] = SilentExecutor()
        deps = dataclasses.replace(
            self.make_dependencies(executors=registry),
            getloadavg=lambda: (60.0, 1.0, 1.0),
            sleep=lambda _seconds: None,
        )
        result = gate.run_live_gate(deps, self.arguments)
        first_row = result["rows"][0]
        self.assertEqual(first_row["verdict"], "BLOCKED")
        self.assertEqual(first_row["reason"], "environment_load")
        self.assertTrue(
            all(row["reason"] == "fail-fast" for row in result["rows"][1:])
        )
        self.assertTrue(self.fake_host.stopped)

    def test_host_harness_refuses_ports_without_touching_8357(self) -> None:
        ports = FakePortInspector()
        ports.busy_ports.add(gate.HOST_PORT)
        host = gate.ManagedHostHarness(
            self.root,
            self.root / gate.CAPTURE_RELATIVE,
            self.state_root_for(self.run_id),
            self.run_id,
            process_factory=lambda *_args, **_kwargs: self.fail("must not spawn"),
            port_inspector=ports,
            readiness_probe=lambda: True,
        )
        self.assertFalse(host.start())
        self.assertNotIn(8357, ports.seen)


class L03ProviderRefusalContractTests(unittest.TestCase):
    def test_refusal_has_fail_verdict_and_closed_safe_ownership_labels(self) -> None:
        refusal = gate._l03_provider_refusal_result(
            {
                "refusal_count": 1,
                "refusal_ownership_labels": [
                    "child_process",
                    "host_process",
                    "private-hostname-sentinel",
                ],
                "pid": 445,
                "hostname": "private-hostname-sentinel",
            }
        )

        self.assertEqual(refusal.verdict, "FAIL")
        self.assertEqual(
            refusal.reason, "startup_extra_provider_call_refused"
        )
        self.assertEqual(
            refusal.observed["provider_refusal_ownership_labels"],
            ["child_process", "host_process"],
        )
        serialized = json.dumps(refusal.observed, sort_keys=True)
        self.assertNotIn("445", serialized)
        self.assertNotIn("private-hostname-sentinel", serialized)
        self.assertIn(refusal.reason, gate._DIAGNOSTIC_REASON_CODES)

    def test_late_refusal_reclassifies_l03_as_semantic_fail(self) -> None:
        runner = object.__new__(gate.LiveGateRunner)
        runner.companion_install_root = Path(".")
        runner.context = SimpleNamespace(provider_attempt_window=(1, 2))
        runner.rows = [
            {
                "row_id": "L03",
                "verdict": "PASS",
                "reason": "row_passed_before_final_ledger_check",
                "observed": {"startup_task_receipt_count": 2},
            }
        ]
        runner.semantic_failures = []
        runner.infrastructure_failures = []
        ledger_status = {
            "refusal_count": 1,
            "refusal_ownership_labels": ["child_process"],
            "pid": 445,
            "hostname": "private-hostname-sentinel",
        }

        with patch.object(
            gate, "_context_provider_ledger", return_value=ledger_status
        ):
            runner._check_provider_ledger_during_run("L03")

        row = runner.rows[0]
        self.assertEqual(row["verdict"], "FAIL")
        self.assertEqual(
            row["reason"], "startup_extra_provider_call_refused"
        )
        self.assertEqual(
            row["observed"]["failure_diagnostic"]["reason_code"],
            "startup_extra_provider_call_refused",
        )
        self.assertEqual(runner.infrastructure_failures, [])
        self.assertEqual(
            runner.semantic_failures, ["row_assertion_failed:L03"]
        )
        serialized = json.dumps(row, sort_keys=True)
        self.assertNotIn("445", serialized)
        self.assertNotIn("private-hostname-sentinel", serialized)


if __name__ == "__main__":
    unittest.main()
