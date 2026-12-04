from collections.abc import Callable
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.ai.base import LLMProvider
from app.core.config import Settings
from app.knowledge.embeddings import EmbeddingService
from app.models.workflow import RequestWorkflowRun
from app.services.request import get_request_by_id
from app.workflow.graph import build_workflow_graph
from app.workflow.nodes import WorkflowNodes
from app.workflow.schemas import WorkflowRunResponse
from app.workflow.state import WorkflowState


class WorkflowNotFoundError(Exception):
    """Raised when a request exists but has no recorded workflow run."""


class WorkflowExecutionError(Exception):
    """Raised when the workflow terminates with a structured HTTP error."""

    def __init__(self, *, status_code: int, detail: str, error_code: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.error_code = error_code


def _to_workflow_response(run: RequestWorkflowRun) -> WorkflowRunResponse:
    return WorkflowRunResponse.model_validate(run)


def run_request_workflow(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
    settings: Settings,
    llm_provider_factory: Callable[[], LLMProvider],
    embedding_service_factory: Callable[[], EmbeddingService],
    top_k: int | None = None,
    min_similarity: float | None = None,
    correlation_id: uuid.UUID | None = None,
) -> WorkflowRunResponse:
    """Execute the OPS-006 LangGraph workflow within a single workspace and return the persisted run."""
    resolved_top_k = (
        top_k if top_k is not None else settings.knowledge_search_top_k_default
    )
    if resolved_top_k > settings.knowledge_search_top_k_max:
        raise WorkflowExecutionError(
            status_code=422,
            detail=(
                f"top_k cannot exceed maximum configured limit of "
                f"{settings.knowledge_search_top_k_max}."
            ),
            error_code="invalid_search_parameters",
        )
    resolved_min_similarity = (
        min_similarity
        if min_similarity is not None
        else settings.knowledge_search_min_similarity
    )

    nodes = WorkflowNodes(
        db=db,
        settings=settings,
        llm_provider_factory=llm_provider_factory,
        embedding_service_factory=embedding_service_factory,
    )
    compiled_graph = build_workflow_graph(nodes)
    raw_final_state = compiled_graph.invoke(
        WorkflowState(
            workspace_id=workspace_id,
            request_id=request_id,
            correlation_id=correlation_id or uuid.uuid4(),
            top_k=resolved_top_k,
            min_similarity=resolved_min_similarity,
        )
    )
    final_state = WorkflowState.model_validate(raw_final_state)

    if final_state.error_code:
        raise WorkflowExecutionError(
            status_code=final_state.http_status_code or 500,
            detail=final_state.error_message or "Workflow execution failed.",
            error_code=final_state.error_code,
        )

    if final_state.workflow_run_id is None:
        raise WorkflowExecutionError(
            status_code=500,
            detail="Workflow run did not produce a persisted record.",
            error_code="persistence_failed",
        )

    stmt = select(RequestWorkflowRun).where(
        RequestWorkflowRun.id == final_state.workflow_run_id,
        RequestWorkflowRun.workspace_id == workspace_id,
    )
    persisted = db.scalars(stmt).first()
    if persisted is None:
        raise WorkflowExecutionError(
            status_code=500,
            detail="Persisted workflow run could not be loaded.",
            error_code="persistence_failed",
        )
    return _to_workflow_response(persisted)


def get_latest_request_workflow(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> WorkflowRunResponse:
    """Return the latest persisted workflow run for an existing workspace request."""
    get_request_by_id(db, request_id, workspace_id=workspace_id)
    stmt = (
        select(RequestWorkflowRun)
        .where(
            RequestWorkflowRun.request_id == request_id,
            RequestWorkflowRun.workspace_id == workspace_id,
        )
        .order_by(
            desc(
                func.coalesce(
                    RequestWorkflowRun.completed_at,
                    RequestWorkflowRun.created_at,
                )
            ),
            desc(RequestWorkflowRun.created_at),
            desc(RequestWorkflowRun.id),
        )
        .limit(1)
    )
    latest_run = db.scalars(stmt).first()
    if latest_run is None:
        raise WorkflowNotFoundError(
            "No workflow run exists for this request yet."
        )
    return _to_workflow_response(latest_run)
