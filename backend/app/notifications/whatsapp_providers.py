"""Optional synchronous GoWA WhatsApp adapter and phone helpers (adapted from reference GOWA)."""

from dataclasses import dataclass
import logging
import re
from typing import Protocol

import httpx

from app.core.config import Settings
from app.models.notifications import NotificationDeliveryStatus

logger = logging.getLogger("opsbridge.notifications.whatsapp")

_NON_DIGIT_RE = re.compile(r"\D+")
_PHONE_VALID_RE = re.compile(r"^\d{7,15}$")


def normalize_phone(phone: str) -> str:
    """Strip formatting characters to normalized E.164 digit sequence."""
    return _NON_DIGIT_RE.sub("", (phone or "").strip())


def is_valid_phone(phone: str) -> bool:
    """Validate normalized international phone digits (7..15 digits)."""
    return bool(_PHONE_VALID_RE.match(normalize_phone(phone)))


def mask_phone(phone: str) -> str:
    """Mask phone digits for log-safe / audit-safe display."""
    digits = normalize_phone(phone)
    if len(digits) <= 4:
        return "****"
    return f"{digits[:2]}{'*' * (len(digits) - 4)}{digits[-2:]}"


@dataclass(frozen=True)
class WhatsAppDeliveryResult:
    """Sanitized outcome from a WhatsApp provider send attempt."""

    status: NotificationDeliveryStatus
    provider: str
    phone_masked: str
    provider_message_id: str | None = None
    failure_category: str | None = None


@dataclass(frozen=True)
class WhatsAppHealthResult:
    """Sanitized health/connectivity status without exposing device credentials or QR codes."""

    reachable: bool
    connected: bool
    logged_in: bool
    provider: str
    device_configured: bool
    failure_category: str | None = None


class WhatsAppProvider(Protocol):
    """Provider interface for optional WhatsApp alerting and health checks."""

    provider_name: str

    def is_configured(self) -> bool:
        """Return whether GoWA URL, auth credentials, and device ID are configured."""

    def check_device_health(self) -> WhatsAppHealthResult:
        """Query server-configured GoWA device status cleanly."""

    def send_message(self, *, phone_e164: str, message: str) -> WhatsAppDeliveryResult:
        """Dispatch an operational text message to a normalized phone number."""


class DisabledWhatsAppProvider:
    """Default no-op provider when WhatsApp integration is disabled."""

    provider_name = "disabled"

    def is_configured(self) -> bool:
        return False

    def check_device_health(self) -> WhatsAppHealthResult:
        return WhatsAppHealthResult(
            reachable=False,
            connected=False,
            logged_in=False,
            provider=self.provider_name,
            device_configured=False,
            failure_category="whatsapp_provider_disabled",
        )

    def send_message(self, *, phone_e164: str, message: str) -> WhatsAppDeliveryResult:
        return WhatsAppDeliveryResult(
            status=NotificationDeliveryStatus.DISABLED,
            provider=self.provider_name,
            phone_masked=mask_phone(phone_e164),
            failure_category="whatsapp_provider_disabled",
        )


class GowaWhatsAppProvider:
    """Synchronous httpx adapter for GoWA v9.5+ multi-device REST API (optional/experimental)."""

    provider_name = "gowa"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = (settings.gowa_base_url or "").strip().rstrip("/")
        self._username = (settings.gowa_username or "").strip() or None
        self._password = (
            settings.gowa_password.get_secret_value()
            if settings.gowa_password is not None
            else None
        )
        self._device_id = (settings.gowa_device_id or "").strip()
        self._timeout = settings.gowa_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(
            self._base_url
            and self._device_id
            and self._username
            and self._password is not None
            and self._password.strip()
        )

    def _auth(self) -> httpx.BasicAuth | None:
        if self._username and self._password is not None:
            return httpx.BasicAuth(self._username, self._password)
        return None

    def check_device_health(self) -> WhatsAppHealthResult:
        if not self.is_configured():
            return WhatsAppHealthResult(
                reachable=False,
                connected=False,
                logged_in=False,
                provider=self.provider_name,
                device_configured=False,
                failure_category="missing_gowa_configuration",
            )
        try:
            with httpx.Client(
                base_url=self._base_url,
                timeout=min(self._timeout, 10.0),
                auth=self._auth(),
                transport=self._transport,
            ) as client:
                health_res = client.get("/health")
                if health_res.status_code >= 400:
                    return WhatsAppHealthResult(
                        reachable=False,
                        connected=False,
                        logged_in=False,
                        provider=self.provider_name,
                        device_configured=True,
                        failure_category=f"gowa_health_http_{health_res.status_code}",
                    )
                status_res = client.get(f"/devices/{self._device_id}/status")
                if status_res.status_code in {401, 403}:
                    return WhatsAppHealthResult(
                        reachable=True,
                        connected=False,
                        logged_in=False,
                        provider=self.provider_name,
                        device_configured=True,
                        failure_category="gowa_auth_failed",
                    )
                if status_res.status_code >= 400:
                    return WhatsAppHealthResult(
                        reachable=True,
                        connected=False,
                        logged_in=False,
                        provider=self.provider_name,
                        device_configured=True,
                        failure_category=f"gowa_status_http_{status_res.status_code}",
                    )
                body = status_res.json() if status_res.content else {}
                results = body.get("results", body) if isinstance(body, dict) else {}
                connected = bool(
                    results.get("is_connected")
                    if isinstance(results, dict)
                    else False
                )
                logged_in = bool(
                    results.get("is_logged_in")
                    if isinstance(results, dict)
                    else False
                )
                return WhatsAppHealthResult(
                    reachable=True,
                    connected=connected,
                    logged_in=logged_in,
                    provider=self.provider_name,
                    device_configured=True,
                )
        except httpx.TimeoutException:
            return WhatsAppHealthResult(
                reachable=False,
                connected=False,
                logged_in=False,
                provider=self.provider_name,
                device_configured=True,
                failure_category="gowa_health_timeout",
            )
        except (httpx.HTTPError, ValueError):
            return WhatsAppHealthResult(
                reachable=False,
                connected=False,
                logged_in=False,
                provider=self.provider_name,
                device_configured=True,
                failure_category="gowa_transport_error",
            )

    def send_message(self, *, phone_e164: str, message: str) -> WhatsAppDeliveryResult:
        clean_phone = normalize_phone(phone_e164)
        phone_masked = mask_phone(clean_phone)
        if not is_valid_phone(clean_phone):
            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                phone_masked=phone_masked,
                failure_category="invalid_phone_number",
            )
        if not self.is_configured():
            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                phone_masked=phone_masked,
                failure_category="missing_gowa_configuration",
            )

        try:
            with httpx.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                auth=self._auth(),
                transport=self._transport,
            ) as client:
                response = client.post(
                    "/send/message",
                    headers={"X-Device-Id": self._device_id},
                    json={"phone": clean_phone, "message": message},
                )
        except httpx.TimeoutException:
            logger.warning(
                "gowa_send_timeout_ambiguous",
                extra={"phone_masked": phone_masked},
            )
            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.UNKNOWN_OUTCOME,
                provider=self.provider_name,
                phone_masked=phone_masked,
                failure_category="gowa_timeout_ambiguous",
            )
        except httpx.HTTPError:
            logger.warning(
                "gowa_send_network_error",
                extra={"phone_masked": phone_masked},
            )
            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                phone_masked=phone_masked,
                failure_category="gowa_transport_error",
            )

        if 200 <= response.status_code < 300:
            msg_id: str | None = None
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    results = parsed.get("results", parsed)
                    if isinstance(results, dict):
                        raw_id = results.get("message_id") or results.get("id")
                        if raw_id:
                            msg_id = str(raw_id)[:160]
            except ValueError:
                msg_id = None
            logger.info(
                "gowa_message_accepted",
                extra={
                    "phone_masked": phone_masked,
                    "provider_message_id": msg_id,
                },
            )
            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider=self.provider_name,
                phone_masked=phone_masked,
                provider_message_id=msg_id,
            )

        if response.status_code in {401, 403}:
            category = "gowa_auth_failed"
        elif response.status_code in {404, 412, 422}:
            category = "gowa_device_not_ready"
        else:
            category = f"gowa_http_{response.status_code}"

        logger.warning(
            "gowa_message_rejected",
            extra={
                "phone_masked": phone_masked,
                "status_code": response.status_code,
            },
        )
        return WhatsAppDeliveryResult(
            status=NotificationDeliveryStatus.FAILED,
            provider=self.provider_name,
            phone_masked=phone_masked,
            failure_category=category,
        )


def get_whatsapp_provider(settings: Settings) -> WhatsAppProvider:
    """Resolve optional server-controlled WhatsApp provider (disabled by default)."""
    if settings.whatsapp_provider == "gowa":
        return GowaWhatsAppProvider(settings)
    return DisabledWhatsAppProvider()
