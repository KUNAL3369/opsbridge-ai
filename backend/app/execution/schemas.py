from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionStatus,
    ToolRiskLevel,
)


def _strip_required_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty")
    return stripped


def _strip_optional_text(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    stripped = value.strip()
    return stripped or None


class ToolMetadataResponse(BaseModel):
    """Public metadata and strict schemas describing a registered simulated tool."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    version: str
    risk_classification: ToolRiskLevel
    requires_approval: bool
    enabled: bool
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class ExecutionCreateRequest(BaseModel):
    """Request payload for triggering a controlled tool execution."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(..., min_length=1, max_length=80)
    approval_id: uuid.UUID | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    executed_by: str | None = Field(default=None, max_length=120)

    @field_validator("tool_name", mode="before")
    @classmethod
    def validate_tool_name(cls, value: object) -> str:
        return _strip_required_text(value, "tool_name")

    @field_validator("executed_by", mode="before")
    @classmethod
    def validate_executed_by(cls, value: object) -> str | None:
        return _strip_optional_text(value, "executed_by")


class ExecutionMarkInterruptedRequest(BaseModel):
    """Operator recovery payload requiring explicit confirmation that execution process is inactive."""

    model_config = ConfigDict(extra="forbid")

    operator_name: str = Field(..., min_length=1, max_length=120)
    comment: str = Field(..., min_length=1, max_length=2000)
    confirm_process_inactive: bool

    @field_validator("operator_name", mode="before")
    @classmethod
    def validate_operator_name(cls, value: object) -> str:
        return _strip_required_text(value, "operator_name")

    @field_validator("comment", mode="before")
    @classmethod
    def validate_comment(cls, value: object) -> str:
        return _strip_required_text(value, "comment")


class ExecutionAuditLogResponse(BaseModel):
    """Serialized immutable audit log entry for a tool execution lifecycle event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    execution_id: uuid.UUID
    request_id: uuid.UUID
    approval_id: uuid.UUID | None = None
    event_type: ExecutionAuditEventType
    from_status: ExecutionStatus | None = None
    to_status: ExecutionStatus
    actor_name: str | None = None
    message: str | None = None
    identity_verified: bool = False
    created_at: datetime


class ExecutionResponse(BaseModel):
    """Serialized tool execution record returned by execution endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_id: uuid.UUID
    approval_id: uuid.UUID | None = None
    workflow_run_id: uuid.UUID | None = None
    tool_name: str
    tool_version: str
    tool_risk: ToolRiskLevel
    status: ExecutionStatus
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] | None = None
    executed_by: str | None = None
    idempotency_key: str
    correlation_id: uuid.UUID
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: int | None = None
    is_stale_timestamp: bool = False
    recovery_eligible: bool = False
    identity_verified: bool = False
    created_at: datetime
    updated_at: datetime


class ExecutionDetailResponse(ExecutionResponse):
    """Detailed execution record including immutable chronological audit history."""

    audit_history: list[ExecutionAuditLogResponse] = Field(default_factory=list)


class ExecutionListResponse(BaseModel):
    """List of tool execution records for an operational request."""

    items: list[ExecutionResponse]
    total: int
