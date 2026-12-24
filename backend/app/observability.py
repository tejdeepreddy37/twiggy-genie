"""Request correlation IDs and secret-safe structured logging helpers."""

from __future__ import annotations

import contextvars
import json
import logging
import re
from typing import Any

_REQUEST_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar(
    "twiggy_request_id",
    default="-",
)

_LOGGER = logging.getLogger("twiggy_genie.observability")

_SAFE_METRIC_KEYS = frozenset({"input_tokens", "output_tokens"})
_SENSITIVE_KEY_TOKENS = (
    "authorization",
    "token",
    "password",
    "secret",
    "api_key",
    "apikey",
    "confirmation",
    "cookie",
    "credential",
    "message",
    "prompt",
    "content",
    "email",
    "address",
)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def sanitize_request_id(raw: str | None) -> str | None:
    """Accept caller X-Request-ID only when bounded and safe against log injection."""
    if not raw:
        return None
    stripped = raw.strip()
    if _SAFE_REQUEST_ID_RE.fullmatch(stripped):
        return stripped
    return None


def set_request_id(request_id: str) -> contextvars.Token[str]:
    """Bind a correlation request ID for the current execution context."""
    return _REQUEST_ID_CTX.set(request_id)


def reset_request_id(token: contextvars.Token[str]) -> None:
    """Restore the previous correlation request ID."""
    _REQUEST_ID_CTX.reset(token)


def get_request_id() -> str:
    """Return the active correlation request ID (or '-' outside a request)."""
    return _REQUEST_ID_CTX.get()


def redact_sensitive_mapping(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a shallowly/deeply sanitized copy safe for structured logs."""
    redacted: dict[str, Any] = {}
    for key, value in payload.items():
        lowered = key.lower()
        if lowered not in _SAFE_METRIC_KEYS and any(
            token in lowered for token in _SENSITIVE_KEY_TOKENS
        ):
            redacted[key] = "[REDACTED]"
        elif isinstance(value, dict):
            redacted[key] = redact_sensitive_mapping(value)
        elif isinstance(value, list):
            redacted[key] = f"[list len={len(value)}]"
        else:
            redacted[key] = value
    return redacted


def log_transport_event(
    *,
    transport: str,
    status: str,
    latency_ms: float,
    method: str | None = None,
    path: str | None = None,
    tool_name: str | None = None,
    status_code: int | None = None,
    error_code: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Emit one structured JSON log line without secrets, tokens, or message bodies."""
    record: dict[str, Any] = {
        "event": "transport_request",
        "request_id": get_request_id(),
        "transport": transport,
        "status": status,
        "latency_ms": round(latency_ms, 2),
    }
    if method is not None:
        record["method"] = method
    if path is not None:
        record["path"] = path
    if tool_name is not None:
        record["tool_name"] = tool_name
    if status_code is not None:
        record["status_code"] = status_code
    if error_code is not None:
        record["error_code"] = error_code
    if extra:
        record["extra"] = redact_sensitive_mapping(extra)

    _LOGGER.info(json.dumps(record, sort_keys=True))
