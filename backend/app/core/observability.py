"""Structured JSON logging, secret redaction, and correlation-ID propagation (OPS-009E)."""

from contextvars import ContextVar
from datetime import UTC, datetime
import json
import logging
import re
from typing import Any
import uuid

_correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_workspace_id_ctx: ContextVar[str | None] = ContextVar("workspace_id", default=None)
_actor_user_id_ctx: ContextVar[str | None] = ContextVar("actor_user_id", default=None)

_STANDARD_LOG_ATTRS = frozenset(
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

_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|cookie|set-cookie|csrf|session)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b"), "[REDACTED_API_KEY]"),
    (
        re.compile(
            r"((?:password|secret|api_key|token|cookie|x-csrf-token)\s*[=:]\s*)([^\s,;\"']+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(opsbridge_(?:session|csrf)=)([^;\s]+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"([?&](?:token|otp|code)=)([^&\s\"']+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
)


def set_request_context(
    *,
    correlation_id: str | None = None,
    workspace_id: str | None = None,
    actor_user_id: str | None = None,
) -> tuple[Any, Any, Any]:
    """Bind correlation/tenant/user IDs into ContextVars and return reset tokens."""
    t_corr = _correlation_id_ctx.set(correlation_id)
    t_ws = _workspace_id_ctx.set(workspace_id)
    t_user = _actor_user_id_ctx.set(actor_user_id)
    return t_corr, t_ws, t_user


def reset_request_context(tokens: tuple[Any, Any, Any]) -> None:
    """Restore previous ContextVar state after an HTTP request completes."""
    t_corr, t_ws, t_user = tokens
    _correlation_id_ctx.reset(t_corr)
    _workspace_id_ctx.reset(t_ws)
    _actor_user_id_ctx.reset(t_user)


def bind_actor_context(*, workspace_id: uuid.UUID, actor_user_id: uuid.UUID) -> None:
    """Attach verified tenant/user IDs for downstream structured logs in the current turn."""
    _workspace_id_ctx.set(str(workspace_id))
    _actor_user_id_ctx.set(str(actor_user_id))


def get_current_correlation_id() -> str | None:
    """Return active correlation ID string from ContextVar, if bound."""
    return _correlation_id_ctx.get()


def get_current_correlation_uuid() -> uuid.UUID:
    """Return active correlation ID as UUID, or generate a new UUIDv4 if unbound."""
    raw = _correlation_id_ctx.get()
    if raw:
        try:
            return uuid.UUID(raw)
        except ValueError:
            pass
    return uuid.uuid4()


def redact_sensitive_text(value: str) -> str:
    """Mask secret tokens, API keys, cookies, and passwords in log strings."""
    cleaned = value
    for pattern, replacement in _SENSITIVE_TEXT_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def redact_sensitive_data(value: Any) -> Any:
    """Recursively mask sensitive keys/values inside structured log metadata."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_sensitive_data(v)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


class JsonLogFormatter(logging.Formatter):
    """Structured single-line JSON log formatter with automatic secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }
        corr_id = getattr(record, "correlation_id", None) or _correlation_id_ctx.get()
        ws_id = getattr(record, "workspace_id", None) or _workspace_id_ctx.get()
        user_id = getattr(record, "actor_user_id", None) or _actor_user_id_ctx.get()
        if corr_id:
            payload["correlation_id"] = str(corr_id)
        if ws_id:
            payload["workspace_id"] = str(ws_id)
        if user_id:
            payload["actor_user_id"] = str(user_id)

        for key, val in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key in payload or key.startswith("_"):
                continue
            if _SENSITIVE_KEY_RE.search(key):
                payload[key] = "[REDACTED]"
            else:
                payload[key] = redact_sensitive_data(val)

        if record.exc_info:
            payload["exception"] = redact_sensitive_text(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, default=str, ensure_ascii=True)


def configure_logging(*, level: str = "INFO", json_format: bool = True) -> None:
    """Configure root logger deterministically with redacted JSON or readable formatting."""
    root = logging.getLogger()
    numeric_level = getattr(logging, level.strip().upper(), logging.INFO)
    root.setLevel(numeric_level)

    formatter: logging.Formatter = (
        JsonLogFormatter()
        if json_format
        else logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s"
        )
    )
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            handler.setFormatter(formatter)
