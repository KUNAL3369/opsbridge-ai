"""Notification provider interfaces, email payloads, and PII masking helpers."""

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote

from app.models.notifications import NotificationDeliveryStatus


def mask_email(email: str) -> str:
    """Return a log-safe masked email address (never exposes full local-part)."""
    cleaned = email.strip().lower()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    prefix = local[:1] if local else "*"
    return f"{prefix}***@{domain}"


def build_frontend_action_url(
    base_url: str,
    path: str,
    *,
    token: str | None = None,
) -> str:
    """Build a safe frontend action link strictly from server-configured base URL."""
    clean_base = base_url.strip().rstrip("/")
    clean_path = "/" + path.lstrip("/")
    if token is None:
        return f"{clean_base}{clean_path}"
    return f"{clean_base}{clean_path}?token={quote(token, safe='')}"


@dataclass(frozen=True)
class EmailPayload:
    """Validated outbound plain-text email payload."""

    to_email: str
    subject: str
    text_body: str
    idempotency_key: str | None = None
    reply_to: str | None = None


@dataclass(frozen=True)
class EmailDeliveryResult:
    """Sanitized outcome from an email provider attempt (no secret leakage)."""

    status: NotificationDeliveryStatus
    provider: str
    recipient_masked: str
    provider_message_id: str | None = None
    failure_category: str | None = None


class EmailProvider(Protocol):
    """Provider interface for outbound transactional and invitation emails."""

    provider_name: str

    def is_configured(self) -> bool:
        """Return whether provider credentials and sender address are configured."""

    def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
        """Attempt outbound email delivery and return sanitized provider outcome."""
