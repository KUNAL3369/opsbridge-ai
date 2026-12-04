"""OPS-010D: Extend workspace_integration_policies with optional WhatsApp settings

Revision ID: g4b7c1d5e040
Revises: f3a6b0c4d930
Create Date: 2026-11-30 15:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "g4b7c1d5e040"
down_revision: Union[str, Sequence[str], None] = "f3a6b0c4d930"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add disabled-by-default WhatsApp integration policy columns."""
    op.add_column(
        "workspace_integration_policies",
        sa.Column(
            "external_whatsapp_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "workspace_integration_policies",
        sa.Column(
            "allowed_whatsapp_phones",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "workspace_integration_policies",
        sa.Column(
            "daily_whatsapp_limit",
            sa.Integer(),
            server_default="25",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_workspace_integration_policies_daily_whatsapp_limit_bounds"),
        "workspace_integration_policies",
        "daily_whatsapp_limit >= 1 AND daily_whatsapp_limit <= 1000",
    )


def downgrade() -> None:
    """Remove WhatsApp policy columns cleanly."""
    op.drop_constraint(
        op.f("ck_workspace_integration_policies_daily_whatsapp_limit_bounds"),
        "workspace_integration_policies",
        type_="check",
    )
    op.drop_column("workspace_integration_policies", "daily_whatsapp_limit")
    op.drop_column("workspace_integration_policies", "allowed_whatsapp_phones")
    op.drop_column("workspace_integration_policies", "external_whatsapp_enabled")
