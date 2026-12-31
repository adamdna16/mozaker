"""Model selection and retry helpers for مُذاكِر."""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

logger = logging.getLogger("mozaker.models")

# Models documented as available on the Gemini API Free Tier.
# Gemini 3.6 Flash is temporary: only existing active projects retain access,
# and Google schedules its permanent shutdown for January 28, 2027.
FREE_MODELS = (
    "gemini-3.8-flash",
    "gemini-helium",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
)
MODEL = FREE_MODELS[0]
FALLBACK_MODELS = FREE_MODELS
SAME_MODEL_RETRY_DELAYS = (1, 3)
SERVICE_BUSY_MESSAGE = "الخدمة مزدحمة حاليًا، جرب بعد دقيقة"


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if hasattr(status, "value"):
        status = status.value
    try:
        status = int(status)
    except (TypeError, ValueError):
        match = re.search(r"\b(400|403|404|429|500|502|503|504)\b", str(exc))
        status = int(match.group(1)) if match else None
    message = str(exc).lower()
    return status in (400, 403, 404, 429, 500, 502, 503, 504) or any(
        marker in message
        for marker in (
            "quota", "rate limit", "resource_exhausted", "too many requests",
            "permission_denied", "model not found", "not found", "invalid model",
            "unavailable", "overloaded",
        )
    )


def _log_model_failure(model_name: str, exc: Exception) -> None:
    """Log model diagnostics while redacting the configured API key."""
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code is None:
        match = re.search(r"\b(400|403|404|429|500|502|503|504)\b", str(exc))
        code = match.group(1) if match else None
    message = str(exc)
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    logger.warning(
        "Model failed model=%s code=%s message=%s",
        model_name,
        code if code is not None else "unknown",
        message[:1000],
    )



def _status_code(exc: Exception):
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if hasattr(status, "value"):
        status = status.value
    try:
        return int(status)
    except (TypeError, ValueError):
        match = re.search(r"\b(500|503)\b", str(exc))
        return int(match.group(1)) if match else None


def _generate_with_fallback(
    generate, *, streaming: bool, deadline_seconds: float | None = None
):
    last_error = None
    all_models_failed_with_503 = True
    deadline = time.monotonic() + deadline_seconds if deadline_seconds else None

    def ensure_time_remaining() -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("AI request exceeded its overall time budget") from last_error

    for model_name in FALLBACK_MODELS:
        for attempt in range(len(SAME_MODEL_RETRY_DELAYS) + 1):
            ensure_time_remaining()
            try:
                result = generate(model_name)
                ensure_time_remaining()
                return list(result) if streaming else result
            except TimeoutError:
                raise
            except Exception as exc:
                last_error = exc
                _log_model_failure(model_name, exc)
                status = _status_code(exc)

                if status in (500, 503) and attempt < len(SAME_MODEL_RETRY_DELAYS):
                    delay = SAME_MODEL_RETRY_DELAYS[attempt]
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= delay:
                            raise TimeoutError(
                                "AI request exceeded its overall time budget"
                            ) from exc
                        delay = min(delay, remaining)
                    time.sleep(delay)
                    ensure_time_remaining()
                    continue

                all_models_failed_with_503 = (
                    all_models_failed_with_503 and status == 503
                )
                if not _is_retryable(exc):
                    raise
                break

    if all_models_failed_with_503:
        raise RuntimeError(SERVICE_BUSY_MESSAGE) from last_error
    raise RuntimeError("تعذر الوصول إلى خدمة الذكاء الاصطناعي حاليًا.") from last_error


def generate_content_with_fallback(
    client: Any, *, contents: Any, config: Any = None,
    deadline_seconds: float | None = None,
):
    """Try each model, retrying transient 500/503 errors before falling back."""
    return _generate_with_fallback(
        lambda model_name: client.models.generate_content(
            model=model_name, contents=contents, config=config
        ),
        streaming=False,
        deadline_seconds=deadline_seconds,
    )


def generate_content_stream_with_fallback(
    client: Any, *, contents: Any, config: Any = None,
    deadline_seconds: float | None = None,
):
    """Buffer a complete stream; retry before exposing partial output."""
    return _generate_with_fallback(
        lambda model_name: client.models.generate_content_stream(
            model=model_name, contents=contents, config=config
        ),
        streaming=True,
        deadline_seconds=deadline_seconds,
    )
