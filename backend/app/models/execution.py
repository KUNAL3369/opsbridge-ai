import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DDL,
    DateTime,
    Enum,
    ForeignKey,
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


class ExecutionStatus(str, enum.Enum):
    """Lifecycle states for controlled OPS-008 tool execution records."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class ExecutionAuditEventType(str, enum.Enum):
    """Immutable append-only audit log event types for execution transitions."""

    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class ToolExecution(Base):
    """Persisted record of an OPS-008 controlled tool execution."""

    __tablename__ = "tool_executions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_tool_executions_idempotency_key"),
        Index(
            "uq_tool_executions_approval_id",
            "approval_id",
            unique=True,
            postgresql_where=text("approval_id IS NOT NULL"),
        ),
        CheckConstraint(
            "(tool_risk = 'read_only' AND approval_id IS NULL AND workflow_run_id IS NULL) OR "
            "(tool_risk = 'simulated_write' AND approval_id IS NOT NULL AND workflow_run_id IS NOT NULL)",
            name="risk_approval_consistency",
        ),
        CheckConstraint(
            "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL) OR "
            "(status IN ('succeeded', 'failed', 'interrupted') AND started_at IS NOT NULL AND completed_at IS NOT NULL)",
            name="lifecycle_timestamps",
        ),
        Index("ix_tool_executions_request_id_created_at", "request_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
        nullable=True,
    )
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("request_workflow_runs.id", ondelete="RESTRICT"),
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
        Index(
            "ix_execution_audit_logs_execution_id_created_at",
            "execution_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tool_executions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="RESTRICT"),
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

event.listen(
    ExecutionAuditLog.__table__,
    "after_create",
    DDL(EXECUTION_AUDIT_TRIGGER_SQL).execute_if(dialect="postgresql"),
)
