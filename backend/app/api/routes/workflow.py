from collections.abc import Callable
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai.base import LLMProvider
from app.ai.service import build_llm_provider
from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission
from app.core.config import Settings, get_settings
from app.core.observability import get_current_correlation_uuid
from app.db.session import get_db
from app.knowledge.embeddings import EmbeddingService, build_embedding_service
from app.services.request import RequestNotFoundError
from app.workflow.schemas import WorkflowRunRequest, WorkflowRunResponse
from app.workflow.service import (
    WorkflowExecutionError,
    WorkflowNotFoundError,
    get_latest_request_workflow,
    run_request_workflow,
)

router = APIRouter(prefix="/api/requests", tags=["workflow"])


def get_workflow_llm_provider_factory(
    settings: Settings = Depends(get_settings),
) -> Callable[[], LLMProvider]:
    """Dependency returning a deferred factory for the configured LLMProvider."""

    def _factory() -> LLMProvider:
        return build_llm_provider(settings)

    return _factory


def get_workflow_embedding_service_factory(
    settings: Settings = Depends(get_settings),
) -> Callable[[], EmbeddingService]:
    """Dependency returning a deferred factory for the configured EmbeddingService."""

    def _factory() -> EmbeddingService:
        return build_embedding_service(settings)

    return _factory


@router.post(
    "/{request_id}/workflow",
    response_model=WorkflowRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Run LangGraph AI operations assistant workflow for a request",
)
def trigger_request_workflow_endpoint(
    request_id: uuid.UUID,
    payload: WorkflowRunRequest | None = None,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKFLOW_RUN, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm_provider_factory: Callable[[], LLMProvider] = Depends(
        get_workflow_llm_provider_factory
    ),
    embedding_service_factory: Callable[[], EmbeddingService] = Depends(
        get_workflow_embedding_service_factory
    ),
) -> WorkflowRunResponse:
    """Execute the recommendation-only LangGraph workflow inside the active workspace."""
    request_params = payload or WorkflowRunRequest()
    try:
        return run_request_workflow(
            db,
            request_id=request_id,
            workspace_id=actor.workspace_id,
            settings=settings,
            llm_provider_factory=llm_provider_factory,
            embedding_service_factory=embedding_service_factory,
            top_k=request_params.top_k,
            min_similarity=request_params.min_similarity,
            correlation_id=get_current_correlation_uuid(),
        )
    except WorkflowExecutionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc


@router.get(
    "/{request_id}/workflow",
    response_model=WorkflowRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the latest persisted workflow run for a request",
)
def get_latest_request_workflow_endpoint(
    request_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKFLOW_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Return the most recent persisted workflow run for a workspace request."""
    try:
        return get_latest_request_workflow(
            db,
            request_id=request_id,
            workspace_id=actor.workspace_id,
        )
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Request not found.",
        ) from exc
    except WorkflowNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No workflow run found for this request.",
        ) from exc
