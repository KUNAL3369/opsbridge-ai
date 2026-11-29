from dataclasses import dataclass
import re
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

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

    execution_id: uuid.UUID
    request_id: uuid.UUID
    workflow_run_id: uuid.UUID | None
    approval_id: uuid.UUID | None
    correlation_id: uuid.UUID
    tool_name: str
    tool_version: str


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
