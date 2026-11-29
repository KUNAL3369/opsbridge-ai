"""add approval_requests and immutable approval_audit_logs tables

Revision ID: 5c7d1a9e3b40
Revises: 2a9e7f4b1c30
Create Date: 2026-11-29 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "5c7d1a9e3b40"
down_revision: Union[str, Sequence[str], None] = "2a9e7f4b1c30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create approval_requests and append-only approval_audit_logs with immutability trigger."""
    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_run_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "cancelled",
                "superseded",
                name="approval_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=120), nullable=True),
        sa.Column("decided_by", sa.String(length=120), nullable=True),
        sa.Column("decision_comment", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by_workflow_run_id", sa.Uuid(), nullable=True),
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
            "(status = 'pending' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status IN ('approved', 'rejected', 'cancelled', 'superseded') AND decided_at IS NOT NULL)",
            name=op.f("ck_approval_requests_decision_fields_consistency"),
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_approval_requests_request_id_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_workflow_run_id"],
            ["request_workflow_runs.id"],
            name=op.f(
                "fk_approval_requests_superseded_by_workflow_run_id_request_workflow_runs"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["request_workflow_runs.id"],
            name=op.f("fk_approval_requests_workflow_run_id_request_workflow_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_requests")),
        sa.UniqueConstraint(
            "workflow_run_id",
            name="uq_approval_requests_workflow_run_id",
        ),
    )
    op.create_index(
        op.f("ix_approval_requests_created_at"),
        "approval_requests",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_request_id"),
        "approval_requests",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_requests_request_id_created_at",
        "approval_requests",
        ["request_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_status"),
        "approval_requests",
        ["status"],
        unique=False,
    )

    op.create_table(
        "approval_audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_run_id", sa.Uuid(), nullable=False),
        sa.Column(
            "event_type",
            sa.Enum(
                "created",
                "approved",
                "rejected",
                "cancelled",
                "superseded",
                name="approval_audit_event_type",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "from_status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "cancelled",
                "superseded",
                name="approval_audit_from_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column(
            "to_status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "cancelled",
                "superseded",
                name="approval_audit_to_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("actor_name", sa.String(length=120), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approval_requests.id"],
            name=op.f("fk_approval_audit_logs_approval_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_approval_audit_logs_request_id_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["request_workflow_runs.id"],
            name=op.f("fk_approval_audit_logs_workflow_run_id_request_workflow_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_audit_logs")),
    )
    op.create_index(
        op.f("ix_approval_audit_logs_approval_id"),
        "approval_audit_logs",
        ["approval_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_audit_logs_approval_id_created_at",
        "approval_audit_logs",
        ["approval_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_audit_logs_created_at"),
        "approval_audit_logs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_audit_logs_request_id"),
        "approval_audit_logs",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_audit_logs_workflow_run_id"),
        "approval_audit_logs",
        ["workflow_run_id"],
        unique=False,
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_approval_audit_log_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION USING MESSAGE = 'approval_audit_logs is append-only; ' || TG_OP || ' operations are prohibited';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_approval_audit_log_mutation
        BEFORE UPDATE OR DELETE ON approval_audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_approval_audit_log_mutation();
        """
    )


def downgrade() -> None:
    """Drop immutability trigger, approval_audit_logs, and approval_requests."""
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_approval_audit_log_mutation ON approval_audit_logs"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_approval_audit_log_mutation()")

    op.drop_index(
        op.f("ix_approval_audit_logs_workflow_run_id"),
        table_name="approval_audit_logs",
    )
    op.drop_index(
        op.f("ix_approval_audit_logs_request_id"),
        table_name="approval_audit_logs",
    )
    op.drop_index(
        op.f("ix_approval_audit_logs_created_at"),
        table_name="approval_audit_logs",
    )
    op.drop_index(
        "ix_approval_audit_logs_approval_id_created_at",
        table_name="approval_audit_logs",
    )
    op.drop_index(
        op.f("ix_approval_audit_logs_approval_id"),
        table_name="approval_audit_logs",
    )
    op.drop_table("approval_audit_logs")

    op.drop_index(
        op.f("ix_approval_requests_status"),
        table_name="approval_requests",
    )
    op.drop_index(
        "ix_approval_requests_request_id_created_at",
        table_name="approval_requests",
    )
    op.drop_index(
        op.f("ix_approval_requests_request_id"),
        table_name="approval_requests",
    )
    op.drop_index(
        op.f("ix_approval_requests_created_at"),
        table_name="approval_requests",
    )
    op.drop_table("approval_requests")
