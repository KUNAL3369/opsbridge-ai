from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.request import RequestCategory, RequestPriority


def _strip_required_ai_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty")
    return stripped


class AIAnalysisOutput(BaseModel):
    """Strictly validated structured AI analysis output."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(..., min_length=1, max_length=500)
    suggested_category: RequestCategory
    suggested_priority: RequestPriority
    rationale: str = Field(..., min_length=1, max_length=1000)

    @field_validator("summary", mode="before")
    @classmethod
    def validate_summary(cls, value: object) -> str:
        return _strip_required_ai_text(value, "summary")

    @field_validator("rationale", mode="before")
    @classmethod
    def validate_rationale(cls, value: object) -> str:
        return _strip_required_ai_text(value, "rationale")
