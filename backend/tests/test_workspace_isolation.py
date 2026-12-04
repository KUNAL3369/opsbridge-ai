from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.bootstrap import bootstrap_initial_owner
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.knowledge.embeddings import EmbeddingService
from app.knowledge.service import delete_document_by_id
from app.main import app as fastapi_app
from app.models.approval import (
    ApprovalAuditEventType,
    ApprovalAuditLog,
    ApprovalRequest,
    ApprovalStatus,
)
from app.models.auth import User, Workspace, WorkspaceMembership, WorkspaceRole
from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionAuditLog,
    ExecutionStatus,
    ToolExecution,
    ToolRiskLevel,
)
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeFileType,
    KnowledgeIndexMetadata,
    KnowledgeProcessingStatus,
)
from app.models.request import (
    Request,
    RequestCategory,
    RequestPriority,
    RequestStatus,
)
from app.models.workflow import (
    RequestWorkflowRun,
    WorkflowEvidenceStatus,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)
from tests.conftest import (
    TEST_ORIGIN,
    create_authenticated_client_for_workspace,
)
from tests.test_approvals import _create_request, _create_workflow_run
from tests.test_knowledge import StubEmbeddingProvider
from tests.test_workflow import (
    StubWorkflowLLMProvider,
    _make_embedding_service,
    _override_workflow_factories,
    _seed_knowledge_chunk,
)


def _make_two_workspaces(
    db: Session,
) -> tuple[Workspace, Workspace, TestClient, TestClient]:
    ws_a = Workspace(slug=f"ws-a-{uuid.uuid4().hex[:6]}", name="Workspace Alpha", is_active=True)
    ws_b = Workspace(slug=f"ws-b-{uuid.uuid4().hex[:6]}", name="Workspace Beta", is_active=True)
    db.add_all([ws_a, ws_b])
    db.commit()
    db.refresh(ws_a)
    db.refresh(ws_b)

    client_a = create_authenticated_client_for_workspace(
        db,
        email=f"alice-{uuid.uuid4().hex[:6]}@example.com",
        display_name="Alice Alpha",
        workspace=ws_a,
    )
    client_b = create_authenticated_client_for_workspace(
        db,
        email=f"bob-{uuid.uuid4().hex[:6]}@example.com",
        display_name="Bob Beta",
        workspace=ws_b,
    )
    return ws_a, ws_b, client_a, client_b


def _override_knowledge_stub() -> None:
    from app.api.routes.knowledge import get_embedding_service_factory

    stub_emb = EmbeddingService(
        provider=StubEmbeddingProvider(),
        provider_name="gemini",
        model_name="gemini-embedding-001",
        dimensions=1536,
        batch_size=32,
        max_retries=0,
    )
    fastapi_app.dependency_overrides[get_embedding_service_factory] = lambda: (
        lambda: stub_emb
    )


def test_operational_endpoints_require_auth_csrf_origin_and_membership(
    unauthenticated_client: TestClient,
    db_session: Session,
) -> None:
    ws_a, ws_b, client_a, _ = _make_two_workspaces(db_session)
    req_a = _create_request(db_session, workspace_id=ws_a.id)
    run_a = _create_workflow_run(db_session, request_id=req_a.id, workspace_id=ws_a.id)
    app_a = ApprovalRequest(
        workspace_id=ws_a.id,
        request_id=req_a.id,
        workflow_run_id=run_a.id,
        status=ApprovalStatus.PENDING,
        created_by="alice",
    )
    db_session.add(app_a)
    db_session.commit()

    # 1) Unauthenticated calls fail closed with 401
    for method, path, kwargs in [
        ("GET", "/api/requests", {}),
        ("POST", "/api/requests", {"json": {"title": "t", "description": "d", "category": "general_operations", "priority": "low"}}),
        ("GET", "/api/knowledge/documents", {}),
        ("POST", "/api/knowledge/search", {"json": {"query": "vpn"}}),
        ("GET", f"/api/requests/{req_a.id}/workflow", {}),
        ("POST", f"/api/requests/{req_a.id}/workflow", {}),
        ("GET", f"/api/requests/{req_a.id}/approvals", {}),
        ("POST", f"/api/requests/{req_a.id}/approvals", {"json": {"workflow_run_id": str(run_a.id)}}),
        ("GET", "/api/tools", {}),
        ("GET", f"/api/requests/{req_a.id}/executions", {}),
        ("POST", f"/api/requests/{req_a.id}/executions", {"json": {"tool_name": "check_user_access", "arguments": {"user_email": "a@example.com", "resource_name": "db"}}}),
    ]:
        res = unauthenticated_client.request(method, path, **kwargs)
        assert res.status_code == 401, f"{method} {path} returned {res.status_code}"

    # 2) Authenticated state-changing calls without X-CSRF-Token or with bad Origin fail with 403
    saved_csrf = client_a.headers.pop("X-CSRF-Token")
    for method, path, kwargs in [
        ("POST", "/api/requests", {"json": {"title": "t", "description": "d", "category": "general_operations", "priority": "low"}}),
        ("PATCH", f"/api/requests/{req_a.id}", {"json": {"title": "updated"}}),
        ("POST", f"/api/requests/{req_a.id}/analyze", {}),
        ("DELETE", f"/api/knowledge/documents/{uuid.uuid4()}", {}),
        ("POST", "/api/knowledge/search", {"json": {"query": "vpn"}}),
        ("POST", f"/api/requests/{req_a.id}/workflow", {}),
        ("POST", f"/api/requests/{req_a.id}/approvals", {"json": {"workflow_run_id": str(run_a.id)}}),
        ("POST", f"/api/approvals/{app_a.id}/approve", {"json": {"decided_by": "alice"}}),
        ("POST", f"/api/requests/{req_a.id}/executions", {"headers": {"Idempotency-Key": "csrf-test"}, "json": {"tool_name": "check_user_access", "arguments": {"user_email": "a@example.com", "resource_name": "db"}}}),
        ("POST", f"/api/executions/{uuid.uuid4()}/mark-interrupted", {"json": {"operator_name": "alice", "comment": "c", "confirm_process_inactive": True}}),
    ]:
        res = client_a.request(method, path, **kwargs)
        assert res.status_code == 403, f"Missing CSRF allowed on {method} {path}: {res.status_code}"
        assert res.json()["error_code"] == "csrf_validation_failed"

    client_a.headers["X-CSRF-Token"] = saved_csrf
    bad_origin = client_a.post(
        "/api/requests",
        json={"title": "t", "description": "d", "category": "general_operations", "priority": "low"},
        headers={"Origin": "https://evil.attacker"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error_code"] == "csrf_validation_failed"

    # 3) Spoofed X-Workspace-ID pointing to another workspace fails with 403
    spoof_res = client_a.get(
        "/api/requests",
        headers={"X-Workspace-ID": str(ws_b.id)},
    )
    assert spoof_res.status_code == 403
    assert spoof_res.json()["error_code"] == "workspace_access_denied"
    client_a.close()


def test_two_workspace_isolation_requests_knowledge_rag_workflows_approvals_and_executions(
    db_session: Session,
    tmp_path: Path,
) -> None:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
        knowledge_storage_dir=str(tmp_path),
        llm_max_retries=0,
    )
    try:
        ws_a, ws_b, client_a, client_b = _make_two_workspaces(db_session)
        _override_knowledge_stub()

        # 1) Requests isolation
        req_a_res = client_a.post(
            "/api/requests",
            json={
                "title": "Workspace Alpha VPN request",
                "description": "Need VPN access for Alpha analyst.",
                "category": "access_request",
                "priority": "high",
            },
        )
        assert req_a_res.status_code == 201
        req_a_id = req_a_res.json()["id"]
        assert req_a_res.json()["workspace_id"] == str(ws_a.id)

        req_b_res = client_b.post(
            "/api/requests",
            json={
                "title": "Workspace Beta VPN request",
                "description": "Need VPN access for Beta analyst.",
                "category": "access_request",
                "priority": "low",
            },
        )
        assert req_b_res.status_code == 201
        req_b_id = req_b_res.json()["id"]

        assert client_b.get("/api/requests").json()["total"] == 1
        assert client_b.get("/api/requests").json()["items"][0]["id"] == req_b_id
        assert client_b.get(f"/api/requests/{req_a_id}").status_code == 404
        assert client_b.patch(f"/api/requests/{req_a_id}", json={"title": "hijack"}).status_code == 404
        assert client_b.post(f"/api/requests/{req_a_id}/analyze").status_code == 404

        # 2) Knowledge upload deduplication & search isolation (identical file in both workspaces)
        shared_doc_bytes = b"VPN access policy: manager sign-off required before provisioning."
        up_a = client_a.post(
            "/api/knowledge/documents",
            files={"file": ("vpn_policy.txt", shared_doc_bytes, "text/plain")},
        )
        assert up_a.status_code == 201
        doc_a_id = up_a.json()["id"]
        assert up_a.json()["workspace_id"] == str(ws_a.id)

        # Workspace B uploading the exact same bytes succeeds (no global hash 409 leak)
        up_b = client_b.post(
            "/api/knowledge/documents",
            files={"file": ("vpn_policy_copy.txt", shared_doc_bytes, "text/plain")},
        )
        assert up_b.status_code == 201
        doc_b_id = up_b.json()["id"]
        assert doc_b_id != doc_a_id

        # Workspace B cannot fetch, delete, or search Workspace A's document
        assert client_b.get(f"/api/knowledge/documents/{doc_a_id}").status_code == 404
        assert client_b.delete(f"/api/knowledge/documents/{doc_a_id}").status_code == 404

        search_b = client_b.post("/api/knowledge/search", json={"query": "vpn access"})
        assert search_b.status_code == 200
        returned_doc_ids = {item["document_id"] for item in search_b.json()["results"]}
        assert returned_doc_ids == {doc_b_id}

        # Explicitly supplying Workspace A's document_id from Workspace B yields zero results
        probed_search = client_b.post(
            "/api/knowledge/search",
            json={"query": "vpn access", "document_ids": [doc_a_id]},
        )
        assert probed_search.status_code == 200
        assert probed_search.json()["results"] == []

        # 3) LangGraph Workflow RAG isolation: seed extra invoice doc ONLY in Workspace A
        invoice_doc_a, _ = _seed_knowledge_chunk(
            db_session,
            workspace_id=ws_a.id,
            content="Billing Invoice Runbook: escalate invoice mismatches to FinOps.",
            original_filename="alpha_billing.pdf",
            embedding_vector=[0.0] + [1.0] + [0.0] * 1534,
        )
        llm_stub = StubWorkflowLLMProvider(
            analysis_outcomes=[
                {
                    "summary": "Billing export failure",
                    "suggested_category": "billing_issue",
                    "suggested_priority": "medium",
                    "rationale": "Billing keyword match",
                }
            ],
            structured_outcomes=[
                {
                    "recommendation_status": "needs_more_info",
                    "recommended_action": "Request additional billing logs.",
                    "recommendation_rationale": "No Workspace B billing guidance exists.",
                    "cited_sources": [],
                }
            ],
        )
        # Stub embedding returns vector hot at index 1 (matches invoice_doc_a in WS A, NOT doc_b in WS B)
        emb_index1 = _make_embedding_service(
            vectors=[[0.0, 1.0] + [0.0] * 1534],
            provider_name="gemini",
            model_name="gemini-embedding-001",
        )
        _override_workflow_factories(
            llm_factory=lambda: llm_stub,
            embedding_factory=lambda: emb_index1,
        )

        wf_b = client_b.post(f"/api/requests/{req_b_id}/workflow", json={"min_similarity": 0.8})
        assert wf_b.status_code == 200
        wf_b_body = wf_b.json()
        assert wf_b_body["workspace_id"] == str(ws_b.id)
        assert wf_b_body["retrieved_sources"] == []
        assert str(invoice_doc_a.id) not in str(wf_b_body)
        assert wf_b_body["evidence_status"] == "insufficient"
        assert client_a.get(f"/api/requests/{req_b_id}/workflow").status_code == 404
        assert client_a.post(f"/api/requests/{req_b_id}/workflow").status_code == 404

        # 4) Approvals & Executions + cross-workspace Idempotency-Key independence
        run_a = _create_workflow_run(
            db_session,
            request_id=uuid.UUID(req_a_id),
            workspace_id=ws_a.id,
        )
        app_a_res = client_a.post(
            f"/api/requests/{req_a_id}/approvals",
            json={"workflow_run_id": str(run_a.id)},
        )
        assert app_a_res.status_code == 201
        app_a_id = app_a_res.json()["id"]

        # Workspace B cannot create approval on WS A request, read/decide WS A approval,
        # or reference WS A workflow_run_id from WS B
        assert (
            client_b.post(
                f"/api/requests/{req_b_id}/approvals",
                json={"workflow_run_id": str(run_a.id)},
            ).status_code
            == 404
        )
        assert client_b.get(f"/api/requests/{req_a_id}/approvals").status_code == 404
        assert client_b.get(f"/api/approvals/{app_a_id}").status_code == 404
        assert (
            client_b.post(
                f"/api/approvals/{app_a_id}/approve",
                json={},
            ).status_code
            == 404
        )

        # Separation of duties blocks request creator client_a from approving own request;
        # a second Admin in Workspace A may approve it cleanly.
        assert (
            client_a.post(
                f"/api/approvals/{app_a_id}/approve",
                json={},
            ).status_code
            == 403
        )
        client_a_reviewer = create_authenticated_client_for_workspace(
            db_session,
            email="reviewer-a@example.com",
            display_name="Reviewer A",
            workspace=ws_a,
            role=WorkspaceRole.ADMIN,
        )
        assert (
            client_a_reviewer.post(
                f"/api/approvals/{app_a_id}/approve",
                json={},
            ).status_code
            == 200
        )

        # Workspace B cannot consume WS A approval on WS B request or inspect WS A executions
        assert (
            client_b.post(
                f"/api/requests/{req_b_id}/executions",
                headers={"Idempotency-Key": "cross-ws-hijack"},
                json={
                    "tool_name": "reset_test_password",
                    "approval_id": app_a_id,
                    "arguments": {"user_email": "bob@example.com"},
                },
            ).status_code
            == 404
        )

        # Identical Idempotency-Key succeeds independently in Workspace A and Workspace B!
        shared_key = "shared-idempotency-key-across-tenants"
        exec_a = client_a.post(
            f"/api/requests/{req_a_id}/executions",
            headers={"Idempotency-Key": shared_key},
            json={
                "tool_name": "check_user_access",
                "arguments": {"user_email": "alice@example.com", "resource_name": "alpha-db"},
            },
        )
        assert exec_a.status_code == 201
        exec_a_id = exec_a.json()["id"]

        exec_b = client_b.post(
            f"/api/requests/{req_b_id}/executions",
            headers={"Idempotency-Key": shared_key},
            json={
                "tool_name": "check_user_access",
                "arguments": {"user_email": "bob@example.com", "resource_name": "beta-db"},
            },
        )
        assert exec_b.status_code == 201
        assert exec_b.json()["id"] != exec_a_id
        assert exec_b.json()["workspace_id"] == str(ws_b.id)

        assert client_b.get(f"/api/requests/{req_a_id}/executions").status_code == 404
        assert client_b.get(f"/api/executions/{exec_a_id}").status_code == 404
        assert (
            client_b.post(
                f"/api/executions/{exec_a_id}/mark-interrupted",
                json={
                    "comment": "hijack",
                    "confirm_process_inactive": True,
                },
            ).status_code
            == 404
        )

        client_a.close()
        client_b.close()
    finally:
        fastapi_app.dependency_overrides.clear()


def test_database_composite_fk_and_relationship_consistency_constraints(
    db_session: Session,
) -> None:
    ws_a = Workspace(slug=f"fk-a-{uuid.uuid4().hex[:6]}", name="FK Alpha", is_active=True)
    ws_b = Workspace(slug=f"fk-b-{uuid.uuid4().hex[:6]}", name="FK Beta", is_active=True)
    db_session.add_all([ws_a, ws_b])
    db_session.commit()

    req_a1 = _create_request(db_session, workspace_id=ws_a.id)
    req_a2 = _create_request(db_session, workspace_id=ws_a.id)
    req_b = _create_request(db_session, workspace_id=ws_b.id)
    run_a1 = _create_workflow_run(db_session, request_id=req_a1.id, workspace_id=ws_a.id)
    run_b = _create_workflow_run(db_session, request_id=req_b.id, workspace_id=ws_b.id)
    doc_a, _ = _seed_knowledge_chunk(db_session, workspace_id=ws_a.id)

    # 1) knowledge_chunks cannot attach to WS A document with WS B workspace_id
    with pytest.raises(IntegrityError):
        db_session.add(
            KnowledgeChunk(
                workspace_id=ws_b.id,
                document_id=doc_a.id,
                chunk_index=99,
                content="Cross-workspace chunk",
                token_count=3,
                embedding=[0.0] * 1536,
            )
        )
        db_session.commit()
    db_session.rollback()

    # 2) request_workflow_runs cannot reference WS A request with WS B workspace_id
    with pytest.raises(IntegrityError):
        db_session.add(
            RequestWorkflowRun(
                workspace_id=ws_b.id,
                request_id=req_a1.id,
                workflow_status=WorkflowRunStatus.COMPLETED,
                evidence_status=WorkflowEvidenceStatus.INSUFFICIENT,
                recommendation_status=WorkflowRecommendationStatus.NEEDS_MORE_INFO,
            )
        )
        db_session.commit()
    db_session.rollback()

    # 3) approval_requests cannot reference WS B workflow_run from WS A request
    with pytest.raises(IntegrityError):
        db_session.add(
            ApprovalRequest(
                workspace_id=ws_a.id,
                request_id=req_a1.id,
                workflow_run_id=run_b.id,
                status=ApprovalStatus.PENDING,
            )
        )
        db_session.commit()
    db_session.rollback()

    # 4) approval_requests cannot reference workflow_run belonging to ANOTHER request in SAME workspace
    with pytest.raises(IntegrityError):
        db_session.add(
            ApprovalRequest(
                workspace_id=ws_a.id,
                request_id=req_a2.id,
                workflow_run_id=run_a1.id,
                status=ApprovalStatus.PENDING,
            )
        )
        db_session.commit()
    db_session.rollback()

    # Valid approval on req_a1 / run_a1
    app_a1 = ApprovalRequest(
        workspace_id=ws_a.id,
        request_id=req_a1.id,
        workflow_run_id=run_a1.id,
        status=ApprovalStatus.APPROVED,
        decided_by="alice",
        decided_at=datetime.now(UTC),
    )
    db_session.add(app_a1)
    db_session.commit()

    # 5) approval_audit_logs cannot reference mismatched request_id or workspace_id
    with pytest.raises(IntegrityError):
        db_session.add(
            ApprovalAuditLog(
                workspace_id=ws_a.id,
                approval_id=app_a1.id,
                request_id=req_a2.id,
                workflow_run_id=run_a1.id,
                event_type=ApprovalAuditEventType.CREATED,
                from_status=None,
                to_status=ApprovalStatus.PENDING,
            )
        )
        db_session.commit()
    db_session.rollback()

    # 6) tool_executions cannot pair WS A approval with req_a2 or ws_b
    with pytest.raises(IntegrityError):
        db_session.add(
            ToolExecution(
                workspace_id=ws_a.id,
                request_id=req_a2.id,
                approval_id=app_a1.id,
                workflow_run_id=run_a1.id,
                tool_name="reset_test_password",
                tool_version="1.0.0",
                tool_risk=ToolRiskLevel.SIMULATED_WRITE,
                status=ExecutionStatus.RUNNING,
                input_payload={"user_email": "x@example.com"},
                idempotency_key="fk-mismatch-1",
                request_fingerprint="a" * 64,
                correlation_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )
        )
        db_session.commit()
    db_session.rollback()

    # Valid tool_execution on req_a1 / app_a1
    exec_a1 = ToolExecution(
        workspace_id=ws_a.id,
        request_id=req_a1.id,
        approval_id=app_a1.id,
        workflow_run_id=run_a1.id,
        tool_name="reset_test_password",
        tool_version="1.0.0",
        tool_risk=ToolRiskLevel.SIMULATED_WRITE,
        status=ExecutionStatus.RUNNING,
        input_payload={"user_email": "x@example.com"},
        idempotency_key="fk-valid-1",
        request_fingerprint="b" * 64,
        correlation_id=uuid.uuid4(),
        started_at=datetime.now(UTC),
    )
    db_session.add(exec_a1)
    db_session.commit()

    # 7) execution_audit_logs cannot reference mismatched workspace_id or request_id
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws_b.id,
                execution_id=exec_a1.id,
                request_id=req_a1.id,
                approval_id=app_a1.id,
                event_type=ExecutionAuditEventType.STARTED,
                from_status=None,
                to_status=ExecutionStatus.RUNNING,
            )
        )
        db_session.commit()
    db_session.rollback()

    # 8) Workspace deletion blocked by ON DELETE RESTRICT
    with pytest.raises(IntegrityError):
        db_session.execute(delete(Workspace).where(Workspace.id == ws_a.id))
        db_session.commit()
    db_session.rollback()


def test_bootstrap_attaches_to_existing_default_workspace_and_legacy_file_cleanup(
    db_session: Session,
    tmp_path: Path,
) -> None:
    # Simulate pre-existing default workspace created by migration a3b7c1d94e20 with NULL creator
    default_ws = Workspace(
        slug="default",
        name="Default Workspace",
        is_active=True,
        created_by_user_id=None,
    )
    db_session.add(default_ws)
    db_session.commit()

    owner, slug = bootstrap_initial_owner(
        db_session,
        email="first-owner@example.com",
        display_name="First Owner",
        password="Bootstrap-Owner-Secret-99!",
        workspace_slug="default",
    )
    assert slug == "default"
    db_session.expire_all()
    refreshed_ws = db_session.get(Workspace, default_ws.id)
    assert refreshed_ws is not None
    assert refreshed_ws.created_by_user_id == owner.id

    membership = db_session.scalars(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == default_ws.id,
            WorkspaceMembership.user_id == owner.id,
        )
    ).first()
    assert membership is not None
    assert membership.role == WorkspaceRole.OWNER

    # Legacy flat-path knowledge document (pre-OPS-009B file layout) still deletes cleanly
    doc_id = uuid.uuid4()
    stored_name = f"{doc_id}.txt"
    legacy_file = tmp_path / stored_name
    legacy_file.write_bytes(b"legacy document bytes")
    legacy_doc = KnowledgeDocument(
        id=doc_id,
        workspace_id=default_ws.id,
        filename=stored_name,
        original_filename="legacy.txt",
        file_type=KnowledgeFileType.TXT,
        file_size=21,
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        processing_status=KnowledgeProcessingStatus.COMPLETED,
        chunk_count=0,
    )
    db_session.add(legacy_doc)
    db_session.commit()

    delete_document_by_id(
        db_session,
        doc_id,
        workspace_id=default_ws.id,
        settings=Settings(knowledge_storage_dir=str(tmp_path)),
    )
    assert not legacy_file.exists()
    assert db_session.get(KnowledgeDocument, doc_id) is None
