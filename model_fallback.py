"""Model selection and retry helpers for مُذاكِر."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("mozaker.models")

# Prefer stable API-key-compatible models, with a lightweight fallback.
FREE_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
)
MODEL = FREE_MODELS[0]
FALLBACK_MODELS = FREE_MODELS


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    message = str(exc).lower()
    return status in (400, 403, 404, 429, 500, 502, 503, 504) or any(
        marker in message
        for marker in (
            "quota", "rate limit", "resource_exhausted", "too many requests",
            "permission_denied", "model not found", "not found", "invalid model",
            "unavailable", "overloaded",
        )
    )


def generate_content_with_fallback(client: Any, *, contents: Any, config: Any = None):
    """Try configured stable models for non-streaming generation."""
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
            logger.warning(
                "Model unavailable or limited; trying fallback (status=%s)",
                getattr(exc, "status_code", None) or getattr(exc, "code", None),
            )
    raise RuntimeError("تعذر الوصول إلى خدمة الذكاء الاصطناعي حاليًا.") from last_error


def generate_content_stream_with_fallback(client: Any, *, contents: Any, config: Any = None):
    """Buffer a complete stream and retry only before exposing partial output."""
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
            logger.warning(
                "Streaming model unavailable or limited; trying fallback (status=%s)",
                getattr(exc, "status_code", None) or getattr(exc, "code", None),
            )
    raise RuntimeError("تعذر الوصول إلى خدمة الذكاء الاصطناعي حاليًا.") from last_error
