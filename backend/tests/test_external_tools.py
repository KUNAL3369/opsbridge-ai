"""OPS-010C: Controlled EXTERNAL_WRITE tool, exact approval binding, allowlists, and ambiguous outcome tests."""

from concurrent.futures import ThreadPoolExecutor
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.auth.dependencies import ActorContext
from app.auth.service import create_user, create_workspace_for_user
from app.core.config import get_settings
from app.db.session import get_db
from app.execution.schemas import ExecutionCreateRequest
from app.execution.service import execute_tool_for_request
from app.main import app as fastapi_app
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.auth import User, Workspace, WorkspaceMembership, WorkspaceRole
from app.models.execution import ExecutionAuditLog, ExecutionStatus, ToolExecution
from app.models.notifications import NotificationDeliveryStatus
from app.models.request import Request, RequestCategory, RequestPriority
from app.notifications.interfaces import EmailDeliveryResult, EmailPayload
from tests.conftest import create_authenticated_client_for_workspace
from tests.test_approvals import _create_request, _create_workflow_run


def _seed_verified_workflow_for_user(
    db_session: Session,
    *,
    workspace_id: uuid.UUID,
    created_by_user_id: uuid.UUID | None,
) -> tuple[str, str]:
    req = _create_request(
        db_session,
        workspace_id=workspace_id,
    )
    req.created_by_user_id = created_by_user_id
    db_session.commit()
    run = _create_workflow_run(
        db_session,
        request_id=req.id,
        workspace_id=workspace_id,
    )
    return str(req.id), str(run.id)


def _enable_external_email(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    allowed_domains: list[str] | None = None,
    allowed_recipients: list[str] | None = None,
    daily_limit: int = 25,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "tools_external_email_enabled", True)
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "email_from_address", "ops-sender@example.com")
    monkeypatch.setattr(settings, "email_api_key", "re_test_external_key_999")
    res = client.patch(
        "/api/workspaces/current/integrations",
        json={
            "external_email_enabled": True,
            "allowed_email_domains": allowed_domains or [],
            "allowed_email_recipients": allowed_recipients or [],
            "daily_email_limit": daily_limit,
        },
    )
    assert res.status_code == 200, res.text


def test_external_write_disabled_by_default_and_rbac_enforced(
    db_session: Session,
) -> None:
    """send_ops_email is disabled by default and restricted to Admin/Owner roles."""
    owner = create_user(
        db_session,
        email="ext-owner@example.com",
        display_name="Ext Owner",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    member = create_user(
        db_session,
        email="ext-member@example.com",
        display_name="Ext Member",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws_sum = create_workspace_for_user(
        db_session, user=owner, name="Ext WS", slug="ext-ws-default"
    )
    db_session.add(
        WorkspaceMembership(
            workspace_id=ws_sum.workspace_id,
            user_id=member.id,
            role=WorkspaceRole.MEMBER,
            is_default=True,
        )
    )
    db_session.commit()
    workspace = db_session.get(Workspace, ws_sum.workspace_id)
    assert workspace is not None

    req = Request(
        workspace_id=workspace.id,
        title="Send alert",
        description="Needs approval",
        category=RequestCategory.ACCESS_REQUEST,
        priority=RequestPriority.MEDIUM,
        created_by_user_id=owner.id,
    )
    db_session.add(req)
    db_session.commit()

    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with create_authenticated_client_for_workspace(
            db_session,
            email=owner.email,
            display_name=owner.display_name,
            workspace=workspace,
            role=WorkspaceRole.OWNER,
        ) as owner_client:
            disabled_res = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "ext-disabled-1"},
                json={
                    "tool_name": "send_ops_email",
                    "arguments": {
                        "to_email": "oncall@example.com",
                        "subject": "Alert",
                        "body_text": "Service check",
                    },
                },
            )
            assert disabled_res.status_code == 409
            assert disabled_res.json()["error_code"] == "tool_disabled"

        with create_authenticated_client_for_workspace(
            db_session,
            email=member.email,
            display_name=member.display_name,
            workspace=workspace,
            role=WorkspaceRole.MEMBER,
        ) as member_client:
            forbidden_res = member_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "ext-member-1"},
                json={
                    "tool_name": "send_ops_email",
                    "arguments": {
                        "to_email": "oncall@example.com",
                        "subject": "Alert",
                        "body_text": "Service check",
                    },
                },
            )
            assert forbidden_res.status_code == 403
    finally:
        fastapi_app.dependency_overrides.clear()


def test_exact_approval_binding_allowlist_quota_and_legacy_rejection(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject modified recipient/message/tool/unbound approvals, enforce allowlists/quotas, and reject unverified creators."""
    owner = create_user(
        db_session,
        email="bind-owner@example.com",
        display_name="Bind Owner",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    requester = create_user(
        db_session,
        email="bind-req@example.com",
        display_name="Bind Req",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws_sum = create_workspace_for_user(
        db_session, user=owner, name="Bind WS", slug="bind-ws"
    )
    db_session.add(
        WorkspaceMembership(
            workspace_id=ws_sum.workspace_id,
            user_id=requester.id,
            role=WorkspaceRole.ADMIN,
            is_default=True,
        )
    )
    db_session.commit()
    workspace = db_session.get(Workspace, ws_sum.workspace_id)
    assert workspace is not None

    provider_calls: list[EmailPayload] = []

    class FakeEmailProvider:
        provider_name = "resend"

        def is_configured(self) -> bool:
            return True

        def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
            provider_calls.append(payload)
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider="resend",
                recipient_masked="masked@example.com",
                provider_message_id=f"re_{len(provider_calls)}",
            )

    monkeypatch.setattr(
        "app.execution.tools.get_email_provider",
        lambda _s: FakeEmailProvider(),
    )

    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with (
            create_authenticated_client_for_workspace(
                db_session,
                email=owner.email,
                display_name=owner.display_name,
                workspace=workspace,
                role=WorkspaceRole.OWNER,
            ) as owner_client,
            create_authenticated_client_for_workspace(
                db_session,
                email=requester.email,
                display_name=requester.display_name,
                workspace=workspace,
                role=WorkspaceRole.ADMIN,
            ) as admin_requester_client,
        ):
            _enable_external_email(
                owner_client,
                monkeypatch,
                allowed_recipients=["oncall@example.com"],
                daily_limit=1,
            )

            # Prepare workflow run owned by requester (unbound approval cannot execute external_write)
            req_id, wf_id = _seed_verified_workflow_for_user(
                db_session,
                workspace_id=workspace.id,
                created_by_user_id=requester.id,
            )
            unbound_create = admin_requester_client.post(
                f"/api/requests/{req_id}/approvals",
                json={"workflow_run_id": wf_id},
            )
            assert unbound_create.status_code == 201
            _unbound_approval = unbound_create.json()["id"]
            assert (
                owner_client.post(
                    f"/api/approvals/{_unbound_approval}/approve",
                    json={"comment": "Unbound simulated approval"},
                ).status_code
                == 200
            )
            unbound_attempt = owner_client.post(
                f"/api/requests/{req_id}/executions",
                headers={"Idempotency-Key": "bind-unbound-1"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": _unbound_approval,
                    "arguments": {
                        "to_email": "oncall@example.com",
                        "subject": "Maintenance",
                        "body_text": "Window starts 02:00 UTC.",
                        "template_key": "maintenance_window",
                    },
                },
            )
            assert unbound_attempt.status_code == 409
            assert unbound_attempt.json()["error_code"] == "approval_binding_mismatch"
            assert provider_calls == []

            req3_id, wf3_id = _seed_verified_workflow_for_user(
                db_session,
                workspace_id=workspace.id,
                created_by_user_id=requester.id,
            )

            bound_args = {
                "to_email": "oncall@example.com",
                "subject": "Incident Update",
                "body_text": "Database failover completed safely.",
                "template_key": "incident_notice",
            }
            bound_create = admin_requester_client.post(
                f"/api/requests/{req3_id}/approvals",
                json={
                    "workflow_run_id": wf3_id,
                    "proposed_tool_name": "send_ops_email",
                    "proposed_arguments": bound_args,
                },
            )
            assert bound_create.status_code == 201, bound_create.text
            bound_approval_id = bound_create.json()["id"]
            assert bound_create.json()["bound_tool_name"] == "send_ops_email"

            # Self-approval stays blocked
            self_approve = admin_requester_client.post(
                f"/api/approvals/{bound_approval_id}/approve",
                json={"comment": "self"},
            )
            assert self_approve.status_code == 403

            ok_approve = owner_client.post(
                f"/api/approvals/{bound_approval_id}/approve",
                json={"comment": "Verified exact recipient and message."},
            )
            assert ok_approve.status_code == 200

            # 1) Disallowed recipient fails 403 before reaching provider
            disallowed_rec = owner_client.post(
                f"/api/requests/{req3_id}/executions",
                headers={"Idempotency-Key": "bind-disallow-rec"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": bound_approval_id,
                    "arguments": {**bound_args, "to_email": "attacker@evil.com"},
                },
            )
            assert disallowed_rec.status_code == 403
            assert disallowed_rec.json()["error_code"] == "recipient_not_allowlisted"

            # 2) Modified message content fails 409 approval_binding_mismatch
            tampered_body = owner_client.post(
                f"/api/requests/{req3_id}/executions",
                headers={"Idempotency-Key": "bind-tamper-body"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": bound_approval_id,
                    "arguments": {**bound_args, "body_text": "Tampered unauthorized text."},
                },
            )
            assert tampered_body.status_code == 409
            assert tampered_body.json()["error_code"] == "approval_binding_mismatch"
            assert provider_calls == []

            # 3) Exact approved arguments execute cleanly once + idempotent replay
            ok_exec = owner_client.post(
                f"/api/requests/{req3_id}/executions",
                headers={"Idempotency-Key": "bind-exact-ok-1"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": bound_approval_id,
                    "arguments": bound_args,
                },
            )
            assert ok_exec.status_code == 201, ok_exec.text
            assert ok_exec.json()["status"] == "succeeded"
            assert ok_exec.json()["output_payload"]["delivery_status"] == "accepted_by_provider"
            assert len(provider_calls) == 1

            replay = owner_client.post(
                f"/api/requests/{req3_id}/executions",
                headers={"Idempotency-Key": "bind-exact-ok-1"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": bound_approval_id,
                    "arguments": bound_args,
                },
            )
            assert replay.status_code == 200
            assert len(provider_calls) == 1

            # 4) Daily quota (limit=1) blocks a second email execution in same 24h
            req4_id, wf4_id = _seed_verified_workflow_for_user(
                db_session,
                workspace_id=workspace.id,
                created_by_user_id=requester.id,
            )
            bound4 = admin_requester_client.post(
                f"/api/requests/{req4_id}/approvals",
                json={
                    "workflow_run_id": wf4_id,
                    "proposed_tool_name": "send_ops_email",
                    "proposed_arguments": bound_args,
                },
            )
            assert bound4.status_code == 201
            owner_client.post(
                f"/api/approvals/{bound4.json()['id']}/approve",
                json={"comment": "ok"},
            )
            quota_blocked = owner_client.post(
                f"/api/requests/{req4_id}/executions",
                headers={"Idempotency-Key": "bind-quota-2"},
                json={
                    "tool_name": "send_ops_email",
                    "approval_id": bound4.json()["id"],
                    "arguments": bound_args,
                },
            )
            assert quota_blocked.status_code == 429
            assert quota_blocked.json()["error_code"] == "external_quota_exceeded"
            assert len(provider_calls) == 1

            # 5) Legacy request without created_by_user_id cannot create external-write approval
            legacy_req_id, legacy_wf_id = _seed_verified_workflow_for_user(
                db_session,
                workspace_id=workspace.id,
                created_by_user_id=None,
            )
            legacy_denied = admin_requester_client.post(
                f"/api/requests/{legacy_req_id}/approvals",
                json={
                    "workflow_run_id": legacy_wf_id,
                    "proposed_tool_name": "send_ops_email",
                    "proposed_arguments": bound_args,
                },
            )
            assert legacy_denied.status_code == 422
    finally:
        fastapi_app.dependency_overrides.clear()


def test_ambiguous_timeout_records_unknown_outcome_and_blocks_concurrent_duplicate(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timeout after dispatch records unknown_outcome and concurrent calls cannot double-send."""
    owner = create_user(
        db_session,
        email="ambig-owner@example.com",
        display_name="Ambig Owner",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    admin_req = create_user(
        db_session,
        email="ambig-admin@example.com",
        display_name="Ambig Admin",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws_sum = create_workspace_for_user(
        db_session, user=owner, name="Ambig WS", slug="ambig-ws"
    )
    db_session.add(
        WorkspaceMembership(
            workspace_id=ws_sum.workspace_id,
            user_id=admin_req.id,
            role=WorkspaceRole.ADMIN,
            is_default=True,
        )
    )
    db_session.commit()
    workspace = db_session.get(Workspace, ws_sum.workspace_id)
    assert workspace is not None

    send_count = 0

    class TimeoutProvider:
        provider_name = "smtp"

        def is_configured(self) -> bool:
            return True

        def send_email(self, _payload: EmailPayload) -> EmailDeliveryResult:
            nonlocal send_count
            send_count += 1
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.UNKNOWN_OUTCOME,
                provider="smtp",
                recipient_masked="o***@example.com",
                failure_category="smtp_timeout_ambiguous",
            )

    monkeypatch.setattr(
        "app.execution.tools.get_email_provider",
        lambda _s: TimeoutProvider(),
    )

    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with (
            create_authenticated_client_for_workspace(
                db_session,
                email=owner.email,
                display_name=owner.display_name,
                workspace=workspace,
                role=WorkspaceRole.OWNER,
            ) as owner_client,
            create_authenticated_client_for_workspace(
                db_session,
                email=admin_req.email,
                display_name=admin_req.display_name,
                workspace=workspace,
                role=WorkspaceRole.ADMIN,
            ) as admin_client,
        ):
            _enable_external_email(
                owner_client,
                monkeypatch,
                allowed_domains=["example.com"],
            )
            req_id, wf_id = _seed_verified_workflow_for_user(
                db_session,
                workspace_id=workspace.id,
                created_by_user_id=admin_req.id,
            )
            args = {
                "to_email": "oncall@example.com",
                "subject": "Timeout Check",
                "body_text": "Verify unknown outcome reconciliation.",
                "template_key": "custom_plain",
            }
            created_app = admin_client.post(
                f"/api/requests/{req_id}/approvals",
                json={
                    "workflow_run_id": wf_id,
                    "proposed_tool_name": "send_ops_email",
                    "proposed_arguments": args,
                },
            )
            assert created_app.status_code == 201
            app_id = uuid.UUID(created_app.json()["id"])
            assert (
                owner_client.post(
                    f"/api/approvals/{app_id}/approve",
                    json={"comment": "Proceed"},
                ).status_code
                == 200
            )
    finally:
        fastapi_app.dependency_overrides.clear()

    # Concurrent execution calls against same approval MUST send at most once
    settings = get_settings()
    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    actor = ActorContext(
        user_id=owner.id,
        email=owner.email,
        display_name=owner.display_name,
        workspace_id=workspace.id,
        workspace_slug=workspace.slug,
        workspace_name=workspace.name,
        role=WorkspaceRole.OWNER,
        is_default=True,
    )

    def run_worker(idem_key: str) -> str:
        with SessionFactory() as local_db:
            try:
                detail, _ = execute_tool_for_request(
                    local_db,
                    workspace_id=workspace.id,
                    request_id=uuid.UUID(req_id),
                    idempotency_key=idem_key,
                    payload=ExecutionCreateRequest(
                        tool_name="send_ops_email",
                        approval_id=app_id,
                        arguments=args,
                    ),
                    settings=settings,
                    actor=actor,
                )
                return detail.status.value
            except Exception as exc:
                return getattr(exc, "error_code", type(exc).__name__)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run_worker, ["ambig-race-1", "ambig-race-2"]))

    assert send_count == 1
    assert sorted(outcomes) == ["approval_consumed", "unknown_outcome"]

    db_session.expire_all()
    persisted_exec = db_session.scalars(
        select(ToolExecution).where(ToolExecution.approval_id == app_id)
    ).first()
    assert persisted_exec is not None
    assert persisted_exec.status == ExecutionStatus.UNKNOWN_OUTCOME
    assert persisted_exec.error_code == "smtp_timeout_ambiguous"

    audit_rows = db_session.scalars(
        select(ExecutionAuditLog).where(
            ExecutionAuditLog.execution_id == persisted_exec.id
        )
    ).all()
    assert [row.event_type.value for row in audit_rows] == ["started", "unknown_outcome"]
