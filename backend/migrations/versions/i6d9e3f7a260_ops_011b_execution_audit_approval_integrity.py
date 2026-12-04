"""OPS-011B: Enforce null-safe approval_id equality between execution_audit_logs and tool_executions

Revision ID: i6d9e3f7a260
Revises: h5c8d2e6f150
Create Date: 2026-11-30 15:10:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "i6d9e3f7a260"
down_revision: Union[str, Sequence[str], None] = "h5c8d2e6f150"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TRIGGER_UPGRADE_SQL = """
CREATE OR REPLACE FUNCTION validate_execution_audit_log_approval()
RETURNS TRIGGER AS $$
DECLARE
    parent_approval_id uuid;
BEGIN
    SELECT approval_id
    INTO parent_approval_id
    FROM tool_executions
    WHERE id = NEW.execution_id
      AND request_id = NEW.request_id
      AND workspace_id = NEW.workspace_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'execution_audit_logs references unknown or mismatched tool_execution'
            USING ERRCODE = '23503';
    END IF;

    IF NEW.approval_id IS DISTINCT FROM parent_approval_id THEN
        RAISE EXCEPTION
            'execution_audit_logs.approval_id must match parent tool_executions.approval_id'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_validate_execution_audit_log_approval ON execution_audit_logs;
CREATE TRIGGER trg_validate_execution_audit_log_approval
BEFORE INSERT ON execution_audit_logs
FOR EACH ROW
EXECUTE FUNCTION validate_execution_audit_log_approval();

CREATE OR REPLACE FUNCTION prevent_tool_execution_approval_drift()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.approval_id IS DISTINCT FROM OLD.approval_id THEN
        RAISE EXCEPTION
            'tool_executions.approval_id is immutable once created'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_tool_execution_approval_drift ON tool_executions;
CREATE TRIGGER trg_prevent_tool_execution_approval_drift
BEFORE UPDATE OF approval_id ON tool_executions
FOR EACH ROW
EXECUTE FUNCTION prevent_tool_execution_approval_drift();
"""

_TRIGGER_DOWNGRADE_SQL = """
DROP TRIGGER IF EXISTS trg_prevent_tool_execution_approval_drift ON tool_executions;
DROP FUNCTION IF EXISTS prevent_tool_execution_approval_drift();
DROP TRIGGER IF EXISTS trg_validate_execution_audit_log_approval ON execution_audit_logs;
DROP FUNCTION IF EXISTS validate_execution_audit_log_approval();
"""


def upgrade() -> None:
    """Inspect historical execution_audit_logs first, then enforce DB approval_id equality."""
    conn = op.get_bind()
    inconsistent_rows = conn.execute(
        sa.text(
            """
            SELECT eal.id, eal.execution_id, eal.approval_id AS audit_approval_id, te.approval_id AS exec_approval_id
            FROM execution_audit_logs eal
            LEFT JOIN tool_executions te
              ON te.id = eal.execution_id
             AND te.request_id = eal.request_id
             AND te.workspace_id = eal.workspace_id
            WHERE te.id IS NULL
               OR eal.approval_id IS DISTINCT FROM te.approval_id
            LIMIT 10
            """
        )
    ).fetchall()
    if inconsistent_rows:
        sample = ", ".join(str(row[0]) for row in inconsistent_rows)
        raise RuntimeError(
            f"Cannot enforce execution_audit_logs approval integrity: inconsistent historical rows found ({sample})."
        )

    op.execute(_TRIGGER_UPGRADE_SQL)


def downgrade() -> None:
    """Remove DB-level execution audit approval triggers."""
    op.execute(_TRIGGER_DOWNGRADE_SQL)
