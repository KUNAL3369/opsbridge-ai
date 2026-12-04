from collections.abc import Callable
import logging
import math
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext, require_permission
from app.auth.rbac import Permission
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.knowledge.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingIndexMismatchError,
    EmbeddingProviderError,
    EmbeddingService,
    EmbeddingTimeoutError,
    EmbeddingValidationError,
    build_embedding_service,
)
from app.knowledge.extraction import (
    DocumentExtractionError,
    DocumentValidationError,
    UnsupportedDocumentError,
)
from app.knowledge.schemas import (
    KnowledgeDocumentListResponse,
    KnowledgeDocumentResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeSearchResultItem,
)
from app.knowledge.service import (
    DuplicateKnowledgeDocumentError,
    FileTooLargeError,
    InvalidSearchParameterError,
    KnowledgeDocumentNotFoundError,
    KnowledgeStorageError,
    delete_document_by_id,
    get_document_by_id,
    list_documents,
    process_uploaded_document,
    read_upload_stream_bounded,
    search_knowledge,
)
from app.models.knowledge import KnowledgeProcessingStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def get_embedding_service_factory(
    settings: Settings = Depends(get_settings),
) -> Callable[[], EmbeddingService]:
    """Provide a deferred embedding service factory for route handlers."""
    return lambda: build_embedding_service(settings)


@router.post(
    "/documents",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    actor: ActorContext = Depends(
        require_permission(Permission.KNOWLEDGE_UPLOAD, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_service_factory: Callable[[], EmbeddingService] = Depends(
        get_embedding_service_factory
    ),
) -> KnowledgeDocumentResponse:
    """Upload, extract, chunk, embed, and store a workspace-scoped document."""
    try:
        raw_bytes = await read_upload_stream_bounded(
            file,
            max_bytes=settings.knowledge_max_file_size_bytes,
        )
    except FileTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    finally:
        await file.close()

    try:
        document = process_uploaded_document(
            db,
            workspace_id=actor.workspace_id,
            raw_bytes=raw_bytes,
            original_filename=file.filename or "",
            settings=settings,
            embedding_service_factory=embedding_service_factory,
        )
    except UnsupportedDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except FileTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except DuplicateKnowledgeDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (DocumentValidationError, DocumentExtractionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except EmbeddingIndexMismatchError as exc:
        logger.warning("Embedding index mismatch: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except EmbeddingConfigurationError as exc:
        logger.warning("Embedding service unavailable: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (
        EmbeddingValidationError,
        EmbeddingTimeoutError,
        EmbeddingProviderError,
    ) as exc:
        logger.warning("Embedding provider failure: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except KnowledgeStorageError as exc:
        logger.error("Storage error persisting document: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error storing document: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to store knowledge document due to a database error.",
        ) from exc

    return KnowledgeDocumentResponse.model_validate(document)


@router.get("/documents", response_model=KnowledgeDocumentListResponse)
def list_knowledge_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: KnowledgeProcessingStatus | None = Query(
        default=None, alias="status"
    ),
    actor: ActorContext = Depends(
        require_permission(Permission.KNOWLEDGE_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> KnowledgeDocumentListResponse:
    """List workspace knowledge documents with pagination and status filtering."""
    try:
        items, total = list_documents(
            db,
            workspace_id=actor.workspace_id,
            page=page,
            page_size=page_size,
            status=status_filter,
        )
    except SQLAlchemyError as exc:
        logger.error("Database error listing documents: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to list knowledge documents due to a database error.",
        ) from exc

    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return KnowledgeDocumentListResponse(
        items=[KnowledgeDocumentResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get(
    "/documents/{document_id}",
    response_model=KnowledgeDocumentResponse,
)
def get_knowledge_document(
    document_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.KNOWLEDGE_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> KnowledgeDocumentResponse:
    """Retrieve metadata and processing status for a workspace knowledge document."""
    try:
        document = get_document_by_id(db, document_id, workspace_id=actor.workspace_id)
    except KnowledgeDocumentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error fetching document: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve knowledge document due to a database error.",
        ) from exc

    return KnowledgeDocumentResponse.model_validate(document)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_knowledge_document(
    document_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.KNOWLEDGE_DELETE, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Delete a workspace knowledge document, its chunks, and its local file."""
    try:
        delete_document_by_id(
            db,
            document_id,
            workspace_id=actor.workspace_id,
            settings=settings,
        )
    except KnowledgeDocumentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except KnowledgeStorageError as exc:
        logger.error("Storage error deleting document: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error deleting document: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to delete knowledge document due to a database error.",
        ) from exc

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/search", response_model=KnowledgeSearchResponse)
def search_knowledge_endpoint(
    payload: KnowledgeSearchRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.KNOWLEDGE_SEARCH, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_service_factory: Callable[[], EmbeddingService] = Depends(
        get_embedding_service_factory
    ),
) -> KnowledgeSearchResponse:
    """Search workspace-indexed knowledge chunks using cosine vector similarity."""
    try:
        results, effective_top_k, effective_min_similarity = search_knowledge(
            db,
            payload,
            workspace_id=actor.workspace_id,
            settings=settings,
            embedding_service_factory=embedding_service_factory,
        )
    except InvalidSearchParameterError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except EmbeddingIndexMismatchError as exc:
        logger.warning("Embedding index mismatch during search: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except EmbeddingConfigurationError as exc:
        logger.warning("Embedding service unavailable: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (
        EmbeddingValidationError,
        EmbeddingTimeoutError,
        EmbeddingProviderError,
    ) as exc:
        logger.warning("Embedding provider failure during search: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        logger.error("Database error searching knowledge: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to search knowledge base due to a database error.",
        ) from exc

    return KnowledgeSearchResponse(
        query=payload.query,
        top_k=effective_top_k,
        min_similarity=effective_min_similarity,
        results=[
            KnowledgeSearchResultItem(
                document_id=item.document_id,
                filename=item.filename,
                chunk_id=item.chunk_id,
                chunk_index=item.chunk_index,
                content=item.content,
                page_number=item.page_number,
                similarity=item.similarity,
            )
            for item in results
        ],
    )
