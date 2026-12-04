"""Workspace-scoped governance, workflow, execution, and audit list endpoints (OPS-013E/F)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission, get_permissions_for_role
from app.db.session import get_db
from app.models.approval import ApprovalAuditLog, ApprovalRequest
from app.models.execution import ExecutionAuditLog, ToolExecution
from app.models.request import Request as OperationalRequest
from app.models.workflow import RequestWorkflowRun

router = APIRouter(prefix="/api", tags=["governance"])


class WorkflowListItem(BaseModel):
    id: str
    request_id: str
    request_title: str
    workflow_status: str
    evidence_status: str | None
    recommendation_status: str | None
    created_at: datetime
    completed_at: datetime | None


class WorkflowListResponse(BaseModel):
    items: list[WorkflowListItem]
    total: int


class GovernanceApprovalItem(BaseModel):
    id: str
    request_id: str
    request_title: str
    status: str
    bound_tool_name: str | None
    bound_tool_risk: str | None
    created_by: str | None
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime


class GovernanceApprovalListResponse(BaseModel):
    items: list[GovernanceApprovalItem]
    total: int


class GovernanceExecutionItem(BaseModel):
    id: str
    request_id: str
    request_title: str
    tool_name: str
    tool_risk: str
    status: str
    executed_by: str | None
    duration_ms: int | None
    started_at: datetime
    completed_at: datetime | None


class GovernanceExecutionListResponse(BaseModel):
    items: list[GovernanceExecutionItem]
    total: int


class UnifiedAuditLogItem(BaseModel):
    id: str
    source: Literal["approval", "execution"]
    request_id: str
    event_type: str
    from_status: str | None
    to_status: str
    actor_name: str | None
    identity_verified: bool
    message: str | None
    created_at: datetime


class UnifiedAuditLogListResponse(BaseModel):
    items: list[UnifiedAuditLogItem]
    total: int


@router.get("/workflows", response_model=WorkflowListResponse)
def list_workspace_workflows(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(require_permission(Permission.WORKFLOW_READ, mutation=False)),
    db: Session = Depends(get_db),
) -> WorkflowListResponse:
    ws_id = actor.workspace_id
    total = int(
        db.scalar(
            select(func.count(RequestWorkflowRun.id)).where(
                RequestWorkflowRun.workspace_id == ws_id
            )
        )
        or 0
    )
    rows = db.execute(
        select(RequestWorkflowRun, OperationalRequest.title)
        .join(
            OperationalRequest,
            RequestWorkflowRun.request_id == OperationalRequest.id,
        )
        .where(RequestWorkflowRun.workspace_id == ws_id)
        .order_by(RequestWorkflowRun.created_at.desc(), RequestWorkflowRun.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = [
        WorkflowListItem(
            id=str(wf.id),
            request_id=str(wf.request_id),
            request_title=req_title,
            workflow_status=wf.workflow_status.value if hasattr(wf.workflow_status, "value") else str(wf.workflow_status),
            evidence_status=wf.evidence_status.value if wf.evidence_status and hasattr(wf.evidence_status, "value") else wf.evidence_status,
            recommendation_status=wf.recommendation_status.value if wf.recommendation_status and hasattr(wf.recommendation_status, "value") else wf.recommendation_status,
            created_at=wf.created_at,
            completed_at=wf.completed_at,
        )
        for wf, req_title in rows
    ]
    return WorkflowListResponse(items=items, total=total)


@router.get("/approvals", response_model=GovernanceApprovalListResponse)
def list_workspace_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(require_permission(Permission.APPROVAL_READ, mutation=False)),
    db: Session = Depends(get_db),
) -> GovernanceApprovalListResponse:
    ws_id = actor.workspace_id
    stmt = (
        select(ApprovalRequest, OperationalRequest.title)
        .join(
            OperationalRequest,
            ApprovalRequest.request_id == OperationalRequest.id,
        )
        .where(ApprovalRequest.workspace_id == ws_id)
    )
    count_stmt = select(func.count(ApprovalRequest.id)).where(
        ApprovalRequest.workspace_id == ws_id
    )
    if status_filter:
        stmt = stmt.where(ApprovalRequest.status == status_filter)
        count_stmt = count_stmt.where(ApprovalRequest.status == status_filter)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        stmt.order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = [
        GovernanceApprovalItem(
            id=str(app.id),
            request_id=str(app.request_id),
            request_title=req_title,
            status=app.status.value if hasattr(app.status, "value") else str(app.status),
            bound_tool_name=app.bound_tool_name,
            bound_tool_risk=app.bound_tool_risk,
            created_by=app.created_by,
            decided_by=app.decided_by,
            decided_at=app.decided_at,
            created_at=app.created_at,
        )
        for app, req_title in rows
    ]
    return GovernanceApprovalListResponse(items=items, total=total)


@router.get("/executions", response_model=GovernanceExecutionListResponse)
def list_workspace_executions(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(require_permission(Permission.EXECUTION_READ, mutation=False)),
    db: Session = Depends(get_db),
) -> GovernanceExecutionListResponse:
    ws_id = actor.workspace_id
    stmt = (
        select(ToolExecution, OperationalRequest.title)
        .join(
            OperationalRequest,
            ToolExecution.request_id == OperationalRequest.id,
        )
        .where(ToolExecution.workspace_id == ws_id)
    )
    count_stmt = select(func.count(ToolExecution.id)).where(
        ToolExecution.workspace_id == ws_id
    )
    if status_filter:
        stmt = stmt.where(ToolExecution.status == status_filter)
        count_stmt = count_stmt.where(ToolExecution.status == status_filter)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        stmt.order_by(ToolExecution.started_at.desc(), ToolExecution.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = [
        GovernanceExecutionItem(
            id=str(ex.id),
            request_id=str(ex.request_id),
            request_title=req_title,
            tool_name=ex.tool_name,
            tool_risk=ex.tool_risk.value if hasattr(ex.tool_risk, "value") else str(ex.tool_risk),
            status=ex.status.value if hasattr(ex.status, "value") else str(ex.status),
            executed_by=ex.executed_by,
            duration_ms=ex.duration_ms,
            started_at=ex.started_at,
            completed_at=ex.completed_at,
        )
        for ex, req_title in rows
    ]
    return GovernanceExecutionListResponse(items=items, total=total)


@router.get("/audit-logs", response_model=UnifiedAuditLogListResponse)
def list_workspace_audit_logs(
    limit: int = Query(default=50, ge=1, le=100),
    actor: ActorContext = Depends(require_permission(Permission.REQUEST_READ, mutation=False)),
    db: Session = Depends(get_db),
) -> UnifiedAuditLogListResponse:
    """Unified chronological audit feed with independent per-source authorization."""
    perms = get_permissions_for_role(actor.role)
    can_approval = Permission.APPROVAL_READ in perms
    can_execution = Permission.EXECUTION_READ in perms
    if not can_approval and not can_execution:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing approval:read or execution:read permission.",
        )

    ws_id = actor.workspace_id
    combined: list[UnifiedAuditLogItem] = []

    if can_approval:
        app_logs = db.scalars(
            select(ApprovalAuditLog)
            .where(ApprovalAuditLog.workspace_id == ws_id)
            .order_by(ApprovalAuditLog.created_at.desc(), ApprovalAuditLog.id.desc())
            .limit(limit)
        ).all()
        for log in app_logs:
            combined.append(
                UnifiedAuditLogItem(
                    id=f"app-{log.id}",
                    source="approval",
                    request_id=str(log.request_id),
                    event_type=log.event_type.value if hasattr(log.event_type, "value") else str(log.event_type),
                    from_status=log.from_status.value if log.from_status and hasattr(log.from_status, "value") else log.from_status,
                    to_status=log.to_status.value if hasattr(log.to_status, "value") else str(log.to_status),
                    actor_name=log.actor_name,
                    identity_verified=log.identity_verified,
                    message=log.comment,
                    created_at=log.created_at,
                )
            )

    if can_execution:
        exec_logs = db.scalars(
            select(ExecutionAuditLog)
            .where(ExecutionAuditLog.workspace_id == ws_id)
            .order_by(ExecutionAuditLog.created_at.desc(), ExecutionAuditLog.id.desc())
            .limit(limit)
        ).all()
        for log in exec_logs:
            combined.append(
                UnifiedAuditLogItem(
                    id=f"exec-{log.id}",
                    source="execution",
                    request_id=str(log.request_id),
                    event_type=log.event_type.value if hasattr(log.event_type, "value") else str(log.event_type),
                    from_status=log.from_status.value if log.from_status and hasattr(log.from_status, "value") else log.from_status,
                    to_status=log.to_status.value if hasattr(log.to_status, "value") else str(log.to_status),
                    actor_name=log.actor_name,
                    identity_verified=log.identity_verified,
                    message=log.message,
                    created_at=log.created_at,
                )
            )

    combined.sort(key=lambda item: (item.created_at, item.id), reverse=True)
    sliced = combined[:limit]
    return UnifiedAuditLogListResponse(items=sliced, total=len(sliced))
