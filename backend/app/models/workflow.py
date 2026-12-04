import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.request import RequestCategory, RequestPriority


class WorkflowRunStatus(str, enum.Enum):
    """Execution status of an AI operations orchestration workflow run."""

    COMPLETED = "completed"
    FAILED = "failed"


class WorkflowEvidenceStatus(str, enum.Enum):
    """Grounded evaluation of retrieved knowledge base evidence against the request."""

    SUFFICIENT = "sufficient"
    INSUFFICIENT = "insufficient"
    CONFLICTING = "conflicting"


class WorkflowRecommendationStatus(str, enum.Enum):
    """Recommendation-only disposition produced by the operations workflow."""

    RECOMMENDED = "recommended"
    NEEDS_MORE_INFO = "needs_more_info"
    ESCALATE_REVIEW = "escalate_review"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class RequestWorkflowRun(Base):
    """Persisted record of an OPS-006 LangGraph recommendation workflow execution."""

    __tablename__ = "request_workflow_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["request_id", "workspace_id"],
            ["requests.id", "requests.workspace_id"],
            name="fk_request_workflow_runs_request_workspace",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id",
            "workspace_id",
            name="uq_request_workflow_runs_id_workspace",
        ),
        UniqueConstraint(
            "id",
            "request_id",
            "workspace_id",
            name="uq_request_workflow_runs_id_req_workspace",
        ),
        Index(
            "ix_request_workflow_runs_workspace_request",
            "workspace_id",
            "request_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    correlation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    workflow_status: Mapped[WorkflowRunStatus] = mapped_column(
        Enum(
            WorkflowRunStatus,
            name="workflow_run_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
        index=True,
    )
    analysis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_category: Mapped[RequestCategory | None] = mapped_column(
        Enum(
            RequestCategory,
            name="workflow_suggested_category",
            native_enum=False,
            create_constraint=True,
            length=50,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    suggested_priority: Mapped[RequestPriority | None] = mapped_column(
        Enum(
            RequestPriority,
            name="workflow_suggested_priority",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    analysis_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_status: Mapped[WorkflowEvidenceStatus | None] = mapped_column(
        Enum(
            WorkflowEvidenceStatus,
            name="workflow_evidence_status",
            native_enum=False,
            create_constraint=True,
            length=30,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    evidence_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    recommendation_status: Mapped[WorkflowRecommendationStatus | None] = mapped_column(
        Enum(
            WorkflowRecommendationStatus,
            name="workflow_recommendation_status",
            native_enum=False,
            create_constraint=True,
            length=30,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommendation_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    cited_source_chunk_ids: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    human_review_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
