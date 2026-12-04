from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import threading
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, asc, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.main import app as fastapi_app
from app.models.approval import (
    ApprovalAuditEventType,
    ApprovalAuditLog,
    ApprovalRequest,
    ApprovalStatus,
)
from app.models.request import (
    AIAnalysisStatus,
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
from app.schemas.approval import (
    ApprovalApproveRequest,
    ApprovalCreateRequest,
    ApprovalRejectRequest,
)
from app.models.auth import WorkspaceRole
from app.services.approval import (
    ApprovalConflictError,
    create_approval_for_workflow,
    decide_approval,
    supersede_pending_approvals_for_request,
)
from tests.conftest import (
    create_actor_context_for_workspace,
    ensure_default_workspace,
)
from tests.test_workflow import (
    StubWorkflowLLMProvider,
    _make_embedding_service,
    _override_workflow_factories,
    _seed_knowledge_chunk,
)


@pytest.fixture
def approval_client(request_client: TestClient) -> Generator[TestClient, None, None]:
    yield request_client
    fastapi_app.dependency_overrides.clear()


def _create_request(
    db: Session,
    *,
    workspace_id: uuid.UUID | None = None,
    status: RequestStatus = RequestStatus.SUBMITTED,
) -> Request:
    resolved_ws = workspace_id or ensure_default_workspace(db).id
    record = Request(
        workspace_id=resolved_ws,
        title="Provision PostgreSQL read-only replica role",
        description="BI reporting service requests least-privilege replica access with manager ticket.",
        category=RequestCategory.GENERAL_OPERATIONS,
        priority=RequestPriority.LOW,
        status=status,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _create_workflow_run(
    db: Session,
    *,
    request_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    workflow_status: WorkflowRunStatus = WorkflowRunStatus.COMPLETED,
    evidence_status: WorkflowEvidenceStatus | None = WorkflowEvidenceStatus.SUFFICIENT,
    recommendation_status: WorkflowRecommendationStatus | None = WorkflowRecommendationStatus.RECOMMENDED,
    recommended_action: str | None = "Grant analytics_ro read-only role after verifying manager approval.",
    human_review_required: bool = True,
    retrieved_sources: list[dict[str, object]] | None = None,
    cited_source_chunk_ids: list[str] | None = None,
    created_at: datetime | None = None,
) -> RequestWorkflowRun:
    resolved_ws = workspace_id
    if resolved_ws is None:
        req = db.get(Request, request_id)
        resolved_ws = req.workspace_id if req is not None else ensure_default_workspace(db).id
    doc_id = uuid.uuid4()
    chunk_id = uuid.uuid4()
    if retrieved_sources is None:
        retrieved_sources = [
            {
                "chunk_id": str(chunk_id),
                "document_id": str(doc_id),
                "document_title": "db_policy.pdf",
                "original_filename": "db_policy.pdf",
                "chunk_index": 0,
                "page_number": 2,
                "similarity": 0.91,
                "excerpt": "Read-only replica access requires manager approval.",
            }
        ]
    if cited_source_chunk_ids is None:
        cited_source_chunk_ids = [str(chunk_id)]

    now = created_at or datetime.now(UTC)
    run = RequestWorkflowRun(
        workspace_id=resolved_ws,
        request_id=request_id,
        workflow_status=workflow_status,
        analysis_summary="Read-only PostgreSQL replica access request.",
        suggested_category=RequestCategory.ACCESS_REQUEST,
        suggested_priority=RequestPriority.MEDIUM,
        analysis_rationale="Mentions replica credentials and manager approval.",
        evidence_status=evidence_status,
        evidence_summary="Policy defines replica approval requirements.",
        retrieved_sources=retrieved_sources,
        recommendation_status=recommendation_status,
        recommended_action=recommended_action,
        recommendation_rationale="Supported by internal policy.",
        cited_source_chunk_ids=cited_source_chunk_ids,
        human_review_required=human_review_required,
        error_message=None if workflow_status == WorkflowRunStatus.COMPLETED else "Failed",
        created_at=now,
        completed_at=now if workflow_status == WorkflowRunStatus.COMPLETED else None,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def test_create_approval_happy_path_and_detail_listing(
    approval_client: TestClient,
    db_session: Session,
) -> None:
    req = _create_request(db_session)
    run = _create_workflow_run(db_session, request_id=req.id)

    create_res = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run.id)},
    )
    assert create_res.status_code == 201
    created = create_res.json()

    assert created["request_id"] == str(req.id)
    assert created["workflow_run_id"] == str(run.id)
    assert created["status"] == "pending"
    assert created["created_by"] is not None and "Test Owner" in created["created_by"]
    assert created["created_by_user_id"] is not None
    assert created["decided_by"] is None
    assert created["decided_by_user_id"] is None
    assert created["decision_comment"] is None
    assert created["decided_at"] is None
    assert created["identity_verified"] is True
    assert created["workflow_run"]["id"] == str(run.id)
    assert created["workflow_run"]["recommended_action"] == run.recommended_action
    assert len(created["audit_history"]) == 1
    assert created["audit_history"][0]["event_type"] == "created"
    assert created["audit_history"][0]["from_status"] is None
    assert created["audit_history"][0]["to_status"] == "pending"
    assert created["audit_history"][0]["actor_name"] == created["created_by"]
    assert created["audit_history"][0]["actor_user_id"] == created["created_by_user_id"]
    assert created["audit_history"][0]["identity_verified"] is True

    list_res = approval_client.get(f"/api/requests/{req.id}/approvals")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["id"] == created["id"]

    detail_res = approval_client.get(f"/api/approvals/{created['id']}")
    assert detail_res.status_code == 200
    assert detail_res.json()["id"] == created["id"]

    db_session.expire_all()
    refreshed = db_session.get(Request, req.id)
    assert refreshed is not None
    assert refreshed.category == RequestCategory.GENERAL_OPERATIONS
    assert refreshed.priority == RequestPriority.LOW
    assert refreshed.status == RequestStatus.SUBMITTED
    assert refreshed.ai_analysis_status == AIAnalysisStatus.NOT_STARTED


def test_create_approval_rejects_ineligible_and_mismatched_workflows(
    approval_client: TestClient,
    db_session: Session,
) -> None:
    req = _create_request(db_session)
    other_req = _create_request(db_session)

    # Missing request / workflow
    assert (
        approval_client.post(
            f"/api/requests/{uuid.uuid4()}/approvals",
            json={"workflow_run_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    assert (
        approval_client.post(
            f"/api/requests/{req.id}/approvals",
            json={"workflow_run_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )

    # Wrong request association
    other_run = _create_workflow_run(db_session, request_id=other_req.id)
    wrong_req_res = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(other_run.id)},
    )
    assert wrong_req_res.status_code == 422

    # Ineligible states: failed, needs_more_info, escalate_review, insufficient, conflicting, no sources, bad citation, human_review_required=False
    ineligible_runs = [
        _create_workflow_run(
            db_session,
            request_id=req.id,
            workflow_status=WorkflowRunStatus.FAILED,
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            recommendation_status=WorkflowRecommendationStatus.NEEDS_MORE_INFO,
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            recommendation_status=WorkflowRecommendationStatus.ESCALATE_REVIEW,
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            evidence_status=WorkflowEvidenceStatus.INSUFFICIENT,
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            evidence_status=WorkflowEvidenceStatus.CONFLICTING,
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            retrieved_sources=[],
            cited_source_chunk_ids=[],
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            cited_source_chunk_ids=[str(uuid.uuid4())],
        ),
        _create_workflow_run(
            db_session,
            request_id=req.id,
            human_review_required=False,
        ),
    ]
    for bad_run in ineligible_runs:
        res = approval_client.post(
            f"/api/requests/{req.id}/approvals",
            json={"workflow_run_id": str(bad_run.id)},
        )
        assert res.status_code == 422


@pytest.mark.parametrize(
    "terminal_status",
    [RequestStatus.RESOLVED, RequestStatus.REJECTED, RequestStatus.CANCELLED],
)
def test_create_approval_blocks_terminal_parent_requests_with_409(
    approval_client: TestClient,
    db_session: Session,
    terminal_status: RequestStatus,
) -> None:
    req = _create_request(db_session, status=terminal_status)
    run = _create_workflow_run(db_session, request_id=req.id)

    res = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run.id)},
    )
    assert res.status_code == 409
    assert terminal_status.value in res.json()["detail"]


def test_unique_workflow_run_prevents_reuse_even_after_reject_cancel_or_supersede(
    approval_client: TestClient,
    db_session: Session,
) -> None:
    req = _create_request(db_session)

    # 1) Duplicate pending blocked with 409, then rejected -> still blocked for same workflow_run_id
    run1 = _create_workflow_run(db_session, request_id=req.id)
    r1 = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run1.id)},
    )
    assert r1.status_code == 201
    dup = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run1.id)},
    )
    assert dup.status_code == 409

    # Reject without comment fails 422
    bad_rej = approval_client.post(
        f"/api/approvals/{r1.json()['id']}/reject",
        json={"comment": "   "},
    )
    assert bad_rej.status_code == 422

    # Reject properly -> 200
    rej = approval_client.post(
        f"/api/approvals/{r1.json()['id']}/reject",
        json={"comment": "Missing schema name."},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    assert rej.json()["identity_verified"] is True
    assert len(rej.json()["audit_history"]) == 2

    # Same workflow_run_id cannot be used to create another approval after rejection
    reuse_after_reject = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run1.id)},
    )
    assert reuse_after_reject.status_code == 409

    # 2) New workflow run can be approved; repeated / conflicting decisions return 409
    run2 = _create_workflow_run(
        db_session,
        request_id=req.id,
        created_at=datetime.now(UTC) + timedelta(seconds=1),
    )
    r2 = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run2.id)},
    )
    assert r2.status_code == 201
    app2_id = r2.json()["id"]

    app2 = approval_client.post(
        f"/api/approvals/{app2_id}/approve",
        json={"comment": "Verified manager sign-off."},
    )
    assert app2.status_code == 200
    assert app2.json()["status"] == "approved"
    assert app2.json()["decided_by"] is not None
    assert app2.json()["decided_by_user_id"] is not None
    assert app2.json()["identity_verified"] is True
    assert [e["event_type"] for e in app2.json()["audit_history"]] == [
        "created",
        "approved",
    ]

    # Conflicting / repeated decisions blocked with 409
    for action, body in [
        ("approve", {}),
        ("reject", {"comment": "Late reject"}),
        ("cancel", {}),
    ]:
        conflict_res = approval_client.post(
            f"/api/approvals/{app2_id}/{action}",
            json=body,
        )
        assert conflict_res.status_code == 409

    # 3) Cancelled approval also prevents reuse for same workflow_run_id
    run3 = _create_workflow_run(
        db_session,
        request_id=req.id,
        created_at=datetime.now(UTC) + timedelta(seconds=2),
    )
    r3 = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run3.id)},
    )
    assert r3.status_code == 201
    cancelled = approval_client.post(
        f"/api/approvals/{r3.json()['id']}/cancel",
        json={"comment": "Withdrawn before review."},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (
        approval_client.post(
            f"/api/approvals/{r3.json()['id']}/approve",
            json={},
        ).status_code
        == 409
    )
    assert (
        approval_client.post(
            f"/api/requests/{req.id}/approvals",
            json={"workflow_run_id": str(run3.id)},
        ).status_code
        == 409
    )


def test_newer_workflow_run_supersedes_pending_approval_and_blocks_stale_decision(
    approval_client: TestClient,
    db_session: Session,
) -> None:
    req = _create_request(db_session)
    doc, chunk = _seed_knowledge_chunk(db_session)

    # First run + pending approval
    run1 = _create_workflow_run(
        db_session,
        request_id=req.id,
        retrieved_sources=[
            {
                "chunk_id": str(chunk.id),
                "document_id": str(doc.id),
                "document_title": doc.original_filename,
                "original_filename": doc.original_filename,
                "chunk_index": chunk.chunk_index,
                "page_number": chunk.page_number,
                "similarity": 0.9,
                "excerpt": chunk.content,
            }
        ],
        cited_source_chunk_ids=[str(chunk.id)],
    )
    a1 = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run1.id)},
    )
    assert a1.status_code == 201
    a1_id = a1.json()["id"]

    # Execute Run #2 via live LangGraph POST /workflow endpoint
    stub_llm = StubWorkflowLLMProvider(
        analysis_outcomes=[
            {
                "summary": "Updated analysis for replica access.",
                "suggested_category": "access_request",
                "suggested_priority": "high",
                "rationale": "Updated rationale",
            }
        ],
        structured_outcomes=[
            {
                "evidence_status": "sufficient",
                "evidence_summary": "Policy chunk matches.",
                "relevant_sources": [
                    {"document_id": str(doc.id), "chunk_id": str(chunk.id)}
                ],
            },
            {
                "recommendation_status": "recommended",
                "recommended_action": "Grant analytics_ro after manager verification.",
                "recommendation_rationale": "Policy supports grant.",
                "cited_sources": [
                    {"document_id": str(doc.id), "chunk_id": str(chunk.id)}
                ],
            },
        ],
    )
    _override_workflow_factories(
        llm_factory=lambda: stub_llm,
        embedding_factory=lambda: _make_embedding_service(),
    )
    wf2 = approval_client.post(f"/api/requests/{req.id}/workflow", json={})
    assert wf2.status_code == 200
    run2_id = wf2.json()["id"]

    # Prior pending approval is now superseded
    detail = approval_client.get(f"/api/approvals/{a1_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "superseded"
    assert detail.json()["superseded_by_workflow_run_id"] == run2_id
    assert [e["event_type"] for e in detail.json()["audit_history"]] == [
        "created",
        "superseded",
    ]

    # Attempting to approve superseded approval or recreate on Run #1 returns 409
    assert (
        approval_client.post(
            f"/api/approvals/{a1_id}/approve",
            json={},
        ).status_code
        == 409
    )
    assert (
        approval_client.post(
            f"/api/requests/{req.id}/approvals",
            json={"workflow_run_id": str(run1.id)},
        ).status_code
        == 409
    )

    # Creating approval for Run #2 succeeds and pins Run #2
    a2 = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": run2_id},
    )
    assert a2.status_code == 201
    assert a2.json()["workflow_run_id"] == run2_id


def test_audit_log_blocks_direct_sql_update_delete_and_parent_cascade_delete(
    db_session: Session,
) -> None:
    ws = ensure_default_workspace(db_session)
    actor = create_actor_context_for_workspace(
        db_session,
        email="audit-ops-1@example.com",
        display_name="Ops One",
        workspace=ws,
        role=WorkspaceRole.OWNER,
    )
    req = _create_request(db_session, workspace_id=ws.id)
    run = _create_workflow_run(db_session, request_id=req.id, workspace_id=ws.id)
    detail = create_approval_for_workflow(
        db_session,
        request_id=req.id,
        workspace_id=req.workspace_id,
        payload=ApprovalCreateRequest(workflow_run_id=run.id),
        actor=actor,
    )
    audit_id = detail.audit_history[0].id

    # Direct UPDATE on approval_audit_logs blocked by PostgreSQL trigger
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("UPDATE approval_audit_logs SET comment = 'tampered' WHERE id = :id"),
            {"id": audit_id},
        )
        db_session.commit()
    db_session.rollback()

    # Direct DELETE on approval_audit_logs blocked by PostgreSQL trigger
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("DELETE FROM approval_audit_logs WHERE id = :id"),
            {"id": audit_id},
        )
        db_session.commit()
    db_session.rollback()

    # Deleting parent approval, workflow run, or request blocked by RESTRICT FKs
    for stmt_sql, param_val in [
        ("DELETE FROM approval_requests WHERE id = :id", detail.id),
        ("DELETE FROM request_workflow_runs WHERE id = :id", run.id),
        ("DELETE FROM requests WHERE id = :id", req.id),
    ]:
        with pytest.raises(IntegrityError):
            db_session.execute(text(stmt_sql), {"id": param_val})
            db_session.commit()
        db_session.rollback()

    # Original audit row remains intact
    still_there = db_session.get(ApprovalAuditLog, audit_id)
    assert still_there is not None
    assert still_there.event_type == ApprovalAuditEventType.CREATED


def test_concurrent_approval_decisions_and_workflow_supersession_are_serialized(
    test_engine: Engine,
    db_session: Session,
) -> None:
    SessionMaker = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    # 1) Concurrent approve vs reject on the same pending approval
    ws = ensure_default_workspace(db_session)
    ops_actor = create_actor_context_for_workspace(
        db_session,
        email="conc-ops@example.com",
        display_name="Conc Ops",
        workspace=ws,
        role=WorkspaceRole.MEMBER,
    )
    alice_actor = create_actor_context_for_workspace(
        db_session,
        email="conc-alice@example.com",
        display_name="Conc Alice",
        workspace=ws,
        role=WorkspaceRole.ADMIN,
    )
    bob_actor = create_actor_context_for_workspace(
        db_session,
        email="conc-bob@example.com",
        display_name="Conc Bob",
        workspace=ws,
        role=WorkspaceRole.ADMIN,
    )
    req = _create_request(db_session, workspace_id=ws.id)
    run = _create_workflow_run(db_session, request_id=req.id, workspace_id=ws.id)
    created = create_approval_for_workflow(
        db_session,
        request_id=req.id,
        workspace_id=req.workspace_id,
        payload=ApprovalCreateRequest(workflow_run_id=run.id),
        actor=ops_actor,
    )

    barrier = threading.Barrier(2)

    def _run_approve() -> str:
        s = SessionMaker()
        try:
            barrier.wait(timeout=5)
            decide_approval(
                s,
                approval_id=created.id,
                workspace_id=req.workspace_id,
                target_status=ApprovalStatus.APPROVED,
                payload=ApprovalApproveRequest(comment="ok"),
                actor=alice_actor,
            )
            return "approved_ok"
        except ApprovalConflictError:
            s.rollback()
            return "conflict"
        finally:
            s.close()

    def _run_reject() -> str:
        s = SessionMaker()
        try:
            barrier.wait(timeout=5)
            decide_approval(
                s,
                approval_id=created.id,
                workspace_id=req.workspace_id,
                target_status=ApprovalStatus.REJECTED,
                payload=ApprovalRejectRequest(comment="no"),
                actor=bob_actor,
            )
            return "rejected_ok"
        except ApprovalConflictError:
            s.rollback()
            return "conflict"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_approve)
        f2 = pool.submit(_run_reject)
        outcomes = sorted([f1.result(), f2.result()])

    assert outcomes in (["approved_ok", "conflict"], ["conflict", "rejected_ok"])

    db_session.expire_all()
    audits = list(
        db_session.scalars(
            select(ApprovalAuditLog)
            .where(ApprovalAuditLog.approval_id == created.id)
            .order_by(asc(ApprovalAuditLog.created_at), asc(ApprovalAuditLog.id))
        ).all()
    )
    assert len(audits) == 2
    assert audits[0].event_type == ApprovalAuditEventType.CREATED

    # 2) Concurrent approval creation on the same workflow_run_id
    req2 = _create_request(db_session, workspace_id=ws.id)
    run2 = _create_workflow_run(db_session, request_id=req2.id, workspace_id=ws.id)
    barrier_create = threading.Barrier(2)
    ops_a_actor = create_actor_context_for_workspace(
        db_session,
        email="ops-a@example.com",
        display_name="Ops A",
        workspace=ws,
        role=WorkspaceRole.MEMBER,
    )
    ops_b_actor = create_actor_context_for_workspace(
        db_session,
        email="ops-b@example.com",
        display_name="Ops B",
        workspace=ws,
        role=WorkspaceRole.MEMBER,
    )

    def _run_create(actor_ctx) -> str:
        s = SessionMaker()
        try:
            barrier_create.wait(timeout=5)
            create_approval_for_workflow(
                s,
                request_id=req2.id,
                workspace_id=req2.workspace_id,
                payload=ApprovalCreateRequest(workflow_run_id=run2.id),
                actor=actor_ctx,
            )
            return "created_ok"
        except ApprovalConflictError:
            s.rollback()
            return "conflict"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        c1 = pool.submit(_run_create, ops_a_actor)
        c2 = pool.submit(_run_create, ops_b_actor)
        create_outcomes = sorted([c1.result(), c2.result()])

    assert create_outcomes == ["conflict", "created_ok"]

    # 3) Concurrent workflow supersession vs approval decision coordinated via parent Request row lock
    req3 = _create_request(db_session, workspace_id=ws.id)
    run3_old = _create_workflow_run(db_session, request_id=req3.id, workspace_id=ws.id)
    app3 = create_approval_for_workflow(
        db_session,
        request_id=req3.id,
        workspace_id=req3.workspace_id,
        payload=ApprovalCreateRequest(workflow_run_id=run3_old.id),
        actor=ops_actor,
    )
    barrier_race = threading.Barrier(2)

    def _run_newer_workflow_supersede() -> str:
        s = SessionMaker()
        try:
            barrier_race.wait(timeout=5)
            s.scalars(select(Request).where(Request.id == req3.id).with_for_update()).first()
            newer_run = RequestWorkflowRun(
                workspace_id=req3.workspace_id,
                request_id=req3.id,
                workflow_status=WorkflowRunStatus.COMPLETED,
                analysis_summary="Newer run",
                evidence_status=WorkflowEvidenceStatus.SUFFICIENT,
                retrieved_sources=run3_old.retrieved_sources,
                recommendation_status=WorkflowRecommendationStatus.RECOMMENDED,
                recommended_action="Newer action",
                cited_source_chunk_ids=run3_old.cited_source_chunk_ids,
                human_review_required=True,
                completed_at=datetime.now(UTC) + timedelta(seconds=5),
            )
            s.add(newer_run)
            s.flush()
            superseded = supersede_pending_approvals_for_request(
                s,
                request_id=req3.id,
                workspace_id=req3.workspace_id,
                new_workflow_run_id=newer_run.id,
            )
            s.commit()
            return "superseded" if superseded else "no_pending_to_supersede"
        finally:
            s.close()

    def _run_decide_stale() -> str:
        s = SessionMaker()
        try:
            barrier_race.wait(timeout=5)
            decide_approval(
                s,
                approval_id=app3.id,
                workspace_id=req3.workspace_id,
                target_status=ApprovalStatus.APPROVED,
                payload=ApprovalApproveRequest(comment="approve"),
                actor=alice_actor,
            )
            return "approved_before_newer_run"
        except ApprovalConflictError:
            s.rollback()
            return "blocked_conflict"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        w_res = pool.submit(_run_newer_workflow_supersede)
        d_res = pool.submit(_run_decide_stale)
        race_pair = (w_res.result(), d_res.result())

    # Either supersession won and blocked approval (superseded, blocked_conflict),
    # OR approval committed first before newer run existed (no_pending_to_supersede, approved_before_newer_run).
    assert race_pair in (
        ("superseded", "blocked_conflict"),
        ("no_pending_to_supersede", "approved_before_newer_run"),
    )


def test_approval_transaction_failure_rolls_back_cleanly(
    approval_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = _create_request(db_session)
    run = _create_workflow_run(db_session, request_id=req.id)

    real_commit = db_session.commit

    def _failing_commit() -> None:
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", _failing_commit)
    res = approval_client.post(
        f"/api/requests/{req.id}/approvals",
        json={"workflow_run_id": str(run.id)},
    )
    monkeypatch.setattr(db_session, "commit", real_commit)

    assert res.status_code == 500
    assert db_session.scalars(select(ApprovalRequest)).all() == []
    assert db_session.scalars(select(ApprovalAuditLog)).all() == []
