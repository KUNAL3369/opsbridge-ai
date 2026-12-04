from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import threading
import time
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, asc, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.execution.registry import TOOL_REGISTRY, ToolDefinition
from app.execution.schemas import ExecutionCreateRequest, ExecutionMarkInterruptedRequest
from app.execution.service import (
    ExecutionServiceError,
    execute_tool_for_request,
    mark_execution_interrupted,
)
from app.execution.tools import ExecutionContext, ProvisionTestAccessOutput
from app.main import app as fastapi_app
from app.models.approval import ApprovalAuditLog, ApprovalRequest, ApprovalStatus
from app.models.auth import WorkspaceRole
from tests.conftest import (
    create_actor_context_for_workspace,
    ensure_default_workspace,
)
from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionAuditLog,
    ExecutionStatus,
    ToolExecution,
    ToolRiskLevel,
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
from app.services.approval import _get_latest_completed_workflow_run
from app.workflow.service import get_latest_request_workflow, run_request_workflow
from tests.test_approvals import _create_request, _create_workflow_run
from tests.test_workflow import (
    StubWorkflowLLMProvider,
    _make_embedding_service,
    _seed_knowledge_chunk,
)


@pytest.fixture
def execution_client(request_client: TestClient) -> Generator[TestClient, None, None]:
    yield request_client
    fastapi_app.dependency_overrides.clear()


def _create_approved_request_bundle(
    db: Session,
    *,
    workspace_id: uuid.UUID | None = None,
    request_status: RequestStatus = RequestStatus.SUBMITTED,
    approval_status: ApprovalStatus = ApprovalStatus.APPROVED,
) -> tuple[Request, RequestWorkflowRun, ApprovalRequest]:
    req = _create_request(db, workspace_id=workspace_id, status=request_status)
    run = _create_workflow_run(db, request_id=req.id, workspace_id=req.workspace_id)
    now = datetime.now(UTC)
    approval = ApprovalRequest(
        workspace_id=req.workspace_id,
        request_id=req.id,
        workflow_run_id=run.id,
        status=approval_status,
        created_by="ops-lead",
        decided_by="secops-bob" if approval_status != ApprovalStatus.PENDING else None,
        decision_comment=(
            "Approved for simulation."
            if approval_status != ApprovalStatus.PENDING
            else None
        ),
        decided_at=now if approval_status != ApprovalStatus.PENDING else None,
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return req, run, approval


def test_tool_registry_endpoints_and_no_unenforced_timeouts(
    execution_client: TestClient,
) -> None:
    list_res = execution_client.get("/api/tools")
    assert list_res.status_code == 200
    tools = {t["name"]: t for t in list_res.json()}
    assert set(tools.keys()) == {
        "check_user_access",
        "check_whatsapp_device_health",
        "provision_test_access",
        "reset_test_password",
        "send_ops_email",
        "send_whatsapp_ops_alert",
    }
    for metadata in tools.values():
        assert "timeout_seconds" not in metadata
    assert tools["check_user_access"]["enabled"] is True
    assert tools["provision_test_access"]["enabled"] is True
    assert tools["reset_test_password"]["enabled"] is True
    assert tools["send_ops_email"]["risk_classification"] == "external_write"
    assert tools["send_ops_email"]["requires_approval"] is True
    assert tools["send_ops_email"]["enabled"] is False
    assert tools["send_whatsapp_ops_alert"]["risk_classification"] == "external_write"
    assert tools["send_whatsapp_ops_alert"]["requires_approval"] is True
    assert tools["send_whatsapp_ops_alert"]["enabled"] is False
    assert tools["check_whatsapp_device_health"]["risk_classification"] == "read_only"
    assert tools["check_whatsapp_device_health"]["requires_approval"] is False
    assert tools["check_whatsapp_device_health"]["enabled"] is False
    assert tools["check_user_access"]["risk_classification"] == "read_only"
    assert tools["check_user_access"]["requires_approval"] is False
    assert tools["provision_test_access"]["risk_classification"] == "simulated_write"
    assert tools["provision_test_access"]["requires_approval"] is True

    one_res = execution_client.get("/api/tools/reset_test_password")
    assert one_res.status_code == 200
    assert one_res.json()["name"] == "reset_test_password"

    missing_res = execution_client.get("/api/tools/arbitrary_shell")
    assert missing_res.status_code == 404
    assert missing_res.json()["error_code"] == "tool_not_found"


def test_read_only_execution_lifecycle_audit_idempotency_and_no_approval_consumption(
    execution_client: TestClient,
    db_session: Session,
) -> None:
    req, _, approval = _create_approved_request_bundle(db_session)

    # Rejects explicit approval_id on read_only tool
    bad_readonly = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "ro-bad-approval"},
        json={
            "tool_name": "check_user_access",
            "approval_id": str(approval.id),
            "arguments": {
                "user_email": "analyst@example.com",
                "resource_name": "analytics-pg",
            },
        },
    )
    assert bad_readonly.status_code == 422
    assert bad_readonly.json()["error_code"] == "invalid_tool_arguments"

    # Rejects secret-like credential keys in arguments
    secret_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "ro-secret-key"},
        json={
            "tool_name": "check_user_access",
            "arguments": {
                "user_email": "analyst@example.com",
                "resource_name": "analytics-pg",
                "password": "leaked",
            },
        },
    )
    assert secret_res.status_code == 422
    assert secret_res.json()["error_code"] == "invalid_tool_arguments"

    # Valid read-only execution succeeds (201) with approval_id=NULL & workflow_run_id=NULL
    ro_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "ro-valid-1"},
        json={
            "tool_name": "check_user_access",
            "arguments": {
                "user_email": "existing.user@example.com",
                "resource_name": "analytics-pg",
            },
        },
    )
    assert ro_res.status_code == 201
    body = ro_res.json()
    assert body["tool_risk"] == "read_only"
    assert body["status"] == "succeeded"
    assert body["approval_id"] is None
    assert body["workflow_run_id"] is None
    assert body["identity_verified"] is True
    assert body["executed_by_user_id"] is not None
    assert body["duration_ms"] >= 0
    assert body["output_payload"]["simulated"] is True
    assert body["output_payload"]["access_status"] == "granted"
    assert [e["event_type"] for e in body["audit_history"]] == ["started", "succeeded"]
    assert body["audit_history"][0]["from_status"] is None
    assert body["audit_history"][0]["to_status"] == "running"
    assert body["audit_history"][0]["identity_verified"] is True
    assert body["audit_history"][1]["from_status"] == "running"
    assert body["audit_history"][1]["to_status"] == "succeeded"

    # Existing approved approval on the request was NOT consumed and still executes a write tool
    write_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "write-after-ro-1"},
        json={
            "tool_name": "provision_test_access",
            "approval_id": str(approval.id),
            "arguments": {
                "user_email": "analyst@example.com",
                "resource_name": "analytics-pg",
                "access_level": "read_only",
                "duration_hours": 24,
            },
        },
    )
    assert write_res.status_code == 201
    assert write_res.json()["approval_id"] == str(approval.id)

    # Read-only idempotent replay still works EVEN AFTER parent request becomes resolved
    req.status = RequestStatus.RESOLVED
    db_session.commit()

    replay_ro = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "ro-valid-1"},
        json={
            "tool_name": "check_user_access",
            "arguments": {
                "user_email": "existing.user@example.com",
                "resource_name": "analytics-pg",
            },
        },
    )
    assert replay_ro.status_code == 200
    assert replay_ro.json()["id"] == body["id"]

    # Brand-new read-only execution on closed request is rejected with 409 terminal_request
    closed_ro = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "ro-valid-after-close"},
        json={
            "tool_name": "check_user_access",
            "arguments": {
                "user_email": "existing.user@example.com",
                "resource_name": "analytics-pg",
            },
        },
    )
    assert closed_ro.status_code == 409
    assert closed_ro.json()["error_code"] == "terminal_request"


def test_write_execution_authorization_one_time_consumption_and_idempotency(
    execution_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req, run, approval = _create_approved_request_bundle(db_session)

    # Missing Idempotency-Key -> 422
    no_key = execution_client.post(
        f"/api/requests/{req.id}/executions",
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval.id),
            "arguments": {"user_email": "user@example.com"},
        },
    )
    assert no_key.status_code == 422
    assert no_key.json()["error_code"] == "invalid_idempotency_key"

    # Execute simulated_write tool successfully -> 201
    ok_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "write-key-1"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval.id),
            "arguments": {
                "user_email": "User@Example.com",
                "ticket_reference": "INC-42",
            },
        },
    )
    assert ok_res.status_code == 201
    exec_body = ok_res.json()
    assert exec_body["identity_verified"] is True
    assert exec_body["executed_by_user_id"] is not None
    assert exec_body["status"] == "succeeded"
    assert exec_body["approval_id"] == str(approval.id)
    assert exec_body["workflow_run_id"] == str(run.id)
    assert exec_body["output_payload"]["simulated_status"] == "simulated_reset_initiated"
    assert "password" not in str(exec_body["output_payload"]).lower().replace("password reset", "")

    # Different key with already consumed approval -> 409 approval_consumed
    reuse_approval = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "write-key-2"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval.id),
            "arguments": {"user_email": "user@example.com", "ticket_reference": "INC-42"},
        },
    )
    assert reuse_approval.status_code == 409
    assert reuse_approval.json()["error_code"] == "approval_consumed"

    # Same key with different arguments -> 409 idempotency_conflict
    mismatch_args = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "write-key-1"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval.id),
            "arguments": {"user_email": "other@example.com", "ticket_reference": "INC-42"},
        },
    )
    assert mismatch_args.status_code == 409
    assert mismatch_args.json()["error_code"] == "idempotency_conflict"

    # Even after parent Request closes AND tool is disabled, existing execution replays 200 OK
    req.status = RequestStatus.CANCELLED
    db_session.commit()
    disabled_def = ToolDefinition(**{**TOOL_REGISTRY["reset_test_password"].__dict__, "enabled": False})
    monkeypatch.setitem(TOOL_REGISTRY, "reset_test_password", disabled_def)

    replay = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "write-key-1"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval.id),
            "arguments": {"user_email": "user@example.com", "ticket_reference": "INC-42"},
        },
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == exec_body["id"]

    # Operational & OPS-004 request fields never mutated by execution
    db_session.expire_all()
    refreshed = db_session.get(Request, req.id)
    assert refreshed is not None
    assert refreshed.category == RequestCategory.GENERAL_OPERATIONS
    assert refreshed.priority == RequestPriority.LOW
    assert refreshed.ai_analysis_status == AIAnalysisStatus.NOT_STARTED

    # Listing and detail endpoints work
    assert execution_client.get(f"/api/requests/{req.id}/executions").json()["total"] == 1
    assert execution_client.get(f"/api/executions/{exec_body['id']}").status_code == 200


def test_write_authorization_rejects_unapproved_stale_disabled_and_wrong_request(
    execution_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req1, run1, pending_app = _create_approved_request_bundle(
        db_session,
        approval_status=ApprovalStatus.PENDING,
    )
    req2, _, approved_app2 = _create_approved_request_bundle(db_session)

    # Pending approval rejected -> 409 approval_not_approved
    r_pend = execution_client.post(
        f"/api/requests/{req1.id}/executions",
        headers={"Idempotency-Key": "auth-pend"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(pending_app.id),
            "arguments": {"user_email": "u@example.com"},
        },
    )
    assert r_pend.status_code == 409
    assert r_pend.json()["error_code"] == "approval_not_approved"

    # Approval belonging to another request rejected -> 409 approval_not_approved
    r_wrong = execution_client.post(
        f"/api/requests/{req1.id}/executions",
        headers={"Idempotency-Key": "auth-wrong-req"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approved_app2.id),
            "arguments": {"user_email": "u@example.com"},
        },
    )
    assert r_wrong.status_code == 409
    assert r_wrong.json()["error_code"] == "approval_not_approved"

    # Stale workflow (newer completed run exists on req2) rejected -> 409 stale_workflow
    _create_workflow_run(
        db_session,
        request_id=req2.id,
        created_at=datetime.now(UTC) + timedelta(seconds=5),
    )
    r_stale = execution_client.post(
        f"/api/requests/{req2.id}/executions",
        headers={"Idempotency-Key": "auth-stale"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approved_app2.id),
            "arguments": {"user_email": "u@example.com"},
        },
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["error_code"] == "stale_workflow"

    # Disabled tool on fresh key rejected -> 409 tool_disabled
    disabled = ToolDefinition(**{**TOOL_REGISTRY["check_user_access"].__dict__, "enabled": False})
    monkeypatch.setitem(TOOL_REGISTRY, "check_user_access", disabled)
    r_dis = execution_client.post(
        f"/api/requests/{req1.id}/executions",
        headers={"Idempotency-Key": "auth-disabled"},
        json={
            "tool_name": "check_user_access",
            "arguments": {"user_email": "u@example.com", "resource_name": "db"},
        },
    )
    assert r_dis.status_code == 409
    assert r_dis.json()["error_code"] == "tool_disabled"


def test_handler_failure_keeps_approval_consumed_and_phase_a_rollback_keeps_unconsumed(
    execution_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req, _, approval = _create_approved_request_bundle(db_session)

    # Handler exception in Phase B persists 'failed' + consumes approval permanently
    def _exploding_handler(payload, context) -> ProvisionTestAccessOutput:
        raise RuntimeError("simulated handler crash")

    broken_tool = ToolDefinition(**{**TOOL_REGISTRY["provision_test_access"].__dict__, "handler": _exploding_handler})
    monkeypatch.setitem(TOOL_REGISTRY, "provision_test_access", broken_tool)

    fail_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "fail-write-1"},
        json={
            "tool_name": "provision_test_access",
            "approval_id": str(approval.id),
            "arguments": {
                "user_email": "a@example.com",
                "resource_name": "db",
                "access_level": "read_only",
                "duration_hours": 10,
            },
        },
    )
    assert fail_res.status_code == 201
    assert fail_res.json()["status"] == "failed"
    assert fail_res.json()["error_code"] == "tool_handler_error"
    assert [e["event_type"] for e in fail_res.json()["audit_history"]] == [
        "started",
        "failed",
    ]

    # Approval cannot be reused even after failed execution
    retry_res = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "fail-write-2"},
        json={
            "tool_name": "provision_test_access",
            "approval_id": str(approval.id),
            "arguments": {
                "user_email": "a@example.com",
                "resource_name": "db",
                "access_level": "read_only",
                "duration_hours": 10,
            },
        },
    )
    assert retry_res.status_code == 409
    assert retry_res.json()["error_code"] == "approval_consumed"

    # Phase A DB rollback leaves a fresh approval unconsumed
    req2, _, approval2 = _create_approved_request_bundle(db_session)
    real_commit = db_session.commit

    def _failing_commit() -> None:
        raise SQLAlchemyError("simulated phase A failure")

    monkeypatch.setattr(db_session, "commit", _failing_commit)
    err_res = execution_client.post(
        f"/api/requests/{req2.id}/executions",
        headers={"Idempotency-Key": "rollback-key-1"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval2.id),
            "arguments": {"user_email": "a@example.com"},
        },
    )
    monkeypatch.setattr(db_session, "commit", real_commit)
    assert err_res.status_code == 500
    assert err_res.json()["error_code"] == "persistence_failed"

    # Since Phase A rolled back, approval2 IS still unconsumed and executable
    ok_after_rollback = execution_client.post(
        f"/api/requests/{req2.id}/executions",
        headers={"Idempotency-Key": "rollback-key-1"},
        json={
            "tool_name": "reset_test_password",
            "approval_id": str(approval2.id),
            "arguments": {"user_email": "a@example.com"},
        },
    )
    assert ok_after_rollback.status_code == 201


def test_postgres_concurrency_integrity_error_recovery_and_phase_c_interrupted_race(
    test_engine: Engine,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SessionMaker = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    settings = get_settings()

    # 1) Cross-request Idempotency-Key race forcing real IntegrityError + db.rollback() recovery
    ws = ensure_default_workspace(db_session)
    exec_actor = create_actor_context_for_workspace(
        db_session,
        email="exec-race-actor@example.com",
        display_name="Exec Race Actor",
        workspace=ws,
        role=WorkspaceRole.OWNER,
    )
    req_a = _create_request(db_session, workspace_id=ws.id)
    req_b = _create_request(db_session, workspace_id=ws.id)
    barrier_precheck = threading.Barrier(2)

    orig_scalar = Session.scalars

    def _sync_after_precheck(self, statement, *args, **kwargs):
        res = orig_scalar(self, statement, *args, **kwargs)
        sql_text = str(statement)
        if "WHERE tool_executions.idempotency_key" in sql_text and "ORDER BY" not in sql_text:
            # Wait only during initial Phase A lookup (when row does not yet exist)
            pass
        return res

    # Simpler deterministic trigger: run two threads calling execute_tool_for_request across req_a & req_b
    # where both pass the SELECT lookup at the barrier before adding ToolExecution -> hits real PostgreSQL UniqueViolation!
    seen_initial_select = threading.Barrier(2)
    select_hook_lock = threading.Lock()
    initial_hits = 0

    def _coordinated_scalars(self, statement, *args, **kwargs):
        nonlocal initial_hits
        sql_text = str(statement)
        should_wait = False
        if "FROM tool_executions" in sql_text and "idempotency_key =" in sql_text:
            with select_hook_lock:
                if initial_hits < 2:
                    initial_hits += 1
                    should_wait = True
        result = orig_scalar(self, statement, *args, **kwargs)
        if should_wait:
            seen_initial_select.wait(timeout=5)
        return result

    monkeypatch.setattr(Session, "scalars", _coordinated_scalars)

    def _run_cross_req(target_req_id: uuid.UUID) -> tuple[str, int, str]:
        s = SessionMaker()
        try:
            detail, replay = execute_tool_for_request(
                s,
                workspace_id=req_a.workspace_id,
                request_id=target_req_id,
                idempotency_key="shared-race-key",
                payload=ExecutionCreateRequest(
                    tool_name="check_user_access",
                    arguments={"user_email": "race@example.com", "resource_name": "db"},
                ),
                settings=settings,
                actor=exec_actor,
            )
            return ("ok", 200 if replay else 201, detail.status.value)
        except ExecutionServiceError as exc:
            return ("err", exc.status_code, exc.error_code)
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_a = pool.submit(_run_cross_req, req_a.id)
        f_b = pool.submit(_run_cross_req, req_b.id)
        cross_outcomes = sorted([f_a.result(), f_b.result()])

    monkeypatch.setattr(Session, "scalars", orig_scalar)
    assert cross_outcomes == [
        ("err", 409, "idempotency_conflict"),
        ("ok", 201, "succeeded"),
    ]

    # 2) Concurrent approval-consumption race with distinct Idempotency-Keys
    req_c, _, app_c = _create_approved_request_bundle(db_session)
    barrier_app = threading.Barrier(2)

    def _run_same_approval(key: str) -> tuple[int, str]:
        s = SessionMaker()
        try:
            barrier_app.wait(timeout=5)
            detail, _ = execute_tool_for_request(
                s,
                workspace_id=req_c.workspace_id,
                request_id=req_c.id,
                idempotency_key=key,
                payload=ExecutionCreateRequest(
                    tool_name="reset_test_password",
                    approval_id=app_c.id,
                    arguments={"user_email": "race@example.com"},
                ),
                settings=settings,
                actor=exec_actor,
            )
            return (201, detail.status.value)
        except ExecutionServiceError as exc:
            return (exc.status_code, exc.error_code)
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_run_same_approval, "app-race-1")
        r2 = pool.submit(_run_same_approval, "app-race-2")
        app_outcomes = sorted([r1.result(), r2.result()])

    assert app_outcomes == [(201, "succeeded"), (409, "approval_consumed")]

    # 3) Phase C vs mark-interrupted race: Phase C never overwrites 'interrupted'
    req_d, _, app_d = _create_approved_request_bundle(db_session)
    in_handler = threading.Event()
    proceed_handler = threading.Event()
    captured_exec_id: list[uuid.UUID] = []

    def _slow_handler(payload, context: ExecutionContext) -> ProvisionTestAccessOutput:
        captured_exec_id.append(context.execution_id)
        in_handler.set()
        assert proceed_handler.wait(timeout=5)
        return ProvisionTestAccessOutput(
            resource_name=payload.resource_name,
            assigned_access_level=payload.access_level,
            duration_hours=payload.duration_hours,
            simulation_notice="simulated",
        )

    monkeypatch.setitem(
        TOOL_REGISTRY,
        "provision_test_access",
        ToolDefinition(**{**TOOL_REGISTRY["provision_test_access"].__dict__, "handler": _slow_handler}),
    )

    def _run_slow_exec():
        s = SessionMaker()
        try:
            return execute_tool_for_request(
                s,
                workspace_id=req_d.workspace_id,
                request_id=req_d.id,
                idempotency_key="recovery-race-key",
                payload=ExecutionCreateRequest(
                    tool_name="provision_test_access",
                    approval_id=app_d.id,
                    arguments={
                        "user_email": "slow@example.com",
                        "resource_name": "db",
                        "access_level": "read_only",
                        "duration_hours": 12,
                    },
                ),
                settings=settings,
                actor=exec_actor,
            )
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        slow_future = pool.submit(_run_slow_exec)
        assert in_handler.wait(timeout=5)

        # Backdate started_at so stale age check permits manual recovery while Phase B is paused
        rec_session = SessionMaker()
        try:
            exec_id = captured_exec_id[0]
            # First confirm fresh execution cannot be marked interrupted (409 recovery_conflict)
            with pytest.raises(ExecutionServiceError) as fresh_err:
                mark_execution_interrupted(
                    rec_session,
                    workspace_id=req_d.workspace_id,
                    execution_id=exec_id,
                    payload=ExecutionMarkInterruptedRequest(
                        comment="too early",
                        confirm_process_inactive=True,
                    ),
                    settings=settings,
                    actor=exec_actor,
                )
            assert fresh_err.value.error_code == "recovery_conflict"

            rec_session.execute(
                text(
                    "UPDATE tool_executions SET started_at = :old_ts WHERE id = :id"
                ),
                {"old_ts": datetime.now(UTC) - timedelta(seconds=600), "id": exec_id},
            )
            rec_session.commit()

            interrupted = mark_execution_interrupted(
                rec_session,
                workspace_id=req_d.workspace_id,
                execution_id=exec_id,
                payload=ExecutionMarkInterruptedRequest(
                    comment="Verified worker offline.",
                    confirm_process_inactive=True,
                ),
                settings=settings,
                actor=exec_actor,
            )
            assert interrupted.status == ExecutionStatus.INTERRUPTED
        finally:
            rec_session.close()

        proceed_handler.set()
        final_detail, _ = slow_future.result()

    # Phase C did NOT overwrite 'interrupted' and did NOT add duplicate terminal audit row
    assert final_detail.status == ExecutionStatus.INTERRUPTED
    assert [e.event_type for e in final_detail.audit_history] == [
        ExecutionAuditEventType.STARTED,
        ExecutionAuditEventType.INTERRUPTED,
    ]


def test_workflow_completion_ordering_slow_start_fast_finish_race(
    test_engine: Engine,
    db_session: Session,
) -> None:
    SessionMaker = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    req = _create_request(db_session)
    doc, chunk = _seed_knowledge_chunk(db_session)

    run_a_started_analysis = threading.Event()
    allow_run_a_finish = threading.Event()

    class SlowWorkflowAProvider(StubWorkflowLLMProvider):
        def analyze_request(self, *, title: str, description: str) -> dict[str, object]:
            res = super().analyze_request(title=title, description=description)
            run_a_started_analysis.set()
            assert allow_run_a_finish.wait(timeout=5)
            return res  # type: ignore[return-value]

    llm_a = SlowWorkflowAProvider(
        analysis_outcomes=[
            {
                "summary": "Slow Run A summary",
                "suggested_category": "access_request",
                "suggested_priority": "high",
                "rationale": "Slow A",
            }
        ],
        structured_outcomes=[
            {
                "evidence_status": "sufficient",
                "evidence_summary": "A evidence",
                "relevant_sources": [{"document_id": str(doc.id), "chunk_id": str(chunk.id)}],
            },
            {
                "recommendation_status": "recommended",
                "recommended_action": "Slow Run A action",
                "recommendation_rationale": "Supported",
                "cited_sources": [{"document_id": str(doc.id), "chunk_id": str(chunk.id)}],
            },
        ],
    )
    llm_b = StubWorkflowLLMProvider(
        analysis_outcomes=[
            {
                "summary": "Fast Run B summary",
                "suggested_category": "access_request",
                "suggested_priority": "low",
                "rationale": "Fast B",
            }
        ],
        structured_outcomes=[
            {
                "evidence_status": "sufficient",
                "evidence_summary": "B evidence",
                "relevant_sources": [{"document_id": str(doc.id), "chunk_id": str(chunk.id)}],
            },
            {
                "recommendation_status": "recommended",
                "recommended_action": "Fast Run B action",
                "recommendation_rationale": "Supported",
                "cited_sources": [{"document_id": str(doc.id), "chunk_id": str(chunk.id)}],
            },
        ],
    )
    emb = _make_embedding_service()
    settings = Settings(llm_max_retries=0, llm_max_input_chars=6000)

    def _exec_workflow(provider):
        s = SessionMaker()
        try:
            return run_request_workflow(
                s,
                request_id=req.id,
                workspace_id=req.workspace_id,
                settings=settings,
                llm_provider_factory=lambda: provider,
                embedding_service_factory=lambda: emb,
            )
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_exec_workflow, llm_a)
        assert run_a_started_analysis.wait(timeout=5)
        time.sleep(0.05)  # Ensure Run B transaction starts strictly AFTER Run A's created_at
        res_b = pool.submit(_exec_workflow, llm_b).result()
        allow_run_a_finish.set()
        res_a = fut_a.result()

    # Run A started earlier (created_at <= Run B) but completed strictly AFTER Run B
    assert res_a.created_at <= res_b.created_at
    assert res_a.completed_at is not None and res_b.completed_at is not None
    assert res_a.completed_at > res_b.completed_at

    # Latest completed workflow query identifies Run A cleanly
    latest_completed = _get_latest_completed_workflow_run(
        db_session,
        request_id=req.id,
        workspace_id=req.workspace_id,
    )
    assert latest_completed is not None
    assert latest_completed.id == res_a.id
    assert (
        get_latest_request_workflow(
            db_session,
            request_id=req.id,
            workspace_id=req.workspace_id,
        ).id
        == res_a.id
    )

    # Stale Run B cannot have an approval created or executed
    stale_app = ApprovalRequest(
        workspace_id=req.workspace_id,
        request_id=req.id,
        workflow_run_id=res_b.id,
        status=ApprovalStatus.APPROVED,
        decided_by="bob",
        decided_at=datetime.now(UTC),
    )
    db_session.add(stale_app)
    db_session.commit()
    ws = ensure_default_workspace(db_session)
    stale_actor = create_actor_context_for_workspace(
        db_session,
        email="stale-exec-actor@example.com",
        display_name="Stale Exec Actor",
        workspace=ws,
        role=WorkspaceRole.OWNER,
    )
    with pytest.raises(ExecutionServiceError) as stale_err:
        execute_tool_for_request(
            db_session,
            workspace_id=req.workspace_id,
            request_id=req.id,
            idempotency_key="stale-order-check",
            payload=ExecutionCreateRequest(
                tool_name="reset_test_password",
                approval_id=stale_app.id,
                arguments={"user_email": "x@example.com"},
            ),
            settings=settings,
            actor=stale_actor,
        )
    assert stale_err.value.error_code == "stale_workflow"

    # Also confirm a subsequent FAILED run (completed_at=NULL) does not hide completed Run A in _get_latest_completed_workflow_run
    failed_run = _create_workflow_run(
        db_session,
        request_id=req.id,
        workflow_status=WorkflowRunStatus.FAILED,
        created_at=datetime.now(UTC) + timedelta(seconds=10),
    )
    assert failed_run.completed_at is None
    still_a = _get_latest_completed_workflow_run(
        db_session,
        request_id=req.id,
        workspace_id=req.workspace_id,
    )
    assert still_a is not None and still_a.id == res_a.id


def test_execution_audit_immutability_and_recovery_validation(
    execution_client: TestClient,
    db_session: Session,
) -> None:
    req = _create_request(db_session)
    ro = execution_client.post(
        f"/api/requests/{req.id}/executions",
        headers={"Idempotency-Key": "audit-check-key"},
        json={
            "tool_name": "check_user_access",
            "arguments": {"user_email": "u@example.com", "resource_name": "db"},
        },
    ).json()
    audit_id = uuid.UUID(ro["audit_history"][0]["id"])
    exec_id = uuid.UUID(ro["id"])

    # confirm_process_inactive=False rejected 422
    no_confirm = execution_client.post(
        f"/api/executions/{exec_id}/mark-interrupted",
        json={
            "comment": "checking",
            "confirm_process_inactive": False,
        },
    )
    assert no_confirm.status_code == 422
    assert no_confirm.json()["error_code"] == "recovery_confirmation_required"

    # Direct SQL UPDATE and DELETE blocked by PostgreSQL trigger
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("UPDATE execution_audit_logs SET message = 'tampered' WHERE id = :id"),
            {"id": audit_id},
        )
        db_session.commit()
    db_session.rollback()

    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("DELETE FROM execution_audit_logs WHERE id = :id"),
            {"id": audit_id},
        )
        db_session.commit()
    db_session.rollback()

    # RESTRICT FKs prevent parent deletion
    for sql_stmt, pid in [
        ("DELETE FROM tool_executions WHERE id = :id", exec_id),
        ("DELETE FROM requests WHERE id = :id", req.id),
    ]:
        with pytest.raises(IntegrityError):
            db_session.execute(text(sql_stmt), {"id": pid})
            db_session.commit()
        db_session.rollback()
