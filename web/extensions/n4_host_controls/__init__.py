# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Guarded, loopback-only host controls for the N4 Capture_Arena harness."""

from __future__ import annotations

import os
import threading

from flask import Flask, Response, request

from .guards import CopyIdentity, is_host_control_namespace
from .routes import HostControlState, register_routes
from .types import HostControlServices

# TABLETOP MODE: Capture process-start controls once; requests never configure them.
# The harness opt-in and identity are captured once when the host imports this
# extension. Request data can never enable or alter them.
PROCESS_START_ENABLED = os.environ.get("NEQ_N4_R2_HOST_CONTROLS") == "1"
PROCESS_START_BINDINGS = {
    "booking_id": os.environ.get("NEQ_N4_BOOKING_ID", ""),
    "run_id": os.environ.get("NEQ_N4_RUN_ID", ""),
    "source_sha": os.environ.get("NEQ_N4_SOURCE_SHA", ""),
    "manifest_sha256": os.environ.get("NEQ_N4_MANIFEST_SHA256", ""),
    "instance_id": os.environ.get("NEQ_N4_INSTANCE_ID", ""),
}
_REGISTERED_CONTROL_STATE_LOCK = threading.RLock()
_REGISTERED_CONTROL_STATE: HostControlState | None = None
_REGISTERED_COPY_IDENTITY: CopyIdentity | None = None


def register_n4_host_controls(
    app: Flask,
    services: HostControlServices,
) -> bool:
    """Register the five R2 routes only for an opted-in, validated copy."""
    _set_registered_control_state(None, None)
    if not PROCESS_START_ENABLED:
        _install_unavailable_filter(app)
        return False

    state = HostControlState(services, dict(PROCESS_START_BINDINGS))
    identity = state.guard.validate_copy_identity()
    if identity is None:
        _install_unavailable_filter(app)
        return False

    register_routes(app, state)
    app.extensions["n4_host_controls"] = state
    _set_registered_control_state(state, identity)
    return True


# TABLETOP MODE: Only an accepted player receipt may reach this host-guarded consumer.
def consume_armed_ack_cut() -> bool:
    """Consume one armed acknowledgement cut only for the registered copy."""
    if PROCESS_START_ENABLED is not True:
        return False
    try:
        with _REGISTERED_CONTROL_STATE_LOCK:
            state = _REGISTERED_CONTROL_STATE
            identity = _REGISTERED_COPY_IDENTITY
            if state is None or identity is None:
                return False
            with state.ledger.lock:
                if not state.identity_is_current(identity):
                    return False
                if (
                    state.ledger.cut_armed is not True
                    or state.ledger.cut_requested is not True
                ):
                    return False
                state.ledger.cut_armed = False
                state.ledger.cut_requested = False
                return True
    except Exception:
        return False


def _set_registered_control_state(
    state: HostControlState | None,
    identity: CopyIdentity | None,
) -> None:
    """Publish only the latest successfully validated process-local control state."""
    global _REGISTERED_CONTROL_STATE, _REGISTERED_COPY_IDENTITY
    with _REGISTERED_CONTROL_STATE_LOCK:
        _REGISTERED_CONTROL_STATE = state
        _REGISTERED_COPY_IDENTITY = identity


def _install_unavailable_filter(app: Flask) -> None:
    """Keep disabled or invalid-copy requests uniformly unavailable without routes."""
    filter_key = "n4_host_controls_unavailable_filter"
    if app.extensions.get(filter_key):
        return

    @app.before_request
    def _refuse_unregistered_n4_host_controls() -> Response | None:
        if not is_host_control_namespace(request.path):
            return None
        response = Response(
            b'{"error":"unavailable"}',
            status=404,
            content_type="application/json",
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.extensions[filter_key] = True


__all__ = [
    "PROCESS_START_BINDINGS",
    "PROCESS_START_ENABLED",
    "consume_armed_ack_cut",
    "register_n4_host_controls",
]
