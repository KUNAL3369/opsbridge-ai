"""Controlled OPS-008 tool execution service.

Enforces:
- Uniform Phase A lifecycle persistence for both `read_only` and `simulated_write` tools.
- Pre-terminal / pre-disabled idempotency resolution under parent Request FOR UPDATE lock.
- Full 14-point backend authorization and one-time approval consumption for `simulated_write`.
- Mandatory PostgreSQL `db.rollback()` recovery on `IntegrityError` before follow-up SELECT lookups.
- Recovery-race-safe Phase C terminal persistence guarding `'interrupted'` executions.
"""

from datetime import UTC, datetime
import hashlib
import json
import logging
import time
from typing import Any
import uuid

from pydantic import ValidationError
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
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
from app.execution.tools import ExecutionContext, contains_forbidden_secret_keys
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionAuditLog,
    ExecutionStatus,
    ToolExecution,
    ToolRiskLevel,
)
from app.models.request import Request
from app.models.workflow import RequestWorkflowRun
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


def build_tool_metadata_response(tool: ToolDefinition) -> ToolMetadataResponse:
    """Serialize static ToolDefinition metadata and schemas for API consumers."""
    return ToolMetadataResponse(
        name=tool.name,
        description=tool.description,
        version=tool.version,
        risk_classification=tool.risk,
        requires_approval=tool.requires_approval,
        enabled=tool.enabled,
        input_schema=tool.input_model.model_json_schema(),
        output_schema=tool.output_model.model_json_schema(),
    )


def get_tool_metadata_list() -> list[ToolMetadataResponse]:
    """Return metadata for all registered tools."""
    return [build_tool_metadata_response(tool) for tool in list_registered_tools()]


def get_tool_metadata(tool_name: str) -> ToolMetadataResponse:
    """Return metadata for a single registered tool or raise 404 tool_not_found."""
    tool = get_registered_tool(tool_name)
    if tool is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="tool_not_found",
            detail=f"Tool '{tool_name}' is not registered.",
        )
    return build_tool_metadata_response(tool)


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
    request_id: uuid.UUID,
    tool_name: str,
    approval_id: uuid.UUID | None,
    normalized_arguments: dict[str, Any],
) -> str:
    """Compute canonical SHA-256 fingerprint for idempotent request matching."""
    canonical_payload = {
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
            "identity_verified": False,
        }
    )


def _to_execution_detail(
    db: Session,
    execution: ToolExecution,
    settings: Settings,
) -> ExecutionDetailResponse:
    audit_stmt = (
        select(ExecutionAuditLog)
        .where(ExecutionAuditLog.execution_id == execution.id)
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
    request_id: uuid.UUID,
    approval_id: uuid.UUID | None,
) -> tuple[uuid.UUID, uuid.UUID]:
    if approval_id is None:
        raise ExecutionServiceError(
            status_code=422,
            error_code="workflow_ineligible",
            detail="Simulated write tool executions require an approved approval_id.",
        )

    approval = db.scalars(
        select(ApprovalRequest)
        .where(ApprovalRequest.id == approval_id)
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

    prior_execution = db.scalars(
        select(ToolExecution).where(ToolExecution.approval_id == approval.id)
    ).first()
    if prior_execution is not None:
        raise ExecutionServiceError(
            status_code=409,
            error_code="approval_consumed",
            detail="Approval has already been consumed by a prior execution.",
        )

    workflow_run = db.get(RequestWorkflowRun, approval.workflow_run_id)
    if workflow_run is None:
        raise ExecutionServiceError(
            status_code=422,
            error_code="workflow_ineligible",
            detail="Associated workflow run was not found.",
        )

    latest_completed = _get_latest_completed_workflow_run(db, request_id=request_id)
    try:
        _validate_workflow_run_eligibility(
            request_id=request_id,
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


def execute_tool_for_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    idempotency_key: str | None,
    payload: ExecutionCreateRequest,
    settings: Settings,
) -> tuple[ExecutionDetailResponse, bool]:
    """Execute a registered simulated tool using uniform Phase A/B/C persistence."""
    clean_key = _validate_idempotency_key(idempotency_key)

    tool = get_registered_tool(payload.tool_name)
    if tool is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="tool_not_found",
            detail=f"Tool '{payload.tool_name}' is not registered.",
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
        request_id=request_id,
        tool_name=tool.name,
        approval_id=payload.approval_id,
        normalized_arguments=normalized_arguments,
    )

    # Phase A Step 1: Lock parent Request row and verify existence
    request_record = db.scalars(
        select(Request).where(Request.id == request_id).with_for_update()
    ).first()
    if request_record is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="request_not_found",
            detail="Request not found.",
        )

    # Phase A Step 2: Check Idempotency-Key BEFORE terminal-request and tool-enabled checks
    existing = db.scalars(
        select(ToolExecution).where(ToolExecution.idempotency_key == clean_key)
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

    if not tool.enabled:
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
        resolved_approval_id: uuid.UUID | None = None
        resolved_workflow_run_id: uuid.UUID | None = None
    else:
        resolved_approval_id, resolved_workflow_run_id = _authorize_write_execution(
            db,
            request_id=request_id,
            approval_id=payload.approval_id,
        )

    execution_id = uuid.uuid4()
    correlation_id = uuid.uuid4()
    execution_record = ToolExecution(
        id=execution_id,
        request_id=request_id,
        approval_id=resolved_approval_id,
        workflow_run_id=resolved_workflow_run_id,
        tool_name=tool.name,
        tool_version=tool.version,
        tool_risk=tool.risk,
        status=ExecutionStatus.RUNNING,
        input_payload=normalized_arguments,
        output_payload=None,
        executed_by=payload.executed_by,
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
                execution_id=execution_record.id,
                request_id=request_id,
                approval_id=resolved_approval_id,
                event_type=ExecutionAuditEventType.STARTED,
                from_status=None,
                to_status=ExecutionStatus.RUNNING,
                actor_name=payload.executed_by,
                message=f"Execution started for tool '{tool.name}' ({tool.risk.value}).",
            )
        )
        db.commit()
    except IntegrityError as exc:
        # Mandatory PostgreSQL transaction recovery: rollback BEFORE any follow-up SELECT
        db.rollback()
        existing_after_conflict = db.scalars(
            select(ToolExecution).where(ToolExecution.idempotency_key == clean_key)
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
                    ToolExecution.approval_id == resolved_approval_id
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
        execution_id=execution_id,
        request_id=request_id,
        workflow_run_id=resolved_workflow_run_id,
        approval_id=resolved_approval_id,
        correlation_id=correlation_id,
        tool_name=tool.name,
        tool_version=tool.version,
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
        db.scalars(
            select(Request).where(Request.id == request_id).with_for_update()
        ).first()
        locked_exec = db.scalars(
            select(ToolExecution)
            .where(ToolExecution.id == execution_id)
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
                execution_id=locked_exec.id,
                request_id=request_id,
                approval_id=resolved_approval_id,
                event_type=audit_event_type,
                from_status=ExecutionStatus.RUNNING,
                to_status=terminal_status,
                actor_name=payload.executed_by,
                message=audit_message,
            )
        )
        db.commit()
        db.refresh(locked_exec)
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

    return _to_execution_detail(db, locked_exec, settings), False


def list_executions_for_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    settings: Settings,
) -> tuple[list[ExecutionResponse], int]:
    """List tool executions for an existing request ordered newest-first."""
    try:
        get_request_by_id(db, request_id)
    except RequestNotFoundError as exc:
        raise ExecutionServiceError(
            status_code=404,
            error_code="request_not_found",
            detail="Request not found.",
        ) from exc

    stmt = (
        select(ToolExecution)
        .where(ToolExecution.request_id == request_id)
        .order_by(desc(ToolExecution.created_at), desc(ToolExecution.id))
    )
    rows = list(db.scalars(stmt).all())
    return [_to_execution_response(row, settings) for row in rows], len(rows)


def get_execution_detail(
    db: Session,
    *,
    execution_id: uuid.UUID,
    settings: Settings,
) -> ExecutionDetailResponse:
    """Return full execution record and chronological immutable audit history."""
    execution = db.get(ToolExecution, execution_id)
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
    execution_id: uuid.UUID,
    payload: ExecutionMarkInterruptedRequest,
    settings: Settings,
) -> ExecutionDetailResponse:
    """Manually mark a stale 'running' execution as 'interrupted' after process verification."""
    if not payload.confirm_process_inactive:
        raise ExecutionServiceError(
            status_code=422,
            error_code="recovery_confirmation_required",
            detail=(
                "Explicit confirmation (confirm_process_inactive=true) verifying no execution process remains active is required."
            ),
        )

    request_id = db.scalars(
        select(ToolExecution.request_id).where(ToolExecution.id == execution_id)
    ).first()
    if request_id is None:
        raise ExecutionServiceError(
            status_code=404,
            error_code="execution_not_found",
            detail=f"Execution {execution_id} was not found.",
        )

    # Consistent lock order: Request -> ToolExecution
    db.scalars(
        select(Request).where(Request.id == request_id).with_for_update()
    ).first()
    execution = db.scalars(
        select(ToolExecution)
        .where(ToolExecution.id == execution_id)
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
                execution_id=execution.id,
                request_id=execution.request_id,
                approval_id=execution.approval_id,
                event_type=ExecutionAuditEventType.INTERRUPTED,
                from_status=ExecutionStatus.RUNNING,
                to_status=ExecutionStatus.INTERRUPTED,
                actor_name=payload.operator_name,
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

    return _to_execution_detail(db, execution, settings)
