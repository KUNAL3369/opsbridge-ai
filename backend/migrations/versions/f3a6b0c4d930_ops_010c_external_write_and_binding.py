"""OPS-010C: Add external_write risk tier, unknown_outcome status, approval binding, and workspace policies

Revision ID: f3a6b0c4d930
Revises: e2f5a9b3c820
Create Date: 2026-11-30 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f3a6b0c4d930"
down_revision: Union[str, Sequence[str], None] = "e2f5a9b3c820"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Extend tool_executions/execution_audit_logs for external_write/unknown_outcome, add approval binding and policies."""
    # 1. Expand tool_executions constraints safely
    op.drop_constraint("tool_risk_level", "tool_executions", type_="check")
    op.create_check_constraint(
        "tool_risk_level",
        "tool_executions",
        "tool_risk IN ('read_only', 'simulated_write', 'external_write')",
    )

    op.drop_constraint("execution_status", "tool_executions", type_="check")
    op.create_check_constraint(
        "execution_status",
        "tool_executions",
        "status IN ('running', 'succeeded', 'failed', 'interrupted', 'unknown_outcome')",
    )

    op.drop_constraint(
        op.f("ck_tool_executions_risk_approval_consistency"),
        "tool_executions",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_tool_executions_risk_approval_consistency"),
        "tool_executions",
        "(tool_risk = 'read_only' AND approval_id IS NULL AND workflow_run_id IS NULL) OR "
        "(tool_risk IN ('simulated_write', 'external_write') AND approval_id IS NOT NULL AND workflow_run_id IS NOT NULL)",
    )

    op.drop_constraint(
        op.f("ck_tool_executions_lifecycle_timestamps"),
        "tool_executions",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_tool_executions_lifecycle_timestamps"),
        "tool_executions",
        "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL) OR "
        "(status IN ('succeeded', 'failed', 'interrupted', 'unknown_outcome') AND started_at IS NOT NULL AND completed_at IS NOT NULL)",
    )

    # 2. Expand execution_audit_logs constraints (preserves immutability trigger on DML)
    op.drop_constraint("execution_audit_event_type", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_event_type",
        "execution_audit_logs",
        "event_type IN ('started', 'succeeded', 'failed', 'interrupted', 'unknown_outcome')",
    )

    op.drop_constraint("execution_audit_from_status", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_from_status",
        "execution_audit_logs",
        "from_status IN ('running', 'succeeded', 'failed', 'interrupted', 'unknown_outcome')",
    )

    op.drop_constraint("execution_audit_to_status", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_to_status",
        "execution_audit_logs",
        "to_status IN ('running', 'succeeded', 'failed', 'interrupted', 'unknown_outcome')",
    )

    # 3. Exact approval binding columns on approval_requests
    op.add_column(
        "approval_requests",
        sa.Column("bound_tool_name", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column("bound_tool_risk", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column(
            "bound_arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "approval_requests",
        sa.Column("bound_provider_identity", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column("bound_intent_fingerprint", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_approval_requests_bound_intent_fingerprint"),
        "approval_requests",
        ["bound_intent_fingerprint"],
        unique=False,
    )

    # 4. Workspace-scoped external integration enablement, allowlists, and quotas
    op.create_table(
        "workspace_integration_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "external_email_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "allowed_email_domains",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "allowed_email_recipients",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "daily_email_limit",
            sa.Integer(),
            server_default="25",
            nullable=False,
        ),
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
            "daily_email_limit >= 1 AND daily_email_limit <= 1000",
            name=op.f("ck_workspace_integration_policies_daily_email_limit_bounds"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_integration_policies_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_integration_policies")),
        sa.UniqueConstraint(
            "workspace_id",
            name="uq_workspace_integration_policies_workspace_id",
        ),
    )
    op.create_index(
        op.f("ix_workspace_integration_policies_workspace_id"),
        "workspace_integration_policies",
        ["workspace_id"],
        unique=False,
    )


def downgrade() -> None:
    """Fail closed if external_write/unknown_outcome rows exist before tightening constraints."""
    bind = op.get_bind()
    existing_ext = bind.execute(
        sa.text(
            "SELECT 1 FROM tool_executions WHERE tool_risk = 'external_write' OR status = 'unknown_outcome' LIMIT 1"
        )
    ).first()
    existing_audit = bind.execute(
        sa.text(
            "SELECT 1 FROM execution_audit_logs WHERE event_type = 'unknown_outcome' "
            "OR from_status = 'unknown_outcome' OR to_status = 'unknown_outcome' LIMIT 1"
        )
    ).first()
    if existing_ext is not None or existing_audit is not None:
        raise RuntimeError(
            "Cannot safely downgrade f3a6b0c4d930: external_write or unknown_outcome audit/execution rows exist."
        )

    op.drop_index(
        op.f("ix_workspace_integration_policies_workspace_id"),
        table_name="workspace_integration_policies",
    )
    op.drop_table("workspace_integration_policies")

    op.drop_index(
        op.f("ix_approval_requests_bound_intent_fingerprint"),
        table_name="approval_requests",
    )
    op.drop_column("approval_requests", "bound_intent_fingerprint")
    op.drop_column("approval_requests", "bound_provider_identity")
    op.drop_column("approval_requests", "bound_arguments")
    op.drop_column("approval_requests", "bound_tool_risk")
    op.drop_column("approval_requests", "bound_tool_name")

    op.drop_constraint("execution_audit_to_status", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_to_status",
        "execution_audit_logs",
        "to_status IN ('running', 'succeeded', 'failed', 'interrupted')",
    )

    op.drop_constraint("execution_audit_from_status", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_from_status",
        "execution_audit_logs",
        "from_status IN ('running', 'succeeded', 'failed', 'interrupted')",
    )

    op.drop_constraint("execution_audit_event_type", "execution_audit_logs", type_="check")
    op.create_check_constraint(
        "execution_audit_event_type",
        "execution_audit_logs",
        "event_type IN ('started', 'succeeded', 'failed', 'interrupted')",
    )

    op.drop_constraint(
        op.f("ck_tool_executions_lifecycle_timestamps"),
        "tool_executions",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_tool_executions_lifecycle_timestamps"),
        "tool_executions",
        "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL) OR "
        "(status IN ('succeeded', 'failed', 'interrupted') AND started_at IS NOT NULL AND completed_at IS NOT NULL)",
    )

    op.drop_constraint(
        op.f("ck_tool_executions_risk_approval_consistency"),
        "tool_executions",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_tool_executions_risk_approval_consistency"),
        "tool_executions",
        "(tool_risk = 'read_only' AND approval_id IS NULL AND workflow_run_id IS NULL) OR "
        "(tool_risk = 'simulated_write' AND approval_id IS NOT NULL AND workflow_run_id IS NOT NULL)",
    )

    op.drop_constraint("execution_status", "tool_executions", type_="check")
    op.create_check_constraint(
        "execution_status",
        "tool_executions",
        "status IN ('running', 'succeeded', 'failed', 'interrupted')",
    )

    op.drop_constraint("tool_risk_level", "tool_executions", type_="check")
    op.create_check_constraint(
        "tool_risk_level",
        "tool_executions",
        "tool_risk IN ('read_only', 'simulated_write')",
    )
