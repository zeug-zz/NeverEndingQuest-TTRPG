# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""TABLETOP MODE: the one path for image generation calls."""

from types import SimpleNamespace
from typing import Any

from model_config import IMAGE_GENERATION_MODEL

_model_missing = False


class ImageModelUnavailableError(RuntimeError):
    """The configured image model does not exist for this API account."""


def sent_quality(quality: Any) -> str:
    """Return the quality that is actually sent to the image API."""
    return quality if quality in ("low", "medium", "high") else "medium"


def pin_image_client(client: Any) -> Any:
    """Wrap a client so images.generate always uses the configured model."""

    def generate(**kwargs: Any) -> Any:
        global _model_missing
        message = (
            f"Image model '{IMAGE_GENERATION_MODEL}' does not exist. "
            "Change model_config.IMAGE_GENERATION_MODEL and restart."
        )
        if _model_missing:
            raise ImageModelUnavailableError(message)
        kwargs.pop("style", None)
        kwargs["model"] = IMAGE_GENERATION_MODEL
        kwargs["quality"] = sent_quality(kwargs.get("quality"))
        try:
            return client.images.generate(**kwargs)
        except Exception as exc:
            text = str(exc).lower()
            missing = "model_not_found" in text or (
                "model" in text and "does not exist" in text
            )
            if not missing or getattr(exc, "status_code", 400) not in (400, 404):
                raise
            _model_missing = True
            raise ImageModelUnavailableError(message) from exc

    return SimpleNamespace(images=SimpleNamespace(generate=generate))
