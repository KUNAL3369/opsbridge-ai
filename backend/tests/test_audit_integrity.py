"""Direct PostgreSQL DB-level tests for OPS-011B execution_audit_logs approval integrity."""

from datetime import UTC, datetime
import uuid

import pytest
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.auth import User, Workspace
from app.models.execution import (
    ExecutionAuditEventType,
    ExecutionAuditLog,
    ExecutionStatus,
    ToolExecution,
    ToolRiskLevel,
)
from app.models.request import Request, RequestCategory, RequestPriority, RequestStatus
from app.models.workflow import (
    RequestWorkflowRun,
    WorkflowRecommendationStatus,
    WorkflowRunStatus,
)


def _seed_workspace_request_and_two_approvals(db_session):
    ws1 = Workspace(id=uuid.uuid4(), name="Audit WS 1", slug=f"audit-ws-1-{uuid.uuid4().hex[:6]}")
    ws2 = Workspace(id=uuid.uuid4(), name="Audit WS 2", slug=f"audit-ws-2-{uuid.uuid4().hex[:6]}")
    user = User(
        id=uuid.uuid4(),
        email=f"auditor-{uuid.uuid4().hex[:6]}@example.com",
        display_name="Auditor",
        password_hash="hash",
        is_active=True,
    )
    db_session.add_all([ws1, ws2, user])
    db_session.flush()

    req1 = Request(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        created_by_user_id=user.id,
        title="Req 1",
        description="Req 1 desc",
        category=RequestCategory.ACCESS_REQUEST,
        priority=RequestPriority.HIGH,
        status=RequestStatus.SUBMITTED,
    )
    req2 = Request(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        created_by_user_id=user.id,
        title="Req 2 Same WS",
        description="Req 2 desc",
        category=RequestCategory.ACCESS_REQUEST,
        priority=RequestPriority.HIGH,
        status=RequestStatus.SUBMITTED,
    )
    req_ws2 = Request(
        id=uuid.uuid4(),
        workspace_id=ws2.id,
        created_by_user_id=user.id,
        title="Req WS 2",
        description="Req WS 2 desc",
        category=RequestCategory.ACCESS_REQUEST,
        priority=RequestPriority.HIGH,
        status=RequestStatus.SUBMITTED,
    )
    db_session.add_all([req1, req2, req_ws2])
    db_session.flush()

    wf1_a = RequestWorkflowRun(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        workflow_status=WorkflowRunStatus.COMPLETED,
        recommendation_status=WorkflowRecommendationStatus.RECOMMENDED,
        recommended_action="Provision access A",
        recommendation_rationale="Provision access",
        correlation_id=uuid.uuid4(),
    )
    wf1_b = RequestWorkflowRun(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        workflow_status=WorkflowRunStatus.COMPLETED,
        recommendation_status=WorkflowRecommendationStatus.RECOMMENDED,
        recommended_action="Send ops email B",
        recommendation_rationale="Send ops email",
        correlation_id=uuid.uuid4(),
    )
    wf2 = RequestWorkflowRun(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req2.id,
        workflow_status=WorkflowRunStatus.COMPLETED,
        recommendation_status=WorkflowRecommendationStatus.RECOMMENDED,
        recommended_action="Other req",
        recommendation_rationale="Other req",
        correlation_id=uuid.uuid4(),
    )
    wf_ws2 = RequestWorkflowRun(
        id=uuid.uuid4(),
        workspace_id=ws2.id,
        request_id=req_ws2.id,
        workflow_status=WorkflowRunStatus.COMPLETED,
        recommendation_status=WorkflowRecommendationStatus.RECOMMENDED,
        recommended_action="Other ws",
        recommendation_rationale="Other ws",
        correlation_id=uuid.uuid4(),
    )
    db_session.add_all([wf1_a, wf1_b, wf2, wf_ws2])
    db_session.flush()

    now = datetime.now(UTC)
    app1_a = ApprovalRequest(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        workflow_run_id=wf1_a.id,
        status=ApprovalStatus.APPROVED,
        bound_tool_name="provision_test_access",
        created_by_user_id=user.id,
        decided_by_user_id=user.id,
        decided_by="Auditor",
        decided_at=now,
        identity_verified=True,
    )
    app1_b = ApprovalRequest(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        workflow_run_id=wf1_b.id,
        status=ApprovalStatus.APPROVED,
        bound_tool_name="send_ops_email",
        created_by_user_id=user.id,
        decided_by_user_id=user.id,
        decided_by="Auditor",
        decided_at=now,
        identity_verified=True,
    )
    app2 = ApprovalRequest(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req2.id,
        workflow_run_id=wf2.id,
        status=ApprovalStatus.APPROVED,
        bound_tool_name="provision_test_access",
        created_by_user_id=user.id,
        decided_by_user_id=user.id,
        decided_by="Auditor",
        decided_at=now,
        identity_verified=True,
    )
    app_ws2 = ApprovalRequest(
        id=uuid.uuid4(),
        workspace_id=ws2.id,
        request_id=req_ws2.id,
        workflow_run_id=wf_ws2.id,
        status=ApprovalStatus.APPROVED,
        bound_tool_name="provision_test_access",
        created_by_user_id=user.id,
        decided_by_user_id=user.id,
        decided_by="Auditor",
        decided_at=now,
        identity_verified=True,
    )
    db_session.add_all([app1_a, app1_b, app2, app_ws2])
    db_session.commit()
    return ws1, ws2, req1, req2, req_ws2, wf1_a, wf1_b, app1_a, app1_b, app2, app_ws2


def test_execution_audit_log_approval_integrity_and_immutability(db_session):
    """Verify DB enforces exact null-safe approval_id equality and preserves append-only immutability."""
    ws1, _ws2, req1, _req2, _req_ws2, wf1_a, wf1_b, app1_a, app1_b, app2, app_ws2 = (
        _seed_workspace_request_and_two_approvals(db_session)
    )
    now = datetime.now(UTC)

    ro_exec = ToolExecution(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        approval_id=None,
        workflow_run_id=None,
        tool_name="check_user_access",
        tool_version="1.0.0",
        tool_risk=ToolRiskLevel.READ_ONLY,
        status=ExecutionStatus.SUCCEEDED,
        idempotency_key="ro-audit-1",
        request_fingerprint="a" * 64,
        correlation_id=uuid.uuid4(),
        completed_at=now,
        identity_verified=True,
    )
    sim_exec = ToolExecution(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        approval_id=app1_a.id,
        workflow_run_id=wf1_a.id,
        tool_name="provision_test_access",
        tool_version="1.0.0",
        tool_risk=ToolRiskLevel.SIMULATED_WRITE,
        status=ExecutionStatus.SUCCEEDED,
        idempotency_key="sim-audit-1",
        request_fingerprint="b" * 64,
        correlation_id=uuid.uuid4(),
        completed_at=now,
        identity_verified=True,
    )
    ext_exec = ToolExecution(
        id=uuid.uuid4(),
        workspace_id=ws1.id,
        request_id=req1.id,
        approval_id=app1_b.id,
        workflow_run_id=wf1_b.id,
        tool_name="send_ops_email",
        tool_version="1.0.0",
        tool_risk=ToolRiskLevel.EXTERNAL_WRITE,
        status=ExecutionStatus.SUCCEEDED,
        idempotency_key="ext-audit-1",
        request_fingerprint="c" * 64,
        correlation_id=uuid.uuid4(),
        completed_at=now,
        identity_verified=True,
    )
    db_session.add_all([ro_exec, sim_exec, ext_exec])
    db_session.commit()

    # 1. Valid read-only (NULL == NULL), simulated-write, and external-write audit rows
    valid_ro = ExecutionAuditLog(
        workspace_id=ws1.id,
        execution_id=ro_exec.id,
        request_id=req1.id,
        approval_id=None,
        event_type=ExecutionAuditEventType.STARTED,
        to_status=ExecutionStatus.RUNNING,
        identity_verified=True,
    )
    valid_sim = ExecutionAuditLog(
        workspace_id=ws1.id,
        execution_id=sim_exec.id,
        request_id=req1.id,
        approval_id=app1_a.id,
        event_type=ExecutionAuditEventType.SUCCEEDED,
        to_status=ExecutionStatus.SUCCEEDED,
        identity_verified=True,
    )
    valid_ext = ExecutionAuditLog(
        workspace_id=ws1.id,
        execution_id=ext_exec.id,
        request_id=req1.id,
        approval_id=app1_b.id,
        event_type=ExecutionAuditEventType.SUCCEEDED,
        to_status=ExecutionStatus.SUCCEEDED,
        identity_verified=True,
    )
    db_session.add_all([valid_ro, valid_sim, valid_ext])
    db_session.commit()

    # 2. Different approval within the SAME request must fail at DB level
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws1.id,
                execution_id=sim_exec.id,
                request_id=req1.id,
                approval_id=app1_b.id,
                event_type=ExecutionAuditEventType.FAILED,
                to_status=ExecutionStatus.FAILED,
                identity_verified=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 3. Approval from another request must fail at DB level
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws1.id,
                execution_id=sim_exec.id,
                request_id=req1.id,
                approval_id=app2.id,
                event_type=ExecutionAuditEventType.FAILED,
                to_status=ExecutionStatus.FAILED,
                identity_verified=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 4. Approval from another workspace must fail at DB level
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws1.id,
                execution_id=sim_exec.id,
                request_id=req1.id,
                approval_id=app_ws2.id,
                event_type=ExecutionAuditEventType.FAILED,
                to_status=ExecutionStatus.FAILED,
                identity_verified=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 5. Incorrect NULL approval on write execution must fail at DB level
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws1.id,
                execution_id=ext_exec.id,
                request_id=req1.id,
                approval_id=None,
                event_type=ExecutionAuditEventType.FAILED,
                to_status=ExecutionStatus.FAILED,
                identity_verified=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 6. Read-only execution cannot attach a non-null approval
    with pytest.raises(IntegrityError):
        db_session.add(
            ExecutionAuditLog(
                workspace_id=ws1.id,
                execution_id=ro_exec.id,
                request_id=req1.id,
                approval_id=app1_a.id,
                event_type=ExecutionAuditEventType.SUCCEEDED,
                to_status=ExecutionStatus.SUCCEEDED,
                identity_verified=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 7. Parent execution approval_id drift must fail at DB level
    with pytest.raises(IntegrityError):
        sim_exec.approval_id = app1_b.id
        db_session.flush()
    db_session.rollback()

    # 8. Existing append-only immutability trigger on execution_audit_logs remains intact
    with pytest.raises(ProgrammingError, match="append-only"):
        valid_sim.message = "tampered"
        db_session.flush()
    db_session.rollback()
