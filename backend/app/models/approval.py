import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DDL,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ApprovalStatus(str, enum.Enum):
    """Lifecycle statuses for human approval of an eligible AI workflow recommendation."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class ApprovalAuditEventType(str, enum.Enum):
    """Immutable append-only audit log event types for approval lifecycle history."""

    CREATED = "created"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class ApprovalRequest(Base):
    """Human approval record pinned 1:1 to a single eligible RequestWorkflowRun."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("workflow_run_id", name="uq_approval_requests_workflow_run_id"),
        UniqueConstraint(
            "id",
            "request_id",
            "workspace_id",
            name="uq_approval_requests_id_req_ws",
        ),
        UniqueConstraint(
            "id",
            "request_id",
            "workflow_run_id",
            "workspace_id",
            name="uq_approval_requests_id_req_run_ws",
        ),
        ForeignKeyConstraint(
            ["request_id", "workspace_id"],
            ["requests.id", "requests.workspace_id"],
            name="fk_approval_requests_request_workspace",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workflow_run_id", "request_id", "workspace_id"],
            [
                "request_workflow_runs.id",
                "request_workflow_runs.request_id",
                "request_workflow_runs.workspace_id",
            ],
            name="fk_approval_requests_run_req_workspace",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["superseded_by_workflow_run_id", "request_id", "workspace_id"],
            [
                "request_workflow_runs.id",
                "request_workflow_runs.request_id",
                "request_workflow_runs.workspace_id",
            ],
            name="fk_approval_requests_superseded_run_req_workspace",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status IN ('approved', 'rejected', 'cancelled', 'superseded') AND decided_at IS NOT NULL)",
            name="decision_fields_consistency",
        ),
        Index("ix_approval_requests_request_id_created_at", "request_id", "created_at"),
        Index("ix_approval_requests_workspace_request", "workspace_id", "request_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )
    status: Mapped[ApprovalStatus] = mapped_column(
        Enum(
            ApprovalStatus,
            name="approval_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=ApprovalStatus.PENDING,
        server_default=ApprovalStatus.PENDING.value,
        index=True,
    )
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    identity_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    decision_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    bound_tool_name: Mapped[str | None] = mapped_column(
        String(80),
        nullable=True,
    )
    bound_tool_risk: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )
    bound_arguments: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )
    bound_provider_identity: Mapped[str | None] = mapped_column(
        String(160),
        nullable=True,
    )
    bound_intent_fingerprint: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    superseded_by_workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ApprovalAuditLog(Base):
    """Append-only immutable audit history for every approval lifecycle transition."""

    __tablename__ = "approval_audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["approval_id", "request_id", "workflow_run_id", "workspace_id"],
            [
                "approval_requests.id",
                "approval_requests.request_id",
                "approval_requests.workflow_run_id",
                "approval_requests.workspace_id",
            ],
            name="fk_approval_audit_logs_approval_req_run_ws",
            ondelete="RESTRICT",
        ),
        Index("ix_approval_audit_logs_approval_id_created_at", "approval_id", "created_at"),
        Index("ix_approval_audit_logs_workspace_approval", "workspace_id", "approval_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    event_type: Mapped[ApprovalAuditEventType] = mapped_column(
        Enum(
            ApprovalAuditEventType,
            name="approval_audit_event_type",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
    )
    from_status: Mapped[ApprovalStatus | None] = mapped_column(
        Enum(
            ApprovalStatus,
            name="approval_audit_from_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    to_status: Mapped[ApprovalStatus] = mapped_column(
        Enum(
            ApprovalStatus,
            name="approval_audit_to_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
    )
    actor_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    identity_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )


APPROVAL_AUDIT_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION prevent_approval_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = 'approval_audit_logs is append-only; ' || TG_OP || ' operations are prohibited';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_approval_audit_log_mutation ON approval_audit_logs;
CREATE TRIGGER trg_prevent_approval_audit_log_mutation
BEFORE UPDATE OR DELETE ON approval_audit_logs
FOR EACH ROW
EXECUTE FUNCTION prevent_approval_audit_log_mutation();
"""

event.listen(
    ApprovalAuditLog.__table__,
    "after_create",
    DDL(APPROVAL_AUDIT_TRIGGER_SQL).execute_if(dialect="postgresql"),
)
