from dataclasses import dataclass
from functools import lru_cache
import re

import tiktoken

from app.knowledge.extraction import ExtractedPage

DEFAULT_TIKTOKEN_ENCODING = "cl100k_base"
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class TextChunk:
    """Token-bounded text chunk with deterministic ordering and page attribution."""

    chunk_index: int
    content: str
    page_number: int | None
    token_count: int


@lru_cache
def get_tokenizer() -> tiktoken.Encoding:
    """Return cached tiktoken cl100k_base encoder."""
    return tiktoken.get_encoding(DEFAULT_TIKTOKEN_ENCODING)


def count_tokens(text: str) -> int:
    """Count tokens using the cl100k_base tokenizer."""
    if not text:
        return 0
    return len(get_tokenizer().encode(text))


def _split_oversized_unit(text: str, chunk_size_tokens: int) -> list[str]:
    """Split a single paragraph exceeding chunk_size_tokens by sentences or tokens."""
    if count_tokens(text) <= chunk_size_tokens:
        return [text]

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if len(sentences) > 1:
        units: list[str] = []
        current: list[str] = []
        for sentence in sentences:
            if count_tokens(sentence) > chunk_size_tokens:
                if current:
                    units.append(" ".join(current))
                    current = []
                units.extend(_split_by_tokens(sentence, chunk_size_tokens))
            else:
                candidate = " ".join([*current, sentence])
                if count_tokens(candidate) <= chunk_size_tokens:
                    current.append(sentence)
                else:
                    if current:
                        units.append(" ".join(current))
                    current = [sentence]
        if current:
            units.append(" ".join(current))
        return units

    return _split_by_tokens(text, chunk_size_tokens)


def _split_by_tokens(text: str, chunk_size_tokens: int) -> list[str]:
    encoder = get_tokenizer()
    tokens = encoder.encode(text)
    parts: list[str] = []
    for start in range(0, len(tokens), chunk_size_tokens):
        piece = encoder.decode(tokens[start : start + chunk_size_tokens]).strip()
        if piece:
            parts.append(piece)
    return parts


def _build_overlap_units(
    units: list[str],
    overlap_tokens: int,
) -> list[str]:
    if overlap_tokens <= 0 or not units:
        return []

    kept: list[str] = []
    running_tokens = 0
    for unit in reversed(units):
        unit_tokens = count_tokens(unit)
        if kept and running_tokens + unit_tokens > overlap_tokens:
            break
        if not kept and unit_tokens > overlap_tokens:
            encoder = get_tokenizer()
            tail_tokens = encoder.encode(unit)[-overlap_tokens:]
            tail_text = encoder.decode(tail_tokens).strip()
            if tail_text:
                kept.insert(0, tail_text)
            break
        kept.insert(0, unit)
        running_tokens += unit_tokens
        if running_tokens >= overlap_tokens:
            break
    return kept


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    chunk_size_tokens: int = 800,
    chunk_overlap_tokens: int = 120,
) -> list[TextChunk]:
    """Split extracted pages into page-aware token-bounded chunks with overlap."""
    if chunk_size_tokens <= 0:
        raise ValueError("chunk_size_tokens must be positive")
    if chunk_overlap_tokens < 0 or chunk_overlap_tokens >= chunk_size_tokens:
        raise ValueError(
            "chunk_overlap_tokens must be non-negative and less than chunk_size_tokens"
        )

    chunks: list[TextChunk] = []
    next_index = 0

    for page in pages:
        raw_paragraphs = [
            para.strip() for para in page.text.split("\n\n") if para.strip()
        ]
        units: list[str] = []
        for para in raw_paragraphs:
            units.extend(_split_oversized_unit(para, chunk_size_tokens))

        if not units:
            continue

        current_units: list[str] = []
        for unit in units:
            candidate = "\n\n".join([*current_units, unit]) if current_units else unit
            if count_tokens(candidate) <= chunk_size_tokens:
                current_units.append(unit)
            else:
                if current_units:
                    content = "\n\n".join(current_units).strip()
                    if content:
                        chunks.append(
                            TextChunk(
                                chunk_index=next_index,
                                content=content,
                                page_number=page.page_number,
                                token_count=count_tokens(content),
                            )
                        )
                        next_index += 1

                    overlap_units = _build_overlap_units(
                        current_units,
                        chunk_overlap_tokens,
                    )
                    while (
                        overlap_units
                        and count_tokens("\n\n".join([*overlap_units, unit]))
                        > chunk_size_tokens
                    ):
                        overlap_units.pop(0)
                    current_units = [*overlap_units, unit]
                else:
                    current_units = [unit]

        if current_units:
            content = "\n\n".join(current_units).strip()
            if content:
                chunks.append(
                    TextChunk(
                        chunk_index=next_index,
                        content=content,
                        page_number=page.page_number,
                        token_count=count_tokens(content),
                    )
                )
                next_index += 1

    return chunks
