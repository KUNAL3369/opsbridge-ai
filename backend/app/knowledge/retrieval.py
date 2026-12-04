from dataclasses import dataclass
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.knowledge import (
    EMBEDDING_VECTOR_DIMENSIONS,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeProcessingStatus,
)


@dataclass(frozen=True)
class RetrievedChunk:
    """Retrieved document chunk with source attribution and cosine similarity."""

    document_id: uuid.UUID
    filename: str
    chunk_id: uuid.UUID
    chunk_index: int
    content: str
    page_number: int | None
    similarity: float


def search_knowledge_chunks(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    query_embedding: list[float],
    top_k: int,
    min_similarity: float,
    document_ids: list[uuid.UUID] | None = None,
) -> list[RetrievedChunk]:
    """Perform workspace-scoped pgvector cosine similarity search over completed chunks."""
    if len(query_embedding) != EMBEDDING_VECTOR_DIMENSIONS:
        raise ValueError(
            f"Query embedding dimension {len(query_embedding)} does not match "
            f"{EMBEDDING_VECTOR_DIMENSIONS}."
        )

    if document_ids is not None and len(document_ids) == 0:
        return []

    distance_expr = KnowledgeChunk.embedding.cosine_distance(query_embedding)
    similarity_expr = 1.0 - distance_expr

    filters = [
        KnowledgeDocument.workspace_id == workspace_id,
        KnowledgeChunk.workspace_id == workspace_id,
        KnowledgeDocument.processing_status == KnowledgeProcessingStatus.COMPLETED,
        similarity_expr >= min_similarity,
    ]
    if document_ids:
        filters.append(KnowledgeDocument.id.in_(document_ids))

    stmt = (
        select(
            KnowledgeChunk.id,
            KnowledgeChunk.document_id,
            KnowledgeDocument.original_filename,
            KnowledgeChunk.chunk_index,
            KnowledgeChunk.content,
            KnowledgeChunk.page_number,
            similarity_expr.label("similarity"),
        )
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(*filters)
        .order_by(
            distance_expr.asc(),
            KnowledgeChunk.document_id.asc(),
            KnowledgeChunk.chunk_index.asc(),
        )
        .limit(top_k)
    )

    rows = db.execute(stmt).all()
    results: list[RetrievedChunk] = []
    for row in rows:
        similarity = max(-1.0, min(1.0, float(row.similarity)))
        results.append(
            RetrievedChunk(
                document_id=row.document_id,
                filename=row.original_filename,
                chunk_id=row.id,
                chunk_index=row.chunk_index,
                content=row.content,
                page_number=row.page_number,
                similarity=round(similarity, 4),
            )
        )
    return results
