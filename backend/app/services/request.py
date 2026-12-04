from collections.abc import Callable
from datetime import datetime, timezone
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.base import (
    LLMConfigurationError,
    LLMProviderError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.ai.service import AIAnalysisService
from app.models.request import (
    AIAnalysisStatus,
    Request,
    RequestCategory,
    RequestPriority,
    RequestStatus,
)
from app.schemas.request import RequestCreate, RequestUpdate

TERMINAL_STATUSES: frozenset[RequestStatus] = frozenset(
    {
        RequestStatus.RESOLVED,
        RequestStatus.REJECTED,
        RequestStatus.CANCELLED,
    }
)

ALLOWED_STATUS_TRANSITIONS: dict[RequestStatus, frozenset[RequestStatus]] = {
    RequestStatus.SUBMITTED: frozenset(
        {
            RequestStatus.UNDER_REVIEW,
            RequestStatus.AWAITING_INFORMATION,
            RequestStatus.RESOLVED,
            RequestStatus.REJECTED,
            RequestStatus.CANCELLED,
        }
    ),
    RequestStatus.UNDER_REVIEW: frozenset(
        {
            RequestStatus.AWAITING_INFORMATION,
            RequestStatus.RESOLVED,
            RequestStatus.REJECTED,
            RequestStatus.CANCELLED,
        }
    ),
    RequestStatus.AWAITING_INFORMATION: frozenset(
        {
            RequestStatus.UNDER_REVIEW,
            RequestStatus.RESOLVED,
            RequestStatus.REJECTED,
            RequestStatus.CANCELLED,
        }
    ),
    RequestStatus.RESOLVED: frozenset(),
    RequestStatus.REJECTED: frozenset(),
    RequestStatus.CANCELLED: frozenset(),
}


class RequestNotFoundError(Exception):
    """Raised when a request record cannot be found."""


class InvalidStatusTransitionError(Exception):
    """Raised when a request status transition violates lifecycle policy."""


class TerminalRequestError(Exception):
    """Raised when attempting to modify a request in a terminal status."""


def get_allowed_next_statuses(current_status: RequestStatus) -> frozenset[RequestStatus]:
    """Return allowed target statuses from the given lifecycle status."""
    return ALLOWED_STATUS_TRANSITIONS.get(current_status, frozenset())


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def create_request(
    db: Session,
    payload: RequestCreate,
    *,
    workspace_id: uuid.UUID,
    created_by_user_id: uuid.UUID | None = None,
) -> Request:
    """Create and persist a new request in PostgreSQL within a workspace."""
    record = Request(
        workspace_id=workspace_id,
        created_by_user_id=created_by_user_id,
        title=payload.title,
        description=payload.description,
        category=payload.category,
        priority=payload.priority,
        status=RequestStatus.SUBMITTED,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise
    return record


def get_request_by_id(
    db: Session,
    request_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
) -> Request:
    """Fetch a single workspace-scoped request by UUID or raise RequestNotFoundError."""
    record = db.scalars(
        select(Request).where(
            Request.id == request_id,
            Request.workspace_id == workspace_id,
        )
    ).first()
    if record is None:
        raise RequestNotFoundError(f"Request {request_id} not found")
    return record


def list_requests(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    page: int,
    page_size: int,
    status: RequestStatus | None = None,
    category: RequestCategory | None = None,
    priority: RequestPriority | None = None,
    search: str | None = None,
) -> tuple[list[Request], int]:
    """Return paginated workspace requests ordered newest first alongside total count."""
    filters = [Request.workspace_id == workspace_id]
    if status is not None:
        filters.append(Request.status == status)
    if category is not None:
        filters.append(Request.category == category)
    if priority is not None:
        filters.append(Request.priority == priority)
    if search is not None:
        cleaned = search.strip()
        if cleaned:
            pattern = f"%{_escape_like(cleaned)}%"
            filters.append(
                or_(
                    Request.title.ilike(pattern, escape="\\"),
                    Request.description.ilike(pattern, escape="\\"),
                )
            )

    count_stmt = select(func.count()).select_from(Request).where(*filters)
    total = int(db.execute(count_stmt).scalar_one())

    offset = (page - 1) * page_size
    items_stmt = (
        select(Request)
        .where(*filters)
        .order_by(Request.created_at.desc(), Request.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    items = list(db.execute(items_stmt).scalars().all())
    return items, total


def update_request(
    db: Session,
    request_id: uuid.UUID,
    payload: RequestUpdate,
    *,
    workspace_id: uuid.UUID,
) -> Request:
    """Update allowed fields on a workspace request while enforcing lifecycle policy."""
    record = get_request_by_id(db, request_id, workspace_id=workspace_id)

    if record.status in TERMINAL_STATUSES:
        raise TerminalRequestError(
            f"Requests in terminal status '{record.status.value}' cannot be modified."
        )

    if payload.status is not None and payload.status != record.status:
        allowed = get_allowed_next_statuses(record.status)
        if payload.status not in allowed:
            raise InvalidStatusTransitionError(
                f"Cannot transition status from '{record.status.value}' to '{payload.status.value}'."
            )

    for field_name in payload.model_fields_set:
        setattr(record, field_name, getattr(payload, field_name))

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise
    return record


def _record_failed_analysis_status(
    db: Session,
    request_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
) -> None:
    """Record failed AI status in an isolated transaction without touching prior results."""
    try:
        target = db.scalars(
            select(Request).where(
                Request.id == request_id,
                Request.workspace_id == workspace_id,
            )
        ).first()
        if target is None:
            return
        target.ai_analysis_status = AIAnalysisStatus.FAILED
        db.commit()
    except SQLAlchemyError:
        db.rollback()


def analyze_request_by_id(
    db: Session,
    request_id: uuid.UUID,
    ai_service_factory: Callable[[], AIAnalysisService],
    *,
    workspace_id: uuid.UUID,
) -> Request:
    """Analyze a workspace request with AI and persist validated analysis fields only."""
    record = get_request_by_id(db, request_id, workspace_id=workspace_id)

    try:
        ai_service = ai_service_factory()
        analysis = ai_service.analyze_request(
            title=record.title,
            description=record.description,
        )
    except (
        LLMConfigurationError,
        LLMValidationError,
        LLMTimeoutError,
        LLMProviderError,
    ):
        _record_failed_analysis_status(db, record.id, workspace_id=workspace_id)
        raise

    record.ai_summary = analysis.summary
    record.ai_suggested_category = analysis.suggested_category
    record.ai_suggested_priority = analysis.suggested_priority
    record.ai_rationale = analysis.rationale
    record.ai_analysis_status = AIAnalysisStatus.COMPLETED
    record.ai_analyzed_at = datetime.now(timezone.utc)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        _record_failed_analysis_status(db, request_id, workspace_id=workspace_id)
        raise

    return record
