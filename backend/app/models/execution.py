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
    Integer,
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


class ToolRiskLevel(str, enum.Enum):
    """Risk classification governing execution authorization requirements."""

    READ_ONLY = "read_only"
    SIMULATED_WRITE = "simulated_write"
    EXTERNAL_WRITE = "external_write"


class ExecutionStatus(str, enum.Enum):
    """Lifecycle states for controlled OPS-008 / OPS-010 tool execution records."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    UNKNOWN_OUTCOME = "unknown_outcome"


class ExecutionAuditEventType(str, enum.Enum):
    """Immutable append-only audit log event types for execution transitions."""

    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    UNKNOWN_OUTCOME = "unknown_outcome"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class ToolExecution(Base):
    """Persisted record of an OPS-008 controlled tool execution."""

    __tablename__ = "tool_executions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "idempotency_key",
            name="uq_tool_executions_workspace_idempotency_key",
        ),
        UniqueConstraint(
            "id",
            "request_id",
            "workspace_id",
            name="uq_tool_executions_id_req_ws",
        ),
        Index(
            "uq_tool_executions_approval_id",
            "approval_id",
            unique=True,
            postgresql_where=text("approval_id IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["request_id", "workspace_id"],
            ["requests.id", "requests.workspace_id"],
            name="fk_tool_executions_request_workspace",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["approval_id", "request_id", "workflow_run_id", "workspace_id"],
            [
                "approval_requests.id",
                "approval_requests.request_id",
                "approval_requests.workflow_run_id",
                "approval_requests.workspace_id",
            ],
            name="fk_tool_executions_approval_req_run_ws",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(tool_risk = 'read_only' AND approval_id IS NULL AND workflow_run_id IS NULL) OR "
            "(tool_risk IN ('simulated_write', 'external_write') AND approval_id IS NOT NULL AND workflow_run_id IS NOT NULL)",
            name="risk_approval_consistency",
        ),
        CheckConstraint(
            "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL) OR "
            "(status IN ('succeeded', 'failed', 'interrupted', 'unknown_outcome') AND started_at IS NOT NULL AND completed_at IS NOT NULL)",
            name="lifecycle_timestamps",
        ),
        Index("ix_tool_executions_request_id_created_at", "request_id", "created_at"),
        Index("ix_tool_executions_workspace_request", "workspace_id", "request_id"),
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
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    tool_version: Mapped[str] = mapped_column(String(20), nullable=False)
    tool_risk: Mapped[ToolRiskLevel] = mapped_column(
        Enum(
            ToolRiskLevel,
            name="tool_risk_level",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
    )
    status: Mapped[ExecutionStatus] = mapped_column(
        Enum(
            ExecutionStatus,
            name="execution_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
        index=True,
    )
    input_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    output_payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )
    executed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    executed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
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
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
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


class ExecutionAuditLog(Base):
    """Append-only immutable audit history for every execution lifecycle transition."""

    __tablename__ = "execution_audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["execution_id", "request_id", "workspace_id"],
            [
                "tool_executions.id",
                "tool_executions.request_id",
                "tool_executions.workspace_id",
            ],
            name="fk_execution_audit_logs_exec_req_ws",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["approval_id", "request_id", "workspace_id"],
            [
                "approval_requests.id",
                "approval_requests.request_id",
                "approval_requests.workspace_id",
            ],
            name="fk_execution_audit_logs_approval_req_ws",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_execution_audit_logs_execution_id_created_at",
            "execution_id",
            "created_at",
        ),
        Index(
            "ix_execution_audit_logs_workspace_execution",
            "workspace_id",
            "execution_id",
        ),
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
    execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    event_type: Mapped[ExecutionAuditEventType] = mapped_column(
        Enum(
            ExecutionAuditEventType,
            name="execution_audit_event_type",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
    )
    from_status: Mapped[ExecutionStatus | None] = mapped_column(
        Enum(
            ExecutionStatus,
            name="execution_audit_from_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    to_status: Mapped[ExecutionStatus] = mapped_column(
        Enum(
            ExecutionStatus,
            name="execution_audit_to_status",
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
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )


EXECUTION_AUDIT_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION prevent_execution_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = 'execution_audit_logs is append-only; ' || TG_OP || ' operations are prohibited';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_execution_audit_log_mutation ON execution_audit_logs;
CREATE TRIGGER trg_prevent_execution_audit_log_mutation
BEFORE UPDATE OR DELETE ON execution_audit_logs
FOR EACH ROW
EXECUTE FUNCTION prevent_execution_audit_log_mutation();
"""

EXECUTION_AUDIT_APPROVAL_INTEGRITY_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION validate_execution_audit_log_approval()
RETURNS TRIGGER AS $$
DECLARE
    parent_approval_id uuid;
BEGIN
    SELECT approval_id
    INTO parent_approval_id
    FROM tool_executions
    WHERE id = NEW.execution_id
      AND request_id = NEW.request_id
      AND workspace_id = NEW.workspace_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'execution_audit_logs references unknown or mismatched tool_execution'
            USING ERRCODE = '23503';
    END IF;

    IF NEW.approval_id IS DISTINCT FROM parent_approval_id THEN
        RAISE EXCEPTION
            'execution_audit_logs.approval_id must match parent tool_executions.approval_id'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_validate_execution_audit_log_approval ON execution_audit_logs;
CREATE TRIGGER trg_validate_execution_audit_log_approval
BEFORE INSERT ON execution_audit_logs
FOR EACH ROW
EXECUTE FUNCTION validate_execution_audit_log_approval();

CREATE OR REPLACE FUNCTION prevent_tool_execution_approval_drift()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.approval_id IS DISTINCT FROM OLD.approval_id THEN
        RAISE EXCEPTION
            'tool_executions.approval_id is immutable once created'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_tool_execution_approval_drift ON tool_executions;
CREATE TRIGGER trg_prevent_tool_execution_approval_drift
BEFORE UPDATE OF approval_id ON tool_executions
FOR EACH ROW
EXECUTE FUNCTION prevent_tool_execution_approval_drift();
"""

event.listen(
    ExecutionAuditLog.__table__,
    "after_create",
    DDL(EXECUTION_AUDIT_TRIGGER_SQL).execute_if(dialect="postgresql"),
)
event.listen(
    ExecutionAuditLog.__table__,
    "after_create",
    DDL(EXECUTION_AUDIT_APPROVAL_INTEGRITY_TRIGGER_SQL).execute_if(dialect="postgresql"),
)
