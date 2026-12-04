"""enforce workspace NOT NULL, workspace-scoped uniqueness, and composite foreign keys

Revision ID: b8c4e2f10a30
Revises: a3b7c1d94e20
Create Date: 2026-11-29 23:56:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "b8c4e2f10a30"
down_revision: Union[str, Sequence[str], None] = "a3b7c1d94e20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES_FOR_WORKSPACE = (
    "requests",
    "knowledge_documents",
    "knowledge_chunks",
    "request_workflow_runs",
    "approval_requests",
    "approval_audit_logs",
    "tool_executions",
    "execution_audit_logs",
)


def upgrade() -> None:
    """Enforce NOT NULL workspace_id, workspace-scoped uniqueness, and composite FKs."""
    for table_name in _TABLES_FOR_WORKSPACE:
        op.alter_column(table_name, "workspace_id", nullable=False)
        op.create_index(
            op.f(f"ix_{table_name}_workspace_id"),
            table_name,
            ["workspace_id"],
            unique=False,
        )
        op.create_foreign_key(
            op.f(f"fk_{table_name}_workspace_id_workspaces"),
            table_name,
            "workspaces",
            ["workspace_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    # Additional workspace-scoped query indexes
    op.create_index(
        "ix_requests_workspace_id_created_at",
        "requests",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_knowledge_documents_workspace_id_created_at",
        "knowledge_documents",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_knowledge_documents_workspace_content_hash",
        "knowledge_documents",
        ["workspace_id", "content_hash"],
        unique=True,
        postgresql_where=sa.text("processing_status != 'failed'"),
    )
    op.create_index(
        "ix_knowledge_chunks_workspace_document",
        "knowledge_chunks",
        ["workspace_id", "document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_request_workflow_runs_correlation_id"),
        "request_workflow_runs",
        ["correlation_id"],
        unique=False,
    )
    op.create_index(
        "ix_request_workflow_runs_workspace_request",
        "request_workflow_runs",
        ["workspace_id", "request_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_requests_workspace_request",
        "approval_requests",
        ["workspace_id", "request_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_audit_logs_workspace_approval",
        "approval_audit_logs",
        ["workspace_id", "approval_id"],
        unique=False,
    )
    op.create_index(
        "ix_tool_executions_workspace_request",
        "tool_executions",
        ["workspace_id", "request_id"],
        unique=False,
    )
    op.create_index(
        "ix_execution_audit_logs_workspace_execution",
        "execution_audit_logs",
        ["workspace_id", "execution_id"],
        unique=False,
    )

    # Replace global execution idempotency uniqueness with workspace-scoped uniqueness
    op.drop_constraint(
        "uq_tool_executions_idempotency_key",
        "tool_executions",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_tool_executions_workspace_idempotency_key",
        "tool_executions",
        ["workspace_id", "idempotency_key"],
    )

    # Parent composite unique targets required by PostgreSQL composite FKs
    op.create_unique_constraint(
        "uq_requests_id_workspace",
        "requests",
        ["id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_knowledge_documents_id_workspace",
        "knowledge_documents",
        ["id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_request_workflow_runs_id_workspace",
        "request_workflow_runs",
        ["id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_request_workflow_runs_id_req_workspace",
        "request_workflow_runs",
        ["id", "request_id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_approval_requests_id_req_ws",
        "approval_requests",
        ["id", "request_id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_approval_requests_id_req_run_ws",
        "approval_requests",
        ["id", "request_id", "workflow_run_id", "workspace_id"],
    )
    op.create_unique_constraint(
        "uq_tool_executions_id_req_ws",
        "tool_executions",
        ["id", "request_id", "workspace_id"],
    )

    # Drop legacy single-column child->parent FKs and replace with composite FKs
    op.drop_constraint(
        op.f("fk_knowledge_chunks_document_id_knowledge_documents"),
        "knowledge_chunks",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_knowledge_chunks_document_workspace",
        "knowledge_chunks",
        "knowledge_documents",
        ["document_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        op.f("fk_request_workflow_runs_request_id_requests"),
        "request_workflow_runs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_request_workflow_runs_request_workspace",
        "request_workflow_runs",
        "requests",
        ["request_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        op.f("fk_approval_requests_request_id_requests"),
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_approval_requests_workflow_run_id_request_workflow_runs"),
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_approval_requests_superseded_by_workflow_run_id_request_workflow_runs"),
        "approval_requests",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_approval_requests_request_workspace",
        "approval_requests",
        "requests",
        ["request_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_approval_requests_run_req_workspace",
        "approval_requests",
        "request_workflow_runs",
        ["workflow_run_id", "request_id", "workspace_id"],
        ["id", "request_id", "workspace_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_approval_requests_superseded_run_req_workspace",
        "approval_requests",
        "request_workflow_runs",
        ["superseded_by_workflow_run_id", "request_id", "workspace_id"],
        ["id", "request_id", "workspace_id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        op.f("fk_approval_audit_logs_approval_id_approval_requests"),
        "approval_audit_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_approval_audit_logs_request_id_requests"),
        "approval_audit_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_approval_audit_logs_workflow_run_id_request_workflow_runs"),
        "approval_audit_logs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_approval_audit_logs_approval_req_run_ws",
        "approval_audit_logs",
        "approval_requests",
        ["approval_id", "request_id", "workflow_run_id", "workspace_id"],
        ["id", "request_id", "workflow_run_id", "workspace_id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        op.f("fk_tool_executions_approval_id_approval_requests"),
        "tool_executions",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_tool_executions_request_id_requests"),
        "tool_executions",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_tool_executions_workflow_run_id_request_workflow_runs"),
        "tool_executions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_tool_executions_request_workspace",
        "tool_executions",
        "requests",
        ["request_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_tool_executions_approval_req_run_ws",
        "tool_executions",
        "approval_requests",
        ["approval_id", "request_id", "workflow_run_id", "workspace_id"],
        ["id", "request_id", "workflow_run_id", "workspace_id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        op.f("fk_execution_audit_logs_approval_id_approval_requests"),
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_execution_audit_logs_execution_id_tool_executions"),
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_execution_audit_logs_request_id_requests"),
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_execution_audit_logs_exec_req_ws",
        "execution_audit_logs",
        "tool_executions",
        ["execution_id", "request_id", "workspace_id"],
        ["id", "request_id", "workspace_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_execution_audit_logs_approval_req_ws",
        "execution_audit_logs",
        "approval_requests",
        ["approval_id", "request_id", "workspace_id"],
        ["id", "request_id", "workspace_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Restore single-column FKs, global idempotency constraint, and nullable workspace_id."""
    op.drop_constraint(
        "fk_execution_audit_logs_approval_req_ws",
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_execution_audit_logs_exec_req_ws",
        "execution_audit_logs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_execution_audit_logs_request_id_requests"),
        "execution_audit_logs",
        "requests",
        ["request_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_execution_audit_logs_execution_id_tool_executions"),
        "execution_audit_logs",
        "tool_executions",
        ["execution_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_execution_audit_logs_approval_id_approval_requests"),
        "execution_audit_logs",
        "approval_requests",
        ["approval_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "fk_tool_executions_approval_req_run_ws",
        "tool_executions",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_tool_executions_request_workspace",
        "tool_executions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_tool_executions_workflow_run_id_request_workflow_runs"),
        "tool_executions",
        "request_workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_tool_executions_request_id_requests"),
        "tool_executions",
        "requests",
        ["request_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_tool_executions_approval_id_approval_requests"),
        "tool_executions",
        "approval_requests",
        ["approval_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "fk_approval_audit_logs_approval_req_run_ws",
        "approval_audit_logs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_approval_audit_logs_workflow_run_id_request_workflow_runs"),
        "approval_audit_logs",
        "request_workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_approval_audit_logs_request_id_requests"),
        "approval_audit_logs",
        "requests",
        ["request_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_approval_audit_logs_approval_id_approval_requests"),
        "approval_audit_logs",
        "approval_requests",
        ["approval_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "fk_approval_requests_superseded_run_req_workspace",
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_approval_requests_run_req_workspace",
        "approval_requests",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_approval_requests_request_workspace",
        "approval_requests",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_approval_requests_superseded_by_workflow_run_id_request_workflow_runs"),
        "approval_requests",
        "request_workflow_runs",
        ["superseded_by_workflow_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_approval_requests_workflow_run_id_request_workflow_runs"),
        "approval_requests",
        "request_workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_approval_requests_request_id_requests"),
        "approval_requests",
        "requests",
        ["request_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "fk_request_workflow_runs_request_workspace",
        "request_workflow_runs",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_request_workflow_runs_request_id_requests"),
        "request_workflow_runs",
        "requests",
        ["request_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_knowledge_chunks_document_workspace",
        "knowledge_chunks",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_knowledge_chunks_document_id_knowledge_documents"),
        "knowledge_chunks",
        "knowledge_documents",
        ["document_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "uq_tool_executions_id_req_ws", "tool_executions", type_="unique"
    )
    op.drop_constraint(
        "uq_approval_requests_id_req_run_ws", "approval_requests", type_="unique"
    )
    op.drop_constraint(
        "uq_approval_requests_id_req_ws", "approval_requests", type_="unique"
    )
    op.drop_constraint(
        "uq_request_workflow_runs_id_req_workspace",
        "request_workflow_runs",
        type_="unique",
    )
    op.drop_constraint(
        "uq_request_workflow_runs_id_workspace",
        "request_workflow_runs",
        type_="unique",
    )
    op.drop_constraint(
        "uq_knowledge_documents_id_workspace",
        "knowledge_documents",
        type_="unique",
    )
    op.drop_constraint("uq_requests_id_workspace", "requests", type_="unique")

    op.drop_constraint(
        "uq_tool_executions_workspace_idempotency_key",
        "tool_executions",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_tool_executions_idempotency_key",
        "tool_executions",
        ["idempotency_key"],
    )

    op.drop_index(
        "ix_execution_audit_logs_workspace_execution",
        table_name="execution_audit_logs",
    )
    op.drop_index(
        "ix_tool_executions_workspace_request", table_name="tool_executions"
    )
    op.drop_index(
        "ix_approval_audit_logs_workspace_approval",
        table_name="approval_audit_logs",
    )
    op.drop_index(
        "ix_approval_requests_workspace_request", table_name="approval_requests"
    )
    op.drop_index(
        "ix_request_workflow_runs_workspace_request",
        table_name="request_workflow_runs",
    )
    op.drop_index(
        op.f("ix_request_workflow_runs_correlation_id"),
        table_name="request_workflow_runs",
    )
    op.drop_index(
        "ix_knowledge_chunks_workspace_document", table_name="knowledge_chunks"
    )
    op.drop_index(
        "uq_knowledge_documents_workspace_content_hash",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_workspace_id_created_at",
        table_name="knowledge_documents",
    )
    op.drop_index("ix_requests_workspace_id_created_at", table_name="requests")

    for table_name in reversed(_TABLES_FOR_WORKSPACE):
        op.drop_constraint(
            op.f(f"fk_{table_name}_workspace_id_workspaces"),
            table_name,
            type_="foreignkey",
        )
        op.drop_index(
            op.f(f"ix_{table_name}_workspace_id"),
            table_name=table_name,
        )
        op.alter_column(table_name, "workspace_id", nullable=True)
