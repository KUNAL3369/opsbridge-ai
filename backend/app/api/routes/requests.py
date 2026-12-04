from collections.abc import Callable
import logging
import math
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.base import (
    LLMConfigurationError,
    LLMInputTooLargeError,
    LLMProviderError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.ai.service import AIAnalysisService, build_ai_service
from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.request import RequestCategory, RequestPriority, RequestStatus
from app.schemas.request import (
    RequestCreate,
    RequestListResponse,
    RequestResponse,
    RequestUpdate,
)
from app.services.request import (
    InvalidStatusTransitionError,
    RequestNotFoundError,
    TerminalRequestError,
    analyze_request_by_id,
    create_request,
    get_request_by_id,
    list_requests,
    update_request,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/requests", tags=["requests"])


def get_ai_service_factory(
    settings: Settings = Depends(get_settings),
) -> Callable[[], AIAnalysisService]:
    """Provide a deferred factory so request existence is checked before provider setup."""
    return lambda: build_ai_service(settings)


@router.post(
    "",
    response_model=RequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_request_endpoint(
    payload: RequestCreate,
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_CREATE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> RequestResponse:
    """Submit a new operational request inside the active workspace."""
    try:
        record = create_request(
            db,
            payload,
            workspace_id=actor.workspace_id,
            created_by_user_id=actor.user_id,
        )
    except SQLAlchemyError as exc:
        logger.error("Database error creating request: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create request due to a database error.",
        ) from exc
    return RequestResponse.model_validate(record)


@router.get("", response_model=RequestListResponse)
def list_requests_endpoint(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: RequestStatus | None = Query(default=None, alias="status"),
    category: RequestCategory | None = Query(default=None),
    priority: RequestPriority | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> RequestListResponse:
    """List workspace operational requests with filtering, search, and pagination."""
    try:
        items, total = list_requests(
            db,
            workspace_id=actor.workspace_id,
            page=page,
            page_size=page_size,
            status=status_filter,
            category=category,
            priority=priority,
            search=search,
        )
    except SQLAlchemyError as exc:
        logger.error("Database error listing requests: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to list requests due to a database error.",
        ) from exc

    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return RequestListResponse(
        items=[RequestResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{request_id}", response_model=RequestResponse)
def get_request_endpoint(
    request_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> RequestResponse:
    """Retrieve a single workspace-scoped operational request by UUID."""
    try:
        record = get_request_by_id(db, request_id, workspace_id=actor.workspace_id)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error fetching request: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve request due to a database error.",
        ) from exc
    return RequestResponse.model_validate(record)


@router.patch("/{request_id}", response_model=RequestResponse)
def update_request_endpoint(
    request_id: uuid.UUID,
    payload: RequestUpdate,
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_UPDATE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> RequestResponse:
    """Update safe request fields within the active workspace."""
    try:
        record = update_request(
            db,
            request_id,
            payload,
            workspace_id=actor.workspace_id,
        )
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (InvalidStatusTransitionError, TerminalRequestError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error updating request: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update request due to a database error.",
        ) from exc
    return RequestResponse.model_validate(record)


@router.post("/{request_id}/analyze", response_model=RequestResponse)
def analyze_request_endpoint(
    request_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_ANALYZE, mutation=True)
    ),
    db: Session = Depends(get_db),
    ai_service_factory: Callable[[], AIAnalysisService] = Depends(
        get_ai_service_factory
    ),
) -> RequestResponse:
    """Analyze a workspace operational request using the configured LLM provider."""
    try:
        record = analyze_request_by_id(
            db,
            request_id,
            ai_service_factory,
            workspace_id=actor.workspace_id,
        )
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except LLMInputTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except LLMConfigurationError as exc:
        logger.warning("AI analysis unavailable: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (LLMValidationError, LLMTimeoutError, LLMProviderError) as exc:
        logger.warning("AI analysis upstream failure: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error persisting AI analysis: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to persist AI analysis due to a database error.",
        ) from exc

    return RequestResponse.model_validate(record)
