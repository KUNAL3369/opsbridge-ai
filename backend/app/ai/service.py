import logging

from pydantic import ValidationError

from app.ai.base import (
    LLMConfigurationError,
    LLMError,
    LLMInputTooLargeError,
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.ai.providers.openai import OpenAIProvider
from app.ai.schemas import AIAnalysisOutput
from app.core.config import Settings

logger = logging.getLogger(__name__)


def validate_analysis_payload(raw_payload: str | dict[str, object]) -> AIAnalysisOutput:
    """Validate raw LLM output strictly against AIAnalysisOutput."""
    try:
        if isinstance(raw_payload, str):
            return AIAnalysisOutput.model_validate_json(raw_payload)
        if isinstance(raw_payload, dict):
            return AIAnalysisOutput.model_validate(raw_payload)
    except ValidationError as exc:
        raise LLMValidationError(
            "LLM provider returned malformed or schema-invalid output."
        ) from exc

    raise LLMValidationError("LLM provider returned an unsupported response type.")


class AIAnalysisService:
    """Coordinates input limits, provider calls, bounded retries, and validation."""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        max_retries: int = 2,
        max_input_chars: int = 6000,
    ) -> None:
        self._provider = provider
        self._max_retries = max(0, max_retries)
        self._max_input_chars = max_input_chars

    def analyze_request(self, *, title: str, description: str) -> AIAnalysisOutput:
        """Analyze request content and return validated structured recommendations."""
        total_chars = len(title) + len(description)
        if total_chars > self._max_input_chars:
            raise LLMInputTooLargeError(
                f"Request content exceeds maximum LLM input size of {self._max_input_chars} characters."
            )

        last_error: LLMError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                raw_response = self._provider.analyze_request(
                    title=title,
                    description=description,
                )
                return validate_analysis_payload(raw_response)
            except (LLMValidationError, LLMConfigurationError):
                raise
            except LLMTimeoutError as exc:
                last_error = exc
                logger.warning(
                    "LLM analysis attempt %d/%d timed out",
                    attempt + 1,
                    self._max_retries + 1,
                )
            except LLMProviderError as exc:
                last_error = exc
                logger.warning(
                    "LLM analysis attempt %d/%d failed (%s)",
                    attempt + 1,
                    self._max_retries + 1,
                    "transient" if exc.is_transient else "non-transient",
                )
                if not exc.is_transient:
                    raise

        assert last_error is not None
        raise last_error


GEMINI_OPENAI_COMPAT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_DISALLOWED_EMBEDDING_MODEL_MARKERS = ("embedding", "text-embedding", "gemini-embedding")


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Construct the configured LLMProvider (openai or gemini) without mixing embedding credentials."""
    provider_name = (settings.llm_provider or "").strip().lower()
    model_name = (settings.llm_model or "").strip()
    api_key = (
        settings.llm_api_key.get_secret_value().strip()
        if settings.llm_api_key is not None
        else ""
    )
    configured_base_url = (settings.llm_base_url or "").strip()

    if not provider_name:
        raise LLMConfigurationError("LLM provider is not configured.")
    if provider_name not in {"openai", "gemini"}:
        raise LLMConfigurationError(
            f"Unsupported LLM provider '{provider_name}'."
        )
    if not model_name:
        raise LLMConfigurationError("LLM model is not configured.")
    if any(marker in model_name.lower() for marker in _DISALLOWED_EMBEDDING_MODEL_MARKERS):
        raise LLMConfigurationError(
            f"Configured LLM_MODEL '{model_name}' appears to be an embedding model; configure a text-generation model."
        )
    if not api_key:
        raise LLMConfigurationError("LLM API key is not configured.")

    base_url: str | None = configured_base_url or None
    if provider_name == "gemini" and not base_url:
        base_url = GEMINI_OPENAI_COMPAT_BASE_URL

    return OpenAIProvider(
        api_key=api_key,
        model=model_name,
        timeout_seconds=settings.llm_timeout_seconds,
        base_url=base_url,
    )


def build_ai_service(settings: Settings) -> AIAnalysisService:
    """Construct an AIAnalysisService from application settings."""
    provider = build_llm_provider(settings)
    return AIAnalysisService(
        provider=provider,
        max_retries=settings.llm_max_retries,
        max_input_chars=settings.llm_max_input_chars,
    )
