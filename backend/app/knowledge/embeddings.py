from abc import ABC, abstractmethod
import logging
import math
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

from app.core.config import Settings
from app.models.knowledge import EMBEDDING_VECTOR_DIMENSIONS

logger = logging.getLogger(__name__)

GEMINI_OPENAI_COMPAT_BASE_URL = (
    "https://generativelanguage.googleapis.com/v1beta/openai/"
)
SUPPORTED_EMBEDDING_PROVIDERS = frozenset({"openai", "gemini"})


class EmbeddingError(Exception):
    """Base exception for embedding generation failures."""


class EmbeddingConfigurationError(EmbeddingError):
    """Raised when embedding provider settings are missing or incompatible."""


class EmbeddingIndexMismatchError(EmbeddingConfigurationError):
    """Raised when configured embedding provider/model/dimensions conflict with the persisted index."""


class EmbeddingTimeoutError(EmbeddingError):
    """Raised when an upstream embedding request times out."""


class EmbeddingProviderError(EmbeddingError):
    """Raised when an upstream embedding provider call fails."""

    def __init__(self, message: str, *, is_transient: bool = True) -> None:
        super().__init__(message)
        self.is_transient = is_transient


class EmbeddingValidationError(EmbeddingError):
    """Raised when embedding vectors fail dimension or numerical validation."""


class EmbeddingProvider(ABC):
    """Provider-independent interface for generating dense text embeddings."""

    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        """Generate an embedding vector for a single text string."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate embedding vectors for a batch of text strings."""


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI-compatible SDK implementation of EmbeddingProvider."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        dimensions: int,
        timeout_seconds: float,
        base_url: str | None = None,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._dimensions = dimensions
        if client is not None:
            self._client = client
        else:
            client_kwargs: dict[str, Any] = {
                "api_key": api_key,
                "timeout": timeout_seconds,
                "max_retries": 0,
            }
            if base_url:
                client_kwargs["base_url"] = base_url
            self._client = OpenAI(**client_kwargs)

    def embed_text(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        try:
            response = self._client.embeddings.create(
                model=self._model,
                input=texts,
                dimensions=self._dimensions,
            )
        except APITimeoutError as exc:
            raise EmbeddingTimeoutError("Embedding provider request timed out.") from exc
        except (RateLimitError, APIConnectionError, InternalServerError) as exc:
            raise EmbeddingProviderError(
                "Embedding provider is temporarily unavailable.",
                is_transient=True,
            ) from exc
        except APIStatusError as exc:
            is_transient = exc.status_code >= 500 or exc.status_code == 429
            raise EmbeddingProviderError(
                "Embedding provider rejected the embedding request.",
                is_transient=is_transient,
            ) from exc
        except OpenAIError as exc:
            raise EmbeddingProviderError(
                "Embedding provider encountered an unexpected error.",
                is_transient=False,
            ) from exc

        data = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in data]


class EmbeddingService:
    """Coordinates batched embedding generation, bounded retries, and vector checks."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        provider_name: str = "openai",
        model_name: str = "text-embedding-3-small",
        dimensions: int = EMBEDDING_VECTOR_DIMENSIONS,
        batch_size: int = 32,
        max_retries: int = 2,
    ) -> None:
        if dimensions != EMBEDDING_VECTOR_DIMENSIONS:
            raise EmbeddingConfigurationError(
                f"Configured embedding dimensions ({dimensions}) do not match "
                f"database vector column dimensions ({EMBEDDING_VECTOR_DIMENSIONS})."
            )
        self._provider = provider
        self.provider_name = provider_name.strip().lower()
        self.model_name = model_name.strip()
        self.dimensions = dimensions
        self._dimensions = dimensions
        self._batch_size = max(1, batch_size)
        self._max_retries = max(0, max_retries)

    def _validate_vectors(
        self,
        vectors: list[list[float]],
        *,
        expected_count: int,
    ) -> list[list[float]]:
        if len(vectors) != expected_count:
            raise EmbeddingValidationError(
                f"Expected {expected_count} embedding vectors, received {len(vectors)}."
            )

        validated: list[list[float]] = []
        for vec in vectors:
            if not isinstance(vec, (list, tuple)) or len(vec) != self._dimensions:
                actual = len(vec) if isinstance(vec, (list, tuple)) else "non-sequence"
                raise EmbeddingValidationError(
                    f"Embedding dimension mismatch: expected {self._dimensions}, got {actual}."
                )
            floats: list[float] = []
            for value in vec:
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    raise EmbeddingValidationError(
                        "Embedding vector contains non-numeric values."
                    )
                fval = float(value)
                if not math.isfinite(fval):
                    raise EmbeddingValidationError(
                        "Embedding vector contains non-finite values."
                    )
                floats.append(fval)
            if self.provider_name == "gemini":
                norm = math.sqrt(sum(val * val for val in floats))
                if norm > 0.0:
                    floats = [val / norm for val in floats]
            validated.append(floats)
        return validated

    def _call_with_retries(self, batch: list[str]) -> list[list[float]]:
        last_error: EmbeddingError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                if len(batch) == 1:
                    raw = [self._provider.embed_text(batch[0])]
                else:
                    raw = self._provider.embed_texts(batch)
                return self._validate_vectors(raw, expected_count=len(batch))
            except (EmbeddingValidationError, EmbeddingConfigurationError):
                raise
            except EmbeddingTimeoutError as exc:
                last_error = exc
                logger.warning(
                    "Embedding attempt %d/%d timed out",
                    attempt + 1,
                    self._max_retries + 1,
                )
            except EmbeddingProviderError as exc:
                last_error = exc
                logger.warning(
                    "Embedding attempt %d/%d failed (%s)",
                    attempt + 1,
                    self._max_retries + 1,
                    "transient" if exc.is_transient else "non-transient",
                )
                if not exc.is_transient:
                    raise

        assert last_error is not None
        raise last_error

    def embed_text(self, text: str) -> list[float]:
        """Generate and validate an embedding vector for a single query or chunk."""
        cleaned = text.strip()
        if not cleaned:
            raise EmbeddingValidationError("Cannot embed empty text.")
        return self._call_with_retries([cleaned])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate and validate embedding vectors for all texts in batches."""
        if not texts:
            return []
        if any(not item.strip() for item in texts):
            raise EmbeddingValidationError("Cannot embed empty text items.")

        all_vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            all_vectors.extend(self._call_with_retries(batch))
        return all_vectors


def build_embedding_service(settings: Settings) -> EmbeddingService:
    """Construct an EmbeddingService from explicit application settings."""
    provider_name = (settings.embedding_provider or "").strip().lower()
    model_name = (settings.embedding_model or "").strip()
    api_key = (
        settings.embedding_api_key.get_secret_value().strip()
        if settings.embedding_api_key is not None
        else ""
    )

    if not provider_name:
        raise EmbeddingConfigurationError("Embedding provider is not configured.")
    if provider_name not in SUPPORTED_EMBEDDING_PROVIDERS:
        raise EmbeddingConfigurationError(
            f"Unsupported embedding provider '{provider_name}'."
        )
    if not model_name:
        raise EmbeddingConfigurationError("Embedding model is not configured.")
    if not api_key:
        raise EmbeddingConfigurationError("Embedding API key is not configured.")
    if settings.embedding_dimensions != EMBEDDING_VECTOR_DIMENSIONS:
        raise EmbeddingConfigurationError(
            f"Configured EMBEDDING_DIMENSIONS ({settings.embedding_dimensions}) does not "
            f"match database vector column ({EMBEDDING_VECTOR_DIMENSIONS}). "
            "Run a schema migration and re-embed existing documents before changing dimensions."
        )

    configured_base_url = (settings.embedding_base_url or "").strip() or None
    effective_base_url = (
        configured_base_url
        if configured_base_url is not None
        else (
            GEMINI_OPENAI_COMPAT_BASE_URL
            if provider_name == "gemini"
            else None
        )
    )

    provider = OpenAIEmbeddingProvider(
        api_key=api_key,
        model=model_name,
        dimensions=settings.embedding_dimensions,
        timeout_seconds=settings.embedding_timeout_seconds,
        base_url=effective_base_url,
    )
    return EmbeddingService(
        provider=provider,
        provider_name=provider_name,
        model_name=model_name,
        dimensions=settings.embedding_dimensions,
        batch_size=settings.embedding_batch_size,
        max_retries=settings.embedding_max_retries,
    )
