import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.request import (
    AIAnalysisStatus,
    RequestCategory,
    RequestPriority,
    RequestStatus,
)


def _strip_required_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty")
    return stripped


class RequestCreate(BaseModel):
    """Payload for creating a new operational request."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=5000)
    category: RequestCategory
    priority: RequestPriority

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value: object) -> str:
        return _strip_required_text(value, "title")

    @field_validator("description", mode="before")
    @classmethod
    def validate_description(cls, value: object) -> str:
        return _strip_required_text(value, "description")


class RequestUpdate(BaseModel):
    """Payload for updating safe fields on an existing request."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    category: RequestCategory | None = None
    priority: RequestPriority | None = None
    status: RequestStatus | None = None

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value: object) -> object:
        if value is None:
            return None
        return _strip_required_text(value, "title")

    @field_validator("description", mode="before")
    @classmethod
    def validate_description(cls, value: object) -> object:
        if value is None:
            return None
        return _strip_required_text(value, "description")

    @model_validator(mode="after")
    def validate_non_empty_patch(self) -> "RequestUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one updatable field must be provided")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class RequestResponse(BaseModel):
    """Serialized operational request returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    created_by_user_id: uuid.UUID | None = None
    title: str
    description: str
    category: RequestCategory
    priority: RequestPriority
    status: RequestStatus
    created_at: datetime
    updated_at: datetime
    ai_summary: str | None = None
    ai_suggested_category: RequestCategory | None = None
    ai_suggested_priority: RequestPriority | None = None
    ai_rationale: str | None = None
    ai_analysis_status: AIAnalysisStatus = AIAnalysisStatus.NOT_STARTED
    ai_analyzed_at: datetime | None = None


class RequestListResponse(BaseModel):
    """Paginated list of operational requests."""

    items: list[RequestResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
