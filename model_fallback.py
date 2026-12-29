"""Free-tier-only model selection and retry helpers for مُذاكِر."""
from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("mozaker.models")

# Keep this allowlist explicit: an environment variable must never silently select a
# paid model. Google currently lists Standard input/output as free for these models.
FREE_MODELS = (
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
)
MODEL = FREE_MODELS[0]  # Fixed to the strongest model in the current free Standard tier.

FALLBACK_MODELS = tuple(dict.fromkeys((MODEL, *FREE_MODELS)))


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    message = str(exc).lower()
    return status in (403, 404, 429, 500, 502, 503, 504) or any(
        marker in message
        for marker in (
            "quota", "rate limit", "resource_exhausted", "too many requests",
            "permission_denied", "model not found", "unavailable", "overloaded",
        )
    )


def generate_content_with_fallback(client: Any, *, contents: Any, config: Any = None):
    """Try only allowlisted free-tier models for non-streaming generation."""
    last_error = None
    for model_name in FALLBACK_MODELS:
        try:
            return client.models.generate_content(
                model=model_name, contents=contents, config=config
            )
        except Exception as exc:
            last_error = exc
            if not _is_retryable(exc):
                raise
            logger.warning("Free model unavailable or limited; trying next fallback (status=%s)",
                           getattr(exc, "status_code", None) or getattr(exc, "code", None))
    raise RuntimeError("تعذر الوصول إلى نماذج المساعد المجانية حاليًا.") from last_error


def generate_content_stream_with_fallback(client: Any, *, contents: Any, config: Any = None):
    """Buffer a complete stream and retry only before exposing any partial answer."""
    last_error = None
    for model_name in FALLBACK_MODELS:
        try:
            stream = client.models.generate_content_stream(
                model=model_name, contents=contents, config=config
            )
            return list(stream)
        except Exception as exc:
            last_error = exc
            if not _is_retryable(exc):
                raise
            logger.warning("Free streaming model unavailable or limited; trying next fallback (status=%s)",
                           getattr(exc, "status_code", None) or getattr(exc, "code", None))
    raise RuntimeError("تعذر الوصول إلى نماذج المساعد المجانية حاليًا.") from last_error
