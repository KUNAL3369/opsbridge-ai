import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.request import RequestCategory, RequestPriority
from app.models.workflow import (
    WorkflowEvidenceStatus,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)

MAX_SOURCE_EXCERPT_CHARS = 600


class WorkflowRunRequest(BaseModel):
    """Optional parameters when triggering the operations assistant workflow."""

    model_config = ConfigDict(extra="forbid")

    top_k: int | None = Field(default=None, ge=1, le=20)
    min_similarity: float | None = Field(default=None, ge=-1.0, le=1.0)


class WorkflowCitationRef(BaseModel):
    """Explicit (document_id, chunk_id) citation reference verified together."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    chunk_id: uuid.UUID


class WorkflowEvidenceSource(BaseModel):
    """Retrieved knowledge base chunk snapshot stored on a workflow run."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str = Field(min_length=1, max_length=255)
    original_filename: str = Field(min_length=1, max_length=255)
    chunk_index: int = Field(ge=0)
    page_number: int | None = Field(default=None, ge=1)
    similarity: float
    excerpt: str = Field(min_length=1, max_length=MAX_SOURCE_EXCERPT_CHARS)


class EvidenceEvaluationOutput(BaseModel):
    """Validated structured JSON output from the evidence evaluation node."""

    model_config = ConfigDict(extra="forbid")

    evidence_status: WorkflowEvidenceStatus
    evidence_summary: str = Field(min_length=1, max_length=1000)
    relevant_sources: list[WorkflowCitationRef] = Field(
        default_factory=list,
        max_length=20,
    )


class WorkflowRecommendationOutput(BaseModel):
    """Validated structured JSON output from the recommendation generation node."""

    model_config = ConfigDict(extra="forbid")

    recommendation_status: WorkflowRecommendationStatus
    recommended_action: str = Field(min_length=1, max_length=1200)
    recommendation_rationale: str = Field(min_length=1, max_length=1500)
    cited_sources: list[WorkflowCitationRef] = Field(
        default_factory=list,
        max_length=20,
    )


class WorkflowRunResponse(BaseModel):
    """API response schema representing a persisted OPS-006 workflow run."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    request_id: uuid.UUID
    correlation_id: uuid.UUID | None = None
    workflow_status: WorkflowRunStatus
    analysis_summary: str | None = None
    suggested_category: RequestCategory | None = None
    suggested_priority: RequestPriority | None = None
    analysis_rationale: str | None = None
    evidence_status: WorkflowEvidenceStatus | None = None
    evidence_summary: str | None = None
    retrieved_sources: list[WorkflowEvidenceSource] = Field(default_factory=list)
    recommendation_status: WorkflowRecommendationStatus | None = None
    recommended_action: str | None = None
    recommendation_rationale: str | None = None
    cited_source_chunk_ids: list[uuid.UUID] = Field(default_factory=list)
    cited_sources: list[WorkflowCitationRef] = Field(default_factory=list)
    human_review_required: bool = True
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def _populate_cited_sources(self) -> "WorkflowRunResponse":
        if not self.cited_sources and self.cited_source_chunk_ids:
            by_chunk_id = {src.chunk_id: src for src in self.retrieved_sources}
            resolved: list[WorkflowCitationRef] = []
            for cid in self.cited_source_chunk_ids:
                src = by_chunk_id.get(cid)
                if src is not None:
                    resolved.append(
                        WorkflowCitationRef(
                            document_id=src.document_id,
                            chunk_id=src.chunk_id,
                        )
                    )
            self.cited_sources = resolved
        return self
