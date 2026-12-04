"""OPS-010E: Add password_recovery_tokens, otp_challenges, and user phone columns

Revision ID: h5c8d2e6f150
Revises: g4b7c1d5e040
Create Date: 2026-11-30 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "h5c8d2e6f150"
down_revision: Union[str, Sequence[str], None] = "g4b7c1d5e040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add password recovery tokens, HMAC-protected OTP challenges, and phone enrollment columns."""
    op.add_column("users", sa.Column("phone_e164", sa.String(length=20), nullable=True))
    op.add_column(
        "users",
        sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "password_recovery_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_password_recovery_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_recovery_tokens")),
        sa.UniqueConstraint(
            "token_hash",
            name="uq_password_recovery_tokens_token_hash",
        ),
    )
    op.create_index(
        op.f("ix_password_recovery_tokens_expires_at"),
        "password_recovery_tokens",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_password_recovery_tokens_user_active",
        "password_recovery_tokens",
        ["user_id", "consumed_at", "revoked_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_password_recovery_tokens_user_id"),
        "password_recovery_tokens",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "otp_challenges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("destination_masked", sa.String(length=120), nullable=False),
        sa.Column("otp_verifier_hmac", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name=op.f("ck_otp_challenges_non_negative_attempts"),
        ),
        sa.CheckConstraint(
            "max_attempts >= 1",
            name=op.f("ck_otp_challenges_positive_max_attempts"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_otp_challenges_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_otp_challenges")),
    )
    op.create_index(
        op.f("ix_otp_challenges_expires_at"),
        "otp_challenges",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_otp_challenges_user_id"),
        "otp_challenges",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_otp_challenges_user_purpose",
        "otp_challenges",
        ["user_id", "purpose", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop OTP challenges, password recovery tokens, and user phone enrollment columns."""
    op.drop_index("ix_otp_challenges_user_purpose", table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_user_id"), table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_expires_at"), table_name="otp_challenges")
    op.drop_table("otp_challenges")

    op.drop_index(op.f("ix_password_recovery_tokens_user_id"), table_name="password_recovery_tokens")
    op.drop_index("ix_password_recovery_tokens_user_active", table_name="password_recovery_tokens")
    op.drop_index(op.f("ix_password_recovery_tokens_expires_at"), table_name="password_recovery_tokens")
    op.drop_table("password_recovery_tokens")

    op.drop_column("users", "phone_verified_at")
    op.drop_column("users", "phone_e164")
