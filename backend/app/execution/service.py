"""Controlled OPS-008 tool execution service.

Enforces:
- Uniform Phase A lifecycle persistence for both `read_only` and `simulated_write` tools.
- Pre-terminal / pre-disabled idempotency resolution under parent Request FOR UPDATE lock.
- Full 14-point backend authorization and one-time approval consumption for `simulated_write`.
- Mandatory PostgreSQL `db.rollback()` recovery on `IntegrityError` before follow-up SELECT lookups.
- Recovery-race-safe Phase C terminal persistence guarding `'interrupted'` executions.
"""

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import logging
import time
from typing import Any
import uuid

from pydantic import ValidationError
from sqlalchemy import asc, desc, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext
from app.auth.rbac import Permission, has_permission
from app.auth.service import PermissionDeniedError
from app.core.config import Settings, get_settings
from app.core.observability import get_current_correlation_uuid
from app.execution.registry import (
    ToolDefinition,
    get_registered_tool,
    list_registered_tools,
)
from app.execution.schemas import (
    ExecutionAuditLogResponse,
    ExecutionCreateRequest,
    ExecutionDetailResponse,
    ExecutionMarkInterruptedRequest,
    ExecutionResponse,
    ToolMetadataResponse,
)
from app.execution.tools import (
    AmbiguousExternalOutcomeError,
    ExecutionContext,
    ExternalToolDeliveryError,
    compute_approval_intent_fingerprint,
    contains_forbidden_secret_keys,
    get_external_provider_identity,
)
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionAuditLog,
    ExecutionStatus,
    ToolExecution,
    ToolRiskLevel,
)
from app.models.notifications import WorkspaceIntegrationPolicy
from app.models.request import Request
from app.models.workflow import RequestWorkflowRun
from app.notifications.service import dispatch_operational_event_notifications
from app.services.approval import (
    ApprovalConflictError,
    ApprovalEligibilityError,
    _get_latest_completed_workflow_run,
    _validate_workflow_run_eligibility,
)
from app.services.request import RequestNotFoundError, TERMINAL_STATUSES, get_request_by_id

logger = logging.getLogger(__name__)


class ExecutionServiceError(Exception):
    """Structured error carrying HTTP status and machine-readable error_code."""

    def __init__(self, *, status_code: int, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


def _is_tool_globally_enabled(tool: ToolDefinition, settings: Settings) -> bool:
    if not tool.enabled:
        return False
    if tool.name == "send_ops_email":
        return bool(
            settings.tools_external_email_enabled
            and settings.email_provider != "disabled"
        )
    if tool.name in {"send_whatsapp_ops_alert", "check_whatsapp_device_health"}:
        return bool(
            settings.tools_external_whatsapp_enabled
            and settings.whatsapp_provider != "disabled"
        )
    if tool.risk == ToolRiskLevel.EXTERNAL_WRITE:
        # Unknown external_write tool fails closed unless explicitly wired above.
        return False
    return True


def build_tool_metadata_response(
    tool: ToolDefinition,
    settings: Settings | None = None,
) -> ToolMetadataResponse:
    """Serialize static ToolDefinition metadata and schemas for API consumers."""
    resolved_settings = settings or get_settings()
    return ToolMetadataResponse(
        name=tool.name,
        description=tool.description,
        version=tool.version,
        risk_classification=tool.risk,
        requires_approval=tool.requires_approval,
        enabled=_is_tool_globally_enabled(tool, resolved_settings),
        input_schema=tool.input_model.model_json_schema(),
        output_schema=tool.output_model.model_json_schema(),
    )


def get_tool_metadata_list(
    settings: Settings | None = None,
) -> list[ToolMetadataResponse]:
    """Return metadata for all registered tools."""
    resolved_settings = settings or get_settings()
    return [
        build_tool_metadata_response(tool, resolved_settings)
        for tool in list_registered_tools()
    ]


def get_tool_metadata(
    tool_name: str,
    settings: Settings | None = None,
) -> ToolMetadataResponse:
    """Return metadata for a single registered tool or raise 404 tool_not_found."""
    tool = get_registered_tool(tool_name)
    if tool is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="tool_not_found",
            detail=f"Tool '{tool_name}' is not registered.",
        )
    return build_tool_metadata_response(tool, settings)


def _validate_idempotency_key(raw_key: str | None) -> str:
    if raw_key is None or not raw_key.strip():
        raise ExecutionServiceError(
            status_code=422,
            error_code="invalid_idempotency_key",
            detail="Idempotency-Key header is required and must not be empty.",
        )
    cleaned = raw_key.strip()
    if len(cleaned) > 128 or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ExecutionServiceError(
            status_code=422,
            error_code="invalid_idempotency_key",
            detail="Idempotency-Key header must be 1..128 printable characters.",
        )
    return cleaned


def compute_request_fingerprint(
    *,
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    tool_name: str,
    approval_id: uuid.UUID | None,
    normalized_arguments: dict[str, Any],
) -> str:
    """Compute canonical SHA-256 fingerprint for workspace-scoped idempotent matching."""
    canonical_payload = {
        "workspace_id": str(workspace_id),
        "request_id": str(request_id),
        "tool_name": tool_name,
        "approval_id": str(approval_id) if approval_id is not None else None,
        "arguments": normalized_arguments,
    }
    serialized = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _is_stale_timestamp(execution: ToolExecution, settings: Settings) -> bool:
    if execution.status != ExecutionStatus.RUNNING:
        return False
    elapsed_seconds = (datetime.now(UTC) - execution.started_at).total_seconds()
    return elapsed_seconds >= settings.execution_stale_after_seconds


def _to_execution_response(
    execution: ToolExecution,
    settings: Settings,
) -> ExecutionResponse:
    stale = _is_stale_timestamp(execution, settings)
    base = ExecutionResponse.model_validate(execution)
    return base.model_copy(
        update={
            "is_stale_timestamp": stale,
            "recovery_eligible": stale,
        }
    )


def _to_execution_detail(
    db: Session,
    execution: ToolExecution,
    settings: Settings,
) -> ExecutionDetailResponse:
    audit_stmt = (
        select(ExecutionAuditLog)
        .where(
            ExecutionAuditLog.execution_id == execution.id,
            ExecutionAuditLog.workspace_id == execution.workspace_id,
        )
        .order_by(asc(ExecutionAuditLog.created_at), asc(ExecutionAuditLog.id))
    )
    audit_rows = list(db.scalars(audit_stmt).all())
    summary = _to_execution_response(execution, settings)
    return ExecutionDetailResponse(
        **summary.model_dump(),
        audit_history=[
            ExecutionAuditLogResponse.model_validate(row) for row in audit_rows
        ],
    )


def _resolve_existing_by_idempotency(
    db: Session,
    *,
    existing: ToolExecution,
    expected_fingerprint: str,
    settings: Settings,
) -> tuple[ExecutionDetailResponse, bool]:
    if existing.request_fingerprint != expected_fingerprint:
        raise ExecutionServiceError(
            status_code=409,
            error_code="idempotency_conflict",
            detail=(
                "Idempotency-Key was already used with a different request, tool, approval, or arguments."
            ),
        )
    if existing.status == ExecutionStatus.RUNNING:
        raise ExecutionServiceError(
            status_code=409,
            error_code="execution_in_progress",
            detail="An execution with this Idempotency-Key is currently in progress.",
        )
    return _to_execution_detail(db, existing, settings), True


def _authorize_write_execution(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    request_record: Request,
    approval_id: uuid.UUID | None,
    tool: ToolDefinition,
    normalized_arguments: dict[str, Any],
    settings: Settings,
) -> tuple[uuid.UUID, uuid.UUID]:
    request_id = request_record.id
    if approval_id is None:
        raise ExecutionServiceError(
            status_code=422,
            error_code="workflow_ineligible",
            detail="Write tool executions require an approved approval_id.",
        )

    approval = db.scalars(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if approval is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="approval_not_found",
            detail=f"Approval {approval_id} was not found.",
        )
    if approval.request_id != request_id:
        raise ExecutionServiceError(
            status_code=409,
            error_code="approval_not_approved",
            detail="Approval does not belong to the specified request.",
        )
    if approval.status != ApprovalStatus.APPROVED:
        raise ExecutionServiceError(
            status_code=409,
            error_code="approval_not_approved",
            detail=(
                f"Approval must have status 'approved' before execution (current status: '{approval.status.value}')."
            ),
        )

    if tool.risk == ToolRiskLevel.EXTERNAL_WRITE:
        # Strict verified-identity & separation-of-duties check for external side effects
        if (
            not approval.identity_verified
            or request_record.created_by_user_id is None
            or approval.created_by_user_id is None
            or approval.decided_by_user_id is None
            or request_record.created_by_user_id == approval.decided_by_user_id
        ):
            raise ExecutionServiceError(
                status_code=409,
                error_code="approval_identity_unverified",
                detail=(
                    "External-write execution requires verified independent requester and approver identities."
                ),
            )
        # Strict exact-argument, tool, risk, and sender binding verification
        current_provider_identity = get_external_provider_identity(tool.name, settings)
        expected_intent = compute_approval_intent_fingerprint(
            workspace_id=workspace_id,
            request_id=request_id,
            workflow_run_id=approval.workflow_run_id,
            tool_name=tool.name,
            tool_risk=tool.risk.value,
            normalized_arguments=normalized_arguments,
            provider_identity=current_provider_identity,
        )
        if (
            approval.bound_tool_name != tool.name
            or approval.bound_tool_risk != ToolRiskLevel.EXTERNAL_WRITE.value
            or not approval.bound_intent_fingerprint
            or not hmac.compare_digest(
                approval.bound_intent_fingerprint,
                expected_intent,
            )
        ):
            raise ExecutionServiceError(
                status_code=409,
                error_code="approval_binding_mismatch",
                detail=(
                    "Approval is not bound to this exact external tool, arguments, or provider configuration. Request a new approval."
                ),
            )
    elif (
        approval.bound_tool_risk == ToolRiskLevel.EXTERNAL_WRITE.value
        and approval.bound_tool_name != tool.name
    ):
        raise ExecutionServiceError(
            status_code=409,
            error_code="approval_binding_mismatch",
            detail="Approval bound for an external operation cannot be reused for a different tool.",
        )

    prior_execution = db.scalars(
        select(ToolExecution).where(
            ToolExecution.approval_id == approval.id,
            ToolExecution.workspace_id == workspace_id,
        )
    ).first()
    if prior_execution is not None:
        raise ExecutionServiceError(
            status_code=409,
            error_code="approval_consumed",
            detail="Approval has already been consumed by a prior execution.",
        )

    workflow_run = db.scalars(
        select(RequestWorkflowRun).where(
            RequestWorkflowRun.id == approval.workflow_run_id,
            RequestWorkflowRun.workspace_id == workspace_id,
        )
    ).first()
    if workflow_run is None:
        raise ExecutionServiceError(
            status_code=422,
            error_code="workflow_ineligible",
            detail="Associated workflow run was not found.",
        )

    latest_completed = _get_latest_completed_workflow_run(
        db,
        request_id=request_id,
        workspace_id=workspace_id,
    )
    try:
        _validate_workflow_run_eligibility(
            request_id=request_id,
            workspace_id=workspace_id,
            workflow_run=workflow_run,
            latest_completed_run=latest_completed,
        )
    except ApprovalConflictError as exc:
        raise ExecutionServiceError(
            status_code=409,
            error_code="stale_workflow",
            detail=str(exc),
        ) from exc
    except ApprovalEligibilityError as exc:
        raise ExecutionServiceError(
            status_code=422,
            error_code="workflow_ineligible",
            detail=str(exc),
        ) from exc

    return approval.id, workflow_run.id


def _enforce_workspace_external_policy(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    tool: ToolDefinition,
    normalized_arguments: dict[str, Any],
) -> None:
    policy = db.scalars(
        select(WorkspaceIntegrationPolicy).where(
            WorkspaceIntegrationPolicy.workspace_id == workspace_id
        )
    ).first()
    if tool.name == "send_ops_email":
        if policy is None or not policy.external_email_enabled:
            raise ExecutionServiceError(
                status_code=409,
                error_code="external_integration_disabled",
                detail="External email integration is not enabled for this workspace.",
            )
        to_email = str(normalized_arguments.get("to_email") or "").strip().lower()
        domain = to_email.split("@", 1)[1] if "@" in to_email else ""
        allowed_recipients = {
            str(item).strip().lower()
            for item in (policy.allowed_email_recipients or [])
            if str(item).strip()
        }
        allowed_domains = {
            str(item).strip().lower().lstrip("@")
            for item in (policy.allowed_email_domains or [])
            if str(item).strip()
        }
        if to_email not in allowed_recipients and domain not in allowed_domains:
            raise ExecutionServiceError(
                status_code=403,
                error_code="recipient_not_allowlisted",
                detail=(
                    "Target recipient is not permitted by this workspace's email allowlist."
                ),
            )
        since = datetime.now(UTC) - timedelta(hours=24)
        used_today = int(
            db.scalar(
                select(func.count(ToolExecution.id)).where(
                    ToolExecution.workspace_id == workspace_id,
                    ToolExecution.tool_name == "send_ops_email",
                    ToolExecution.created_at >= since,
                    ToolExecution.status != ExecutionStatus.FAILED,
                )
            )
            or 0
        )
        if used_today >= policy.daily_email_limit:
            raise ExecutionServiceError(
                status_code=429,
                error_code="external_quota_exceeded",
                detail="Workspace daily external email send quota exceeded.",
            )
    elif tool.name in {"send_whatsapp_ops_alert", "check_whatsapp_device_health"}:
        if policy is None or not policy.external_whatsapp_enabled:
            raise ExecutionServiceError(
                status_code=409,
                error_code="external_integration_disabled",
                detail="External WhatsApp integration is not enabled for this workspace.",
            )
        if tool.name == "send_whatsapp_ops_alert":
            target_phone = str(normalized_arguments.get("phone_e164") or "").strip()
            allowed_phones = {
                "".join(ch for ch in str(item) if ch.isdigit())
                for item in (policy.allowed_whatsapp_phones or [])
                if str(item).strip()
            }
            if not target_phone or target_phone not in allowed_phones:
                raise ExecutionServiceError(
                    status_code=403,
                    error_code="recipient_not_allowlisted",
                    detail=(
                        "Target phone number is not permitted by this workspace's WhatsApp allowlist."
                    ),
                )
            since = datetime.now(UTC) - timedelta(hours=24)
            used_today = int(
                db.scalar(
                    select(func.count(ToolExecution.id)).where(
                        ToolExecution.workspace_id == workspace_id,
                        ToolExecution.tool_name == "send_whatsapp_ops_alert",
                        ToolExecution.created_at >= since,
                        ToolExecution.status != ExecutionStatus.FAILED,
                    )
                )
                or 0
            )
            if used_today >= policy.daily_whatsapp_limit:
                raise ExecutionServiceError(
                    status_code=429,
                    error_code="external_quota_exceeded",
                    detail="Workspace daily WhatsApp alert send quota exceeded.",
                )


def execute_tool_for_request(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    idempotency_key: str | None,
    payload: ExecutionCreateRequest,
    settings: Settings,
    actor: ActorContext,
) -> tuple[ExecutionDetailResponse, bool]:
    """Execute a registered tool using uniform Phase A/B/C workspace-scoped persistence."""
    clean_key = _validate_idempotency_key(idempotency_key)

    tool = get_registered_tool(payload.tool_name)
    if tool is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="tool_not_found",
            detail=f"Tool '{payload.tool_name}' is not registered.",
        )

    if tool.risk == ToolRiskLevel.READ_ONLY:
        required_perm = Permission.EXECUTION_RUN_READ_ONLY
    elif tool.risk == ToolRiskLevel.SIMULATED_WRITE:
        required_perm = Permission.EXECUTION_RUN_WRITE
    elif tool.risk == ToolRiskLevel.EXTERNAL_WRITE:
        required_perm = Permission.EXECUTION_RUN_EXTERNAL_WRITE
    else:
        raise PermissionDeniedError(
            f"Unsupported tool risk classification '{tool.risk}'."
        )

    if not has_permission(actor.role, required_perm):
        raise PermissionDeniedError(
            f"Role '{actor.role.value}' is not permitted to run {tool.risk.value} tool '{tool.name}'."
        )

    forbidden_key = contains_forbidden_secret_keys(payload.arguments)
    if forbidden_key is not None:
        raise ExecutionServiceError(
            status_code=422,
            error_code="invalid_tool_arguments",
            detail=f"Forbidden credential-like field '{forbidden_key}' is not permitted in tool arguments.",
        )

    try:
        validated_input = tool.input_model.model_validate(payload.arguments)
    except ValidationError as exc:
        raise ExecutionServiceError(
            status_code=422,
            error_code="invalid_tool_arguments",
            detail=f"Invalid arguments for tool '{tool.name}': {exc.errors()[0]['msg']}",
        ) from exc

    normalized_arguments = validated_input.model_dump(mode="json")
    expected_fingerprint = compute_request_fingerprint(
        workspace_id=workspace_id,
        request_id=request_id,
        tool_name=tool.name,
        approval_id=payload.approval_id,
        normalized_arguments=normalized_arguments,
    )

    # Phase A Step 1: Lock parent Request row (scoped by workspace) and verify existence
    request_record = db.scalars(
        select(Request)
        .where(
            Request.id == request_id,
            Request.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if request_record is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="request_not_found",
            detail="Request not found.",
        )

    # Phase A Step 2: Check workspace-scoped Idempotency-Key BEFORE terminal-request and tool-enabled checks
    existing = db.scalars(
        select(ToolExecution).where(
            ToolExecution.workspace_id == workspace_id,
            ToolExecution.idempotency_key == clean_key,
        )
    ).first()
    if existing is not None:
        return _resolve_existing_by_idempotency(
            db,
            existing=existing,
            expected_fingerprint=expected_fingerprint,
            settings=settings,
        )

    # Phase A Step 3: Only for new executions, enforce request status, tool enabled, and risk policy
    if request_record.status in TERMINAL_STATUSES:
        raise ExecutionServiceError(
            status_code=409,
            error_code="terminal_request",
            detail=(
                f"Cannot execute tools for a request in terminal status '{request_record.status.value}'."
            ),
        )

    if not _is_tool_globally_enabled(tool, settings):
        raise ExecutionServiceError(
            status_code=409,
            error_code="tool_disabled",
            detail=f"Tool '{tool.name}' is currently disabled.",
        )

    if tool.risk == ToolRiskLevel.READ_ONLY:
        if payload.approval_id is not None:
            raise ExecutionServiceError(
                status_code=422,
                error_code="invalid_tool_arguments",
                detail="Read-only tools do not accept or consume an approval_id.",
            )
        if tool.name == "check_whatsapp_device_health":
            _enforce_workspace_external_policy(
                db,
                workspace_id=workspace_id,
                tool=tool,
                normalized_arguments=normalized_arguments,
            )
        resolved_approval_id: uuid.UUID | None = None
        resolved_workflow_run_id: uuid.UUID | None = None
    else:
        if tool.risk == ToolRiskLevel.EXTERNAL_WRITE:
            _enforce_workspace_external_policy(
                db,
                workspace_id=workspace_id,
                tool=tool,
                normalized_arguments=normalized_arguments,
            )
        resolved_approval_id, resolved_workflow_run_id = _authorize_write_execution(
            db,
            workspace_id=workspace_id,
            request_record=request_record,
            approval_id=payload.approval_id,
            tool=tool,
            normalized_arguments=normalized_arguments,
            settings=settings,
        )

    execution_id = uuid.uuid4()
    correlation_id = get_current_correlation_uuid()
    execution_record = ToolExecution(
        id=execution_id,
        workspace_id=workspace_id,
        request_id=request_id,
        approval_id=resolved_approval_id,
        workflow_run_id=resolved_workflow_run_id,
        tool_name=tool.name,
        tool_version=tool.version,
        tool_risk=tool.risk,
        status=ExecutionStatus.RUNNING,
        input_payload=normalized_arguments,
        output_payload=None,
        executed_by=actor.actor_label,
        executed_by_user_id=actor.user_id,
        identity_verified=True,
        idempotency_key=clean_key,
        request_fingerprint=expected_fingerprint,
        correlation_id=correlation_id,
        started_at=datetime.now(UTC),
    )

    try:
        db.add(execution_record)
        db.flush()
        db.add(
            ExecutionAuditLog(
                workspace_id=workspace_id,
                execution_id=execution_record.id,
                request_id=request_id,
                approval_id=resolved_approval_id,
                event_type=ExecutionAuditEventType.STARTED,
                from_status=None,
                to_status=ExecutionStatus.RUNNING,
                actor_name=actor.actor_label,
                actor_user_id=actor.user_id,
                identity_verified=True,
                message=f"Execution started for tool '{tool.name}' ({tool.risk.value}).",
            )
        )
        db.commit()
    except IntegrityError as exc:
        # Mandatory PostgreSQL transaction recovery: rollback BEFORE any follow-up SELECT
        db.rollback()
        existing_after_conflict = db.scalars(
            select(ToolExecution).where(
                ToolExecution.workspace_id == workspace_id,
                ToolExecution.idempotency_key == clean_key,
            )
        ).first()
        if existing_after_conflict is not None:
            return _resolve_existing_by_idempotency(
                db,
                existing=existing_after_conflict,
                expected_fingerprint=expected_fingerprint,
                settings=settings,
            )
        if resolved_approval_id is not None:
            existing_approval_exec = db.scalars(
                select(ToolExecution).where(
                    ToolExecution.workspace_id == workspace_id,
                    ToolExecution.approval_id == resolved_approval_id,
                )
            ).first()
            if existing_approval_exec is not None:
                raise ExecutionServiceError(
                    status_code=409,
                    error_code="approval_consumed",
                    detail="Approval has already been consumed by a prior execution.",
                ) from exc
        raise ExecutionServiceError(
            status_code=500,
            error_code="persistence_failed",
            detail="Failed to reserve tool execution.",
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception(
            "Failed Phase A persistence for request_id=%s tool=%s",
            request_id,
            tool.name,
        )
        raise ExecutionServiceError(
            status_code=500,
            error_code="persistence_failed",
            detail="Failed to persist tool execution.",
        ) from exc

    # Phase B: Execute synchronous deterministic handler outside DB locks
    context = ExecutionContext(
        workspace_id=workspace_id,
        execution_id=execution_id,
        request_id=request_id,
        workflow_run_id=resolved_workflow_run_id,
        approval_id=resolved_approval_id,
        correlation_id=correlation_id,
        tool_name=tool.name,
        tool_version=tool.version,
        settings=settings,
    )
    t_start = time.perf_counter()
    terminal_status: ExecutionStatus
    output_dict: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    audit_event_type: ExecutionAuditEventType
    audit_message: str

    try:
        raw_output = tool.handler(validated_input, context)
        validated_output = tool.output_model.model_validate(raw_output)
        dumped_output = validated_output.model_dump(mode="json")
        forbidden_out_key = contains_forbidden_secret_keys(dumped_output)
        if forbidden_out_key is not None:
            raise ValueError(
                f"Handler emitted forbidden credential field '{forbidden_out_key}'."
            )
        terminal_status = ExecutionStatus.SUCCEEDED
        output_dict = dumped_output
        audit_event_type = ExecutionAuditEventType.SUCCEEDED
        audit_message = f"Tool '{tool.name}' completed successfully."
    except AmbiguousExternalOutcomeError as exc:
        terminal_status = ExecutionStatus.UNKNOWN_OUTCOME
        error_code = exc.error_code
        error_message = exc.detail
        audit_event_type = ExecutionAuditEventType.UNKNOWN_OUTCOME
        audit_message = f"External tool '{tool.name}' returned ambiguous timeout outcome ({exc.error_code}); manual reconciliation required."
    except ExternalToolDeliveryError as exc:
        terminal_status = ExecutionStatus.FAILED
        error_code = exc.error_code
        error_message = exc.detail
        audit_event_type = ExecutionAuditEventType.FAILED
        audit_message = f"External tool '{tool.name}' failed safely before provider acceptance ({exc.error_code})."
    except ValidationError:
        terminal_status = ExecutionStatus.FAILED
        error_code = "invalid_tool_output"
        error_message = "Tool handler returned schema-invalid output."
        audit_event_type = ExecutionAuditEventType.FAILED
        audit_message = "Tool handler output failed schema validation."
    except Exception:
        terminal_status = ExecutionStatus.FAILED
        error_code = "tool_handler_error"
        error_message = "Tool handler execution failed safely."
        audit_event_type = ExecutionAuditEventType.FAILED
        audit_message = "Tool handler raised an unhandled exception."

    duration_ms = max(0, round((time.perf_counter() - t_start) * 1000))

    # Phase C: Lock Request -> ToolExecution, verify still 'running', persist once
    try:
        locked_request = db.scalars(
            select(Request)
            .where(
                Request.id == request_id,
                Request.workspace_id == workspace_id,
            )
            .with_for_update()
        ).first()
        locked_exec = db.scalars(
            select(ToolExecution)
            .where(
                ToolExecution.id == execution_id,
                ToolExecution.workspace_id == workspace_id,
            )
            .with_for_update()
        ).first()
        if locked_exec is None:
            db.rollback()
            raise ExecutionServiceError(
                status_code=500,
                error_code="persistence_failed",
                detail="Execution record vanished before completion persistence.",
            )
        if locked_exec.status != ExecutionStatus.RUNNING:
            # Recovery already transitioned to 'interrupted'; preserve state and audit history
            db.rollback()
            return _to_execution_detail(db, locked_exec, settings), False

        locked_exec.status = terminal_status
        locked_exec.output_payload = output_dict
        locked_exec.error_code = error_code
        locked_exec.error_message = error_message
        locked_exec.completed_at = datetime.now(UTC)
        locked_exec.duration_ms = duration_ms
        db.add(
            ExecutionAuditLog(
                workspace_id=workspace_id,
                execution_id=locked_exec.id,
                request_id=request_id,
                approval_id=resolved_approval_id,
                event_type=audit_event_type,
                from_status=ExecutionStatus.RUNNING,
                to_status=terminal_status,
                actor_name=actor.actor_label,
                actor_user_id=actor.user_id,
                identity_verified=True,
                message=audit_message,
            )
        )
        db.commit()
        db.refresh(locked_exec)
        logger.info(
            "execution_completed",
            extra={
                "execution_id": str(locked_exec.id),
                "request_id": str(request_id),
                "tool_name": tool.name,
                "tool_risk": tool.risk.value,
                "execution_status": terminal_status.value,
                "correlation_id": str(correlation_id),
            },
        )
    except ExecutionServiceError:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception(
            "Failed Phase C persistence for execution_id=%s",
            execution_id,
        )
        raise ExecutionServiceError(
            status_code=500,
            error_code="persistence_failed",
            detail="Failed to persist tool execution outcome.",
        ) from exc

    if terminal_status in {ExecutionStatus.SUCCEEDED, ExecutionStatus.FAILED}:
        event_type = (
            "execution_completed"
            if terminal_status == ExecutionStatus.SUCCEEDED
            else "execution_failed"
        )
        status_label = (
            "Execution Completed"
            if terminal_status == ExecutionStatus.SUCCEEDED
            else "Execution Failed"
        )
        req_creator_id = (
            locked_request.created_by_user_id if locked_request is not None else None
        )
        req_title = locked_request.title if locked_request is not None else tool.name
        recipients = [
            uid
            for uid in (req_creator_id, locked_exec.executed_by_user_id)
            if uid is not None
        ]
        dispatch_operational_event_notifications(
            db,
            settings=settings,
            workspace_id=workspace_id,
            event_type=event_type,
            event_category="execution",
            entity_id=locked_exec.id,
            request_id=request_id,
            request_title=req_title,
            status_label=status_label,
            summary_note=f"Tool '{tool.name}' ended with status '{terminal_status.value}'.",
            target_user_ids=recipients,
            correlation_id=correlation_id,
        )

    return _to_execution_detail(db, locked_exec, settings), False


def list_executions_for_request(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    settings: Settings,
) -> tuple[list[ExecutionResponse], int]:
    """List tool executions for an existing workspace request ordered newest-first."""
    try:
        get_request_by_id(db, request_id, workspace_id=workspace_id)
    except RequestNotFoundError as exc:
        raise ExecutionServiceError(
            status_code=404,
            error_code="request_not_found",
            detail="Request not found.",
        ) from exc

    stmt = (
        select(ToolExecution)
        .where(
            ToolExecution.request_id == request_id,
            ToolExecution.workspace_id == workspace_id,
        )
        .order_by(desc(ToolExecution.created_at), desc(ToolExecution.id))
    )
    rows = list(db.scalars(stmt).all())
    return [_to_execution_response(row, settings) for row in rows], len(rows)


def get_execution_detail(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    execution_id: uuid.UUID,
    settings: Settings,
) -> ExecutionDetailResponse:
    """Return full execution record and audit history scoped to a workspace."""
    execution = db.scalars(
        select(ToolExecution).where(
            ToolExecution.id == execution_id,
            ToolExecution.workspace_id == workspace_id,
        )
    ).first()
    if execution is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="execution_not_found",
            detail=f"Execution {execution_id} was not found.",
        )
    return _to_execution_detail(db, execution, settings)


def mark_execution_interrupted(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    execution_id: uuid.UUID,
    payload: ExecutionMarkInterruptedRequest,
    settings: Settings,
    actor: ActorContext,
) -> ExecutionDetailResponse:
    """Manually mark a stale 'running' workspace execution as 'interrupted' after verification."""
    if not has_permission(actor.role, Permission.EXECUTION_RECOVER):
        raise PermissionDeniedError(
            f"Role '{actor.role.value}' is not permitted to recover interrupted executions."
        )
    if not payload.confirm_process_inactive:
        raise ExecutionServiceError(
            status_code=422,
            error_code="recovery_confirmation_required",
            detail=(
                "Explicit confirmation (confirm_process_inactive=true) verifying no execution process remains active is required."
            ),
        )

    request_id = db.scalars(
        select(ToolExecution.request_id).where(
            ToolExecution.id == execution_id,
            ToolExecution.workspace_id == workspace_id,
        )
    ).first()
    if request_id is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="execution_not_found",
            detail=f"Execution {execution_id} was not found.",
        )

    # Consistent lock order: Request -> ToolExecution
    locked_request = db.scalars(
        select(Request)
        .where(
            Request.id == request_id,
            Request.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    execution = db.scalars(
        select(ToolExecution)
        .where(
            ToolExecution.id == execution_id,
            ToolExecution.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if execution is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="execution_not_found",
            detail=f"Execution {execution_id} was not found.",
        )

    if execution.status != ExecutionStatus.RUNNING:
        raise ExecutionServiceError(
            status_code=409,
            error_code="recovery_conflict",
            detail=(
                f"Execution is already in terminal status '{execution.status.value}' and cannot be marked interrupted."
            ),
        )

    if not _is_stale_timestamp(execution, settings):
        raise ExecutionServiceError(
            status_code=409,
            error_code="recovery_conflict",
            detail=(
                "Execution has not yet exceeded the stale age threshold and cannot be marked interrupted."
            ),
        )

    execution.status = ExecutionStatus.INTERRUPTED
    execution.error_code = "execution_interrupted"
    execution.error_message = payload.comment
    execution.completed_at = datetime.now(UTC)

    try:
        db.add(
            ExecutionAuditLog(
                workspace_id=workspace_id,
                execution_id=execution.id,
                request_id=execution.request_id,
                approval_id=execution.approval_id,
                event_type=ExecutionAuditEventType.INTERRUPTED,
                from_status=ExecutionStatus.RUNNING,
                to_status=ExecutionStatus.INTERRUPTED,
                actor_name=actor.actor_label,
                actor_user_id=actor.user_id,
                identity_verified=True,
                message=f"Operator confirmed process inactive: {payload.comment}",
            )
        )
        db.commit()
        db.refresh(execution)
    except SQLAlchemyError as exc:
        db.rollback()
        raise ExecutionServiceError(
            status_code=500,
            error_code="persistence_failed",
            detail="Failed to mark execution as interrupted.",
        ) from exc

    req_creator_id = (
        locked_request.created_by_user_id if locked_request is not None else None
    )
    req_title = locked_request.title if locked_request is not None else execution.tool_name
    recipients = [
        uid
        for uid in (req_creator_id, execution.executed_by_user_id)
        if uid is not None
    ]
    dispatch_operational_event_notifications(
        db,
        settings=settings,
        workspace_id=workspace_id,
        event_type="execution_interrupted",
        event_category="execution",
        entity_id=execution.id,
        request_id=execution.request_id,
        request_title=req_title,
        status_label="Execution Interrupted",
        summary_note=f"Tool '{execution.tool_name}' was marked interrupted by {actor.display_name}.",
        target_user_ids=recipients,
        correlation_id=execution.correlation_id,
    )

    return _to_execution_detail(db, execution, settings)
