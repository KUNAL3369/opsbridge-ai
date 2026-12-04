from collections.abc import Callable
import hashlib
import logging
from pathlib import Path
import uuid

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.knowledge.chunking import chunk_pages
from app.knowledge.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingIndexMismatchError,
    EmbeddingProviderError,
    EmbeddingService,
    EmbeddingTimeoutError,
    EmbeddingValidationError,
)
from app.knowledge.extraction import (
    DocumentExtractionError,
    DocumentValidationError,
    UnsupportedDocumentError,
    extract_text_from_bytes,
    sanitize_filename,
    validate_file_type,
)
from app.knowledge.retrieval import RetrievedChunk, search_knowledge_chunks
from app.knowledge.schemas import KnowledgeSearchRequest
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeIndexMetadata,
    KnowledgeProcessingStatus,
)

logger = logging.getLogger(__name__)

_STREAM_CHUNK_BYTES = 64 * 1024


class KnowledgeDocumentNotFoundError(Exception):
    """Raised when a requested knowledge document does not exist."""


class DuplicateKnowledgeDocumentError(Exception):
    """Raised when a document with identical content is already indexed."""


class FileTooLargeError(Exception):
    """Raised when an uploaded file exceeds the configured byte size limit."""


class InvalidSearchParameterError(Exception):
    """Raised when a semantic search parameter exceeds configured limits."""


class KnowledgeStorageError(Exception):
    """Raised when local document storage and database state cannot be synchronized safely."""


def resolve_safe_storage_path(
    storage_dir: Path,
    stored_filename: str,
    *,
    workspace_id: uuid.UUID | None = None,
) -> Path:
    """Resolve a stored filename strictly inside storage_dir (optionally scoped by workspace_id)."""
    base_dir = (
        (storage_dir / str(workspace_id)).resolve()
        if workspace_id is not None
        else storage_dir.resolve()
    )
    leaf = Path(stored_filename).name
    if not leaf or leaf != stored_filename:
        raise DocumentValidationError("Invalid storage filename.")
    candidate = (base_dir / leaf).resolve()
    if not candidate.is_relative_to(base_dir):
        raise DocumentValidationError("Unsafe storage path rejected.")
    return candidate


async def read_upload_stream_bounded(
    upload: UploadFile,
    *,
    max_bytes: int,
) -> bytes:
    """Read an uploaded file stream in chunks, aborting if size exceeds max_bytes."""
    buffer = bytearray()
    while True:
        chunk = await upload.read(_STREAM_CHUNK_BYTES)
        if not chunk:
            break
        if len(buffer) + len(chunk) > max_bytes:
            raise FileTooLargeError(
                f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes."
            )
        buffer.extend(chunk)
    return bytes(buffer)


def ensure_index_metadata_compatible(
    db: Session,
    embedding_service: EmbeddingService,
) -> KnowledgeIndexMetadata | None:
    """Verify configured embedding provider/model/dimensions match the persisted index."""
    index_meta = db.get(KnowledgeIndexMetadata, 1)
    if index_meta is None:
        return None

    if (
        index_meta.embedding_provider != embedding_service.provider_name
        or index_meta.embedding_model != embedding_service.model_name
        or index_meta.embedding_dimensions != embedding_service.dimensions
    ):
        raise EmbeddingIndexMismatchError(
            "Configured embedding settings "
            f"({embedding_service.provider_name}/{embedding_service.model_name}, "
            f"{embedding_service.dimensions} dims) do not match the existing knowledge index "
            f"({index_meta.embedding_provider}/{index_meta.embedding_model}, "
            f"{index_meta.embedding_dimensions} dims). Restore the original embedding "
            "configuration or re-index the knowledge base before proceeding."
        )
    return index_meta


def _mark_document_failed(
    db: Session,
    document_id: uuid.UUID,
    error_message: str,
    *,
    workspace_id: uuid.UUID,
) -> None:
    """Record failed processing status and safe error without keeping partial chunks."""
    try:
        doc = db.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.workspace_id == workspace_id,
            )
        ).first()
        if doc is None:
            return
        doc.processing_status = KnowledgeProcessingStatus.FAILED
        doc.processing_error = error_message[:500]
        doc.chunk_count = 0
        db.commit()
    except SQLAlchemyError:
        db.rollback()


def process_uploaded_document(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    raw_bytes: bytes,
    original_filename: str,
    settings: Settings,
    embedding_service_factory: Callable[[], EmbeddingService],
) -> KnowledgeDocument:
    """Validate, store, extract, chunk, embed, and persist a workspace-scoped document."""
    sanitized_name = sanitize_filename(original_filename)
    file_type = validate_file_type(sanitized_name)

    if not raw_bytes:
        raise DocumentValidationError("Uploaded file is empty.")
    if len(raw_bytes) > settings.knowledge_max_file_size_bytes:
        raise FileTooLargeError(
            f"Uploaded file exceeds maximum allowed size of "
            f"{settings.knowledge_max_file_size_bytes} bytes."
        )

    content_hash = hashlib.sha256(raw_bytes).hexdigest()
    existing_doc = db.execute(
        select(KnowledgeDocument).where(
            KnowledgeDocument.workspace_id == workspace_id,
            KnowledgeDocument.content_hash == content_hash,
            KnowledgeDocument.processing_status != KnowledgeProcessingStatus.FAILED,
        )
    ).scalar_one_or_none()
    if existing_doc is not None:
        raise DuplicateKnowledgeDocumentError(
            f"Document with identical content already exists in this workspace (id: {existing_doc.id})."
        )

    document_id = uuid.uuid4()
    stored_filename = f"{document_id}.{file_type.value}"
    storage_dir = Path(settings.knowledge_storage_dir)
    workspace_dir = storage_dir / str(workspace_id)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    target_path = resolve_safe_storage_path(
        storage_dir,
        stored_filename,
        workspace_id=workspace_id,
    )

    try:
        target_path.write_bytes(raw_bytes)
    except OSError as exc:
        logger.error("Failed to write uploaded knowledge file: %s", exc.__class__.__name__)
        raise KnowledgeStorageError("Unable to store uploaded document file.") from exc

    document = KnowledgeDocument(
        id=document_id,
        workspace_id=workspace_id,
        filename=stored_filename,
        original_filename=sanitized_name,
        file_type=file_type,
        file_size=len(raw_bytes),
        content_hash=content_hash,
        processing_status=KnowledgeProcessingStatus.UPLOADED,
        processing_error=None,
        chunk_count=0,
    )
    try:
        db.add(document)
        db.commit()
        db.refresh(document)
    except SQLAlchemyError:
        db.rollback()
        target_path.unlink(missing_ok=True)
        raise

    # Transition to processing; retain document row + local file if processing fails
    try:
        document.processing_status = KnowledgeProcessingStatus.PROCESSING
        db.commit()

        pages = extract_text_from_bytes(
            raw_bytes,
            file_type,
            max_pdf_pages=settings.knowledge_max_pdf_pages,
            max_docx_uncompressed_bytes=settings.knowledge_max_docx_uncompressed_bytes,
        )
        chunks = chunk_pages(
            pages,
            chunk_size_tokens=settings.knowledge_chunk_size_tokens,
            chunk_overlap_tokens=settings.knowledge_chunk_overlap_tokens,
        )
        if not chunks:
            raise DocumentExtractionError(
                "Document produced no non-empty text chunks."
            )

        embedding_service = embedding_service_factory()
        existing_index_meta = ensure_index_metadata_compatible(db, embedding_service)

        vectors = embedding_service.embed_texts([c.content for c in chunks])
        if len(vectors) != len(chunks):
            raise EmbeddingValidationError(
                "Embedding count did not match chunk count."
            )

        if existing_index_meta is None:
            db.add(
                KnowledgeIndexMetadata(
                    id=1,
                    embedding_provider=embedding_service.provider_name,
                    embedding_model=embedding_service.model_name,
                    embedding_dimensions=embedding_service.dimensions,
                )
            )

        chunk_models = [
            KnowledgeChunk(
                workspace_id=workspace_id,
                document_id=document.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                page_number=chunk.page_number,
                token_count=chunk.token_count,
                embedding=vector,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        db.add_all(chunk_models)
        document.chunk_count = len(chunk_models)
        document.processing_status = KnowledgeProcessingStatus.COMPLETED
        document.processing_error = None
        db.commit()
        db.refresh(document)
        return document

    except (
        DocumentValidationError,
        DocumentExtractionError,
        UnsupportedDocumentError,
    ) as exc:
        db.rollback()
        _mark_document_failed(db, document.id, str(exc), workspace_id=workspace_id)
        raise
    except (
        EmbeddingIndexMismatchError,
        EmbeddingConfigurationError,
        EmbeddingValidationError,
        EmbeddingTimeoutError,
        EmbeddingProviderError,
    ) as exc:
        db.rollback()
        _mark_document_failed(db, document.id, str(exc), workspace_id=workspace_id)
        raise
    except SQLAlchemyError:
        db.rollback()
        _mark_document_failed(
            db,
            document.id,
            "Database error while persisting document chunks.",
            workspace_id=workspace_id,
        )
        raise


def list_documents(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    page: int,
    page_size: int,
    status: KnowledgeProcessingStatus | None = None,
) -> tuple[list[KnowledgeDocument], int]:
    """Return paginated workspace knowledge documents ordered newest first."""
    filters = [KnowledgeDocument.workspace_id == workspace_id]
    if status is not None:
        filters.append(KnowledgeDocument.processing_status == status)

    total = int(
        db.execute(
            select(func.count()).select_from(KnowledgeDocument).where(*filters)
        ).scalar_one()
    )

    offset = (page - 1) * page_size
    stmt = (
        select(KnowledgeDocument)
        .where(*filters)
        .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    items = list(db.execute(stmt).scalars().all())
    return items, total


def get_document_by_id(
    db: Session,
    document_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
) -> KnowledgeDocument:
    """Fetch a workspace-scoped knowledge document by UUID or raise KnowledgeDocumentNotFoundError."""
    record = db.scalars(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.workspace_id == workspace_id,
        )
    ).first()
    if record is None:
        raise KnowledgeDocumentNotFoundError(
            f"Knowledge document {document_id} not found."
        )
    return record


def delete_document_by_id(
    db: Session,
    document_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
    settings: Settings,
) -> None:
    """Atomically delete workspace document DB rows and local file without silent split-brain."""
    record = get_document_by_id(db, document_id, workspace_id=workspace_id)
    stored_filename = record.filename
    storage_dir = Path(settings.knowledge_storage_dir)
    target_path = resolve_safe_storage_path(
        storage_dir,
        stored_filename,
        workspace_id=workspace_id,
    )
    if not target_path.exists():
        legacy_path = resolve_safe_storage_path(storage_dir, stored_filename)
        if legacy_path.exists():
            target_path = legacy_path
    staged_path = target_path.with_name(f"{target_path.name}.deleting")

    file_staged = False
    try:
        db.delete(record)
        db.flush()
        if target_path.exists():
            target_path.replace(staged_path)
            file_staged = True
        db.commit()
    except OSError as exc:
        db.rollback()
        if file_staged and staged_path.exists() and not target_path.exists():
            try:
                staged_path.replace(target_path)
            except OSError:
                pass
        raise KnowledgeStorageError(
            "Unable to remove local document file during deletion."
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        if file_staged and staged_path.exists() and not target_path.exists():
            try:
                staged_path.replace(target_path)
            except OSError as restore_exc:
                logger.error(
                    "Failed to restore staged file after DB rollback for %s: %s",
                    document_id,
                    restore_exc.__class__.__name__,
                )
        raise

    if file_staged and staged_path.exists():
        try:
            staged_path.unlink(missing_ok=True)
        except OSError as exc:
            raise KnowledgeStorageError(
                "Document removed from database, but final file cleanup failed."
            ) from exc


def search_knowledge(
    db: Session,
    payload: KnowledgeSearchRequest,
    *,
    workspace_id: uuid.UUID,
    settings: Settings,
    embedding_service_factory: Callable[[], EmbeddingService],
) -> tuple[list[RetrievedChunk], int, float]:
    """Embed query text and retrieve matching grounded chunks within one workspace."""
    top_k = (
        payload.top_k
        if payload.top_k is not None
        else settings.knowledge_search_top_k_default
    )
    if top_k > settings.knowledge_search_top_k_max:
        raise InvalidSearchParameterError(
            f"top_k cannot exceed maximum configured limit of {settings.knowledge_search_top_k_max}."
        )

    min_similarity = (
        payload.min_similarity
        if payload.min_similarity is not None
        else settings.knowledge_search_min_similarity
    )

    embedding_service = embedding_service_factory()
    ensure_index_metadata_compatible(db, embedding_service)
    query_vector = embedding_service.embed_text(payload.query)

    results = search_knowledge_chunks(
        db,
        workspace_id=workspace_id,
        query_embedding=query_vector,
        top_k=top_k,
        min_similarity=min_similarity,
        document_ids=payload.document_ids,
    )
    return results, top_k, min_similarity
