from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.notifications import NotificationDeliveryStatus
from app.notifications.email_providers import get_email_provider
from app.notifications.interfaces import EmailPayload, mask_email
from app.notifications.whatsapp_providers import (
    get_whatsapp_provider,
    is_valid_phone,
    mask_phone,
    normalize_phone,
)

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_RESOURCE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
_FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "credential",
        "credentials",
        "private_key",
        "access_token",
        "refresh_token",
    }
)


@dataclass(frozen=True)
class ExecutionContext:
    """Immutable read-only context passed from the execution service to handlers."""

    workspace_id: uuid.UUID
    execution_id: uuid.UUID
    request_id: uuid.UUID
    workflow_run_id: uuid.UUID | None
    approval_id: uuid.UUID | None
    correlation_id: uuid.UUID
    tool_name: str
    tool_version: str
    settings: Any | None = None


class AmbiguousExternalOutcomeError(Exception):
    """Raised when an external write times out after possible provider acceptance."""

    def __init__(self, *, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail


class ExternalToolDeliveryError(Exception):
    """Raised when a configured external provider cleanly rejects/fails before acceptance."""

    def __init__(self, *, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail


def get_external_provider_identity(tool_name: str, settings: Any | None) -> str | None:
    """Return server-controlled sender/provider identity bound into external approvals."""
    if settings is None:
        return None
    if tool_name == "send_ops_email":
        provider = (getattr(settings, "email_provider", "disabled") or "disabled").strip().lower()
        sender = (getattr(settings, "email_from_address", None) or "unconfigured").strip().lower()
        return f"email:{provider}:{sender}"[:160]
    if tool_name == "send_whatsapp_ops_alert":
        provider = (getattr(settings, "whatsapp_provider", "disabled") or "disabled").strip().lower()
        device = (getattr(settings, "gowa_device_id", None) or "unconfigured").strip().lower()
        return f"whatsapp:{provider}:{device}"[:160]
    return None


def compute_approval_intent_fingerprint(
    *,
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    workflow_run_id: uuid.UUID,
    tool_name: str,
    tool_risk: str,
    normalized_arguments: dict[str, Any],
    provider_identity: str | None,
) -> str:
    """Compute canonical SHA-256 fingerprint binding an external approval to exact args & sender."""
    payload = {
        "workspace_id": str(workspace_id),
        "request_id": str(request_id),
        "workflow_run_id": str(workflow_run_id),
        "tool_name": tool_name,
        "tool_risk": tool_risk,
        "arguments": normalized_arguments,
        "provider_identity": provider_identity,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def contains_forbidden_secret_keys(value: Any) -> str | None:
    """Return the first forbidden credential-like key detected anywhere in payload."""
    if isinstance(value, dict):
        for raw_key, nested in value.items():
            normalized_key = str(raw_key).strip().lower()
            if normalized_key in _FORBIDDEN_SECRET_KEYS:
                return str(raw_key)
            found = contains_forbidden_secret_keys(nested)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = contains_forbidden_secret_keys(item)
            if found is not None:
                return found
    return None


def _validate_email(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("user_email must be a string")
    cleaned = value.strip().lower()
    if len(cleaned) > 254 or not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("user_email must be a valid email address")
    return cleaned


def _validate_resource_name(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("resource_name must be a string")
    cleaned = value.strip()
    if not _RESOURCE_PATTERN.match(cleaned):
        raise ValueError(
            "resource_name must start with an alphanumeric character and contain only safe identifier characters"
        )
    return cleaned


class CheckUserAccessInput(BaseModel):
    """Strict input schema for simulated read-only check_user_access."""

    model_config = ConfigDict(extra="forbid")

    user_email: str
    resource_name: str

    @field_validator("user_email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return _validate_email(value)

    @field_validator("resource_name", mode="before")
    @classmethod
    def check_resource(cls, value: object) -> str:
        return _validate_resource_name(value)


class CheckUserAccessOutput(BaseModel):
    """Strict output schema for simulated read-only check_user_access."""

    model_config = ConfigDict(extra="forbid")

    user_email: str
    resource_name: str
    access_status: Literal["granted", "not_granted", "pending_review"]
    explanation: str
    simulated: Literal[True] = True


class ProvisionTestAccessInput(BaseModel):
    """Strict input schema for simulated_write tool provision_test_access."""

    model_config = ConfigDict(extra="forbid")

    user_email: str
    resource_name: str
    access_level: Literal["read_only", "standard"]
    duration_hours: int = Field(ge=1, le=720)

    @field_validator("user_email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return _validate_email(value)

    @field_validator("resource_name", mode="before")
    @classmethod
    def check_resource(cls, value: object) -> str:
        return _validate_resource_name(value)


class ProvisionTestAccessOutput(BaseModel):
    """Strict output schema for simulated_write tool provision_test_access."""

    model_config = ConfigDict(extra="forbid")

    simulated_status: Literal["simulated_provisioned"] = "simulated_provisioned"
    resource_name: str
    assigned_access_level: Literal["read_only", "standard"]
    duration_hours: int
    simulation_notice: str


class ResetTestPasswordInput(BaseModel):
    """Strict input schema for simulated_write tool reset_test_password."""

    model_config = ConfigDict(extra="forbid")

    user_email: str
    ticket_reference: str | None = Field(default=None, min_length=1, max_length=60)

    @field_validator("user_email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return _validate_email(value)

    @field_validator("ticket_reference", mode="before")
    @classmethod
    def check_ticket(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("ticket_reference must be a string")
        cleaned = value.strip()
        return cleaned or None


class ResetTestPasswordOutput(BaseModel):
    """Strict output schema for simulated_write tool reset_test_password."""

    model_config = ConfigDict(extra="forbid")

    simulated_status: Literal["simulated_reset_initiated"] = "simulated_reset_initiated"
    explanation: str
    simulation_notice: str


def run_check_user_access(
    payload: CheckUserAccessInput,
    _context: ExecutionContext,
) -> CheckUserAccessOutput:
    """Deterministic local simulation for checking internal resource access."""
    if payload.user_email.startswith("existing"):
        status: Literal["granted", "not_granted", "pending_review"] = "granted"
        explanation = (
            f"Simulated directory check: '{payload.user_email}' already holds access to '{payload.resource_name}'."
        )
    else:
        status = "not_granted"
        explanation = (
            f"Simulated directory check: '{payload.user_email}' does not currently hold access to '{payload.resource_name}'."
        )
    return CheckUserAccessOutput(
        user_email=payload.user_email,
        resource_name=payload.resource_name,
        access_status=status,
        explanation=explanation,
        simulated=True,
    )


def run_provision_test_access(
    payload: ProvisionTestAccessInput,
    _context: ExecutionContext,
) -> ProvisionTestAccessOutput:
    """Deterministic local simulation for provisioning test access without real mutations."""
    return ProvisionTestAccessOutput(
        simulated_status="simulated_provisioned",
        resource_name=payload.resource_name,
        assigned_access_level=payload.access_level,
        duration_hours=payload.duration_hours,
        simulation_notice=(
            f"SIMULATION ONLY: No real identity provider or permissions were modified for '{payload.user_email}'."
        ),
    )


def run_reset_test_password(
    payload: ResetTestPasswordInput,
    _context: ExecutionContext,
) -> ResetTestPasswordOutput:
    """Deterministic local simulation for password reset without generating or storing credentials."""
    ticket_suffix = (
        f" (ticket: {payload.ticket_reference})" if payload.ticket_reference else ""
    )
    return ResetTestPasswordOutput(
        simulated_status="simulated_reset_initiated",
        explanation=(
            f"Simulated password reset initiated for '{payload.user_email}'{ticket_suffix}. No credentials were generated or stored."
        ),
        simulation_notice=(
            "SIMULATION ONLY: Real user accounts and credentials remain untouched."
        ),
    )


class SendOpsEmailInput(BaseModel):
    """Strict input schema for controlled EXTERNAL_WRITE tool send_ops_email."""

    model_config = ConfigDict(extra="forbid")

    to_email: str
    subject: str = Field(..., min_length=3, max_length=140)
    body_text: str = Field(..., min_length=3, max_length=4000)
    template_key: Literal[
        "custom_plain",
        "incident_notice",
        "access_update",
        "maintenance_window",
    ] = "custom_plain"

    @field_validator("to_email", mode="before")
    @classmethod
    def check_to_email(cls, value: object) -> str:
        return _validate_email(value)

    @field_validator("subject", mode="before")
    @classmethod
    def check_subject(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("subject must be a string")
        cleaned = value.strip()
        if any(ch in cleaned for ch in ("\r", "\n")):
            raise ValueError("subject must not contain newline characters")
        if len(cleaned) < 3 or len(cleaned) > 140:
            raise ValueError("subject must be between 3 and 140 characters")
        return cleaned

    @field_validator("body_text", mode="before")
    @classmethod
    def check_body(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("body_text must be a string")
        cleaned = value.strip()
        if len(cleaned) < 3 or len(cleaned) > 4000:
            raise ValueError("body_text must be between 3 and 4000 characters")
        return cleaned


class SendOpsEmailOutput(BaseModel):
    """Strict sanitized output schema for send_ops_email (masks recipient PII)."""

    model_config = ConfigDict(extra="forbid")

    delivery_status: Literal["accepted_by_provider"] = "accepted_by_provider"
    provider: str
    provider_message_id: str | None = None
    recipient_masked: str
    template_key: str
    external_operation: Literal[True] = True


def run_send_ops_email(
    payload: SendOpsEmailInput,
    context: ExecutionContext,
) -> SendOpsEmailOutput:
    """Execute controlled external plain-text email dispatch via server-configured provider."""
    if context.settings is None:
        raise ExternalToolDeliveryError(
            error_code="provider_settings_missing",
            detail="Server email provider settings are unavailable.",
        )

    provider = get_email_provider(context.settings)
    if provider.provider_name == "disabled":
        raise ExternalToolDeliveryError(
            error_code="email_provider_disabled",
            detail="Server email provider is disabled.",
        )

    prefix_map = {
        "incident_notice": "[Incident Notice] ",
        "access_update": "[Access Update] ",
        "maintenance_window": "[Maintenance] ",
        "custom_plain": "",
    }
    subject = f"{prefix_map[payload.template_key]}{payload.subject}"[:140]
    body = (
        f"{payload.body_text}\n\n"
        f"--\n"
        f"OpsBridge AI Execution ID: {context.execution_id}\n"
        f"Request ID: {context.request_id}\n"
    )
    result = provider.send_email(
        EmailPayload(
            to_email=payload.to_email,
            subject=subject,
            text_body=body,
            idempotency_key=f"opsbridge-exec-{context.execution_id}",
        )
    )
    if result.status == NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER:
        return SendOpsEmailOutput(
            delivery_status="accepted_by_provider",
            provider=result.provider,
            provider_message_id=result.provider_message_id,
            recipient_masked=mask_email(payload.to_email),
            template_key=payload.template_key,
            external_operation=True,
        )
    if result.status == NotificationDeliveryStatus.UNKNOWN_OUTCOME:
        raise AmbiguousExternalOutcomeError(
            error_code=result.failure_category or "external_timeout_ambiguous",
            detail=(
                "External email provider timed out after transmission; delivery outcome is unknown. "
                "Do not automatically retry; reconcile manually before re-authorizing."
            ),
        )
    raise ExternalToolDeliveryError(
        error_code=result.failure_category or "external_delivery_failed",
        detail=f"External email provider '{result.provider}' rejected or failed delivery ({result.failure_category or 'error'}).",
    )


class SendWhatsAppOpsAlertInput(BaseModel):
    """Strict input schema for controlled EXTERNAL_WRITE tool send_whatsapp_ops_alert."""

    model_config = ConfigDict(extra="forbid")

    phone_e164: str
    message: str = Field(..., min_length=3, max_length=1000)
    severity: Literal["info", "warn", "critical"] = "info"

    @field_validator("phone_e164", mode="before")
    @classmethod
    def check_phone(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("phone_e164 must be a string")
        normalized = normalize_phone(value)
        if not is_valid_phone(normalized):
            raise ValueError("phone_e164 must contain 7..15 digits")
        return normalized

    @field_validator("message", mode="before")
    @classmethod
    def check_message(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("message must be a string")
        cleaned = value.strip()
        if len(cleaned) < 3 or len(cleaned) > 1000:
            raise ValueError("message must be between 3 and 1000 characters")
        return cleaned


class SendWhatsAppOpsAlertOutput(BaseModel):
    """Strict sanitized output schema for send_whatsapp_ops_alert (masks phone PII)."""

    model_config = ConfigDict(extra="forbid")

    delivery_status: Literal["accepted_by_provider"] = "accepted_by_provider"
    provider: str
    provider_message_id: str | None = None
    phone_masked: str
    severity: Literal["info", "warn", "critical"]
    external_operation: Literal[True] = True


class CheckWhatsAppDeviceHealthInput(BaseModel):
    """Strict read-only input schema for check_whatsapp_device_health (no user URLs)."""

    model_config = ConfigDict(extra="forbid")

    check_connectivity: bool = True


class CheckWhatsAppDeviceHealthOutput(BaseModel):
    """Sanitized WhatsApp device connectivity status (never exposes QR codes or secrets)."""

    model_config = ConfigDict(extra="forbid")

    reachable: bool
    connected: bool
    logged_in: bool
    provider: str
    device_configured: bool
    failure_category: str | None = None


def run_send_whatsapp_ops_alert(
    payload: SendWhatsAppOpsAlertInput,
    context: ExecutionContext,
) -> SendWhatsAppOpsAlertOutput:
    """Execute controlled external WhatsApp operational alert via server-configured GoWA provider."""
    if context.settings is None:
        raise ExternalToolDeliveryError(
            error_code="provider_settings_missing",
            detail="Server WhatsApp provider settings are unavailable.",
        )

    provider = get_whatsapp_provider(context.settings)
    if provider.provider_name == "disabled":
        raise ExternalToolDeliveryError(
            error_code="whatsapp_provider_disabled",
            detail="Server WhatsApp provider is disabled.",
        )

    formatted_msg = (
        f"[OpsBridge AI | {payload.severity.upper()}]\n"
        f"{payload.message}\n"
        f"(Exec: {str(context.execution_id)[:8]})"
    )[:1000]
    result = provider.send_message(
        phone_e164=payload.phone_e164,
        message=formatted_msg,
    )
    if result.status == NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER:
        return SendWhatsAppOpsAlertOutput(
            delivery_status="accepted_by_provider",
            provider=result.provider,
            provider_message_id=result.provider_message_id,
            phone_masked=mask_phone(payload.phone_e164),
            severity=payload.severity,
            external_operation=True,
        )
    if result.status == NotificationDeliveryStatus.UNKNOWN_OUTCOME:
        raise AmbiguousExternalOutcomeError(
            error_code=result.failure_category or "gowa_timeout_ambiguous",
            detail=(
                "External WhatsApp provider timed out after transmission; delivery outcome is unknown. "
                "Do not automatically retry."
            ),
        )
    raise ExternalToolDeliveryError(
        error_code=result.failure_category or "whatsapp_delivery_failed",
        detail=f"External WhatsApp provider '{result.provider}' rejected or failed delivery ({result.failure_category or 'error'}).",
    )


def run_check_whatsapp_device_health(
    _payload: CheckWhatsAppDeviceHealthInput,
    context: ExecutionContext,
) -> CheckWhatsAppDeviceHealthOutput:
    """Safely check server-configured GoWA device health without exposing pairing data."""
    if context.settings is None:
        return CheckWhatsAppDeviceHealthOutput(
            reachable=False,
            connected=False,
            logged_in=False,
            provider="disabled",
            device_configured=False,
            failure_category="provider_settings_missing",
        )
    provider = get_whatsapp_provider(context.settings)
    res = provider.check_device_health()
    return CheckWhatsAppDeviceHealthOutput(
        reachable=res.reachable,
        connected=res.connected,
        logged_in=res.logged_in,
        provider=res.provider,
        device_configured=res.device_configured,
        failure_category=res.failure_category,
    )
