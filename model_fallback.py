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
# Chat alone uses the subset whose official thinking guide documents LOW.
CHAT_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
)
SAME_MODEL_RETRY_DELAYS = (1, 3)
MAX_TOTAL_MODEL_ATTEMPTS = 5


class EmptyStreamError(RuntimeError):
    """Raised when all eligible chat models finish without any visible text chunk."""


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
    generate, *, deadline_seconds: float | None = None,
    max_total_attempts: int | None = None, on_attempt=None, model_names=None,
):
    last_error = None
    all_models_failed_with_503 = True
    deadline = time.monotonic() + deadline_seconds if deadline_seconds else None
    attempt_limit = max(1, int(max_total_attempts)) if max_total_attempts else None
    total_attempts = 0

    for model_name in (model_names or FALLBACK_MODELS):
        for attempt in range(len(SAME_MODEL_RETRY_DELAYS) + 1):
            if attempt_limit is not None and total_attempts >= attempt_limit:
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("AI request exceeded its overall time budget") from last_error
            total_attempts += 1
            if on_attempt:
                on_attempt(model_name, total_attempts)
            try:
                return generate(model_name)
            except Exception as exc:
                last_error = exc
                _log_model_failure(model_name, exc)
                status = _status_code(exc)

                if status in (500, 503) and attempt < len(SAME_MODEL_RETRY_DELAYS):
                    delay = SAME_MODEL_RETRY_DELAYS[attempt]
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= delay:
                            raise TimeoutError("AI request exceeded its overall time budget") from exc
                        delay = min(delay, remaining)
                    time.sleep(delay)
                    continue

                all_models_failed_with_503 = all_models_failed_with_503 and status == 503
                is_timeout = (deadline is not None and
                              ("timeout" in type(exc).__name__.lower()
                               or "timeout" in str(exc).lower()))
                if not _is_retryable(exc) and not is_timeout:
                    raise
                break

    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("AI request exceeded its overall time budget") from last_error
    if all_models_failed_with_503:
        raise RuntimeError(SERVICE_BUSY_MESSAGE) from last_error
    raise RuntimeError("تعذر الوصول إلى خدمة الذكاء الاصطناعي حاليًا.") from last_error


def generate_content_with_fallback(
    client: Any, *, contents: Any, config: Any = None,
    deadline_seconds: float | None = None,
    max_total_attempts: int | None = None,
    on_attempt=None, model_names=None,
):
    """Try configured models, optionally enforcing a wall-clock and attempt budget."""
    return _generate_with_fallback(
        lambda model_name: client.models.generate_content(
            model=model_name, contents=contents, config=config
        ),
        deadline_seconds=deadline_seconds,
        max_total_attempts=max_total_attempts,
        on_attempt=on_attempt,
        model_names=model_names,
    )

def generate_content_stream_with_fallback(
    client: Any, *, contents: Any, config: Any = None,
    deadline_seconds: float = 155,
    max_total_attempts: int = MAX_TOTAL_MODEL_ATTEMPTS,
    on_attempt=None,
    on_first_chunk=None,
):
    """Yield provider chunks immediately; retry/fallback only before the first chunk."""
    deadline = time.monotonic() + max(0.001, float(deadline_seconds))
    attempt_limit = max(1, min(MAX_TOTAL_MODEL_ATTEMPTS, int(max_total_attempts)))
    total_attempts = 0
    last_error = None
    all_models_failed_with_503 = True

    for model_name in CHAT_MODELS:
        same_model_retries = 0
        while total_attempts < attempt_limit:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Chat model generation exceeded its overall deadline") from last_error

            total_attempts += 1
            if on_attempt:
                on_attempt(model_name, total_attempts)
            received_chunk = False
            try:
                stream = client.models.generate_content_stream(
                    model=model_name, contents=contents, config=config
                )
                for chunk in stream:
                    chunk_text = getattr(chunk, "text", None)
                    if not received_chunk:
                        if not isinstance(chunk_text, str) or not chunk_text.strip():
                            # Ignore metadata/empty fragments until there is visible text.
                            continue
                        received_chunk = True
                        if on_first_chunk:
                            on_first_chunk(model_name, total_attempts)
                    # Once visible text is exposed, an exception must reach the caller;
                    # retrying now would splice two different answers together.
                    yield chunk
                if not received_chunk:
                    raise EmptyStreamError("Model completed without a visible text chunk")
                return
            except Exception as exc:
                last_error = exc
                _log_model_failure(model_name, exc)
                if received_chunk:
                    raise
                status = _status_code(exc)
                all_models_failed_with_503 = all_models_failed_with_503 and status == 503

                if (status in (500, 503) and
                        same_model_retries < len(SAME_MODEL_RETRY_DELAYS) and
                        total_attempts < attempt_limit):
                    delay = SAME_MODEL_RETRY_DELAYS[same_model_retries]
                    same_model_retries += 1
                    remaining = deadline - time.monotonic()
                    if remaining <= delay:
                        raise TimeoutError("Chat model generation exceeded its overall deadline") from exc
                    time.sleep(delay)
                    continue

                is_timeout = ("timeout" in type(exc).__name__.lower()
                              or "timeout" in str(exc).lower())
                is_empty_stream = isinstance(exc, EmptyStreamError)
                if not _is_retryable(exc) and not is_timeout and not is_empty_stream:
                    raise
                break

        if total_attempts >= attempt_limit:
            break

    if time.monotonic() >= deadline:
        raise TimeoutError("Chat model generation exceeded its overall deadline") from last_error
    if isinstance(last_error, EmptyStreamError):
        raise last_error
    if all_models_failed_with_503:
        raise RuntimeError(SERVICE_BUSY_MESSAGE) from last_error
    raise RuntimeError("تعذر الوصول إلى خدمة الذكاء الاصطناعي حاليًا.") from last_error
