# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""One-time compatibility notice for removed runtime configuration."""

# TABLETOP MODE: This is the sole legacy runtime-config read; it never selects behavior.
import importlib
import threading

from utils.enhanced_logger import warning


_CHECK_LOCK = threading.Lock()
_CHECKED = False


def warn_if_legacy_multiplayer_mode_false() -> None:
    """Warn once when an existing config explicitly sets the retired option."""
    global _CHECKED

    with _CHECK_LOCK:
        if _CHECKED:
            return
        _CHECKED = True

        try:
            config = importlib.import_module("config")
        except ImportError:
            return

        if getattr(config, "MULTIPLAYER_MODE", None) is False:
            warning(
                "Legacy config option MULTIPLAYER_MODE=False is ignored; "
                "tabletop mode remains enabled.",
                category="startup",
            )
