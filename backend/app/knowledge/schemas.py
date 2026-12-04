from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.knowledge import KnowledgeFileType, KnowledgeProcessingStatus


class KnowledgeDocumentResponse(BaseModel):
    """Serialized knowledge document metadata without internal filesystem paths."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    filename: str
    original_filename: str
    file_type: KnowledgeFileType
    file_size: int
    content_hash: str
    processing_status: KnowledgeProcessingStatus
    processing_error: str | None = None
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class KnowledgeDocumentListResponse(BaseModel):
    """Paginated list of uploaded knowledge documents."""

    items: list[KnowledgeDocumentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class KnowledgeSearchRequest(BaseModel):
    """Semantic search query parameters."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1)
    min_similarity: float | None = Field(default=None, ge=-1.0, le=1.0)
    document_ids: list[uuid.UUID] | None = None

    @field_validator("query", mode="before")
    @classmethod
    def validate_query(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("query must be a string")
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be empty")
        return stripped


class KnowledgeSearchResultItem(BaseModel):
    """Retrieved document excerpt with source attribution and cosine similarity."""

    document_id: uuid.UUID
    filename: str
    chunk_id: uuid.UUID
    chunk_index: int
    content: str
    page_number: int | None = None
    similarity: float = Field(
        ...,
        description="Cosine vector similarity score (-1.0 to 1.0); measures semantic proximity, not factual certainty.",
    )


class KnowledgeSearchResponse(BaseModel):
    """Semantic retrieval response containing grounded document excerpts."""

    query: str
    results: list[KnowledgeSearchResultItem]
    top_k: int
    min_similarity: float
