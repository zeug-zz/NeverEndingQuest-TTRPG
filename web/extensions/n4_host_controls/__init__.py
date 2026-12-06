# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Guarded, loopback-only host controls for the N4 Capture_Arena harness."""

from __future__ import annotations

import os
from typing import Any

from flask import Flask, Response, request

from .guards import is_host_control_namespace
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


def register_n4_host_controls(
    app: Flask,
    services: HostControlServices,
) -> bool:
    """Register the five R2 routes only for an opted-in, validated copy."""
    if not PROCESS_START_ENABLED:
        _install_unavailable_filter(app)
        return False

    state = HostControlState(services, dict(PROCESS_START_BINDINGS))
    if state.guard.validate_copy_identity() is None:
        _install_unavailable_filter(app)
        return False

    register_routes(app, state)
    app.extensions["n4_host_controls"] = state
    return True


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
    "register_n4_host_controls",
]
