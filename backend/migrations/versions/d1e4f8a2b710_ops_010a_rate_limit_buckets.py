"""OPS-010A: Add shared PostgreSQL rate_limit_buckets table

Revision ID: d1e4f8a2b710
Revises: c4d8e2a19f40
Create Date: 2026-11-30 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d1e4f8a2b710"
down_revision: Union[str, Sequence[str], None] = "c4d8e2a19f40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create shared rate_limit_buckets table for multi-worker auth throttling."""
    op.create_table(
        "rate_limit_buckets",
        sa.Column("bucket_key", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=40), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "hit_count >= 1",
            name=op.f("ck_rate_limit_buckets_positive_hit_count"),
        ),
        sa.PrimaryKeyConstraint("bucket_key", name=op.f("pk_rate_limit_buckets")),
    )
    op.create_index(
        op.f("ix_rate_limit_buckets_expires_at"),
        "rate_limit_buckets",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_rate_limit_buckets_scope"),
        "rate_limit_buckets",
        ["scope"],
        unique=False,
    )


def downgrade() -> None:
    """Drop shared rate_limit_buckets table."""
    op.drop_index(op.f("ix_rate_limit_buckets_scope"), table_name="rate_limit_buckets")
    op.drop_index(op.f("ix_rate_limit_buckets_expires_at"), table_name="rate_limit_buckets")
    op.drop_table("rate_limit_buckets")
