# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""The exact five-route R2 HTTP surface and admission dispatch."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import signal
from collections.abc import Mapping
from typing import Any

from flask import Blueprint, Flask, Response, g, request

from .actions import submit_host_action
from .canaries import seed_canonical_canaries
from .guards import (
    HOST_CONTROL_PATHS,
    CopyIdentity,
    GuardPipeline,
    GuardResult,
    is_host_control_namespace,
)
from .ledger import ControlError, RunLedger
from .snapshot import build_snapshot
from .types import HostControlServices

_ERROR_STATUS = {
    "unavailable": 404,
    "bad_request": 400,
    "too_large": 413,
    "replay": 409,
    "conflict": 409,
    "busy": 409,
    "operation_refused": 409,
    "internal": 500,
}
_UNAVAILABLE_BODY = b'{"error":"unavailable"}'
_LOGGER = logging.getLogger(__name__)


# TABLETOP MODE: This blueprint is the complete isolated R2 HTTP allowlist.
class HostControlState:
    """Process-local R2 ledger, guards, and operation state."""

    def __init__(
        self,
        services: HostControlServices,
        process_bindings: dict[str, str],
    ) -> None:
        self.services = services
        self.process_bindings = dict(process_bindings)
        self.guard = GuardPipeline(services.runtime_root, self.process_bindings)
        self.ledger = RunLedger()
        self.owned_pid = os.getpid()
        self.canary_handles: dict[str, tuple[str, ...]] = {}

    def identity_is_current(self, identity: CopyIdentity) -> bool:
        """Revalidate the run and the only PID this process can own."""
        current = self.guard.validate_copy_identity()
        return (
            current is not None
            and current == identity
            and self.owned_pid == os.getpid()
            and current.instance_id == self.process_bindings.get("instance_id")
        )

def _json_response(value: Mapping[str, Any], status: int = 200) -> Response:
    body = json.dumps(
        value,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    if len(body) > 64 * 1024:
        return _error_response("internal")
    response = Response(body, status=status, content_type="application/json")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _error_response(code: str) -> Response:
    if code not in _ERROR_STATUS:
        code = "internal"
    if code == "unavailable":
        body = _UNAVAILABLE_BODY
        status = 404
    else:
        body = json.dumps(
            {"error": code},
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
        status = _ERROR_STATUS[code]
    response = Response(body, status=status, content_type="application/json")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _ledger_call(
    state: HostControlState,
    payload: dict[str, Any],
    *,
    path: str,
    rate_key: str,
    rate_limit: int,
    run_limit: int,
    operation: Any,
) -> tuple[dict[str, Any], bool, str]:
    request_id = payload.get("requestId")
    fingerprint = state.ledger.fingerprint(request.method, path, payload)
    result = state.ledger.execute(
        request_id,
        fingerprint,
        lambda: operation(fingerprint),
        rate_key=rate_key,
        rate_limit=rate_limit,
        run_limit=run_limit,
    )
    return result.value, result.replayed, fingerprint


def register_routes(app: Flask, state: HostControlState) -> None:
    """Register only the approved D16 method/path pairs on the host app."""
    blueprint = Blueprint("n4_host_controls", __name__)

    @app.before_request
    def _guard_n4_host_control_dispatch() -> Response | None:
        path = request.path
        matched = path in HOST_CONTROL_PATHS
        if not matched and not is_host_control_namespace(path):
            return None

        identity = state.guard.validate_copy_identity()
        if identity is None:
            return _error_response("unavailable")
        if not state.guard.validate_listener(request):
            return _error_response("unavailable")
        if not state.guard.authenticate(request, identity):
            return _error_response("unavailable")

        if not matched:
            return _error_response("unavailable")
        expected_method, _expected_keys = HOST_CONTROL_PATHS[path]
        if request.method != expected_method:
            return _error_response("bad_request")
        try:
            payload = state.guard.parse_request(request, path, request.method)
        except ControlError as control_error:
            return _error_response(control_error.code)
        g.n4_host_control_context = GuardResult(identity=identity, payload=payload)
        return None

    @blueprint.route("/api/n4/host/snapshot", methods=["GET"])
    def snapshot_route() -> Response:
        context = g.n4_host_control_context
        try:
            with state.ledger.lock:
                state.ledger.admit_read("snapshot", rate_limit=60)
                snapshot = build_snapshot(
                    state.services,
                    state.ledger,
                    run_id=context.identity.run_id,
                    instance_id=context.identity.instance_id,
                )
            return _json_response(snapshot)
        except ControlError as control_error:
            return _error_response(control_error.code)
        except Exception:
            _LOGGER.error("N4 snapshot operation failed")
            return _error_response("internal")

    @blueprint.route("/api/n4/host/seed-canaries", methods=["POST"])
    def seed_canaries_route() -> Response:
        context = g.n4_host_control_context
        payload = context.payload
        path = request.path
        try:
            def seed(_fingerprint: str) -> dict[str, Any]:
                party_shape = payload["partyShape"]
                if party_shape in state.ledger.seeded_shapes:
                    raise ControlError("conflict")
                handle, markers = seed_canonical_canaries(
                    state.services,
                    party_shape,
                    context.identity.run_id,
                )
                state.ledger.seeded_shapes.add(party_shape)
                state.canary_handles[handle] = markers
                return {"kind": "canary-handle", "handle": handle}

            result, _replayed, _fingerprint = _ledger_call(
                state,
                payload,
                path=path,
                rate_key="seed",
                rate_limit=2,
                run_limit=2,
                operation=seed,
            )
            return _json_response(result)
        except ControlError as control_error:
            return _error_response(control_error.code)
        except Exception:
            _LOGGER.error("N4 canary seed operation failed")
            return _error_response("internal")

    @blueprint.route("/api/n4/host/submit-action", methods=["POST"])
    def submit_action_route() -> Response:
        context = g.n4_host_control_context
        payload = context.payload
        path = request.path
        try:
            result, replayed, _fingerprint = _ledger_call(
                state,
                payload,
                path=path,
                rate_key="submit",
                rate_limit=30,
                run_limit=120,
                operation=lambda fingerprint: submit_host_action(
                    state.services,
                    state.ledger,
                    payload["action"],
                    fingerprint,
                ),
            )
            if replayed:
                result["applied"] = False
                result["duplicate"] = True
            return _json_response(result)
        except ControlError as control_error:
            return _error_response(control_error.code)
        except Exception:
            _LOGGER.error("N4 host action operation failed")
            return _error_response("internal")

    @blueprint.route("/api/n4/host/cut-ack-next-submission", methods=["POST"])
    def cut_ack_route() -> Response:
        payload = g.n4_host_control_context.payload
        try:
            result, _replayed, _fingerprint = _ledger_call(
                state,
                payload,
                path=request.path,
                rate_key="cut",
                rate_limit=1,
                run_limit=1,
                operation=lambda _fingerprint: _arm_cut(state),
            )
            return _json_response(result)
        except ControlError as control_error:
            return _error_response(control_error.code)
        except Exception:
            _LOGGER.error("N4 acknowledgement-cut operation failed")
            return _error_response("internal")

    @blueprint.route("/api/n4/host/restart-owned-server", methods=["POST"])
    def restart_route() -> Response:
        context = g.n4_host_control_context
        payload = context.payload
        try:
            result, replayed, _fingerprint = _ledger_call(
                state,
                payload,
                path=request.path,
                rate_key="restart",
                rate_limit=1,
                run_limit=1,
                operation=lambda _fingerprint: _restart_owned_server(
                    state,
                    context.identity,
                    payload["instanceId"],
                ),
            )
            response = _json_response(result)
            if not replayed:
                response.call_on_close(
                    lambda: state.services.signal(state.owned_pid, signal.SIGTERM)
                )
            return response
        except ControlError as control_error:
            return _error_response(control_error.code)
        except Exception:
            _LOGGER.error("N4 owned-server restart operation failed")
            return _error_response("internal")

    app.register_blueprint(blueprint)


def _arm_cut(state: HostControlState) -> dict[str, Any]:
    if state.ledger.cut_requested:
        raise ControlError("conflict")
    state.ledger.cut_requested = True
    state.ledger.cut_armed = True
    return {"cut": True}


def _restart_owned_server(
    state: HostControlState,
    identity: CopyIdentity,
    requested_instance_id: str,
) -> dict[str, Any]:
    if (
        state.ledger.restart_requested
        or not state.identity_is_current(identity)
        or requested_instance_id != identity.instance_id
        or state.owned_pid != os.getpid()
    ):
        raise ControlError("conflict")
    state.ledger.restart_requested = True
    instance_digest = hashlib.sha256(
        identity.instance_id.encode("ascii")
    ).hexdigest()
    return {
        "instance_id_sha256": instance_digest,
        "running_count": 1,
        "stopped_count": 1,
        "restarted": True,
    }
