"""OPS-010B: Add notification_deliveries and notification_preferences tables

Revision ID: e2f5a9b3c820
Revises: d1e4f8a2b710
Create Date: 2026-11-30 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "e2f5a9b3c820"
down_revision: Union[str, Sequence[str], None] = "d1e4f8a2b710"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create workspace-scoped notification delivery and preference tables."""
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("notification_type", sa.String(length=64), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(
                "email",
                "whatsapp",
                name="notification_channel",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("template_id", sa.String(length=64), nullable=False),
        sa.Column("event_key", sa.String(length=180), nullable=False),
        sa.Column("recipient_masked", sa.String(length=254), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column(
            "delivery_status",
            sa.Enum(
                "disabled",
                "pending",
                "processing",
                "accepted_by_provider",
                "failed",
                "unknown_outcome",
                name="notification_delivery_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("provider_message_id", sa.String(length=160), nullable=True),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column("correlation_id", sa.Uuid(), nullable=True),
        sa.Column("failure_category", sa.String(length=80), nullable=True),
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
            "attempt_count >= 1",
            name=op.f("ck_notification_deliveries_positive_attempt_count"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_notification_deliveries_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint(
            "workspace_id",
            "event_key",
            name="uq_notification_deliveries_workspace_event_key",
        ),
    )
    op.create_index(
        op.f("ix_notification_deliveries_correlation_id"),
        "notification_deliveries",
        ["correlation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_deliveries_delivery_status"),
        "notification_deliveries",
        ["delivery_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_deliveries_notification_type"),
        "notification_deliveries",
        ["notification_type"],
        unique=False,
    )
    op.create_index(
        "ix_notification_deliveries_workspace_created",
        "notification_deliveries",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_deliveries_workspace_id"),
        "notification_deliveries",
        ["workspace_id"],
        unique=False,
    )

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "email_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "approval_events_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "execution_events_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "whatsapp_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("whatsapp_phone_e164", sa.String(length=20), nullable=True),
        sa.Column("whatsapp_verified_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_notification_preferences_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_preferences_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            name="fk_notification_preferences_membership",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_preferences")),
        sa.UniqueConstraint(
            "workspace_id",
            "user_id",
            name="uq_notification_preferences_workspace_user",
        ),
    )
    op.create_index(
        op.f("ix_notification_preferences_user_id"),
        "notification_preferences",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_preferences_workspace_id"),
        "notification_preferences",
        ["workspace_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop workspace-scoped notification tables."""
    op.drop_index(op.f("ix_notification_preferences_workspace_id"), table_name="notification_preferences")
    op.drop_index(op.f("ix_notification_preferences_user_id"), table_name="notification_preferences")
    op.drop_table("notification_preferences")
    op.drop_index(op.f("ix_notification_deliveries_workspace_id"), table_name="notification_deliveries")
    op.drop_index("ix_notification_deliveries_workspace_created", table_name="notification_deliveries")
    op.drop_index(op.f("ix_notification_deliveries_notification_type"), table_name="notification_deliveries")
    op.drop_index(op.f("ix_notification_deliveries_delivery_status"), table_name="notification_deliveries")
    op.drop_index(op.f("ix_notification_deliveries_correlation_id"), table_name="notification_deliveries")
    op.drop_table("notification_deliveries")
