import asyncio
import io
from pathlib import Path
import uuid
from unittest.mock import MagicMock
import zipfile

import docx
from fastapi import UploadFile
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes.knowledge import get_embedding_service_factory
from app.core.config import Settings, get_settings
from app.knowledge.chunking import chunk_pages, count_tokens
from app.knowledge.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingIndexMismatchError,
    EmbeddingProvider,
    EmbeddingProviderError,
    EmbeddingService,
    EmbeddingTimeoutError,
    EmbeddingValidationError,
    OpenAIEmbeddingProvider,
    build_embedding_service,
)
from app.knowledge.extraction import (
    DocumentExtractionError,
    DocumentValidationError,
    ExtractedPage,
    UnsupportedDocumentError,
    extract_text_from_bytes,
    validate_docx_archive,
    validate_file_type,
)
from app.knowledge.schemas import KnowledgeSearchRequest
from app.knowledge.service import (
    FileTooLargeError,
    KnowledgeStorageError,
    delete_document_by_id,
    ensure_index_metadata_compatible,
    read_upload_stream_bounded,
    resolve_safe_storage_path,
)
from app.main import app as fastapi_app
from app.models.knowledge import (
    EMBEDDING_VECTOR_DIMENSIONS,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeFileType,
    KnowledgeIndexMetadata,
    KnowledgeProcessingStatus,
)


def _make_unit_vector(hot_index: int, secondary_index: int | None = None) -> list[float]:
    vec = [0.0] * EMBEDDING_VECTOR_DIMENSIONS
    if secondary_index is None:
        vec[hot_index] = 1.0
    else:
        vec[hot_index] = 0.8
        vec[secondary_index] = 0.6
    return vec


class StubEmbeddingProvider(EmbeddingProvider):
    """Deterministic stub embedding provider keyed by text keywords."""

    def __init__(
        self,
        *,
        outcomes: list[object] | None = None,
        dimension: int = EMBEDDING_VECTOR_DIMENSIONS,
    ) -> None:
        self._outcomes = list(outcomes) if outcomes else None
        self._dimension = dimension
        self.calls: list[list[str]] = []

    def _vector_for_text(self, text_value: str) -> list[float]:
        lower = text_value.lower()
        if "vpn" in lower or "access" in lower:
            return _make_unit_vector(0)
        if "invoice" in lower or "billing" in lower:
            return _make_unit_vector(1)
        if "laptop" in lower or "hardware" in lower:
            return _make_unit_vector(0, 2)
        vec = [0.0] * self._dimension
        if self._dimension > 3:
            vec[3] = 1.0
        return vec

    def embed_text(self, text_value: str) -> list[float]:
        return self.embed_texts([text_value])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self._outcomes is not None:
            if not self._outcomes:
                raise AssertionError("No stubbed embedding outcomes left")
            outcome = self._outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome  # type: ignore[return-value]
        return [self._vector_for_text(item) for item in texts]


def _build_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create a real multi-page PDF document with embedded Helvetica text."""
    writer = PdfWriter()
    for text_value in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        font_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_ref = writer._add_object(font_dict)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        escaped = (
            text_value.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
        stream_ref = writer._add_object(stream)
        page[NameObject("/Contents")] = stream_ref

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_docx_bytes(
    paragraphs: list[str],
    *,
    table_rows: list[list[str]] | None = None,
) -> bytes:
    doc = docx.Document()
    for para in paragraphs:
        doc.add_paragraph(para)
    if table_rows:
        table = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, cell_text in enumerate(row):
                table.cell(r_idx, c_idx).text = cell_text
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def knowledge_client(
    request_client: TestClient,
    tmp_path: Path,
) -> TestClient:
    """Configure isolated temp storage and deterministic stub embeddings."""
    storage_dir = tmp_path / "knowledge_storage"
    test_settings = Settings(
        knowledge_storage_dir=str(storage_dir),
        knowledge_max_file_size_bytes=512 * 1024,
        embedding_provider="openai",
        embedding_model="text-embedding-3-small",
        embedding_api_key="test-placeholder-key",
        embedding_dimensions=EMBEDDING_VECTOR_DIMENSIONS,
        embedding_batch_size=32,
        knowledge_search_top_k_default=5,
        knowledge_search_top_k_max=10,
        knowledge_search_min_similarity=0.0,
    )
    stub_provider = StubEmbeddingProvider()
    service = EmbeddingService(
        provider=stub_provider,
        provider_name="openai",
        model_name="text-embedding-3-small",
        dimensions=EMBEDDING_VECTOR_DIMENSIONS,
        batch_size=test_settings.embedding_batch_size,
        max_retries=1,
    )

    fastapi_app.dependency_overrides[get_settings] = lambda: test_settings
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: service
    )
    try:
        yield request_client
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)
        fastapi_app.dependency_overrides.pop(get_embedding_service_factory, None)


# --- Unit Tests (No PostgreSQL Required) ---


def test_unit_pdf_docx_and_txt_extraction_and_malformed_rejection() -> None:
    pdf_bytes = _build_pdf_bytes(["Page one   policy.", "Page two\t\tdetails."])
    pdf_pages = extract_text_from_bytes(pdf_bytes, KnowledgeFileType.PDF)
    assert [(p.page_number, p.text) for p in pdf_pages] == [
        (1, "Page one policy."),
        (2, "Page two details."),
    ]

    docx_bytes = _build_docx_bytes(
        ["Access Policy Header"],
        table_rows=[["Role", "Approver"], ["Admin", "Security Lead"]],
    )
    docx_pages = extract_text_from_bytes(docx_bytes, KnowledgeFileType.DOCX)
    assert len(docx_pages) == 1
    assert docx_pages[0].page_number is None
    assert "Access Policy Header" in docx_pages[0].text
    assert "Admin | Security Lead" in docx_pages[0].text

    txt_pages = extract_text_from_bytes(
        b"First paragraph.\r\n\r\n   Second   paragraph   with spaces.  ",
        KnowledgeFileType.TXT,
    )
    assert txt_pages[0].text == "First paragraph.\n\nSecond paragraph with spaces."

    with pytest.raises(UnsupportedDocumentError):
        validate_file_type("notes.md")
    with pytest.raises(DocumentValidationError):
        extract_text_from_bytes(b"", KnowledgeFileType.TXT)
    with pytest.raises(DocumentExtractionError):
        extract_text_from_bytes(b"   \n\n  ", KnowledgeFileType.TXT)
    with pytest.raises(DocumentExtractionError):
        extract_text_from_bytes(b"abc\x00def", KnowledgeFileType.TXT)
    with pytest.raises(DocumentExtractionError):
        extract_text_from_bytes(b"not-a-pdf", KnowledgeFileType.PDF)
    with pytest.raises(DocumentExtractionError):
        extract_text_from_bytes(b"not-a-zip", KnowledgeFileType.DOCX)


def test_unit_docx_zip_bomb_and_streaming_size_limit_and_path_traversal(
    tmp_path: Path,
) -> None:
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"0" * (3 * 1024 * 1024))
    with pytest.raises(DocumentValidationError):
        validate_docx_archive(zip_buf.getvalue(), max_uncompressed_bytes=10 * 1024 * 1024)

    # Streaming upload rejects oversized payloads mid-stream
    oversized_upload = UploadFile(
        filename="large.txt",
        file=io.BytesIO(b"X" * (200 * 1024)),
    )
    with pytest.raises(FileTooLargeError):
        asyncio.run(read_upload_stream_bounded(oversized_upload, max_bytes=100 * 1024))

    # Path traversal rejected
    with pytest.raises(DocumentValidationError):
        resolve_safe_storage_path(tmp_path, "../escape.txt")
    with pytest.raises(DocumentValidationError):
        resolve_safe_storage_path(tmp_path, "nested/escape.txt")


def test_unit_page_aware_chunking_and_overlap() -> None:
    paragraphs = [
        f"Paragraph {idx} operational guidance details for team workflows."
        + " Additional context sentence." * 2
        for idx in range(1, 7)
    ]
    long_pages = [
        ExtractedPage(page_number=1, text="\n\n".join(paragraphs)),
        ExtractedPage(page_number=2, text="Final page guidance."),
    ]
    chunks = chunk_pages(
        long_pages,
        chunk_size_tokens=60,
        chunk_overlap_tokens=20,
    )
    assert len(chunks) >= 3
    assert all(c.content.strip() for c in chunks)
    assert all(c.token_count == count_tokens(c.content) for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert chunks[-1].page_number == 2
    assert all(c.page_number == 1 for c in chunks[:-1])
    assert all(c.token_count <= 60 for c in chunks)
    # Overlap carries at least one trailing paragraph from chunk 0 into chunk 1
    chunk0_paras = set(chunks[0].content.split("\n\n"))
    chunk1_paras = set(chunks[1].content.split("\n\n"))
    assert len(chunk0_paras & chunk1_paras) >= 1


def test_unit_embedding_batching_retries_vector_count_dims_and_non_finite() -> None:
    # Batching: 5 inputs with batch_size=2 => 3 calls ([2, 2, 1])
    provider = StubEmbeddingProvider()
    service = EmbeddingService(provider=provider, dimensions=1536, batch_size=2)
    vectors = service.embed_texts(["vpn 1", "vpn 2", "vpn 3", "vpn 4", "vpn 5"])
    assert len(vectors) == 5
    assert [len(batch) for batch in provider.calls] == [2, 2, 1]

    # Wrong vector count rejected without retry
    wrong_count_provider = StubEmbeddingProvider(outcomes=[[_make_unit_vector(0)]])
    wrong_count_service = EmbeddingService(
        provider=wrong_count_provider, dimensions=1536, max_retries=2
    )
    with pytest.raises(EmbeddingValidationError):
        wrong_count_service.embed_texts(["chunk 1", "chunk 2"])
    assert len(wrong_count_provider.calls) == 1

    # Dimension mismatch rejected without retry
    bad_dim_provider = StubEmbeddingProvider(outcomes=[[[0.1] * 512]])
    bad_dim_service = EmbeddingService(
        provider=bad_dim_provider, dimensions=1536, max_retries=2
    )
    with pytest.raises(EmbeddingValidationError):
        bad_dim_service.embed_text("vpn query")
    assert len(bad_dim_provider.calls) == 1

    # NaN, +inf, -inf vectors rejected
    for bad_scalar in (float("nan"), float("inf"), float("-inf")):
        bad_vec = [0.0] * 1536
        bad_vec[0] = bad_scalar
        bad_scalar_provider = StubEmbeddingProvider(outcomes=[[bad_vec]])
        bad_scalar_service = EmbeddingService(
            provider=bad_scalar_provider, dimensions=1536
        )
        with pytest.raises(EmbeddingValidationError):
            bad_scalar_service.embed_text("vpn query")

    # Transient timeout retried then succeeds
    retry_provider = StubEmbeddingProvider(
        outcomes=[EmbeddingTimeoutError("timeout"), [_make_unit_vector(0)]]
    )
    retry_service = EmbeddingService(
        provider=retry_provider, dimensions=1536, max_retries=2
    )
    recovered = retry_service.embed_text("vpn query")
    assert len(recovered) == 1536
    assert len(retry_provider.calls) == 2

    # Configuration dimension mismatch rejected explicitly
    with pytest.raises(EmbeddingConfigurationError):
        build_embedding_service(
            Settings(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
                embedding_api_key="test-key",
                embedding_dimensions=768,
            )
        )

    # Gemini provider resolves OpenAI-compatible base URL and normalizes vectors
    gemini_service = build_embedding_service(
        Settings(
            embedding_provider="gemini",
            embedding_model="gemini-embedding-001",
            embedding_api_key="test-key",
            embedding_dimensions=1536,
        )
    )
    assert gemini_service.provider_name == "gemini"
    assert gemini_service.model_name == "gemini-embedding-001"
    unnormalized = [3.0, 4.0] + [0.0] * 1534
    normed = EmbeddingService(
        provider=StubEmbeddingProvider(outcomes=[[unnormalized]]),
        provider_name="gemini",
        model_name="gemini-embedding-001",
        dimensions=1536,
    ).embed_text("test")
    assert pytest.approx(normed[:2], abs=1e-6) == [0.6, 0.8]


def test_unit_embedding_index_metadata_consistency_and_similarity_schema() -> None:
    stored_meta = KnowledgeIndexMetadata(
        id=1,
        embedding_provider="openai",
        embedding_model="text-embedding-3-small",
        embedding_dimensions=1536,
    )
    mock_db = MagicMock()
    mock_db.get.return_value = stored_meta

    matching = EmbeddingService(
        provider=StubEmbeddingProvider(),
        provider_name="openai",
        model_name="text-embedding-3-small",
        dimensions=1536,
    )
    assert ensure_index_metadata_compatible(mock_db, matching) is stored_meta

    mismatched_model = EmbeddingService(
        provider=StubEmbeddingProvider(),
        provider_name="openai",
        model_name="text-embedding-3-large",
        dimensions=1536,
    )
    with pytest.raises(EmbeddingIndexMismatchError) as exc_info:
        ensure_index_metadata_compatible(mock_db, mismatched_model)
    assert "text-embedding-3-small" in str(exc_info.value)
    assert "text-embedding-3-large" in str(exc_info.value)

    mismatched_provider = EmbeddingService(
        provider=StubEmbeddingProvider(),
        provider_name="azure-openai",
        model_name="text-embedding-3-small",
        dimensions=1536,
    )
    with pytest.raises(EmbeddingIndexMismatchError):
        ensure_index_metadata_compatible(mock_db, mismatched_provider)

    # Similarity threshold bounds validated by Pydantic
    with pytest.raises(ValidationError):
        KnowledgeSearchRequest(query="access", min_similarity=1.5)
    with pytest.raises(ValidationError):
        KnowledgeSearchRequest(query="access", min_similarity=-1.5)


def test_unit_delete_atomic_rollback_on_file_or_db_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    stored_name = f"{doc_id}.txt"
    ws_dir = tmp_path / str(ws_id)
    ws_dir.mkdir(parents=True, exist_ok=True)
    file_path = ws_dir / stored_name
    file_path.write_bytes(b"important policy")

    settings = Settings(knowledge_storage_dir=str(tmp_path))
    record = KnowledgeDocument(
        id=doc_id,
        workspace_id=ws_id,
        filename=stored_name,
        original_filename="policy.txt",
        file_type=KnowledgeFileType.TXT,
        file_size=16,
        content_hash="abc",
        processing_status=KnowledgeProcessingStatus.COMPLETED,
        chunk_count=1,
    )

    # Case 1: File lock/OSError before commit rolls back DB and preserves file
    db_lock_fail = MagicMock()
    db_lock_fail.scalars.return_value.first.return_value = record
    monkeypatch.setattr(
        Path,
        "replace",
        MagicMock(side_effect=OSError("File is locked")),
    )
    with pytest.raises(KnowledgeStorageError):
        delete_document_by_id(db_lock_fail, doc_id, workspace_id=ws_id, settings=settings)
    db_lock_fail.rollback.assert_called_once()
    db_lock_fail.commit.assert_not_called()
    assert file_path.exists()

    # Case 2: DB commit failure restores staged file so neither DB nor file is lost
    monkeypatch.undo()
    db_commit_fail = MagicMock()
    db_commit_fail.scalars.return_value.first.return_value = record
    db_commit_fail.commit.side_effect = SQLAlchemyError("Commit failed")
    with pytest.raises(SQLAlchemyError):
        delete_document_by_id(db_commit_fail, doc_id, workspace_id=ws_id, settings=settings)
    db_commit_fail.rollback.assert_called_once()
    assert file_path.exists()


def test_unit_openai_embedding_provider_exception_mapping() -> None:
    mock_client = MagicMock()
    mock_client.embeddings.create.side_effect = APITimeoutError(
        request=MagicMock()
    )
    provider = OpenAIEmbeddingProvider(
        api_key="test-key",
        model="text-embedding-3-small",
        dimensions=1536,
        timeout_seconds=5.0,
        client=mock_client,
    )
    with pytest.raises(EmbeddingTimeoutError):
        provider.embed_text("hello")

    mock_client.embeddings.create.side_effect = APIConnectionError(
        request=MagicMock()
    )
    with pytest.raises(EmbeddingProviderError) as exc_info:
        provider.embed_texts(["hello"])
    assert exc_info.value.is_transient is True


# --- PostgreSQL + pgvector Integration Tests ---


def test_pgvector_extension_enabled_in_opsbridge_test(test_engine: Engine) -> None:
    with test_engine.connect() as conn:
        ext = conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one_or_none()
        assert ext == "vector"


def test_upload_valid_pdf_preserves_page_numbers_and_persists_index_metadata(
    knowledge_client: TestClient,
    test_engine: Engine,
) -> None:
    pdf_bytes = _build_pdf_bytes(
        [
            "Employee access request policy requires manager approval.",
            "VPN access is revoked automatically upon offboarding.",
        ]
    )
    response = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("../secrets/access_policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["original_filename"] == "access_policy.pdf"
    assert data["filename"].endswith(".pdf")
    assert "/" not in data["filename"]
    assert "\\" not in data["filename"]
    assert data["file_type"] == "pdf"
    assert data["processing_status"] == "completed"
    assert data["chunk_count"] == 2

    with Session(test_engine) as session:
        doc = session.get(KnowledgeDocument, uuid.UUID(data["id"]))
        assert doc is not None
        chunks = (
            session.query(KnowledgeChunk)
            .filter(KnowledgeChunk.document_id == doc.id)
            .order_by(KnowledgeChunk.chunk_index.asc())
            .all()
        )
        assert len(chunks) == 2
        assert [c.page_number for c in chunks] == [1, 2]
        assert [c.chunk_index for c in chunks] == [0, 1]
        assert all(len(c.embedding) == EMBEDDING_VECTOR_DIMENSIONS for c in chunks)

        index_meta = session.get(KnowledgeIndexMetadata, 1)
        assert index_meta is not None
        assert index_meta.embedding_provider == "openai"
        assert index_meta.embedding_model == "text-embedding-3-small"
        assert index_meta.embedding_dimensions == 1536


def test_upload_valid_docx_and_txt_and_duplicate_rejection(
    knowledge_client: TestClient,
) -> None:
    docx_bytes = _build_docx_bytes(
        [
            "Billing Issue Escalation Guide",
            "Invoice corrections require finance lead approval.",
        ]
    )
    docx_resp = knowledge_client.post(
        "/api/knowledge/documents",
        files={
            "file": (
                "billing_guide.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert docx_resp.status_code == 201
    assert docx_resp.json()["file_type"] == "docx"
    assert docx_resp.json()["processing_status"] == "completed"
    assert docx_resp.json()["chunk_count"] >= 1

    txt_bytes = b"Laptop hardware replacement policy.\n\nSubmit an IT request for replacements."
    txt_resp = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("hardware_policy.txt", txt_bytes, "text/plain")},
    )
    assert txt_resp.status_code == 201
    assert txt_resp.json()["file_type"] == "txt"
    assert txt_resp.json()["processing_status"] == "completed"

    dup_resp = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("duplicate.txt", txt_bytes, "text/plain")},
    )
    assert dup_resp.status_code == 409


def test_upload_unsupported_and_oversized_and_empty_rejection(
    knowledge_client: TestClient,
) -> None:
    bad_ext = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("script.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    empty_file = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert empty_file.status_code == 422

    oversized = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("huge.txt", b"A" * (600 * 1024), "text/plain")},
    )
    assert oversized.status_code == 413


def test_malformed_documents_retain_metadata_and_file_for_inspection(
    knowledge_client: TestClient,
) -> None:
    bad_pdf = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("broken.pdf", b"not-a-real-pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 422

    docs = knowledge_client.get("/api/knowledge/documents").json()["items"]
    failed_docs = [d for d in docs if d["original_filename"] == "broken.pdf"]
    assert len(failed_docs) == 1
    assert failed_docs[0]["processing_status"] == "failed"
    assert failed_docs[0]["processing_error"] is not None

    settings = fastapi_app.dependency_overrides[get_settings]()
    retained_path = (
        Path(settings.knowledge_storage_dir)
        / failed_docs[0]["workspace_id"]
        / failed_docs[0]["filename"]
    )
    assert retained_path.exists()


def test_embedding_failure_marks_document_failed_and_retains_file(
    knowledge_client: TestClient,
) -> None:
    failing_provider = StubEmbeddingProvider(
        outcomes=[EmbeddingProviderError("Embedding API down", is_transient=False)]
    )
    failing_service = EmbeddingService(provider=failing_provider, dimensions=1536)
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: failing_service
    )

    resp = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("policy.txt", b"Employee VPN policy text.", "text/plain")},
    )
    assert resp.status_code == 502

    docs = knowledge_client.get("/api/knowledge/documents").json()["items"]
    assert len(docs) == 1
    assert docs[0]["processing_status"] == "failed"
    assert docs[0]["chunk_count"] == 0
    assert "Embedding API down" in docs[0]["processing_error"]

    settings = fastapi_app.dependency_overrides[get_settings]()
    retained_path = (
        Path(settings.knowledge_storage_dir)
        / docs[0]["workspace_id"]
        / docs[0]["filename"]
    )
    assert retained_path.exists()


def test_embedding_model_mismatch_rejected_on_upload_and_search(
    knowledge_client: TestClient,
) -> None:
    # First document establishes openai / text-embedding-3-small / 1536
    first = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("first.txt", b"VPN access policy.", "text/plain")},
    )
    assert first.status_code == 201

    # Switch configured model to text-embedding-3-large (same 1536 dims!)
    different_model_service = EmbeddingService(
        provider=StubEmbeddingProvider(),
        provider_name="openai",
        model_name="text-embedding-3-large",
        dimensions=1536,
    )
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: different_model_service
    )

    upload_conflict = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("second.txt", b"Billing policy.", "text/plain")},
    )
    assert upload_conflict.status_code == 409

    search_conflict = knowledge_client.post(
        "/api/knowledge/search",
        json={"query": "VPN access policy"},
    )
    assert search_conflict.status_code == 409


def test_document_listing_detail_and_delete_cleanup(
    knowledge_client: TestClient,
    test_engine: Engine,
) -> None:
    r1 = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("doc1.txt", b"VPN access guide.", "text/plain")},
    )
    r2 = knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("doc2.txt", b"Invoice correction guide.", "text/plain")},
    )
    assert r1.status_code == 201 and r2.status_code == 201
    doc1 = r1.json()

    settings = fastapi_app.dependency_overrides[get_settings]()
    stored_path = (
        Path(settings.knowledge_storage_dir)
        / doc1["workspace_id"]
        / doc1["filename"]
    )
    assert stored_path.exists()

    listed = knowledge_client.get("/api/knowledge/documents?page=1&page_size=1")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    assert listed.json()["total_pages"] == 2
    assert len(listed.json()["items"]) == 1

    detail = knowledge_client.get(f"/api/knowledge/documents/{doc1['id']}")
    assert detail.status_code == 200
    assert detail.json()["original_filename"] == "doc1.txt"

    missing = knowledge_client.get(f"/api/knowledge/documents/{uuid.uuid4()}")
    assert missing.status_code == 404

    deleted = knowledge_client.delete(f"/api/knowledge/documents/{doc1['id']}")
    assert deleted.status_code == 204
    assert not stored_path.exists()

    with Session(test_engine) as session:
        remaining_chunks = (
            session.query(KnowledgeChunk)
            .filter(KnowledgeChunk.document_id == uuid.UUID(doc1["id"]))
            .all()
        )
        assert remaining_chunks == []

    deleted_again = knowledge_client.delete(f"/api/knowledge/documents/{doc1['id']}")
    assert deleted_again.status_code == 404


def test_semantic_search_top_k_threshold_document_filter_and_empty_kb(
    knowledge_client: TestClient,
) -> None:
    empty_search = knowledge_client.post(
        "/api/knowledge/search",
        json={"query": "What is our employee VPN access policy?"},
    )
    assert empty_search.status_code == 200
    assert empty_search.json()["results"] == []

    doc_vpn = knowledge_client.post(
        "/api/knowledge/documents",
        files={
            "file": (
                "vpn_policy.pdf",
                _build_pdf_bytes(["Employee VPN access requires security approval."]),
                "application/pdf",
            )
        },
    ).json()
    doc_laptop = knowledge_client.post(
        "/api/knowledge/documents",
        files={
            "file": (
                "hardware.txt",
                b"Laptop hardware replacement instructions.",
                "text/plain",
            )
        },
    ).json()
    doc_billing = knowledge_client.post(
        "/api/knowledge/documents",
        files={
            "file": (
                "billing.txt",
                b"Invoice correction and billing approval guide.",
                "text/plain",
            )
        },
    ).json()
    knowledge_client.post(
        "/api/knowledge/documents",
        files={"file": ("bad.pdf", b"corrupt", "application/pdf")},
    )

    search_resp = knowledge_client.post(
        "/api/knowledge/search",
        json={"query": "employee vpn access", "top_k": 2},
    )
    assert search_resp.status_code == 200
    results = search_resp.json()["results"]
    assert len(results) == 2
    assert results[0]["document_id"] == doc_vpn["id"]
    assert results[0]["filename"] == "vpn_policy.pdf"
    assert results[0]["page_number"] == 1
    assert results[0]["similarity"] >= 0.99
    assert results[1]["document_id"] == doc_laptop["id"]

    strict_resp = knowledge_client.post(
        "/api/knowledge/search",
        json={
            "query": "employee vpn access",
            "top_k": 5,
            "min_similarity": 0.9,
        },
    )
    assert strict_resp.status_code == 200
    assert len(strict_resp.json()["results"]) == 1
    assert strict_resp.json()["results"][0]["document_id"] == doc_vpn["id"]

    filtered_resp = knowledge_client.post(
        "/api/knowledge/search",
        json={
            "query": "employee vpn access",
            "document_ids": [doc_billing["id"]],
        },
    )
    assert filtered_resp.status_code == 200
    assert len(filtered_resp.json()["results"]) == 1
    assert filtered_resp.json()["results"][0]["document_id"] == doc_billing["id"]

    too_many = knowledge_client.post(
        "/api/knowledge/search",
        json={"query": "employee vpn access", "top_k": 50},
    )
    assert too_many.status_code == 422


def test_search_failure_when_embedding_unconfigured_or_provider_errors(
    request_client: TestClient,
) -> None:
    unconfigured = Settings(
        embedding_provider=None,
        embedding_model=None,
        embedding_api_key=None,
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: unconfigured
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: build_embedding_service(unconfigured)
    )
    try:
        resp_503 = request_client.post(
            "/api/knowledge/search",
            json={"query": "access policy"},
        )
        assert resp_503.status_code == 503
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)
        fastapi_app.dependency_overrides.pop(get_embedding_service_factory, None)

    broken_service = EmbeddingService(
        provider=StubEmbeddingProvider(
            outcomes=[EmbeddingProviderError("Upstream down", is_transient=False)]
        ),
        dimensions=1536,
    )
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: broken_service
    )
    try:
        resp_502 = request_client.post(
            "/api/knowledge/search",
            json={"query": "access policy"},
        )
        assert resp_502.status_code == 502
    finally:
        fastapi_app.dependency_overrides.pop(get_embedding_service_factory, None)
