"""Security middleware, input guards, rate limiting, and board-action sanitization for Mozaker."""
from __future__ import annotations

import hmac
import logging
import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("mozaker.security")

TRUST_PROXY = os.getenv("TRUST_PROXY", "false").strip().lower() in {"1", "true", "yes"}
MAX_JSON_BODY_BYTES = max(16 * 1024, int(os.getenv("MAX_JSON_BODY_BYTES", str(128 * 1024))))
MAX_UPLOAD_BODY_BYTES = max(1024 * 1024, int(os.getenv("MAX_UPLOAD_BODY_BYTES", str(10 * 1024 * 1024))))

JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")
ROOM_CODE_RE = re.compile(r"^[A-F0-9]{6}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

SAFE_BOARD_COLORS = {
    "navy": "#1d3557",
    "ink": "#1a202c",
    "blue": "#2563eb",
    "teal": "#0f766e",
    "green": "#15803d",
    "gold": "#b45309",
    "red": "#dc2626",
    "purple": "#7c3aed",
    "white": "#f8fafc",
    "yellow": "#facc15",
}

CSP_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "connect-src 'self' ws: wss:"
)


def strip_control_chars(value: str) -> str:
    return CONTROL_CHARS_RE.sub("", value)


def sanitize_plain_text(value: Any, max_len: int = 1000) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = strip_control_chars(value).strip()
    return cleaned[:max_len]


def safe_client_ip(request: Request) -> str:
    """Return client IP safely; only honor X-Forwarded-For when TRUST_PROXY is explicitly enabled."""
    if TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            # The trusted proxy appends its observed client address last.
            forwarded_ip = forwarded.split(",")[-1].strip()
            if forwarded_ip and len(forwarded_ip) <= 64:
                return forwarded_ip
    return request.client.host if request.client else "unknown"


def is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    if TRUST_PROXY and request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower() == "https":
        return True
    return False


def is_allowed_ws_origin(websocket: WebSocket, allowed_origins: list[str]) -> bool:
    """Allow same-host WebSocket connections or explicitly configured CORS origins."""
    origin = websocket.headers.get("origin")
    if not origin:
        # Non-browser clients / tests may omit Origin; room token still protects access.
        return True
    parsed_origin = urlparse(origin)
    if not parsed_origin.scheme or not parsed_origin.netloc:
        return False
    normalized_origin = f"{parsed_origin.scheme}://{parsed_origin.netloc}".rstrip("/").lower()
    host = (websocket.headers.get("host") or "").strip().lower()
    if host and parsed_origin.netloc.lower() == host:
        return True
    allowed_set = {item.rstrip("/").lower() for item in allowed_origins if item.strip()}
    return normalized_origin in allowed_set


def verify_secret_token(expected: str, provided: str | None) -> bool:
    if not expected or not isinstance(provided, str) or not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def wrap_untrusted_text(label: str, text: str, max_len: int = 4000) -> str:
    """Frame untrusted text clearly to reduce prompt-injection risk."""
    cleaned = sanitize_plain_text(text, max_len=max_len)
    if not cleaned:
        return ""
    safe_label = sanitize_plain_text(label, max_len=60).replace("<", "").replace(">", "")
    # Neutralize accidental closing tags matching our delimiter.
    cleaned = cleaned.replace("</untrusted_data>", "[/untrusted_data]")
    return f'<untrusted_data source="{safe_label}">\n{cleaned}\n</untrusted_data>'


def sanitize_board_color(value: Any, default: str = "#1d3557") -> str:
    if isinstance(value, str):
        stripped = value.strip().lower()
        if HEX_COLOR_RE.match(stripped):
            return stripped
        if stripped in SAFE_BOARD_COLORS:
            return SAFE_BOARD_COLORS[stripped]
    return default


def _clamp_unit(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if value != value:  # NaN check
        return default
    return max(0.0, min(1.0, float(value)))


def _clamp_range(value: Any, lo: float, hi: float, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if value != value:
        return default
    return max(lo, min(hi, float(value)))


def sanitize_board_action(raw: Any) -> dict[str, Any] | None:
    """Validate and normalize a whiteboard drawing command from Gemini Live or HTTP teacher."""
    if not isinstance(raw, dict):
        return None
    action_type = raw.get("type")
    if action_type == "clear":
        return {"type": "clear"}

    if action_type == "text":
        text = sanitize_plain_text(raw.get("text", ""), max_len=160)
        if not text:
            return None
        return {
            "type": "text",
            "x": _clamp_unit(raw.get("x"), 0.5),
            "y": _clamp_unit(raw.get("y"), 0.2),
            "text": text,
            "color": sanitize_board_color(raw.get("color"), "#1d3557"),
            "size": _clamp_range(raw.get("size"), 14.0, 42.0, 22.0),
        }

    if action_type == "card":
        title = sanitize_plain_text(raw.get("title", ""), max_len=80)
        body = sanitize_plain_text(raw.get("body", ""), max_len=300)
        if not title and not body:
            return None
        return {
            "type": "card",
            "x": _clamp_unit(raw.get("x"), 0.08),
            "y": _clamp_unit(raw.get("y"), 0.14),
            "w": _clamp_range(raw.get("w"), 0.18, 0.9, 0.42),
            "h": _clamp_range(raw.get("h"), 0.12, 0.8, 0.26),
            "title": title,
            "body": body,
            "color": sanitize_board_color(raw.get("color"), "#0f766e"),
        }

    if action_type in {"line", "arrow"}:
        if not all(isinstance(raw.get(k), (int, float)) and not isinstance(raw.get(k), bool) for k in ("x1", "y1", "x2", "y2")):
            return None
        cleaned: dict[str, Any] = {
            "type": action_type,
            "x1": _clamp_unit(raw.get("x1")),
            "y1": _clamp_unit(raw.get("y1")),
            "x2": _clamp_unit(raw.get("x2")),
            "y2": _clamp_unit(raw.get("y2")),
            "color": sanitize_board_color(raw.get("color"), "#2563eb"),
            "width": _clamp_range(raw.get("width"), 1.0, 10.0, 3.0),
        }
        if action_type == "arrow":
            label = sanitize_plain_text(raw.get("label", ""), max_len=60)
            if label:
                cleaned["label"] = label
        return cleaned

    if action_type == "circle":
        if not all(isinstance(raw.get(k), (int, float)) and not isinstance(raw.get(k), bool) for k in ("x", "y", "r")):
            return None
        cleaned = {
            "type": "circle",
            "x": _clamp_unit(raw.get("x")),
            "y": _clamp_unit(raw.get("y")),
            "r": _clamp_range(raw.get("r"), 0.01, 0.45, 0.08),
            "color": sanitize_board_color(raw.get("color"), "#7c3aed"),
            "width": _clamp_range(raw.get("width"), 1.0, 10.0, 3.0),
        }
        label = sanitize_plain_text(raw.get("label", ""), max_len=60)
        if label:
            cleaned["label"] = label
        return cleaned

    if action_type == "rect":
        if not all(isinstance(raw.get(k), (int, float)) and not isinstance(raw.get(k), bool) for k in ("x", "y", "w", "h")):
            return None
        cleaned = {
            "type": "rect",
            "x": _clamp_unit(raw.get("x")),
            "y": _clamp_unit(raw.get("y")),
            "w": _clamp_range(raw.get("w"), 0.02, 0.96, 0.25),
            "h": _clamp_range(raw.get("h"), 0.02, 0.96, 0.16),
            "color": sanitize_board_color(raw.get("color"), "#0f766e"),
            "width": _clamp_range(raw.get("width"), 1.0, 10.0, 3.0),
        }
        label = sanitize_plain_text(raw.get("label", ""), max_len=60)
        if label:
            cleaned["label"] = label
        return cleaned

    return None


class SlidingWindowLimiter:
    """Thread-safe, memory-bounded sliding-window rate limiter."""

    def __init__(self, max_keys: int = 10000) -> None:
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def check(self, bucket: str, identity: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        key = (bucket, identity)
        with self._lock:
            events = self._events[key]
            while events and now - events[0] >= window_seconds:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, int(window_seconds - (now - events[0])))
                return False, retry_after
            events.append(now)

            if len(self._events) > self._max_keys:
                for old_key in list(self._events.keys()):
                    old_events = self._events[old_key]
                    while old_events and now - old_events[0] >= window_seconds:
                        old_events.popleft()
                    if not old_events:
                        self._events.pop(old_key, None)
        return True, 0

    def enforce(self, bucket: str, identity: str, limit: int, window_seconds: int, detail: str) -> None:
        allowed, retry_after = self.check(bucket, identity, limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=detail,
                headers={"Retry-After": str(retry_after)},
            )


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a safe correlation ID header to every response."""

    _VALID_RE = re.compile(r"^[a-zA-Z0-9._-]{8,64}$")

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if self._VALID_RE.match(incoming) else uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply strict security headers across API responses and static assets."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=(), payment=(), usb=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CSP_POLICY
        if is_https_request(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        path = request.url.path
        if path.endswith((".html", ".js", ".css")) or path == "/":
            response.headers.setdefault("Cache-Control", "no-cache")
        return response


class RequestSizeLimitMiddleware:
    """Pure ASGI request-size guard that preserves the server's original receive channel."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        max_bytes = MAX_UPLOAD_BODY_BYTES if scope.get("path") == "/ocr" else MAX_JSON_BODY_BYTES
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                length_val = int(content_length)
            except (TypeError, ValueError):
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "قيمة Content-Length غير صالحة."},
                )
                await response(scope, receive, send)
                return
            if length_val < 0 or length_val > max_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "حجم الطلب أكبر من المسموح به."},
                )
                await response(scope, receive, send)
                return

        # Buffer and cap the actual body, including chunked requests without
        # Content-Length. Replay it once, then delegate to the original receive
        # callable so StreamingResponse can still observe real disconnects.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > max_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "حجم الطلب أكبر من المسموح به."},
                )
                await response(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        cached_body = bytes(body)
        replay_pending = True

        async def replay_receive():
            nonlocal replay_pending
            if replay_pending:
                replay_pending = False
                return {"type": "http.request", "body": cached_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)
