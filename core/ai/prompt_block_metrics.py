# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Fail-open, debug-only measurements for model-bound narrator messages.

Keep the original per-message measurements and allow callers to partition
those same bytes into named blocks without adding metadata to messages.
Counts cover UTF-8 content bytes, not JSON envelope or transport overhead.
"""

import json
from collections.abc import Callable
from typing import Any, Dict, Optional


_CATEGORY = "narrator_prompt_metrics"
_ROLES = frozenset({"system", "developer", "user", "assistant", "tool"})


def _metrics_enabled() -> bool:
    """Return True only for an explicitly enabled metrics category."""
    try:
        import debug_config

        categories = debug_config.DEBUG_CATEGORIES
        return isinstance(categories, dict) and categories.get(_CATEGORY) is True
    except Exception:
        return False


def _emit_metrics(payload: Dict[str, Any]) -> None:
    """Emit metadata only; logging failures must not affect narration."""
    try:
        from utils.enhanced_logger import debug

        message = "NARRATOR_PROMPT_METRICS " + json.dumps(
            payload, sort_keys=True, separators=(",", ":")
        )
        debug(message, category=_CATEGORY)
    except Exception:
        # TABLETOP MODE: Prompt diagnostics are optional and fail open.
        pass


def log_narrator_prompt_bytes(
    messages: Any,
    *,
    named_blocks: Optional[Callable[[list[int]], list[tuple[str, int]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Log and return UTF-8 content-byte counts for final message blocks."""
    if not _metrics_enabled():
        return None

    try:
        if not isinstance(messages, (list, tuple)):
            return None

        blocks = []
        total_content_utf8_bytes = 0
        for index, message in enumerate(messages):
            if not isinstance(message, dict):
                return None
            content = message.get("content")
            if not isinstance(content, str):
                return None

            content_utf8_bytes = len(content.encode("utf-8"))
            total_content_utf8_bytes += content_utf8_bytes
            role = message.get("role")
            safe_role = role if role in _ROLES else "other"
            blocks.append(
                {
                    "index": index,
                    "role": safe_role,
                    "content_utf8_bytes": content_utf8_bytes,
                }
            )

        snapshot = {
            "blocks": blocks,
            "total_content_utf8_bytes": total_content_utf8_bytes,
        }
        if named_blocks is not None:
            try:
                counts = named_blocks([block["content_utf8_bytes"] for block in blocks])
                if sum(count for _, count in counts) == total_content_utf8_bytes:
                    snapshot["named_blocks"] = [
                        {"name": name, "content_utf8_bytes": count}
                        for name, count in counts
                    ]
            except Exception:
                # TABLETOP MODE: Preserve baseline byte and receipt metrics if
                # the optional named partition cannot be measured.
                pass
        _emit_metrics(
            {
                "event": "narrator_prompt_bytes",
                **snapshot,
            }
        )
        return snapshot
    except Exception:
        return None


def log_narrator_prompt_usage(
    snapshot: Optional[Dict[str, Any]], receipt: Any
) -> None:
    """Log available provider-reported prompt and cached-token counts."""
    if not _metrics_enabled() or not isinstance(snapshot, dict):
        return

    try:
        def token_count(value: Any) -> Optional[int]:
            if type(value) is int and value >= 0:
                return value
            return None

        _emit_metrics(
            {
                "event": "narrator_prompt_usage",
                "total_content_utf8_bytes": snapshot.get(
                    "total_content_utf8_bytes"
                ),
                "prompt_tokens": token_count(
                    getattr(receipt, "prompt_tokens", None)
                ),
                "cached_tokens": token_count(
                    getattr(receipt, "cached_tokens", None)
                ),
                "attempt_number": token_count(
                    getattr(receipt, "attempt_number", None)
                ),
            }
        )
    except Exception:
        return
