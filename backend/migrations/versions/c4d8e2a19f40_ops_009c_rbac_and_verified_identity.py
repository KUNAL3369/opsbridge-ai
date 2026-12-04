"""OPS-009C: Four-role RBAC, workspace invitations, and verified actor identity columns

Revision ID: c4d8e2a19f40
Revises: b8c4e2f10a30
Create Date: 2026-11-30 00:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "c4d8e2f10a30" if False else "c4d8e2a19f40"
down_revision: Union[str, Sequence[str], None] = "b8c4e2f10a30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply OPS-009C role consolidation, invitations, and verified actor identity schema."""
    # 1. Consolidate legacy workspace roles ('operator', 'reviewer') -> 'member'
    op.drop_constraint(
        "workspace_role",
        "workspace_memberships",
        type_="check",
    )
    op.execute(
        sa.text(
            "UPDATE workspace_memberships SET role = 'member' "
            "WHERE role IN ('operator', 'reviewer')"
        )
    )
    op.create_check_constraint(
        "workspace_role",
        "workspace_memberships",
        "role IN ('owner', 'admin', 'member', 'viewer')",
    )

    # 2. Controlled workspace invitations (no external email delivery wired)
    op.create_table(
        "workspace_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "owner",
                "admin",
                "member",
                "viewer",
                name="invitation_workspace_role",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_invitations_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"],
            ["users.id"],
            name=op.f("fk_workspace_invitations_invited_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["accepted_by_user_id"],
            ["users.id"],
            name=op.f("fk_workspace_invitations_accepted_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_invitations")),
        sa.UniqueConstraint("token_hash", name="uq_workspace_invitations_token_hash"),
    )
    op.create_index(
        op.f("ix_workspace_invitations_workspace_id"),
        "workspace_invitations",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_workspace_invitations_workspace_email",
        "workspace_invitations",
        ["workspace_id", "email"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workspace_invitations_invited_by_user_id"),
        "workspace_invitations",
        ["invited_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workspace_invitations_expires_at"),
        "workspace_invitations",
        ["expires_at"],
        unique=False,
    )

    # 3. Verified actor identity columns on operational tables & audit logs
    op.add_column("requests", sa.Column("created_by_user_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_requests_created_by_user_id"),
        "requests",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_requests_created_by_user_id_users"),
        "requests",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "approval_requests",
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column("decided_by_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column(
            "identity_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        op.f("ix_approval_requests_created_by_user_id"),
        "approval_requests",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_decided_by_user_id"),
        "approval_requests",
        ["decided_by_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_approval_requests_created_by_user_id_users"),
        "approval_requests",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_approval_requests_decided_by_user_id_users"),
        "approval_requests",
        "users",
        ["decided_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # Note: ADD COLUMN ... DEFAULT false does not trigger row-level UPDATE immutability guards.
    op.add_column(
        "approval_audit_logs",
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "approval_audit_logs",
        sa.Column(
            "identity_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        op.f("ix_approval_audit_logs_actor_user_id"),
        "approval_audit_logs",
        ["actor_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_approval_audit_logs_actor_user_id_users"),
        "approval_audit_logs",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "tool_executions",
        sa.Column("executed_by_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "tool_executions",
        sa.Column(
            "identity_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        op.f("ix_tool_executions_executed_by_user_id"),
        "tool_executions",
        ["executed_by_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_tool_executions_executed_by_user_id_users"),
        "tool_executions",
        "users",
        ["executed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "execution_audit_logs",
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "execution_audit_logs",
        sa.Column(
            "identity_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        op.f("ix_execution_audit_logs_actor_user_id"),
        "execution_audit_logs",
        ["actor_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_execution_audit_logs_actor_user_id_users"),
        "execution_audit_logs",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Revert OPS-009C verified actor identity columns, invitations, and legacy role set."""
    op.drop_constraint(
        op.f("fk_execution_audit_logs_actor_user_id_users"),
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_execution_audit_logs_actor_user_id"),
        table_name="execution_audit_logs",
    )
    op.drop_column("execution_audit_logs", "identity_verified")
    op.drop_column("execution_audit_logs", "actor_user_id")

    op.drop_constraint(
        op.f("fk_tool_executions_executed_by_user_id_users"),
        "tool_executions",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_tool_executions_executed_by_user_id"),
        table_name="tool_executions",
    )
    op.drop_column("tool_executions", "identity_verified")
    op.drop_column("tool_executions", "executed_by_user_id")

    op.drop_constraint(
        op.f("fk_approval_audit_logs_actor_user_id_users"),
        "approval_audit_logs",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_approval_audit_logs_actor_user_id"),
        table_name="approval_audit_logs",
    )
    op.drop_column("approval_audit_logs", "identity_verified")
    op.drop_column("approval_audit_logs", "actor_user_id")

    op.drop_constraint(
        op.f("fk_approval_requests_decided_by_user_id_users"),
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_approval_requests_created_by_user_id_users"),
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_approval_requests_decided_by_user_id"),
        table_name="approval_requests",
    )
    op.drop_index(
        op.f("ix_approval_requests_created_by_user_id"),
        table_name="approval_requests",
    )
    op.drop_column("approval_requests", "identity_verified")
    op.drop_column("approval_requests", "decided_by_user_id")
    op.drop_column("approval_requests", "created_by_user_id")

    op.drop_constraint(
        op.f("fk_requests_created_by_user_id_users"),
        "requests",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_requests_created_by_user_id"),
        table_name="requests",
    )
    op.drop_column("requests", "created_by_user_id")

    op.drop_index(
        op.f("ix_workspace_invitations_expires_at"),
        table_name="workspace_invitations",
    )
    op.drop_index(
        op.f("ix_workspace_invitations_invited_by_user_id"),
        table_name="workspace_invitations",
    )
    op.drop_index(
        "ix_workspace_invitations_workspace_email",
        table_name="workspace_invitations",
    )
    op.drop_index(
        op.f("ix_workspace_invitations_workspace_id"),
        table_name="workspace_invitations",
    )
    op.drop_table("workspace_invitations")

    op.drop_constraint(
        "workspace_role",
        "workspace_memberships",
        type_="check",
    )
    op.execute(
        sa.text(
            "UPDATE workspace_memberships SET role = 'operator' WHERE role = 'member'"
        )
    )
    op.create_check_constraint(
        "workspace_role",
        "workspace_memberships",
        "role IN ('owner', 'admin', 'operator', 'reviewer', 'viewer')",
    )
