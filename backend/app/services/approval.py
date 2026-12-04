"""Human approval lifecycle and immutable audit history service (OPS-007).

Important MVP Identity & Future OPS-008 Boundary:
- No authentication or RBAC is enabled yet; `created_by` and `decided_by` represent
  unverified self-reported operator labels (`identity_verified = False`).
- Future OPS-008 controlled execution MUST re-verify before executing that:
  1. An approval exists with `status == 'approved'`.
  2. The approval references the exact eligible completed workflow run.
  3. The approval has not already been consumed by a prior execution.
"""

from datetime import UTC, datetime
import logging
import uuid

from pydantic import ValidationError
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext
from app.auth.rbac import Permission
from app.auth.service import SelfApprovalForbiddenError
from app.core.config import Settings, get_settings
from app.core.observability import get_current_correlation_uuid
from app.models.approval import (
    ApprovalAuditEventType,
    ApprovalAuditLog,
    ApprovalRequest,
    ApprovalStatus,
)
from app.models.execution import ToolRiskLevel
from app.models.request import Request
from app.models.workflow import (
    RequestWorkflowRun,
    WorkflowEvidenceStatus,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)
from app.schemas.approval import (
    ApprovalApproveRequest,
    ApprovalAuditLogResponse,
    ApprovalCancelRequest,
    ApprovalCreateRequest,
    ApprovalDetailResponse,
    ApprovalRejectRequest,
    ApprovalResponse,
)
from app.notifications.service import dispatch_operational_event_notifications
from app.services.request import RequestNotFoundError, TERMINAL_STATUSES, get_request_by_id
from app.workflow.schemas import WorkflowEvidenceSource, WorkflowRunResponse

logger = logging.getLogger(__name__)


class ApprovalNotFoundError(Exception):
    """Raised when an approval or associated workflow run does not exist."""


class ApprovalEligibilityError(Exception):
    """Raised when a workflow run is ineligible for human approval creation."""


class ApprovalConflictError(Exception):
    """Raised on duplicate, terminal, stale, or concurrent approval state conflicts."""


def _get_latest_completed_workflow_run(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> RequestWorkflowRun | None:
    stmt = (
        select(RequestWorkflowRun)
        .where(
            RequestWorkflowRun.request_id == request_id,
            RequestWorkflowRun.workspace_id == workspace_id,
            RequestWorkflowRun.workflow_status == WorkflowRunStatus.COMPLETED,
        )
        .order_by(
            desc(RequestWorkflowRun.completed_at),
            desc(RequestWorkflowRun.created_at),
            desc(RequestWorkflowRun.id),
        )
        .limit(1)
    )
    return db.scalars(stmt).first()


def _validate_workflow_run_eligibility(
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
    workflow_run: RequestWorkflowRun,
    latest_completed_run: RequestWorkflowRun | None,
) -> None:
    if workflow_run.workspace_id != workspace_id:
        raise ApprovalEligibilityError(
            "Workflow run does not belong to the active workspace."
        )
    if workflow_run.request_id != request_id:
        raise ApprovalEligibilityError(
            "Workflow run does not belong to the specified request."
        )
    if workflow_run.workflow_status != WorkflowRunStatus.COMPLETED:
        raise ApprovalEligibilityError(
            "Only completed workflow runs can enter the approval lifecycle."
        )
    if workflow_run.recommendation_status != WorkflowRecommendationStatus.RECOMMENDED:
        raise ApprovalEligibilityError(
            "Only recommendations with status 'recommended' are eligible for human approval."
        )
    if workflow_run.evidence_status != WorkflowEvidenceStatus.SUFFICIENT:
        raise ApprovalEligibilityError(
            "Only recommendations with 'sufficient' evidence are eligible for human approval."
        )
    if not workflow_run.human_review_required:
        raise ApprovalEligibilityError(
            "Workflow run does not require human review."
        )
    if not workflow_run.recommended_action or not workflow_run.recommended_action.strip():
        raise ApprovalEligibilityError(
            "Workflow run is missing a recommended action."
        )

    raw_sources = workflow_run.retrieved_sources or []
    raw_cited = workflow_run.cited_source_chunk_ids or []
    if not raw_sources or not raw_cited:
        raise ApprovalEligibilityError(
            "Workflow recommendation lacks supporting retrieved sources or citations."
        )

    try:
        parsed_sources = [
            WorkflowEvidenceSource.model_validate(item) for item in raw_sources
        ]
        cited_uuids = [uuid.UUID(str(cid)) for cid in raw_cited]
    except (ValidationError, ValueError, TypeError) as exc:
        raise ApprovalEligibilityError(
            "Workflow run contains invalid source attribution metadata."
        ) from exc

    retrieved_by_chunk = {src.chunk_id: src for src in parsed_sources}
    for cid in cited_uuids:
        matched = retrieved_by_chunk.get(cid)
        if matched is None or not matched.document_id or not matched.chunk_id:
            raise ApprovalEligibilityError(
                "Workflow recommendation cites a chunk or document not present in retrieved sources."
            )

    if (
        latest_completed_run is not None
        and latest_completed_run.id != workflow_run.id
    ):
        raise ApprovalConflictError(
            "Workflow run has been superseded by a newer completed workflow run."
        )


def supersede_pending_approvals_for_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
    new_workflow_run_id: uuid.UUID,
) -> list[ApprovalRequest]:
    """Supersede any pending approvals for earlier runs inside the active locked transaction."""
    stmt = (
        select(ApprovalRequest)
        .where(
            ApprovalRequest.request_id == request_id,
            ApprovalRequest.workspace_id == workspace_id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
            ApprovalRequest.workflow_run_id != new_workflow_run_id,
        )
        .order_by(asc(ApprovalRequest.created_at), asc(ApprovalRequest.id))
        .with_for_update()
    )
    pending_list = list(db.scalars(stmt).all())
    if not pending_list:
        return []

    now = datetime.now(UTC)
    for approval in pending_list:
        approval.status = ApprovalStatus.SUPERSEDED
        approval.decided_at = now
        approval.superseded_by_workflow_run_id = new_workflow_run_id
        approval.decision_comment = (
            f"Superseded by newer workflow run {new_workflow_run_id}."
        )
        db.add(
            ApprovalAuditLog(
                workspace_id=approval.workspace_id,
                approval_id=approval.id,
                request_id=approval.request_id,
                workflow_run_id=approval.workflow_run_id,
                event_type=ApprovalAuditEventType.SUPERSEDED,
                from_status=ApprovalStatus.PENDING,
                to_status=ApprovalStatus.SUPERSEDED,
                actor_name=None,
                comment=(
                    f"Superseded by newer workflow run {new_workflow_run_id}."
                ),
            )
        )
    return pending_list


def _to_approval_detail(
    db: Session,
    approval: ApprovalRequest,
) -> ApprovalDetailResponse:
    workflow_run = db.scalars(
        select(RequestWorkflowRun).where(
            RequestWorkflowRun.id == approval.workflow_run_id,
            RequestWorkflowRun.workspace_id == approval.workspace_id,
        )
    ).first()
    if workflow_run is None:
        raise ApprovalNotFoundError("Associated workflow run not found.")

    audit_stmt = (
        select(ApprovalAuditLog)
        .where(
            ApprovalAuditLog.approval_id == approval.id,
            ApprovalAuditLog.workspace_id == approval.workspace_id,
        )
        .order_by(asc(ApprovalAuditLog.created_at), asc(ApprovalAuditLog.id))
    )
    audit_rows = list(db.scalars(audit_stmt).all())
    return ApprovalDetailResponse(
        **ApprovalResponse.model_validate(approval).model_dump(),
        workflow_run=WorkflowRunResponse.model_validate(workflow_run),
        audit_history=[
            ApprovalAuditLogResponse.model_validate(row) for row in audit_rows
        ],
    )


def create_approval_for_workflow(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
    payload: ApprovalCreateRequest,
    actor: ActorContext,
    settings: Settings | None = None,
) -> ApprovalDetailResponse:
    """Create a pending approval pinned to an exact eligible workspace workflow run."""
    resolved_settings = settings or get_settings()
    request_record = db.scalars(
        select(Request)
        .where(
            Request.id == request_id,
            Request.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if request_record is None:
        raise RequestNotFoundError(f"Request {request_id} was not found.")

    if request_record.status in TERMINAL_STATUSES:
        raise ApprovalConflictError(
            f"Cannot create an approval for a request in terminal status '{request_record.status.value}'."
        )

    workflow_run = db.scalars(
        select(RequestWorkflowRun).where(
            RequestWorkflowRun.id == payload.workflow_run_id,
            RequestWorkflowRun.workspace_id == workspace_id,
        )
    ).first()
    if workflow_run is None:
        raise ApprovalNotFoundError(
            f"Workflow run {payload.workflow_run_id} was not found."
        )

    latest_completed = _get_latest_completed_workflow_run(
        db,
        request_id=request_id,
        workspace_id=workspace_id,
    )
    _validate_workflow_run_eligibility(
        request_id=request_id,
        workspace_id=workspace_id,
        workflow_run=workflow_run,
        latest_completed_run=latest_completed,
    )

    existing = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.workflow_run_id == workflow_run.id,
            ApprovalRequest.workspace_id == workspace_id,
        )
    ).first()
    if existing is not None:
        raise ApprovalConflictError(
            f"An approval already exists for workflow run {workflow_run.id} "
            f"(current status: '{existing.status.value}'); generate a new workflow run to reconsider."
        )

    bound_tool_name: str | None = None
    bound_tool_risk: str | None = None
    bound_arguments: dict[str, object] | None = None
    bound_provider_identity: str | None = None
    bound_intent_fingerprint: str | None = None
    if payload.proposed_tool_name is not None:
        from app.execution.registry import get_registered_tool
        from app.execution.tools import (
            compute_approval_intent_fingerprint,
            contains_forbidden_secret_keys,
            get_external_provider_identity,
        )

        proposed_tool = get_registered_tool(payload.proposed_tool_name)
        if proposed_tool is None:
            raise ApprovalEligibilityError(
                f"Proposed tool '{payload.proposed_tool_name}' is not registered."
            )
        if proposed_tool.risk == ToolRiskLevel.READ_ONLY:
            raise ApprovalEligibilityError(
                "Read-only tools do not require human approval binding."
            )
        if (
            proposed_tool.risk == ToolRiskLevel.EXTERNAL_WRITE
            and request_record.created_by_user_id is None
        ):
            raise ApprovalEligibilityError(
                "Legacy requests without verified creator identity cannot approve external-write tools."
            )
        raw_args = payload.proposed_arguments if payload.proposed_arguments is not None else {}
        forbidden_key = contains_forbidden_secret_keys(raw_args)
        if forbidden_key is not None:
            raise ApprovalEligibilityError(
                f"Forbidden credential-like field '{forbidden_key}' is not permitted in proposed arguments."
            )
        try:
            validated_args = proposed_tool.input_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ApprovalEligibilityError(
                f"Invalid proposed arguments for tool '{proposed_tool.name}': {exc.errors()[0]['msg']}"
            ) from exc
        bound_tool_name = proposed_tool.name
        bound_tool_risk = proposed_tool.risk.value
        bound_arguments = validated_args.model_dump(mode="json")
        bound_provider_identity = get_external_provider_identity(
            proposed_tool.name,
            resolved_settings,
        )
        bound_intent_fingerprint = compute_approval_intent_fingerprint(
            workspace_id=workspace_id,
            request_id=request_id,
            workflow_run_id=workflow_run.id,
            tool_name=bound_tool_name,
            tool_risk=bound_tool_risk,
            normalized_arguments=bound_arguments,
            provider_identity=bound_provider_identity,
        )

    approval = ApprovalRequest(
        workspace_id=workspace_id,
        request_id=request_id,
        workflow_run_id=workflow_run.id,
        status=ApprovalStatus.PENDING,
        created_by=actor.actor_label,
        created_by_user_id=actor.user_id,
        identity_verified=True,
        bound_tool_name=bound_tool_name,
        bound_tool_risk=bound_tool_risk,
        bound_arguments=bound_arguments,
        bound_provider_identity=bound_provider_identity,
        bound_intent_fingerprint=bound_intent_fingerprint,
    )
    try:
        db.add(approval)
        db.flush()
        db.add(
            ApprovalAuditLog(
                workspace_id=workspace_id,
                approval_id=approval.id,
                request_id=request_id,
                workflow_run_id=workflow_run.id,
                event_type=ApprovalAuditEventType.CREATED,
                from_status=None,
                to_status=ApprovalStatus.PENDING,
                actor_name=actor.actor_label,
                actor_user_id=actor.user_id,
                identity_verified=True,
                comment="Approval request created for eligible workflow recommendation.",
            )
        )
        db.commit()
        db.refresh(approval)
        logger.info(
            "approval_created",
            extra={
                "approval_id": str(approval.id),
                "request_id": str(request_id),
                "workflow_run_id": str(workflow_run.id),
            },
        )
    except IntegrityError as exc:
        db.rollback()
        raise ApprovalConflictError(
            f"An approval already exists for workflow run {workflow_run.id}; "
            "generate a new workflow run to reconsider."
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        raise

    dispatch_operational_event_notifications(
        db,
        settings=get_settings(),
        workspace_id=workspace_id,
        event_type="approval_requested",
        event_category="approval",
        entity_id=approval.id,
        request_id=request_id,
        request_title=request_record.title,
        status_label="Approval Requested",
        summary_note=f"Action awaiting review: {workflow_run.recommended_action or 'Operational action'}",
        required_permission=Permission.APPROVAL_DECIDE,
        exclude_user_id=request_record.created_by_user_id,
        correlation_id=get_current_correlation_uuid(),
    )

    return _to_approval_detail(db, approval)


def list_approvals_for_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> tuple[list[ApprovalResponse], int]:
    """List all approvals for an existing workspace request ordered newest-first."""
    get_request_by_id(db, request_id, workspace_id=workspace_id)
    stmt = (
        select(ApprovalRequest)
        .where(
            ApprovalRequest.request_id == request_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
        .order_by(desc(ApprovalRequest.created_at), desc(ApprovalRequest.id))
    )
    rows = list(db.scalars(stmt).all())
    return [ApprovalResponse.model_validate(row) for row in rows], len(rows)


def get_approval_detail(
    db: Session,
    *,
    approval_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> ApprovalDetailResponse:
    """Return full approval detail within a workspace or raise ApprovalNotFoundError."""
    approval = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
    ).first()
    if approval is None:
        raise ApprovalNotFoundError(f"Approval {approval_id} was not found.")
    return _to_approval_detail(db, approval)


def decide_approval(
    db: Session,
    *,
    approval_id: uuid.UUID,
    workspace_id: uuid.UUID,
    target_status: ApprovalStatus,
    payload: ApprovalApproveRequest | ApprovalRejectRequest | ApprovalCancelRequest,
    actor: ActorContext,
) -> ApprovalDetailResponse:
    """Apply a one-time atomic decision (approved, rejected, cancelled) under row locking."""
    if target_status not in {
        ApprovalStatus.APPROVED,
        ApprovalStatus.REJECTED,
        ApprovalStatus.CANCELLED,
    }:
        raise ValueError(f"Unsupported decision target status '{target_status}'.")

    # Lookup request_id first (scoped by workspace) so lock order ALWAYS follows Request -> ApprovalRequest
    request_id = db.scalars(
        select(ApprovalRequest.request_id).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
    ).first()
    if request_id is None:
        raise ApprovalNotFoundError(f"Approval {approval_id} was not found.")

    locked_request = db.scalars(
        select(Request)
        .where(
            Request.id == request_id,
            Request.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if locked_request is None:
        raise ApprovalNotFoundError(f"Approval {approval_id} was not found.")

    approval = db.scalars(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if approval is None:
        raise ApprovalNotFoundError(f"Approval {approval_id} was not found.")

    if approval.status != ApprovalStatus.PENDING:
        raise ApprovalConflictError(
            f"Approval is already in terminal status '{approval.status.value}' and cannot be decided again."
        )

    latest_completed = _get_latest_completed_workflow_run(
        db,
        request_id=request_id,
        workspace_id=workspace_id,
    )
    if (
        latest_completed is not None
        and latest_completed.id != approval.workflow_run_id
    ):
        # Serialize staleness cleanly if an earlier run wasn't superseded yet
        now = datetime.now(UTC)
        approval.status = ApprovalStatus.SUPERSEDED
        approval.decided_at = now
        approval.superseded_by_workflow_run_id = latest_completed.id
        approval.decision_comment = (
            f"Superseded by newer workflow run {latest_completed.id}."
        )
        try:
            db.add(
                ApprovalAuditLog(
                    workspace_id=workspace_id,
                    approval_id=approval.id,
                    request_id=approval.request_id,
                    workflow_run_id=approval.workflow_run_id,
                    event_type=ApprovalAuditEventType.SUPERSEDED,
                    from_status=ApprovalStatus.PENDING,
                    to_status=ApprovalStatus.SUPERSEDED,
                    actor_name=None,
                    comment=(
                        f"Superseded by newer workflow run {latest_completed.id}."
                    ),
                )
            )
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
        raise ApprovalConflictError(
            f"Approval has been superseded by newer workflow run {latest_completed.id}."
        )

    if (
        target_status == ApprovalStatus.APPROVED
        and approval.bound_tool_risk == ToolRiskLevel.EXTERNAL_WRITE.value
        and (
            locked_request.created_by_user_id is None
            or approval.created_by_user_id is None
            or not approval.identity_verified
        )
    ):
        raise ApprovalEligibilityError(
            "External-write approvals require verified requester and approval-creator identities."
        )

    if (
        target_status == ApprovalStatus.APPROVED
        and locked_request.created_by_user_id is not None
        and locked_request.created_by_user_id == actor.user_id
    ):
        raise SelfApprovalForbiddenError()

    event_map = {
        ApprovalStatus.APPROVED: ApprovalAuditEventType.APPROVED,
        ApprovalStatus.REJECTED: ApprovalAuditEventType.REJECTED,
        ApprovalStatus.CANCELLED: ApprovalAuditEventType.CANCELLED,
    }
    now = datetime.now(UTC)
    approval.status = target_status
    approval.decided_by = actor.actor_label
    approval.decided_by_user_id = actor.user_id
    approval.identity_verified = True
    approval.decision_comment = payload.comment
    approval.decided_at = now

    try:
        db.add(
            ApprovalAuditLog(
                workspace_id=workspace_id,
                approval_id=approval.id,
                request_id=approval.request_id,
                workflow_run_id=approval.workflow_run_id,
                event_type=event_map[target_status],
                from_status=ApprovalStatus.PENDING,
                to_status=target_status,
                actor_name=actor.actor_label,
                actor_user_id=actor.user_id,
                identity_verified=True,
                comment=payload.comment,
            )
        )
        db.commit()
        db.refresh(approval)
        logger.info(
            "approval_decided",
            extra={
                "approval_id": str(approval.id),
                "request_id": str(approval.request_id),
                "decision": target_status.value,
            },
        )
    except SQLAlchemyError:
        db.rollback()
        raise

    if target_status in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}:
        recipients = [
            uid
            for uid in (locked_request.created_by_user_id, approval.created_by_user_id)
            if uid is not None
        ]
        dispatch_operational_event_notifications(
            db,
            settings=get_settings(),
            workspace_id=workspace_id,
            event_type=f"approval_{target_status.value}",
            event_category="approval",
            entity_id=approval.id,
            request_id=approval.request_id,
            request_title=locked_request.title,
            status_label=f"Approval {target_status.value.capitalize()}",
            summary_note=f"Decision recorded by {actor.display_name}.",
            target_user_ids=recipients,
            exclude_user_id=actor.user_id,
            correlation_id=get_current_correlation_uuid(),
        )

    return _to_approval_detail(db, approval)
