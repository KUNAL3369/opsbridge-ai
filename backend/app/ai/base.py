from abc import ABC, abstractmethod


class LLMError(Exception):
    """Base exception for AI request analysis errors."""


class LLMConfigurationError(LLMError):
    """Raised when the LLM provider is unconfigured or invalid."""


class LLMInputTooLargeError(LLMError):
    """Raised when request content exceeds the maximum allowed LLM input size."""


class LLMValidationError(LLMError):
    """Raised when an LLM response is malformed or fails schema validation."""


class LLMTimeoutError(LLMError):
    """Raised when an upstream LLM call times out."""


class LLMProviderError(LLMError):
    """Raised when an upstream LLM provider call fails."""

    def __init__(self, message: str, *, is_transient: bool = True) -> None:
        super().__init__(message)
        self.is_transient = is_transient


class LLMProvider(ABC):
    """Provider-independent interface for structured operational request analysis."""

    @abstractmethod
    def analyze_request(self, *, title: str, description: str) -> str | dict[str, object]:
        """Analyze request title and description and return raw structured output."""

    def generate_structured_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        response_schema: dict[str, object],
    ) -> str | dict[str, object]:
        """Generate structured JSON output for an arbitrary prompt and JSON schema."""
        raise NotImplementedError(
            "Structured JSON generation is not implemented by this provider."
        )
