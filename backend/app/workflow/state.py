import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.request import RequestCategory, RequestPriority
from app.models.workflow import (
    WorkflowEvidenceStatus,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)
from app.workflow.schemas import WorkflowEvidenceSource


class WorkflowState(BaseModel):
    """Typed LangGraph state for the OPS-006 operations assistant workflow."""

    workspace_id: uuid.UUID
    request_id: uuid.UUID
    correlation_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    top_k: int = 5
    min_similarity: float = 0.0

    # Loaded operational request context (read-only snapshot)
    request_exists: bool = False
    request_title: str | None = None
    request_description: str | None = None
    request_category: str | None = None
    request_priority: str | None = None
    request_status: str | None = None

    # Node 2: Request understanding (OPS-004 reuse)
    analysis_summary: str | None = None
    suggested_category: RequestCategory | None = None
    suggested_priority: RequestPriority | None = None
    analysis_rationale: str | None = None

    # Node 3: Knowledge base retrieval (OPS-005 reuse)
    retrieved_sources: list[WorkflowEvidenceSource] = Field(default_factory=list)

    # Node 4: Evidence evaluation
    evidence_status: WorkflowEvidenceStatus | None = None
    evidence_summary: str | None = None
    relevant_chunk_ids: list[uuid.UUID] = Field(default_factory=list)

    # Node 5: Evidence-backed recommendation (recommendation-only)
    recommendation_status: WorkflowRecommendationStatus | None = None
    recommended_action: str | None = None
    recommendation_rationale: str | None = None
    cited_source_chunk_ids: list[uuid.UUID] = Field(default_factory=list)
    human_review_required: bool = True

    # Failure state
    error_code: str | None = None
    error_message: str | None = None
    http_status_code: int | None = None

    # Persistence record fields
    workflow_run_id: uuid.UUID | None = None
    workflow_status: WorkflowRunStatus | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None
