import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RequestCategory(str, enum.Enum):
    """Supported initial operational request categories."""

    ACCESS_REQUEST = "access_request"
    TECHNICAL_ISSUE = "technical_issue"
    BILLING_ISSUE = "billing_issue"
    INFORMATION_REQUEST = "information_request"
    GENERAL_OPERATIONS = "general_operations"


class RequestPriority(str, enum.Enum):
    """Supported operational request priorities."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class RequestStatus(str, enum.Enum):
    """Request lifecycle statuses, separate from action-execution status."""

    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    AWAITING_INFORMATION = "awaiting_information"
    RESOLVED = "resolved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class AIAnalysisStatus(str, enum.Enum):
    """Persisted status of the AI understanding step for a request."""

    NOT_STARTED = "not_started"
    COMPLETED = "completed"
    FAILED = "failed"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


class Request(Base):
    """Persistent operational request submitted by an employee."""

    __tablename__ = "requests"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_requests_id_workspace"),
        Index("ix_requests_workspace_id_created_at", "workspace_id", "created_at"),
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
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[RequestCategory] = mapped_column(
        Enum(
            RequestCategory,
            native_enum=False,
            create_constraint=True,
            length=50,
            values_callable=_enum_values,
        ),
        nullable=False,
        index=True,
    )
    priority: Mapped[RequestPriority] = mapped_column(
        Enum(
            RequestPriority,
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
        index=True,
    )
    status: Mapped[RequestStatus] = mapped_column(
        Enum(
            RequestStatus,
            native_enum=False,
            create_constraint=True,
            length=30,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=RequestStatus.SUBMITTED,
        server_default=RequestStatus.SUBMITTED.value,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_suggested_category: Mapped[RequestCategory | None] = mapped_column(
        Enum(
            RequestCategory,
            name="ai_suggested_category",
            native_enum=False,
            create_constraint=True,
            length=50,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    ai_suggested_priority: Mapped[RequestPriority | None] = mapped_column(
        Enum(
            RequestPriority,
            name="ai_suggested_priority",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    ai_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_analysis_status: Mapped[AIAnalysisStatus] = mapped_column(
        Enum(
            AIAnalysisStatus,
            name="ai_analysis_status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=AIAnalysisStatus.NOT_STARTED,
        server_default=AIAnalysisStatus.NOT_STARTED.value,
    )
    ai_analyzed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
