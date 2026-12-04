"""Workspace-scoped operations dashboard summary endpoint (OPS-013C)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission, get_permissions_for_role
from app.db.session import get_db
from app.models.approval import ApprovalAuditLog, ApprovalRequest, ApprovalStatus
from app.models.execution import ExecutionAuditLog, ToolExecution
from app.models.knowledge import KnowledgeDocument
from app.models.request import Request as OperationalRequest, RequestStatus

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


class DashboardActivityItem(BaseModel):
    """Single recent operational activity item."""

    id: str
    source: Literal["request", "approval", "execution"]
    title: str
    status: str
    request_id: str
    timestamp: datetime


class DashboardSummaryResponse(BaseModel):
    """Permission-aware, workspace-scoped dashboard summary.

    Unauthorized sections are returned as null (never 0) so absence of
    permission is never conflated with zero records.
    """

    workspace_id: str
    requests_total: int | None = None
    requests_active: int | None = None
    requests_by_status: dict[str, int] | None = None
    requests_by_priority: dict[str, int] | None = None
    pending_approvals_count: int | None = None
    executions_by_status: dict[str, int] | None = None
    knowledge_documents_total: int | None = None
    knowledge_documents_completed: int | None = None
    recent_activity: list[DashboardActivityItem] = []


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get workspace-scoped operational dashboard metrics",
)
def get_dashboard_summary(
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    """Return workspace-scoped aggregate metrics filtered by actor permissions."""
    perms = get_permissions_for_role(actor.role)
    ws_id = actor.workspace_id

    requests_total: int | None = None
    requests_active: int | None = None
    requests_by_status: dict[str, int] | None = None
    requests_by_priority: dict[str, int] | None = None
    pending_approvals_count: int | None = None
    executions_by_status: dict[str, int] | None = None
    knowledge_documents_total: int | None = None
    knowledge_documents_completed: int | None = None
    activity_pool: list[DashboardActivityItem] = []

    if Permission.REQUEST_READ in perms:
        status_rows = db.execute(
            select(OperationalRequest.status, func.count(OperationalRequest.id))
            .where(OperationalRequest.workspace_id == ws_id)
            .group_by(OperationalRequest.status)
        ).all()
        requests_by_status = {
            (st.value if hasattr(st, "value") else str(st)): int(cnt)
            for st, cnt in status_rows
        }
        requests_total = sum(requests_by_status.values())
        terminal = {"resolved", "closed", "completed", "cancelled"}
        requests_active = sum(
            cnt for st, cnt in requests_by_status.items() if st not in terminal
        )

        priority_rows = db.execute(
            select(OperationalRequest.priority, func.count(OperationalRequest.id))
            .where(OperationalRequest.workspace_id == ws_id)
            .group_by(OperationalRequest.priority)
        ).all()
        requests_by_priority = {
            (pr.value if hasattr(pr, "value") else str(pr)): int(cnt)
            for pr, cnt in priority_rows
        }

        recent_reqs = db.scalars(
            select(OperationalRequest)
            .where(OperationalRequest.workspace_id == ws_id)
            .order_by(OperationalRequest.created_at.desc())
            .limit(5)
        ).all()
        for req in recent_reqs:
            activity_pool.append(
                DashboardActivityItem(
                    id=f"req-{req.id}",
                    source="request",
                    title=req.title,
                    status=req.status.value if hasattr(req.status, "value") else str(req.status),
                    request_id=str(req.id),
                    timestamp=req.created_at,
                )
            )

    if Permission.APPROVAL_READ in perms:
        pending_count = db.scalar(
            select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.workspace_id == ws_id,
                ApprovalRequest.status == ApprovalStatus.PENDING,
            )
        )
        pending_approvals_count = int(pending_count or 0)

        recent_app_logs = db.scalars(
            select(ApprovalAuditLog)
            .where(ApprovalAuditLog.workspace_id == ws_id)
            .order_by(ApprovalAuditLog.created_at.desc())
            .limit(5)
        ).all()
        for log in recent_app_logs:
            ev = log.event_type.value if hasattr(log.event_type, "value") else str(log.event_type)
            activity_pool.append(
                DashboardActivityItem(
                    id=f"app-{log.id}",
                    source="approval",
                    title=f"Approval {ev}",
                    status=log.to_status.value if hasattr(log.to_status, "value") else str(log.to_status),
                    request_id=str(log.request_id),
                    timestamp=log.created_at,
                )
            )

    if Permission.EXECUTION_READ in perms:
        exec_rows = db.execute(
            select(ToolExecution.status, func.count(ToolExecution.id))
            .where(ToolExecution.workspace_id == ws_id)
            .group_by(ToolExecution.status)
        ).all()
        executions_by_status = {
            (st.value if hasattr(st, "value") else str(st)): int(cnt)
            for st, cnt in exec_rows
        }

        recent_exec_logs = db.scalars(
            select(ExecutionAuditLog)
            .where(ExecutionAuditLog.workspace_id == ws_id)
            .order_by(ExecutionAuditLog.created_at.desc())
            .limit(5)
        ).all()
        for log in recent_exec_logs:
            ev = log.event_type.value if hasattr(log.event_type, "value") else str(log.event_type)
            activity_pool.append(
                DashboardActivityItem(
                    id=f"exec-{log.id}",
                    source="execution",
                    title=f"Execution {ev}",
                    status=log.to_status.value if hasattr(log.to_status, "value") else str(log.to_status),
                    request_id=str(log.request_id),
                    timestamp=log.created_at,
                )
            )

    if Permission.KNOWLEDGE_READ in perms:
        kb_rows = db.execute(
            select(
                KnowledgeDocument.processing_status,
                func.count(KnowledgeDocument.id),
            )
            .where(KnowledgeDocument.workspace_id == ws_id)
            .group_by(KnowledgeDocument.processing_status)
        ).all()
        kb_map = {
            (st.value if hasattr(st, "value") else str(st)): int(cnt)
            for st, cnt in kb_rows
        }
        knowledge_documents_total = sum(kb_map.values())
        knowledge_documents_completed = kb_map.get("completed", 0)

    activity_pool.sort(key=lambda item: item.timestamp, reverse=True)

    return DashboardSummaryResponse(
        workspace_id=str(ws_id),
        requests_total=requests_total,
        requests_active=requests_active,
        requests_by_status=requests_by_status,
        requests_by_priority=requests_by_priority,
        pending_approvals_count=pending_approvals_count,
        executions_by_status=executions_by_status,
        knowledge_documents_total=knowledge_documents_total,
        knowledge_documents_completed=knowledge_documents_completed,
        recent_activity=activity_pool[:10],
    )
