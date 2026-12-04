import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.approval import ApprovalAuditEventType, ApprovalStatus
from app.workflow.schemas import WorkflowRunResponse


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


class ApprovalCreateRequest(BaseModel):
    """Payload to create a human approval pinned to an exact workflow run."""

    model_config = ConfigDict(extra="forbid")

    workflow_run_id: uuid.UUID
    proposed_tool_name: str | None = Field(default=None, min_length=1, max_length=80)
    proposed_arguments: dict[str, Any] | None = None

    @field_validator("proposed_tool_name", mode="before")
    @classmethod
    def validate_proposed_tool_name(cls, value: object) -> str | None:
        return _strip_optional_text(value, "proposed_tool_name")


class ApprovalApproveRequest(BaseModel):
    """Payload to record an explicit one-time human approval."""

    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("comment", mode="before")
    @classmethod
    def validate_comment(cls, value: object) -> str | None:
        return _strip_optional_text(value, "comment")


class ApprovalRejectRequest(BaseModel):
    """Payload to record an explicit one-time human rejection with required rationale."""

    model_config = ConfigDict(extra="forbid")

    comment: str = Field(..., min_length=1, max_length=2000)

    @field_validator("comment", mode="before")
    @classmethod
    def validate_comment(cls, value: object) -> str:
        return _strip_required_text(value, "comment")


class ApprovalCancelRequest(BaseModel):
    """Payload to cancel a pending human approval before a decision is made."""

    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("comment", mode="before")
    @classmethod
    def validate_comment(cls, value: object) -> str | None:
        return _strip_optional_text(value, "comment")


class ApprovalAuditLogResponse(BaseModel):
    """Serialized immutable audit log entry for an approval lifecycle event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    approval_id: uuid.UUID
    request_id: uuid.UUID
    workflow_run_id: uuid.UUID
    event_type: ApprovalAuditEventType
    from_status: ApprovalStatus | None = None
    to_status: ApprovalStatus
    actor_name: str | None = None
    actor_user_id: uuid.UUID | None = None
    comment: str | None = None
    identity_verified: bool = False
    created_at: datetime


class ApprovalResponse(BaseModel):
    """Serialized approval record with persisted verified vs legacy identity marker."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    request_id: uuid.UUID
    workflow_run_id: uuid.UUID
    status: ApprovalStatus
    created_by: str | None = None
    decided_by: str | None = None
    created_by_user_id: uuid.UUID | None = None
    decided_by_user_id: uuid.UUID | None = None
    decision_comment: str | None = None
    decided_at: datetime | None = None
    superseded_by_workflow_run_id: uuid.UUID | None = None
    identity_verified: bool = False
    bound_tool_name: str | None = None
    bound_tool_risk: str | None = None
    bound_arguments: dict[str, Any] | None = None
    bound_provider_identity: str | None = None
    bound_intent_fingerprint: str | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalDetailResponse(ApprovalResponse):
    """Detailed approval view embedding the pinned workflow recommendation and audit history."""

    workflow_run: WorkflowRunResponse
    audit_history: list[ApprovalAuditLogResponse] = Field(default_factory=list)


class ApprovalListResponse(BaseModel):
    """List of approval records associated with an operational request."""

    items: list[ApprovalResponse]
    total: int
