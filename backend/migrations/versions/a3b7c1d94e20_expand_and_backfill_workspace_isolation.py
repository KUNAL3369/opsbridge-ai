"""expand workspace_id across operational tables and backfill into default workspace

Revision ID: a3b7c1d94e20
Revises: 9a4c3e8d2b10
Create Date: 2026-11-29 23:55:00.000000

"""
from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "a3b7c1d94e20"
down_revision: Union[str, Sequence[str], None] = "9a4c3e8d2b10"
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
    """Add nullable workspace_id columns, ensure default workspace, and backfill safely."""
    conn = op.get_bind()

    candidate_default_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            "INSERT INTO workspaces (id, slug, name, is_active, created_by_user_id) "
            "VALUES (:id, 'default', 'Default Workspace', true, NULL) "
            "ON CONFLICT (slug) DO NOTHING"
        ),
        {"id": candidate_default_id},
    )
    default_ws_id = conn.execute(
        sa.text("SELECT id FROM workspaces WHERE slug = 'default'")
    ).scalar_one()

    for table_name in _TABLES_FOR_WORKSPACE:
        op.add_column(table_name, sa.Column("workspace_id", sa.Uuid(), nullable=True))

    op.add_column(
        "request_workflow_runs",
        sa.Column("correlation_id", sa.Uuid(), nullable=True),
    )

    # Backfill top-level tables
    conn.execute(
        sa.text("UPDATE requests SET workspace_id = :ws_id WHERE workspace_id IS NULL"),
        {"ws_id": default_ws_id},
    )
    conn.execute(
        sa.text(
            "UPDATE knowledge_documents SET workspace_id = :ws_id WHERE workspace_id IS NULL"
        ),
        {"ws_id": default_ws_id},
    )

    # Backfill child tables from parent workspace_id
    conn.execute(
        sa.text(
            "UPDATE knowledge_chunks kc SET workspace_id = kd.workspace_id "
            "FROM knowledge_documents kd "
            "WHERE kc.document_id = kd.id AND kc.workspace_id IS NULL"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE request_workflow_runs rw SET workspace_id = r.workspace_id "
            "FROM requests r "
            "WHERE rw.request_id = r.id AND rw.workspace_id IS NULL"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE approval_requests ar SET workspace_id = r.workspace_id "
            "FROM requests r "
            "WHERE ar.request_id = r.id AND ar.workspace_id IS NULL"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE tool_executions te SET workspace_id = r.workspace_id "
            "FROM requests r "
            "WHERE te.request_id = r.id AND te.workspace_id IS NULL"
        )
    )

    # Temporarily drop immutable audit triggers within this migration transaction
    # so existing historical audit rows can receive their parent workspace_id,
    # then recreate both triggers immediately.
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_approval_audit_log_mutation ON approval_audit_logs"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_execution_audit_log_mutation ON execution_audit_logs"
    )

    conn.execute(
        sa.text(
            "UPDATE approval_audit_logs aal SET workspace_id = ar.workspace_id "
            "FROM approval_requests ar "
            "WHERE aal.approval_id = ar.id AND aal.workspace_id IS NULL"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE execution_audit_logs eal SET workspace_id = te.workspace_id "
            "FROM tool_executions te "
            "WHERE eal.execution_id = te.id AND eal.workspace_id IS NULL"
        )
    )

    op.execute(
        """
        CREATE TRIGGER trg_prevent_approval_audit_log_mutation
        BEFORE UPDATE OR DELETE ON approval_audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_approval_audit_log_mutation();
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
    """Remove expanded workspace_id and correlation_id columns while keeping audit triggers."""
    op.drop_column("request_workflow_runs", "correlation_id")
    for table_name in reversed(_TABLES_FOR_WORKSPACE):
        op.drop_column(table_name, "workspace_id")
