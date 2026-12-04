import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.approval import ApprovalStatus
from app.schemas.approval import (
    ApprovalApproveRequest,
    ApprovalCancelRequest,
    ApprovalCreateRequest,
    ApprovalDetailResponse,
    ApprovalListResponse,
    ApprovalRejectRequest,
)
from app.services.approval import (
    ApprovalConflictError,
    ApprovalEligibilityError,
    ApprovalNotFoundError,
    create_approval_for_workflow,
    decide_approval,
    get_approval_detail,
    list_approvals_for_request,
)
from app.services.request import RequestNotFoundError

router = APIRouter(prefix="/api", tags=["approvals"])


@router.post(
    "/requests/{request_id}/approvals",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a human approval request for an eligible workflow recommendation",
)
def create_approval_endpoint(
    request_id: uuid.UUID,
    payload: ApprovalCreateRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_CREATE, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApprovalDetailResponse:
    """Create a pending approval pinned to a single eligible workspace workflow run."""
    try:
        return create_approval_for_workflow(
            db,
            request_id=request_id,
            workspace_id=actor.workspace_id,
            payload=payload,
            actor=actor,
            settings=settings,
        )
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Request not found.",
        ) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ApprovalEligibilityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist approval request.",
        ) from exc


@router.get(
    "/requests/{request_id}/approvals",
    response_model=ApprovalListResponse,
    status_code=status.HTTP_200_OK,
    summary="List approval requests for an operational request",
)
def list_request_approvals_endpoint(
    request_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> ApprovalListResponse:
    """Return all approval records for a workspace request ordered newest-first."""
    try:
        items, total = list_approvals_for_request(
            db,
            request_id=request_id,
            workspace_id=actor.workspace_id,
        )
        return ApprovalListResponse(items=items, total=total)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Request not found.",
        ) from exc


@router.get(
    "/approvals/{approval_id}",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get approval details, pinned workflow evidence, and immutable audit history",
)
def get_approval_endpoint(
    approval_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Return full details for a single workspace-scoped approval request."""
    try:
        return get_approval_detail(
            db,
            approval_id=approval_id,
            workspace_id=actor.workspace_id,
        )
    except ApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


def _handle_decision_endpoint(
    db: Session,
    *,
    approval_id: uuid.UUID,
    actor: ActorContext,
    target_status: ApprovalStatus,
    payload: ApprovalApproveRequest | ApprovalRejectRequest | ApprovalCancelRequest,
) -> ApprovalDetailResponse:
    try:
        return decide_approval(
            db,
            approval_id=approval_id,
            workspace_id=actor.workspace_id,
            target_status=target_status,
            payload=payload,
            actor=actor,
        )
    except ApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist approval decision.",
        ) from exc


@router.post(
    "/approvals/{approval_id}/approve",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve a pending AI workflow recommendation (one-time decision)",
)
def approve_approval_endpoint(
    approval_id: uuid.UUID,
    payload: ApprovalApproveRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_DECIDE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Record a one-time human approval decision."""
    return _handle_decision_endpoint(
        db,
        approval_id=approval_id,
        actor=actor,
        target_status=ApprovalStatus.APPROVED,
        payload=payload,
    )


@router.post(
    "/approvals/{approval_id}/reject",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject a pending AI workflow recommendation (one-time decision)",
)
def reject_approval_endpoint(
    approval_id: uuid.UUID,
    payload: ApprovalRejectRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_DECIDE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Record a one-time human rejection decision with required comment."""
    return _handle_decision_endpoint(
        db,
        approval_id=approval_id,
        actor=actor,
        target_status=ApprovalStatus.REJECTED,
        payload=payload,
    )


@router.post(
    "/approvals/{approval_id}/cancel",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel a pending approval request",
)
def cancel_approval_endpoint(
    approval_id: uuid.UUID,
    payload: ApprovalCancelRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.APPROVAL_CANCEL, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Cancel a pending approval before a human approve/reject decision occurs."""
    return _handle_decision_endpoint(
        db,
        approval_id=approval_id,
        actor=actor,
        target_status=ApprovalStatus.CANCELLED,
        payload=payload,
    )
