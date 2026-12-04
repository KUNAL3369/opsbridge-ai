from collections.abc import Callable
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.base import (
    LLMConfigurationError,
    LLMInputTooLargeError,
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.ai.service import AIAnalysisService
from app.core.config import Settings
from app.knowledge.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingIndexMismatchError,
    EmbeddingProviderError,
    EmbeddingService,
    EmbeddingTimeoutError,
    EmbeddingValidationError,
)
from app.knowledge.schemas import KnowledgeSearchRequest
from app.knowledge.service import InvalidSearchParameterError, search_knowledge
from app.models.request import Request
from app.models.workflow import (
    RequestWorkflowRun,
    WorkflowEvidenceStatus,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)
from app.services.request import RequestNotFoundError, get_request_by_id
from app.workflow.prompts import (
    EVIDENCE_EVALUATION_JSON_SCHEMA,
    EVIDENCE_EVALUATION_SYSTEM_PROMPT,
    RECOMMENDATION_JSON_SCHEMA,
    RECOMMENDATION_SYSTEM_PROMPT,
    build_evidence_evaluation_prompt,
    build_recommendation_prompt,
)
from app.workflow.schemas import (
    MAX_SOURCE_EXCERPT_CHARS,
    EvidenceEvaluationOutput,
    WorkflowCitationRef,
    WorkflowEvidenceSource,
    WorkflowRecommendationOutput,
)
from app.workflow.state import WorkflowState

logger = logging.getLogger(__name__)


def _truncate_excerpt(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) <= MAX_SOURCE_EXCERPT_CHARS:
        return cleaned
    return f"{cleaned[: MAX_SOURCE_EXCERPT_CHARS - 3].rstrip()}..."


def _parse_json_payload(raw_output: str | dict[str, object]) -> dict[str, object]:
    if isinstance(raw_output, dict):
        return raw_output
    if isinstance(raw_output, str):
        try:
            parsed = json.loads(raw_output)
        except json.JSONDecodeError as exc:
            raise LLMValidationError("LLM provider returned invalid JSON.") from exc
        if isinstance(parsed, dict):
            return parsed
    raise LLMValidationError("LLM provider output must be a JSON object.")


def _deduplicate_verified_citations(
    citations: list[WorkflowCitationRef],
    retrieved_sources: list[WorkflowEvidenceSource],
    *,
    error_context: str,
) -> list[uuid.UUID]:
    """Validate that every cited (document_id, chunk_id) pair matches retrieved evidence."""
    allowed_pairs = {
        (src.document_id, src.chunk_id) for src in retrieved_sources
    }
    verified_chunk_ids: list[uuid.UUID] = []
    seen_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for ref in citations:
        pair = (ref.document_id, ref.chunk_id)
        if pair not in allowed_pairs:
            raise LLMValidationError(error_context)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            verified_chunk_ids.append(ref.chunk_id)
    return verified_chunk_ids


class WorkflowNodes:
    """Node handlers for the OPS-006 LangGraph operations orchestration workflow."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        llm_provider_factory: Callable[[], LLMProvider],
        embedding_service_factory: Callable[[], EmbeddingService],
    ) -> None:
        self._db = db
        self._settings = settings
        self._llm_provider_factory = llm_provider_factory
        self._embedding_service_factory = embedding_service_factory
        self._llm_provider: LLMProvider | None = None

    def _get_llm_provider(self) -> LLMProvider:
        if self._llm_provider is None:
            self._llm_provider = self._llm_provider_factory()
        return self._llm_provider

    def _call_structured_with_retry(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        response_schema: dict[str, object],
    ) -> dict[str, object]:
        provider = self._get_llm_provider()
        max_attempts = max(1, 1 + self._settings.llm_max_retries)
        for attempt in range(1, max_attempts + 1):
            try:
                raw_output = provider.generate_structured_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema_name=schema_name,
                    response_schema=response_schema,
                )
                return _parse_json_payload(raw_output)
            except LLMValidationError:
                raise
            except (LLMTimeoutError, LLMProviderError) as exc:
                is_transient = isinstance(exc, LLMTimeoutError) or exc.is_transient
                if is_transient and attempt < max_attempts:
                    continue
                raise

        raise LLMProviderError(
            "LLM provider request failed after retries.",
            is_transient=False,
        )

    def load_request(self, state: WorkflowState) -> dict[str, Any]:
        """Node 1: Load existing workspace-scoped operational request without mutating it."""
        try:
            record = get_request_by_id(
                self._db,
                state.request_id,
                workspace_id=state.workspace_id,
            )
        except RequestNotFoundError:
            return {
                "request_exists": False,
                "error_code": "request_not_found",
                "error_message": "Request not found.",
                "http_status_code": 404,
            }

        return {
            "request_exists": True,
            "request_title": record.title,
            "request_description": record.description,
            "request_category": record.category.value,
            "request_priority": record.priority.value,
            "request_status": record.status.value,
        }

    def understand_request(self, state: WorkflowState) -> dict[str, Any]:
        """Node 2: Classify and summarize the request using OPS-004 logic."""
        title = state.request_title or ""
        description = state.request_description or ""
        if len(title) + len(description) > self._settings.llm_max_input_chars:
            return {
                "error_code": "input_too_large",
                "error_message": (
                    "Request text exceeds the maximum allowed input size for AI orchestration."
                ),
                "http_status_code": 422,
            }

        try:
            provider = self._get_llm_provider()
            ai_service = AIAnalysisService(
                provider=provider,
                max_retries=self._settings.llm_max_retries,
                max_input_chars=self._settings.llm_max_input_chars,
            )
            analysis = ai_service.analyze_request(
                title=title,
                description=description,
            )
        except LLMInputTooLargeError as exc:
            return {
                "error_code": "input_too_large",
                "error_message": str(exc),
                "http_status_code": 422,
            }
        except LLMConfigurationError as exc:
            return {
                "error_code": "llm_not_configured",
                "error_message": str(exc),
                "http_status_code": 503,
            }
        except (LLMValidationError, LLMTimeoutError, LLMProviderError) as exc:
            return {
                "error_code": "llm_analysis_failed",
                "error_message": str(exc),
                "http_status_code": 502,
            }

        return {
            "analysis_summary": analysis.summary,
            "suggested_category": analysis.suggested_category,
            "suggested_priority": analysis.suggested_priority,
            "analysis_rationale": analysis.rationale,
        }

    def retrieve_knowledge(self, state: WorkflowState) -> dict[str, Any]:
        """Node 3: Retrieve semantic evidence chunks from PostgreSQL pgvector."""
        query_text = (
            f"{state.request_title or ''}\n"
            f"Category: {state.suggested_category.value if state.suggested_category else ''}\n"
            f"Summary: {state.analysis_summary or ''}\n"
            f"{state.request_description or ''}"
        ).strip()[:2000]

        try:
            chunks, _, _ = search_knowledge(
                self._db,
                KnowledgeSearchRequest(
                    query=query_text,
                    top_k=state.top_k,
                    min_similarity=state.min_similarity,
                ),
                workspace_id=state.workspace_id,
                settings=self._settings,
                embedding_service_factory=self._embedding_service_factory,
            )
        except InvalidSearchParameterError as exc:
            return {
                "error_code": "invalid_search_parameters",
                "error_message": str(exc),
                "http_status_code": 422,
            }
        except EmbeddingIndexMismatchError as exc:
            return {
                "error_code": "knowledge_index_mismatch",
                "error_message": str(exc),
                "http_status_code": 409,
            }
        except EmbeddingConfigurationError as exc:
            return {
                "error_code": "embedding_not_configured",
                "error_message": str(exc),
                "http_status_code": 503,
            }
        except (
            EmbeddingValidationError,
            EmbeddingTimeoutError,
            EmbeddingProviderError,
        ) as exc:
            return {
                "error_code": "knowledge_retrieval_failed",
                "error_message": str(exc),
                "http_status_code": 502,
            }

        sources = [
            WorkflowEvidenceSource(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_title=chunk.filename,
                original_filename=chunk.filename,
                chunk_index=chunk.chunk_index,
                page_number=chunk.page_number,
                similarity=chunk.similarity,
                excerpt=_truncate_excerpt(chunk.content),
            )
            for chunk in chunks
        ]
        return {"retrieved_sources": sources}

    def evaluate_evidence(self, state: WorkflowState) -> dict[str, Any]:
        """Node 4: Evaluate whether retrieved evidence is sufficient or conflicting."""
        if not state.retrieved_sources:
            return {
                "evidence_status": WorkflowEvidenceStatus.INSUFFICIENT,
                "evidence_summary": (
                    "No internal knowledge base chunks met the retrieval criteria for this request."
                ),
                "relevant_chunk_ids": [],
            }

        user_prompt = build_evidence_evaluation_prompt(
            title=state.request_title or "",
            description=state.request_description or "",
            analysis_summary=state.analysis_summary or "",
            suggested_category=(
                state.suggested_category.value if state.suggested_category else ""
            ),
            suggested_priority=(
                state.suggested_priority.value if state.suggested_priority else ""
            ),
            sources=state.retrieved_sources,
        )
        try:
            payload = self._call_structured_with_retry(
                system_prompt=EVIDENCE_EVALUATION_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                schema_name="opsbridge_evidence_evaluation",
                response_schema=EVIDENCE_EVALUATION_JSON_SCHEMA,
            )
            evaluated = EvidenceEvaluationOutput.model_validate(payload)
            verified_relevant_ids = _deduplicate_verified_citations(
                evaluated.relevant_sources,
                state.retrieved_sources,
                error_context="LLM referenced a non-retrieved (document_id, chunk_id) pair during evidence evaluation.",
            )
        except ValidationError:
            return {
                "error_code": "evidence_evaluation_invalid",
                "error_message": "LLM returned schema-invalid evidence evaluation output.",
                "http_status_code": 502,
            }
        except LLMConfigurationError as exc:
            return {
                "error_code": "llm_not_configured",
                "error_message": str(exc),
                "http_status_code": 503,
            }
        except (LLMValidationError, LLMTimeoutError, LLMProviderError) as exc:
            return {
                "error_code": "evidence_evaluation_failed",
                "error_message": str(exc),
                "http_status_code": 502,
            }

        return {
            "evidence_status": evaluated.evidence_status,
            "evidence_summary": evaluated.evidence_summary,
            "relevant_chunk_ids": verified_relevant_ids,
        }

    def generate_recommendation(self, state: WorkflowState) -> dict[str, Any]:
        """Node 5: Generate an evidence-backed, human-reviewed recommendation."""
        evidence_status = state.evidence_status or WorkflowEvidenceStatus.INSUFFICIENT
        user_prompt = build_recommendation_prompt(
            title=state.request_title or "",
            description=state.request_description or "",
            analysis_summary=state.analysis_summary or "",
            suggested_category=(
                state.suggested_category.value if state.suggested_category else ""
            ),
            suggested_priority=(
                state.suggested_priority.value if state.suggested_priority else ""
            ),
            evidence_status=evidence_status.value,
            evidence_summary=state.evidence_summary or "",
            relevant_chunk_ids=state.relevant_chunk_ids,
            sources=state.retrieved_sources,
        )
        try:
            payload = self._call_structured_with_retry(
                system_prompt=RECOMMENDATION_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                schema_name="opsbridge_workflow_recommendation",
                response_schema=RECOMMENDATION_JSON_SCHEMA,
            )
            generated = WorkflowRecommendationOutput.model_validate(payload)
            verified_citations = _deduplicate_verified_citations(
                generated.cited_sources,
                state.retrieved_sources,
                error_context="LLM cited a (document_id, chunk_id) pair not present in retrieved sources.",
            )
        except ValidationError:
            return {
                "error_code": "recommendation_invalid",
                "error_message": "LLM returned schema-invalid recommendation output.",
                "http_status_code": 502,
            }
        except LLMConfigurationError as exc:
            return {
                "error_code": "llm_not_configured",
                "error_message": str(exc),
                "http_status_code": 503,
            }
        except (LLMValidationError, LLMTimeoutError, LLMProviderError) as exc:
            return {
                "error_code": "recommendation_failed",
                "error_message": str(exc),
                "http_status_code": 502,
            }

        recommendation_status = generated.recommendation_status
        if evidence_status == WorkflowEvidenceStatus.CONFLICTING:
            if recommendation_status == WorkflowRecommendationStatus.RECOMMENDED:
                recommendation_status = WorkflowRecommendationStatus.ESCALATE_REVIEW
        elif (
            evidence_status == WorkflowEvidenceStatus.INSUFFICIENT
            or not verified_citations
        ):
            if recommendation_status == WorkflowRecommendationStatus.RECOMMENDED:
                recommendation_status = WorkflowRecommendationStatus.NEEDS_MORE_INFO

        return {
            "recommendation_status": recommendation_status,
            "recommended_action": generated.recommended_action,
            "recommendation_rationale": generated.recommendation_rationale,
            "cited_source_chunk_ids": verified_citations,
            "human_review_required": True,
        }

    def persist_workflow_run(self, state: WorkflowState) -> dict[str, Any]:
        """Node 6: Persist completed or failed workflow run without altering request fields."""
        if not state.request_exists:
            return {}

        workflow_status = (
            WorkflowRunStatus.FAILED
            if state.error_code
            else WorkflowRunStatus.COMPLETED
        )

        run_record = RequestWorkflowRun(
            workspace_id=state.workspace_id,
            request_id=state.request_id,
            correlation_id=state.correlation_id,
            workflow_status=workflow_status,
            analysis_summary=state.analysis_summary,
            suggested_category=state.suggested_category,
            suggested_priority=state.suggested_priority,
            analysis_rationale=state.analysis_rationale,
            evidence_status=state.evidence_status,
            evidence_summary=state.evidence_summary,
            retrieved_sources=[
                src.model_dump(mode="json") for src in state.retrieved_sources
            ],
            recommendation_status=state.recommendation_status,
            recommended_action=state.recommended_action,
            recommendation_rationale=state.recommendation_rationale,
            cited_source_chunk_ids=[
                str(cid) for cid in state.cited_source_chunk_ids
            ],
            human_review_required=True,
            error_message=state.error_message,
            completed_at=None,
        )

        try:
            # Lock parent Request row to serialize concurrent workflow runs and approval decisions
            locked_request = self._db.scalars(
                select(Request)
                .where(
                    Request.id == state.request_id,
                    Request.workspace_id == state.workspace_id,
                )
                .with_for_update()
            ).first()
            if locked_request is None:
                self._db.rollback()
                return {
                    "request_exists": False,
                    "error_code": "request_not_found",
                    "error_message": "Request not found.",
                    "http_status_code": 404,
                }

            if workflow_status == WorkflowRunStatus.COMPLETED:
                latest_completed_at = self._db.scalars(
                    select(func.max(RequestWorkflowRun.completed_at)).where(
                        RequestWorkflowRun.request_id == state.request_id,
                        RequestWorkflowRun.workspace_id == state.workspace_id,
                        RequestWorkflowRun.workflow_status
                        == WorkflowRunStatus.COMPLETED,
                    )
                ).first()
                completed_at = datetime.now(UTC)
                if (
                    latest_completed_at is not None
                    and completed_at <= latest_completed_at
                ):
                    completed_at = latest_completed_at + timedelta(microseconds=1)
                run_record.completed_at = completed_at

            self._db.add(run_record)
            self._db.flush()
            if workflow_status == WorkflowRunStatus.COMPLETED:
                from app.services.approval import supersede_pending_approvals_for_request

                supersede_pending_approvals_for_request(
                    self._db,
                    request_id=state.request_id,
                    workspace_id=state.workspace_id,
                    new_workflow_run_id=run_record.id,
                )
            self._db.commit()
            self._db.refresh(run_record)
        except SQLAlchemyError:
            self._db.rollback()
            logger.exception(
                "Failed to persist workflow run for request_id=%s",
                state.request_id,
            )
            return {
                "error_code": "persistence_failed",
                "error_message": "Failed to persist workflow run.",
                "http_status_code": 500,
            }

        return {
            "workflow_run_id": run_record.id,
            "workflow_status": run_record.workflow_status,
            "created_at": run_record.created_at,
            "completed_at": run_record.completed_at,
        }
