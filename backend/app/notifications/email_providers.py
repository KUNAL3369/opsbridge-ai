"""Email delivery providers: Disabled (default), Python stdlib SMTP, and Resend HTTP."""

from email.message import EmailMessage
from email.utils import formataddr
import logging
import smtplib
import socket
import ssl

import httpx

from app.core.config import Settings
from app.models.notifications import NotificationDeliveryStatus
from app.notifications.interfaces import (
    EmailDeliveryResult,
    EmailPayload,
    EmailProvider,
    mask_email,
)

logger = logging.getLogger("opsbridge.notifications.email")


class DisabledEmailProvider:
    """Default no-op email provider when external email is not enabled."""

    provider_name = "disabled"

    def is_configured(self) -> bool:
        return False

    def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
        recipient_masked = mask_email(payload.to_email)
        logger.info(
            "email_delivery_disabled",
            extra={
                "provider": self.provider_name,
                "recipient_masked": recipient_masked,
            },
        )
        return EmailDeliveryResult(
            status=NotificationDeliveryStatus.DISABLED,
            provider=self.provider_name,
            recipient_masked=recipient_masked,
            failure_category="email_provider_disabled",
        )


class SmtpEmailProvider:
    """Python stdlib SMTP provider supporting STARTTLS/SSL with TLS verification and timeouts."""

    provider_name = "smtp"

    def __init__(self, settings: Settings) -> None:
        self._host = (settings.smtp_host or "").strip()
        self._port = settings.smtp_port
        self._security = settings.smtp_security
        self._username = (settings.smtp_username or "").strip() or None
        self._password = (
            settings.smtp_password.get_secret_value()
            if settings.smtp_password is not None
            else None
        )
        self._from_address = (settings.email_from_address or "").strip()
        self._from_name = (settings.email_from_name or "OpsBridge AI").strip()
        self._timeout = settings.email_timeout_seconds

    def is_configured(self) -> bool:
        if not self._host or not self._from_address:
            return False
        if self._username and not self._password:
            return False
        return True

    def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
        recipient_masked = mask_email(payload.to_email)
        if not self.is_configured():
            logger.warning(
                "smtp_provider_missing_configuration",
                extra={"recipient_masked": recipient_masked},
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="missing_credentials_or_config",
            )

        msg = EmailMessage()
        msg["Subject"] = payload.subject
        msg["From"] = formataddr((self._from_name, self._from_address))
        msg["To"] = payload.to_email
        if payload.reply_to:
            msg["Reply-To"] = payload.reply_to
        msg.set_content(payload.text_body, subtype="plain", charset="utf-8")

        tls_context = ssl.create_default_context()
        send_dispatched = False
        server: smtplib.SMTP | None = None
        try:
            if self._security == "ssl":
                server = smtplib.SMTP_SSL(
                    self._host,
                    self._port,
                    timeout=self._timeout,
                    context=tls_context,
                )
                server.ehlo()
            else:
                server = smtplib.SMTP(
                    self._host,
                    self._port,
                    timeout=self._timeout,
                )
                server.ehlo()
                server.starttls(context=tls_context)
                server.ehlo()

            if self._username and self._password is not None:
                server.login(self._username, self._password)

            send_dispatched = True
            refused = server.send_message(msg)
            if refused:
                return EmailDeliveryResult(
                    status=NotificationDeliveryStatus.FAILED,
                    provider=self.provider_name,
                    recipient_masked=recipient_masked,
                    failure_category="smtp_recipient_refused",
                )
            msg_id = str(msg.get("Message-ID") or "").strip() or None
            logger.info(
                "smtp_email_accepted",
                extra={
                    "provider": self.provider_name,
                    "recipient_masked": recipient_masked,
                    "provider_message_id": msg_id,
                },
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                provider_message_id=msg_id,
            )
        except smtplib.SMTPAuthenticationError:
            logger.warning(
                "smtp_authentication_failed",
                extra={"recipient_masked": recipient_masked},
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="smtp_auth_failed",
            )
        except (TimeoutError, socket.timeout, smtplib.SMTPServerDisconnected):
            if send_dispatched:
                logger.warning(
                    "smtp_send_ambiguous_timeout",
                    extra={"recipient_masked": recipient_masked},
                )
                return EmailDeliveryResult(
                    status=NotificationDeliveryStatus.UNKNOWN_OUTCOME,
                    provider=self.provider_name,
                    recipient_masked=recipient_masked,
                    failure_category="smtp_timeout_ambiguous",
                )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="smtp_connect_timeout",
            )
        except (smtplib.SMTPException, ssl.SSLError, OSError) as exc:
            category = (
                "smtp_tls_error"
                if isinstance(exc, ssl.SSLError)
                else "smtp_transport_error"
            )
            logger.warning(
                "smtp_delivery_failed",
                extra={
                    "recipient_masked": recipient_masked,
                    "failure_category": category,
                },
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category=category,
            )
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass


class ResendEmailProvider:
    """Transactional HTTP email adapter (Resend) using sync httpx and idempotency keys."""

    provider_name = "resend"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = (
            settings.email_api_key.get_secret_value()
            if settings.email_api_key is not None
            else None
        )
        self._from_address = (settings.email_from_address or "").strip()
        self._from_name = (settings.email_from_name or "OpsBridge AI").strip()
        self._base_url = settings.resend_api_base_url.strip().rstrip("/")
        self._timeout = settings.email_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._api_key and self._from_address and self._base_url)

    def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
        recipient_masked = mask_email(payload.to_email)
        if not self.is_configured():
            logger.warning(
                "resend_provider_missing_configuration",
                extra={"recipient_masked": recipient_masked},
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="missing_credentials_or_config",
            )

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if payload.idempotency_key:
            headers["Idempotency-Key"] = payload.idempotency_key

        body: dict[str, object] = {
            "from": f"{self._from_name} <{self._from_address}>",
            "to": [payload.to_email],
            "subject": payload.subject,
            "text": payload.text_body,
        }
        if payload.reply_to:
            body["reply_to"] = payload.reply_to

        try:
            with httpx.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                verify=True,
                transport=self._transport,
            ) as client:
                response = client.post("/emails", headers=headers, json=body)
        except httpx.TimeoutException:
            logger.warning(
                "resend_timeout_ambiguous",
                extra={"recipient_masked": recipient_masked},
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.UNKNOWN_OUTCOME,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="http_timeout_ambiguous",
            )
        except httpx.HTTPError:
            logger.warning(
                "resend_network_error",
                extra={"recipient_masked": recipient_masked},
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.FAILED,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                failure_category="http_transport_error",
            )

        if 200 <= response.status_code < 300:
            provider_msg_id: str | None = None
            try:
                parsed = response.json()
                if isinstance(parsed, dict) and parsed.get("id"):
                    provider_msg_id = str(parsed["id"])[:160]
            except ValueError:
                provider_msg_id = None
            logger.info(
                "resend_email_accepted",
                extra={
                    "provider": self.provider_name,
                    "recipient_masked": recipient_masked,
                    "provider_message_id": provider_msg_id,
                },
            )
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider=self.provider_name,
                recipient_masked=recipient_masked,
                provider_message_id=provider_msg_id,
            )

        logger.warning(
            "resend_rejected_request",
            extra={
                "recipient_masked": recipient_masked,
                "status_code": response.status_code,
            },
        )
        return EmailDeliveryResult(
            status=NotificationDeliveryStatus.FAILED,
            provider=self.provider_name,
            recipient_masked=recipient_masked,
            failure_category=f"http_{response.status_code}",
        )


def get_email_provider(settings: Settings) -> EmailProvider:
    """Resolve the configured server-controlled email provider."""
    if settings.email_provider == "smtp":
        return SmtpEmailProvider(settings)
    if settings.email_provider == "resend":
        return ResendEmailProvider(settings)
    return DisabledEmailProvider()
