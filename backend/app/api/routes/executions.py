import uuid

from fastapi import APIRouter, Depends, Header, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.execution.schemas import (
    ExecutionCreateRequest,
    ExecutionDetailResponse,
    ExecutionListResponse,
    ExecutionMarkInterruptedRequest,
    ToolMetadataResponse,
)
from app.execution.service import (
    ExecutionServiceError,
    execute_tool_for_request,
    get_execution_detail,
    get_tool_metadata,
    get_tool_metadata_list,
    list_executions_for_request,
    mark_execution_interrupted,
)

router = APIRouter(prefix="/api", tags=["executions"])


def _error_response(exc: ExecutionServiceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error_code": exc.error_code,
        },
    )


@router.get(
    "/tools",
    response_model=list[ToolMetadataResponse],
    status_code=status.HTTP_200_OK,
    summary="List registered simulated operations tools",
)
def list_tools_endpoint() -> list[ToolMetadataResponse]:
    """Return metadata and strict schemas for all allowlisted tools."""
    return get_tool_metadata_list()


@router.get(
    "/tools/{tool_name}",
    response_model=ToolMetadataResponse,
    status_code=status.HTTP_200_OK,
    summary="Inspect metadata and schemas for a single registered tool",
)
def get_tool_endpoint(tool_name: str) -> ToolMetadataResponse | JSONResponse:
    """Return schema and risk metadata for an allowlisted tool."""
    try:
        return get_tool_metadata(tool_name)
    except ExecutionServiceError as exc:
        return _error_response(exc)


@router.post(
    "/requests/{request_id}/executions",
    response_model=ExecutionDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute a registered simulated tool against an operational request",
)
def create_execution_endpoint(
    request_id: uuid.UUID,
    payload: ExecutionCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExecutionDetailResponse | JSONResponse:
    """Validate authorization/idempotency, persist Phase A/C lifecycle, and run handler."""
    try:
        detail, is_replay = execute_tool_for_request(
            db,
            request_id=request_id,
            idempotency_key=idempotency_key,
            payload=payload,
            settings=settings,
        )
        if is_replay:
            response.status_code = status.HTTP_200_OK
        return detail
    except ExecutionServiceError as exc:
        return _error_response(exc)


@router.get(
    "/requests/{request_id}/executions",
    response_model=ExecutionListResponse,
    status_code=status.HTTP_200_OK,
    summary="List tool executions for an operational request",
)
def list_request_executions_endpoint(
    request_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExecutionListResponse | JSONResponse:
    """Return execution history for a request ordered newest-first."""
    try:
        items, total = list_executions_for_request(
            db,
            request_id=request_id,
            settings=settings,
        )
        return ExecutionListResponse(items=items, total=total)
    except ExecutionServiceError as exc:
        return _error_response(exc)


@router.get(
    "/executions/{execution_id}",
    response_model=ExecutionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve execution details and immutable execution audit history",
)
def get_execution_endpoint(
    execution_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExecutionDetailResponse | JSONResponse:
    """Return full detail and chronological audit history for one execution."""
    try:
        return get_execution_detail(
            db,
            execution_id=execution_id,
            settings=settings,
        )
    except ExecutionServiceError as exc:
        return _error_response(exc)


@router.post(
    "/executions/{execution_id}/mark-interrupted",
    response_model=ExecutionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Manually mark a stale 'running' execution as 'interrupted'",
)
def mark_execution_interrupted_endpoint(
    execution_id: uuid.UUID,
    payload: ExecutionMarkInterruptedRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExecutionDetailResponse | JSONResponse:
    """Recover a stale running execution after operator confirms process inactivity."""
    try:
        return mark_execution_interrupted(
            db,
            execution_id=execution_id,
            payload=payload,
            settings=settings,
        )
    except ExecutionServiceError as exc:
        return _error_response(exc)
