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

from app.ai.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from app.models.request import RequestCategory, RequestPriority

ANALYSIS_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "opsbridge_request_analysis",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "summary",
                "suggested_category",
                "suggested_priority",
                "rationale",
            ],
            "properties": {
                "summary": {"type": "string"},
                "suggested_category": {
                    "type": "string",
                    "enum": [member.value for member in RequestCategory],
                },
                "suggested_priority": {
                    "type": "string",
                    "enum": [member.value for member in RequestPriority],
                },
                "rationale": {"type": "string"},
            },
        },
    },
}


class OpenAIProvider(LLMProvider):
    """OpenAI SDK implementation of LLMProvider using structured JSON output."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float,
        base_url: str | None = None,
        client: Any | None = None,
    ) -> None:
        self._model = model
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

    def _call_structured_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        response_schema: dict[str, object],
    ) -> str:
        try:
            completion = self._client.chat.completions.create(
                model=self._model,
                temperature=0.0,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_name,
                        "strict": True,
                        "schema": response_schema,
                    },
                },
            )
        except APITimeoutError as exc:
            raise LLMTimeoutError("LLM request timed out.") from exc
        except (RateLimitError, APIConnectionError, InternalServerError) as exc:
            raise LLMProviderError(
                "LLM provider is temporarily unavailable.",
                is_transient=True,
            ) from exc
        except APIStatusError as exc:
            status_code = getattr(exc, "status_code", 0)
            if status_code in (401, 403):
                raise LLMConfigurationError(
                    "LLM provider rejected the configured credentials."
                ) from exc
            if status_code == 429 or status_code >= 500:
                raise LLMProviderError(
                    "LLM provider returned a temporary error.",
                    is_transient=True,
                ) from exc
            raise LLMProviderError(
                "LLM provider rejected the request.",
                is_transient=False,
            ) from exc
        except OpenAIError as exc:
            raise LLMProviderError(
                "LLM provider request failed.",
                is_transient=False,
            ) from exc

        choices = getattr(completion, "choices", None)
        if not choices:
            raise LLMValidationError("LLM provider returned no completion choices.")
        content = getattr(choices[0].message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise LLMValidationError("LLM provider returned an empty response.")
        return content

    def generate_structured_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        response_schema: dict[str, object],
    ) -> str | dict[str, object]:
        """Generate structured JSON output via OpenAI-compatible chat completions."""
        return self._call_structured_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_name=schema_name,
            response_schema=response_schema,
        )

    def analyze_request(self, *, title: str, description: str) -> str:
        try:
            completion = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": build_user_prompt(
                            title=title,
                            description=description,
                        ),
                    },
                ],
                response_format=ANALYSIS_RESPONSE_SCHEMA,
                temperature=0.1,
            )
        except APITimeoutError as exc:
            raise LLMTimeoutError("LLM provider request timed out.") from exc
        except (RateLimitError, APIConnectionError, InternalServerError) as exc:
            raise LLMProviderError(
                "LLM provider is temporarily unavailable.",
                is_transient=True,
            ) from exc
        except APIStatusError as exc:
            is_transient = exc.status_code >= 500 or exc.status_code == 429
            raise LLMProviderError(
                "LLM provider rejected the analysis request.",
                is_transient=is_transient,
            ) from exc
        except OpenAIError as exc:
            raise LLMProviderError(
                "LLM provider encountered an unexpected error.",
                is_transient=False,
            ) from exc

        if not completion.choices:
            raise LLMValidationError("LLM provider returned no completion choices.")

        content = completion.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise LLMValidationError("LLM provider returned an empty response.")

        return content
