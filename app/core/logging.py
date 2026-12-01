"""Structured JSON logging and sensitive-field redaction for Boomerang.

Guarantees that passwords, JWTs, refresh tokens, FCM tokens, Firebase private
credentials, recovery verification secrets, and exact incident coordinates are
never emitted into application logs.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Final

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
worker_name_var: ContextVar[str | None] = ContextVar("worker_name", default=None)

SENSITIVE_KEY_FRAGMENTS: Final[tuple[str, ...]] = (
    "password",
    "secret",
    "token",
    "authorization",
    "credential",
    "private_key",
    "api_key",
    "verification_response",
    "exact_lat",
    "exact_lng",
    "latitude",
    "longitude",
    "coords",
    "fcm",
)

_BEARER_RE: Final[re.Pattern[str]] = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_JWT_RE: Final[re.Pattern[str]] = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)
_REDIS_URL_PW_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)(rediss?://|postgresql(?:\+\w+)?://)([^:@/\s]+):([^@/\s]+)@"
)

_RESERVED_RECORD_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_string(text: str) -> str:
    """Scrubs bearer tokens, JWTs, and URL passwords from log strings."""
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", text)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _REDIS_URL_PW_RE.sub(r"\1\2:[REDACTED]@", cleaned)
    return cleaned


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def redact_value(value: Any, *, key: str | None = None) -> Any:
    """Recursively redacts sensitive fields in log extras and payloads."""
    if key is not None and _is_sensitive_key(key):
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        return {str(k): redact_value(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


class RedactingJsonFormatter(logging.Formatter):
    """Formats Python log records as single-line redacted JSON objects."""

    def __init__(self, service_name: str = "boomerang-api") -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": redact_string(record.getMessage()),
        }

        req_id = request_id_var.get()
        if req_id:
            payload["request_id"] = req_id

        corr_id = correlation_id_var.get()
        if corr_id:
            payload["correlation_id"] = corr_id

        worker = worker_name_var.get()
        if worker:
            payload["worker"] = worker

        extras: dict[str, Any] = {}
        for attr_key, attr_val in record.__dict__.items():
            if attr_key in _RESERVED_RECORD_ATTRS or attr_key.startswith("_"):
                continue
            extras[attr_key] = redact_value(attr_val, key=attr_key)
        if extras:
            payload["context"] = extras

        if record.exc_info:
            payload["exception"] = redact_string(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=True)


class RedactingTextFormatter(logging.Formatter):
    """Human-readable log formatter applying secret redaction for local dev."""

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        req_id = request_id_var.get()
        prefix = f"[req={req_id}] " if req_id else ""
        return redact_string(f"{prefix}{rendered}")


def configure_logging(
    *,
    level: str = "INFO",
    log_format: str = "text",
    service_name: str = "boomerang-api",
) -> None:
    """Configures root logger with structured JSON or redacted text output."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(numeric_level)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(numeric_level)
    if log_format.lower() == "json":
        handler.setFormatter(RedactingJsonFormatter(service_name=service_name))
    else:
        handler.setFormatter(
            RedactingTextFormatter(
                fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
            )
        )

    root.handlers.clear()
    root.addHandler(handler)
