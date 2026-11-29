"""add tool_executions and immutable execution_audit_logs tables

Revision ID: 8e2a4c7f9b10
Revises: 5c7d1a9e3b40
Create Date: 2026-11-29 22:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8e2a4c7f9b10"
down_revision: Union[str, Sequence[str], None] = "5c7d1a9e3b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create tool_executions and append-only execution_audit_logs with immutability trigger."""
    op.create_table(
        "tool_executions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("workflow_run_id", sa.Uuid(), nullable=True),
        sa.Column("tool_name", sa.String(length=80), nullable=False),
        sa.Column("tool_version", sa.String(length=20), nullable=False),
        sa.Column(
            "tool_risk",
            sa.Enum(
                "read_only",
                "simulated_write",
                name="tool_risk_level",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "succeeded",
                "failed",
                "interrupted",
                name="execution_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "input_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "output_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("executed_by", sa.String(length=120), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(tool_risk = 'read_only' AND approval_id IS NULL AND workflow_run_id IS NULL) OR "
            "(tool_risk = 'simulated_write' AND approval_id IS NOT NULL AND workflow_run_id IS NOT NULL)",
            name=op.f("ck_tool_executions_risk_approval_consistency"),
        ),
        sa.CheckConstraint(
            "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL) OR "
            "(status IN ('succeeded', 'failed', 'interrupted') AND started_at IS NOT NULL AND completed_at IS NOT NULL)",
            name=op.f("ck_tool_executions_lifecycle_timestamps"),
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approval_requests.id"],
            name=op.f("fk_tool_executions_approval_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_tool_executions_request_id_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["request_workflow_runs.id"],
            name=op.f("fk_tool_executions_workflow_run_id_request_workflow_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_executions")),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_tool_executions_idempotency_key",
        ),
    )
    op.create_index(
        "uq_tool_executions_approval_id",
        "tool_executions",
        ["approval_id"],
        unique=True,
        postgresql_where=sa.text("approval_id IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_tool_executions_created_at"),
        "tool_executions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_request_id"),
        "tool_executions",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        "ix_tool_executions_request_id_created_at",
        "tool_executions",
        ["request_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_status"),
        "tool_executions",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_tool_name"),
        "tool_executions",
        ["tool_name"],
        unique=False,
    )

    op.create_table(
        "execution_audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("execution_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column(
            "event_type",
            sa.Enum(
                "started",
                "succeeded",
                "failed",
                "interrupted",
                name="execution_audit_event_type",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "from_status",
            sa.Enum(
                "running",
                "succeeded",
                "failed",
                "interrupted",
                name="execution_audit_from_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column(
            "to_status",
            sa.Enum(
                "running",
                "succeeded",
                "failed",
                "interrupted",
                name="execution_audit_to_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("actor_name", sa.String(length=120), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approval_requests.id"],
            name=op.f("fk_execution_audit_logs_approval_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["tool_executions.id"],
            name=op.f("fk_execution_audit_logs_execution_id_tool_executions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_execution_audit_logs_request_id_requests"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_execution_audit_logs")),
    )
    op.create_index(
        op.f("ix_execution_audit_logs_approval_id"),
        "execution_audit_logs",
        ["approval_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_execution_audit_logs_created_at"),
        "execution_audit_logs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_execution_audit_logs_execution_id"),
        "execution_audit_logs",
        ["execution_id"],
        unique=False,
    )
    op.create_index(
        "ix_execution_audit_logs_execution_id_created_at",
        "execution_audit_logs",
        ["execution_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_execution_audit_logs_request_id"),
        "execution_audit_logs",
        ["request_id"],
        unique=False,
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_execution_audit_log_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION USING MESSAGE = 'execution_audit_logs is append-only; ' || TG_OP || ' operations are prohibited';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_execution_audit_log_mutation
        BEFORE UPDATE OR DELETE ON execution_audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_execution_audit_log_mutation();
        """
    )


def downgrade() -> None:
    """Drop immutability trigger, execution_audit_logs, and tool_executions."""
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_execution_audit_log_mutation ON execution_audit_logs"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_execution_audit_log_mutation()")

    op.drop_index(
        op.f("ix_execution_audit_logs_request_id"),
        table_name="execution_audit_logs",
    )
    op.drop_index(
        "ix_execution_audit_logs_execution_id_created_at",
        table_name="execution_audit_logs",
    )
    op.drop_index(
        op.f("ix_execution_audit_logs_execution_id"),
        table_name="execution_audit_logs",
    )
    op.drop_index(
        op.f("ix_execution_audit_logs_created_at"),
        table_name="execution_audit_logs",
    )
    op.drop_index(
        op.f("ix_execution_audit_logs_approval_id"),
        table_name="execution_audit_logs",
    )
    op.drop_table("execution_audit_logs")

    op.drop_index(
        op.f("ix_tool_executions_tool_name"),
        table_name="tool_executions",
    )
    op.drop_index(
        op.f("ix_tool_executions_status"),
        table_name="tool_executions",
    )
    op.drop_index(
        "ix_tool_executions_request_id_created_at",
        table_name="tool_executions",
    )
    op.drop_index(
        op.f("ix_tool_executions_request_id"),
        table_name="tool_executions",
    )
    op.drop_index(
        op.f("ix_tool_executions_created_at"),
        table_name="tool_executions",
    )
    op.drop_index(
        "uq_tool_executions_approval_id",
        table_name="tool_executions",
    )
    op.drop_table("tool_executions")
