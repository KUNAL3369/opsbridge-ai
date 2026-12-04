"""OPS-009E production security config, headers, redaction, correlation ID, and readiness tests."""

import json
import logging
import uuid

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy.orm import Session

from app.api.routes.workflow import (
    get_workflow_embedding_service_factory,
    get_workflow_llm_provider_factory,
)
from app.core.config import Settings, get_settings
from app.core.observability import JsonLogFormatter, redact_sensitive_text
from app.main import app as fastapi_app, create_app
from app.models.workflow import RequestWorkflowRun
from tests.test_workflow import (
    StubWorkflowLLMProvider,
    _make_embedding_service,
    _override_workflow_factories,
    _seed_knowledge_chunk,
)


def test_production_settings_validation_blocks_insecure_defaults() -> None:
    """Reject insecure cookies, wildcard CORS/hosts, and default dev password in production."""
    common_prod = {
        "APP_ENV": "production",
        "POSTGRES_PASSWORD": "Prod-Strong-DB-Password-99!",
        "DATABASE_URL": "postgresql+psycopg://opsbridge:Prod-Strong-DB-Password-99!@db:5432/opsbridge",
        "CORS_ORIGINS": "https://ops.example.com",
        "ALLOWED_HOSTS": "ops.example.com,127.0.0.1",
        "SESSION_COOKIE_SECURE": True,
    }

    # Valid hardened production config succeeds
    valid = Settings(**common_prod)
    assert valid.effective_session_cookie_secure is True
    assert valid.effective_log_json is True

    # Reject default dev database placeholder password
    with pytest.raises(ValidationError, match="Default development database password"):
        Settings(
            **{
                **common_prod,
                "POSTGRES_PASSWORD": "change-me-local-postgres-password",
                "DATABASE_URL": "postgresql+psycopg://opsbridge:change-me-local-postgres-password@db:5432/opsbridge",
            }
        )

    # Reject wildcard CORS origins
    with pytest.raises(ValidationError, match="cors_origins"):
        Settings(**{**common_prod, "CORS_ORIGINS": "*"})

    # Reject wildcard AllowedHosts
    with pytest.raises(ValidationError, match="allowed_hosts"):
        Settings(**{**common_prod, "ALLOWED_HOSTS": "*"})

    # Reject insecure cookies in production
    with pytest.raises(ValidationError, match="session_cookie_secure"):
        Settings(**{**common_prod, "SESSION_COOKIE_SECURE": False})


def test_security_headers_trusted_host_and_payload_size_guard(
    unauthenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce security headers, Cache-Control: no-store on /api/*, TrustedHost, and 413 JSON limit."""
    res = unauthenticated_client.get("/health")
    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
    assert res.headers["X-Correlation-ID"]
    uuid.UUID(res.headers["X-Correlation-ID"])

    # API response prevents sensitive caching
    api_res = unauthenticated_client.get("/api/auth/me")
    assert api_res.status_code == 401
    assert api_res.headers["Cache-Control"] == "no-store"

    # Spoofed Host header rejected by TrustedHostMiddleware
    bad_host = unauthenticated_client.get("/health", headers={"Host": "evil.attacker.com"})
    assert bad_host.status_code == 400

    # Oversized JSON payload triggers 413 payload_too_large
    settings = get_settings()
    monkeypatch.setattr(settings, "max_json_body_bytes", 1024)
    app = create_app()
    with TestClient(app) as limited_client:
        oversized = limited_client.post(
            "/api/auth/login",
            json={"email": "a@b.com", "password": "x" * 2048},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error_code"] == "payload_too_large"


def test_json_log_formatter_redacts_secrets_cookies_and_api_keys() -> None:
    """Verify structured JSON logging emits correlation/workspace metadata without secret leaks."""
    formatter = JsonLogFormatter()
    raw_msg = (
        "Failed call Authorization: Bearer super-secret-jwt-999 "
        "Cookie: opsbridge_session=secret-session-token; opsbridge_csrf=secret-csrf "
        "key=sk-proj1234567890abcdef password=my-plaintext-pw"
    )
    redacted = redact_sensitive_text(raw_msg)
    for leak in (
        "super-secret-jwt-999",
        "secret-session-token",
        "secret-csrf",
        "sk-proj1234567890abcdef",
        "my-plaintext-pw",
    ):
        assert leak not in redacted

    record = logging.LogRecord(
        name="opsbridge.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Upstream call failed Bearer secret-bearer-xyz",
        args=(),
        exc_info=None,
    )
    record.api_key = "real-secret-value"
    record.cookie = "opsbridge_session=abc"
    record.correlation_id = "11111111-1111-1111-1111-111111111111"

    parsed = json.loads(formatter.format(record))
    assert parsed["correlation_id"] == "11111111-1111-1111-1111-111111111111"
    assert "secret-bearer-xyz" not in parsed["message"]
    assert parsed["api_key"] == "[REDACTED]"
    assert parsed["cookie"] == "[REDACTED]"


def test_correlation_id_propagates_to_workflow_and_execution(
    request_client: TestClient,
    db_session: Session,
    default_workspace,
) -> None:
    """X-Correlation-ID propagates into persisted workflow runs and tool executions."""
    req_res = request_client.post(
        "/api/requests",
        json={
            "title": "Correlation trace check",
            "description": "Verify end-to-end correlation ID.",
            "category": "access_request",
            "priority": "medium",
        },
    )
    assert req_res.status_code == 201
    req_id = uuid.UUID(req_res.json()["id"])

    doc, chunk = _seed_knowledge_chunk(db_session, workspace_id=default_workspace.id)
    stub_llm = StubWorkflowLLMProvider(
        analysis_outcomes=[
            {
                "summary": "Check access",
                "suggested_category": "access_request",
                "suggested_priority": "medium",
                "rationale": "Standard check",
            }
        ],
        structured_outcomes=[
            {
                "evidence_status": "sufficient",
                "evidence_summary": "Runbook match",
                "relevant_sources": [
                    {"document_id": str(doc.id), "chunk_id": str(chunk.id)}
                ],
            },
            {
                "recommendation_status": "recommended",
                "recommended_action": "Run check_user_access",
                "recommendation_rationale": "Safe check",
                "cited_sources": [
                    {"document_id": str(doc.id), "chunk_id": str(chunk.id)}
                ],
            },
        ],
    )
    corr_wf = str(uuid.uuid4())
    _override_workflow_factories(
        llm_factory=lambda: stub_llm,
        embedding_factory=lambda: _make_embedding_service(),
    )
    try:
        wf_res = request_client.post(
            f"/api/requests/{req_id}/workflow",
            headers={"X-Correlation-ID": corr_wf},
            json={},
        )
    finally:
        fastapi_app.dependency_overrides.pop(get_workflow_llm_provider_factory, None)
        fastapi_app.dependency_overrides.pop(get_workflow_embedding_service_factory, None)
    assert wf_res.status_code == 200
    assert wf_res.headers["X-Correlation-ID"] == corr_wf
    persisted_wf = db_session.get(RequestWorkflowRun, uuid.UUID(wf_res.json()["id"]))
    assert persisted_wf is not None
    assert str(persisted_wf.correlation_id) == corr_wf

    corr_exec = str(uuid.uuid4())
    exec_res = request_client.post(
        f"/api/requests/{req_id}/executions",
        headers={
            "Idempotency-Key": f"corr-exec-{corr_exec}",
            "X-Correlation-ID": corr_exec,
        },
        json={
            "tool_name": "check_user_access",
            "arguments": {"user_email": "trace@example.com", "resource_name": "pg"},
        },
    )
    assert exec_res.status_code == 201
    assert exec_res.headers["X-Correlation-ID"] == corr_exec
    assert exec_res.json()["correlation_id"] == corr_exec


def test_enhanced_health_ready_checks_storage_and_database(
    unauthenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /health/ready reports DB, schema, and knowledge storage status cleanly."""
    ready = unauthenticated_client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert body["checks"]["knowledge_storage"] == "ok"

    # Simulate un-writable storage failure -> 503 not_ready
    monkeypatch.setattr(
        "app.api.health._check_knowledge_storage_writable",
        lambda _dir: (False, "unavailable (PermissionError)"),
    )
    not_ready = unauthenticated_client.get("/health/ready")
    assert not_ready.status_code == 503
    assert not_ready.json()["status"] == "not_ready"
