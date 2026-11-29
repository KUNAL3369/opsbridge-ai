from dataclasses import dataclass
import io
from pathlib import Path
import re
import zipfile

import docx
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.models.knowledge import KnowledgeFileType


class UnsupportedDocumentError(Exception):
    """Raised when an uploaded file has an unsupported extension or content type."""


class DocumentValidationError(Exception):
    """Raised when an uploaded file fails size, emptiness, or safety validation."""


class DocumentExtractionError(Exception):
    """Raised when text cannot be extracted safely from a document."""


@dataclass(frozen=True)
class ExtractedPage:
    """Extracted text segment with optional 1-based page attribution."""

    page_number: int | None
    text: str


_HORIZONTAL_WS_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def sanitize_filename(filename: str | None) -> str:
    """Strip path components and control characters from a client-supplied filename."""
    if not filename:
        return "document"
    leaf = Path(filename.replace("\\", "/")).name
    cleaned = "".join(ch for ch in leaf if ch >= " " and ch != "\x7f").strip()
    return cleaned[:255] if cleaned else "document"


def validate_file_type(filename: str | None) -> KnowledgeFileType:
    """Validate uploaded filename against the supported document extensions."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower().lstrip(".")
    try:
        return KnowledgeFileType(ext)
    except ValueError as exc:
        raise UnsupportedDocumentError(
            "Unsupported file type. Allowed types: PDF, DOCX, TXT."
        ) from exc


def normalize_text(raw: str) -> str:
    """Normalize whitespace while preserving paragraph boundaries."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_WS_RE.sub(" ", line).strip() for line in text.split("\n")]
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def validate_docx_archive(
    raw_bytes: bytes,
    *,
    max_uncompressed_bytes: int = 50 * 1024 * 1024,
    max_entries: int = 500,
    max_compression_ratio: float = 100.0,
) -> None:
    """Inspect a DOCX ZIP container to block malformed archives and ZIP bombs."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            infos = archive.infolist()
            if len(infos) > max_entries:
                raise DocumentValidationError(
                    "DOCX archive exceeds maximum allowed entry count."
                )

            total_uncompressed = 0
            for info in infos:
                if info.file_size < 0 or info.compress_size < 0:
                    raise DocumentExtractionError("Malformed DOCX archive entry.")
                total_uncompressed += info.file_size
                if total_uncompressed > max_uncompressed_bytes:
                    raise DocumentValidationError(
                        "DOCX archive uncompressed content exceeds safety limit."
                    )
                if info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > max_compression_ratio and info.file_size > 1024 * 1024:
                        raise DocumentValidationError(
                            "DOCX archive compression ratio exceeds safety limit."
                        )
                elif info.file_size > 1024 * 1024:
                    raise DocumentValidationError(
                        "DOCX archive entry exceeds uncompressed safety limit."
                    )

            if "word/document.xml" not in archive.namelist():
                raise DocumentExtractionError(
                    "Malformed DOCX file: missing document body."
                )
    except zipfile.BadZipFile as exc:
        raise DocumentExtractionError("Malformed DOCX file.") from exc


def _extract_pdf_pages(
    raw_bytes: bytes,
    *,
    max_pdf_pages: int,
) -> list[ExtractedPage]:
    if not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise DocumentExtractionError("File content is not a valid PDF document.")

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        if reader.is_encrypted:
            raise DocumentExtractionError(
                "Encrypted PDF documents are not supported."
            )
        if len(reader.pages) > max_pdf_pages:
            raise DocumentValidationError(
                f"PDF exceeds maximum allowed page limit of {max_pdf_pages}."
            )

        pages: list[ExtractedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = normalize_text(page.extract_text() or "")
            if page_text:
                pages.append(ExtractedPage(page_number=idx, text=page_text))
    except (DocumentExtractionError, DocumentValidationError):
        raise
    except (PdfReadError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise DocumentExtractionError("Unable to parse PDF document.") from exc

    if not pages:
        raise DocumentExtractionError("PDF document contains no extractable text.")
    return pages


def _extract_docx_pages(
    raw_bytes: bytes,
    *,
    max_docx_uncompressed_bytes: int,
) -> list[ExtractedPage]:
    validate_docx_archive(
        raw_bytes,
        max_uncompressed_bytes=max_docx_uncompressed_bytes,
    )

    try:
        document = docx.Document(io.BytesIO(raw_bytes))
        blocks: list[str] = []
        for para in document.paragraphs:
            cleaned = normalize_text(para.text)
            if cleaned:
                blocks.append(cleaned)
        for table in document.tables:
            for row in table.rows:
                row_cells = [
                    normalize_text(cell.text)
                    for cell in row.cells
                    if normalize_text(cell.text)
                ]
                if row_cells:
                    blocks.append(" | ".join(row_cells))
    except Exception as exc:
        raise DocumentExtractionError("Unable to parse DOCX document.") from exc

    combined = normalize_text("\n\n".join(blocks))
    if not combined:
        raise DocumentExtractionError("DOCX document contains no extractable text.")
    return [ExtractedPage(page_number=None, text=combined)]


def _extract_txt_pages(raw_bytes: bytes) -> list[ExtractedPage]:
    if b"\x00" in raw_bytes:
        raise DocumentExtractionError("TXT file contains binary data.")
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentExtractionError("TXT file must be valid UTF-8 text.") from exc

    normalized = normalize_text(decoded)
    if not normalized:
        raise DocumentExtractionError("TXT document is empty.")
    return [ExtractedPage(page_number=None, text=normalized)]


def extract_text_from_bytes(
    raw_bytes: bytes,
    file_type: KnowledgeFileType,
    *,
    max_pdf_pages: int = 200,
    max_docx_uncompressed_bytes: int = 50 * 1024 * 1024,
) -> list[ExtractedPage]:
    """Extract normalized text pages from PDF, DOCX, or TXT bytes."""
    if not raw_bytes:
        raise DocumentValidationError("Uploaded file is empty.")

    if file_type == KnowledgeFileType.PDF:
        return _extract_pdf_pages(raw_bytes, max_pdf_pages=max_pdf_pages)
    if file_type == KnowledgeFileType.DOCX:
        return _extract_docx_pages(
            raw_bytes,
            max_docx_uncompressed_bytes=max_docx_uncompressed_bytes,
        )
    if file_type == KnowledgeFileType.TXT:
        return _extract_txt_pages(raw_bytes)

    raise UnsupportedDocumentError("Unsupported document type.")
