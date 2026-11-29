"""add request_workflow_runs table

Revision ID: 2a9e7f4b1c30
Revises: 8b4c9e2a1d10
Create Date: 2026-11-28 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "2a9e7f4b1c30"
down_revision: Union[str, Sequence[str], None] = "8b4c9e2a1d10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create request_workflow_runs table for OPS-006 LangGraph workflow persistence."""
    op.create_table(
        "request_workflow_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column(
            "workflow_status",
            sa.Enum(
                "completed",
                "failed",
                name="workflow_run_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("analysis_summary", sa.Text(), nullable=True),
        sa.Column(
            "suggested_category",
            sa.Enum(
                "access_request",
                "technical_issue",
                "billing_issue",
                "information_request",
                "general_operations",
                name="workflow_suggested_category",
                native_enum=False,
                create_constraint=True,
                length=50,
            ),
            nullable=True,
        ),
        sa.Column(
            "suggested_priority",
            sa.Enum(
                "low",
                "medium",
                "high",
                "urgent",
                name="workflow_suggested_priority",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column("analysis_rationale", sa.Text(), nullable=True),
        sa.Column(
            "evidence_status",
            sa.Enum(
                "sufficient",
                "insufficient",
                "conflicting",
                name="workflow_evidence_status",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("evidence_summary", sa.Text(), nullable=True),
        sa.Column(
            "retrieved_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "recommendation_status",
            sa.Enum(
                "recommended",
                "needs_more_info",
                "escalate_review",
                name="workflow_recommendation_status",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("recommended_action", sa.Text(), nullable=True),
        sa.Column("recommendation_rationale", sa.Text(), nullable=True),
        sa.Column(
            "cited_source_chunk_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "human_review_required",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_request_workflow_runs_request_id_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_workflow_runs")),
    )
    op.create_index(
        op.f("ix_request_workflow_runs_created_at"),
        "request_workflow_runs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_request_workflow_runs_request_id"),
        "request_workflow_runs",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_request_workflow_runs_workflow_status"),
        "request_workflow_runs",
        ["workflow_status"],
        unique=False,
    )


def downgrade() -> None:
    """Drop request_workflow_runs table and its indexes."""
    op.drop_index(
        op.f("ix_request_workflow_runs_workflow_status"),
        table_name="request_workflow_runs",
    )
    op.drop_index(
        op.f("ix_request_workflow_runs_request_id"),
        table_name="request_workflow_runs",
    )
    op.drop_index(
        op.f("ix_request_workflow_runs_created_at"),
        table_name="request_workflow_runs",
    )
    op.drop_table("request_workflow_runs")
