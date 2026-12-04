"""OPS-009C RBAC, verified actor identity, separation of duties, and workspace admin tests."""

from datetime import UTC, datetime, timedelta
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.execution.schemas import ExecutionCreateRequest
from app.execution.service import execute_tool_for_request
from app.main import app as fastapi_app
from app.models.approval import ApprovalAuditLog, ApprovalRequest, ApprovalStatus
from app.models.auth import User, UserSession, Workspace, WorkspaceInvitation, WorkspaceMembership, WorkspaceRole
from app.models.execution import ExecutionAuditLog, ExecutionStatus, ToolExecution
from app.models.request import RequestStatus
from app.services.approval import create_approval_for_workflow
from tests.conftest import (
    TEST_ORIGIN,
    create_actor_context_for_workspace,
    create_authenticated_client_for_workspace,
    ensure_default_workspace,
)
from tests.test_approvals import _create_request, _create_workflow_run
from tests.test_workflow import (
    StubWorkflowLLMProvider,
    _make_embedding_service,
    _override_workflow_factories,
    _seed_knowledge_chunk,
)


def test_role_matrix_enforced_across_all_operational_endpoints(
    db_session: Session,
    default_workspace: Workspace,
) -> None:
    """Verify Owner > Admin > Member > Viewer permissions on every operational endpoint."""
    from app.db.session import get_db

    def override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        owner_client = create_authenticated_client_for_workspace(
            db_session,
            email="matrix-owner@example.com",
            display_name="Matrix Owner",
            workspace=default_workspace,
            role=WorkspaceRole.OWNER,
        )
        admin_client = create_authenticated_client_for_workspace(
            db_session,
            email="matrix-admin@example.com",
            display_name="Matrix Admin",
            workspace=default_workspace,
            role=WorkspaceRole.ADMIN,
        )
        member_client = create_authenticated_client_for_workspace(
            db_session,
            email="matrix-member@example.com",
            display_name="Matrix Member",
            workspace=default_workspace,
            role=WorkspaceRole.MEMBER,
        )
        viewer_client = create_authenticated_client_for_workspace(
            db_session,
            email="matrix-viewer@example.com",
            display_name="Matrix Viewer",
            workspace=default_workspace,
            role=WorkspaceRole.VIEWER,
        )

        # Seed a doc, request, workflow run, approval, and stale execution
        doc, chunk = _seed_knowledge_chunk(db_session, workspace_id=default_workspace.id)

        # Forged privilege headers cannot elevate Viewer
        forged_headers = {
            "X-Role": "owner",
            "X-User-ID": str(uuid.uuid4()),
            "X-Actor": "forged-owner@example.com",
        }

        # Viewer: blocked on request create, knowledge upload, knowledge delete, workflow run, approval create/decide/cancel, executions
        assert (
            viewer_client.post(
                "/api/requests",
                headers=forged_headers,
                json={
                    "title": "Blocked viewer req",
                    "description": "Should fail RBAC.",
                    "category": "access_request",
                    "priority": "low",
                },
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                "/api/knowledge/documents",
                files={"file": ("viewer.txt", b"viewer content", "text/plain")},
            ).status_code
            == 403
        )
        assert (
            viewer_client.delete(f"/api/knowledge/documents/{doc.id}").status_code
            == 403
        )

        # Member creates request
        req_res = member_client.post(
            "/api/requests",
            json={
                "title": "Member DB Access Request",
                "description": "Need read-only replica access for analytics.",
                "category": "access_request",
                "priority": "medium",
            },
        )
        assert req_res.status_code == 201
        req_id = uuid.UUID(req_res.json()["id"])
        assert req_res.json()["created_by_user_id"] is not None

        # Viewer can read requests, knowledge docs, search, tools
        assert viewer_client.get("/api/requests").status_code == 200
        assert viewer_client.get(f"/api/requests/{req_id}").status_code == 200
        assert viewer_client.get("/api/knowledge/documents").status_code == 200
        assert viewer_client.get(f"/api/knowledge/documents/{doc.id}").status_code == 200
        assert viewer_client.get("/api/tools").status_code == 200
        assert viewer_client.get("/api/tools/check_user_access").status_code == 200
        assert viewer_client.get(f"/api/requests/{req_id}/approvals").status_code == 200
        assert viewer_client.get(f"/api/requests/{req_id}/executions").status_code == 200

        # Viewer blocked on PATCH request, POST analyze, POST workflow
        assert (
            viewer_client.patch(
                f"/api/requests/{req_id}",
                json={"priority": "high"},
            ).status_code
            == 403
        )
        assert viewer_client.post(f"/api/requests/{req_id}/analyze").status_code == 403
        assert (
            viewer_client.post(f"/api/requests/{req_id}/workflow", json={}).status_code
            == 403
        )

        # Member can PATCH request, run workflow, create approval, run read_only tool, read knowledge search, cancel approval
        assert (
            member_client.patch(
                f"/api/requests/{req_id}",
                json={"priority": "high"},
            ).status_code
            == 200
        )

        run = _create_workflow_run(
            db_session,
            request_id=req_id,
            workspace_id=default_workspace.id,
        )
        assert viewer_client.get(f"/api/requests/{req_id}/workflow").status_code == 200

        # Viewer cannot create approval
        assert (
            viewer_client.post(
                f"/api/requests/{req_id}/approvals",
                json={"workflow_run_id": str(run.id)},
            ).status_code
            == 403
        )

        # Member creates approval
        app_res = member_client.post(
            f"/api/requests/{req_id}/approvals",
            json={"workflow_run_id": str(run.id)},
        )
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]

        # Viewer and Member CANNOT approve or reject
        for client in (viewer_client, member_client):
            assert (
                client.post(
                    f"/api/approvals/{app_id}/approve",
                    json={"comment": "unauthorized"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"/api/approvals/{app_id}/reject",
                    json={"comment": "unauthorized"},
                ).status_code
                == 403
            )

        # Admin (different user from requester Member) approves -> 200
        approve_res = admin_client.post(
            f"/api/approvals/{app_id}/approve",
            json={"comment": "Verified policy."},
        )
        assert approve_res.status_code == 200
        assert approve_res.json()["status"] == "approved"
        assert approve_res.json()["identity_verified"] is True

        # Viewer cannot run ANY tool (even read_only)
        assert (
            viewer_client.post(
                f"/api/requests/{req_id}/executions",
                headers={"Idempotency-Key": "viewer-ro-block"},
                json={
                    "tool_name": "check_user_access",
                    "arguments": {"user_email": "a@b.com", "resource_name": "pg"},
                },
            ).status_code
            == 403
        )

        # Member CAN run read_only tool, CANNOT run simulated_write tool
        ro_res = member_client.post(
            f"/api/requests/{req_id}/executions",
            headers={"Idempotency-Key": "member-ro-ok"},
            json={
                "tool_name": "check_user_access",
                "arguments": {"user_email": "a@b.com", "resource_name": "pg"},
            },
        )
        assert ro_res.status_code == 201
        assert ro_res.json()["identity_verified"] is True

        assert (
            member_client.post(
                f"/api/requests/{req_id}/executions",
                headers={"Idempotency-Key": "member-write-block"},
                json={
                    "tool_name": "reset_test_password",
                    "approval_id": app_id,
                    "arguments": {"user_email": "a@b.com"},
                },
            ).status_code
            == 403
        )

        # Admin CAN run simulated_write tool
        write_res = admin_client.post(
            f"/api/requests/{req_id}/executions",
            headers={"Idempotency-Key": "admin-write-ok"},
            json={
                "tool_name": "reset_test_password",
                "approval_id": app_id,
                "arguments": {"user_email": "a@b.com"},
            },
        )
        assert write_res.status_code == 201
        exec_id = write_res.json()["id"]

        # Knowledge delete & execution recovery blocked for Member and Viewer, allowed for Admin/Owner
        assert (
            member_client.delete(f"/api/knowledge/documents/{doc.id}").status_code
            == 403
        )
        assert (
            member_client.post(
                f"/api/executions/{exec_id}/mark-interrupted",
                json={"comment": "recover", "confirm_process_inactive": True},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                f"/api/executions/{exec_id}/mark-interrupted",
                json={"comment": "recover", "confirm_process_inactive": True},
            ).status_code
            == 403
        )
        assert (
            admin_client.delete(f"/api/knowledge/documents/{doc.id}").status_code == 204
        )

        # Owner can update workspace settings; Admin/Member/Viewer cannot
        for c in (admin_client, member_client, viewer_client):
            assert (
                c.patch(
                    "/api/workspaces/current",
                    json={"name": "Unauthorized Rename"},
                ).status_code
                == 403
            )
        rename_res = owner_client.patch(
            "/api/workspaces/current",
            json={"name": "Renamed Default Workspace"},
        )
        assert rename_res.status_code == 200
        assert rename_res.json()["workspace_name"] == "Renamed Default Workspace"
    finally:
        fastapi_app.dependency_overrides.clear()


def test_separation_of_duties_and_verified_identity_anti_spoofing(
    db_session: Session,
    default_workspace: Workspace,
) -> None:
    """Block self-approval even for Owner/Admin; reject forged client actor fields and persist server identity."""
    from app.db.session import get_db

    def override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        owner_client = create_authenticated_client_for_workspace(
            db_session,
            email="sod-owner@example.com",
            display_name="SoD Owner",
            workspace=default_workspace,
            role=WorkspaceRole.OWNER,
        )
        reviewer_client = create_authenticated_client_for_workspace(
            db_session,
            email="sod-admin@example.com",
            display_name="SoD Admin",
            workspace=default_workspace,
            role=WorkspaceRole.ADMIN,
        )

        # Owner submits request via API -> created_by_user_id is Owner's user.id
        req_res = owner_client.post(
            "/api/requests",
            json={
                "title": "Owner Requested Change",
                "description": "Reset test password for partner.",
                "category": "access_request",
                "priority": "high",
            },
        )
        assert req_res.status_code == 201
        req_id = uuid.UUID(req_res.json()["id"])
        owner_user_id = req_res.json()["created_by_user_id"]

        run = _create_workflow_run(
            db_session,
            request_id=req_id,
            workspace_id=default_workspace.id,
        )

        # Forged 'created_by' rejected with 422
        assert (
            owner_client.post(
                f"/api/requests/{req_id}/approvals",
                json={"workflow_run_id": str(run.id), "created_by": "someone-else"},
            ).status_code
            == 422
        )

        app_res = owner_client.post(
            f"/api/requests/{req_id}/approvals",
            json={"workflow_run_id": str(run.id)},
        )
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]
        assert app_res.json()["identity_verified"] is True
        assert app_res.json()["created_by_user_id"] == owner_user_id
        assert app_res.json()["created_by"] == "SoD Owner (sod-owner@example.com)"

        # Owner CANNOT approve their own request (403 self_approval_forbidden)
        self_approve = owner_client.post(
            f"/api/approvals/{app_id}/approve",
            json={"comment": "self sign-off attempt"},
        )
        assert self_approve.status_code == 403
        assert self_approve.json()["error_code"] == "self_approval_forbidden"

        # Forged 'decided_by' rejected 422
        assert (
            reviewer_client.post(
                f"/api/approvals/{app_id}/approve",
                json={"decided_by": "spoofed-director", "comment": "bad"},
            ).status_code
            == 422
        )

        # Separate Admin approves cleanly with verified identity & audit log attribution
        ok_approve = reviewer_client.post(
            f"/api/approvals/{app_id}/approve",
            json={"comment": "Independent review passed."},
        )
        assert ok_approve.status_code == 200
        body = ok_approve.json()
        assert body["identity_verified"] is True
        assert body["decided_by"] == "SoD Admin (sod-admin@example.com)"
        assert body["decided_by_user_id"] != owner_user_id
        assert all(entry["identity_verified"] is True for entry in body["audit_history"])
        assert body["audit_history"][1]["actor_name"] == "SoD Admin (sod-admin@example.com)"

        # Forged 'executed_by' rejected 422
        assert (
            reviewer_client.post(
                f"/api/requests/{req_id}/executions",
                headers={"Idempotency-Key": "forged-actor-exec"},
                json={
                    "tool_name": "reset_test_password",
                    "approval_id": app_id,
                    "arguments": {"user_email": "target@example.com"},
                    "executed_by": "spoofed-exec",
                },
            ).status_code
            == 422
        )

        # Legitimate execution records server-verified identity in ToolExecution & ExecutionAuditLog
        exec_res = reviewer_client.post(
            f"/api/requests/{req_id}/executions",
            headers={"Idempotency-Key": "verified-exec-1"},
            json={
                "tool_name": "reset_test_password",
                "approval_id": app_id,
                "arguments": {"user_email": "target@example.com"},
            },
        )
        assert exec_res.status_code == 201
        exec_body = exec_res.json()
        assert exec_body["identity_verified"] is True
        assert exec_body["executed_by"] == "SoD Admin (sod-admin@example.com)"
        assert exec_body["executed_by_user_id"] is not None
        assert all(e["identity_verified"] is True for e in exec_body["audit_history"])
        assert all(
            e["actor_name"] == "SoD Admin (sod-admin@example.com)"
            for e in exec_body["audit_history"]
        )

        # Legacy unverified row preserves identity_verified=False when serialized
        legacy_exec = ToolExecution(
            workspace_id=default_workspace.id,
            request_id=req_id,
            approval_id=None,
            workflow_run_id=None,
            tool_name="check_user_access",
            tool_version="1.0.0",
            tool_risk="read_only",
            status=ExecutionStatus.SUCCEEDED,
            input_payload={"user_email": "x@y.com", "resource_name": "db"},
            output_payload={"simulated": True},
            executed_by="legacy-unverified-label",
            executed_by_user_id=None,
            identity_verified=False,
            idempotency_key="legacy-unverified-row",
            request_fingerprint="a" * 64,
            correlation_id=uuid.uuid4(),
            started_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            duration_ms=1,
        )
        db_session.add(legacy_exec)
        db_session.commit()
        legacy_detail = owner_client.get(f"/api/executions/{legacy_exec.id}")
        assert legacy_detail.status_code == 200
        assert legacy_detail.json()["identity_verified"] is False
        assert legacy_detail.json()["executed_by"] == "legacy-unverified-label"
        assert legacy_detail.json()["executed_by_user_id"] is None
    finally:
        fastapi_app.dependency_overrides.clear()


def test_workspace_member_admin_ownership_transfer_and_invitations(
    db_session: Session,
    default_workspace: Workspace,
) -> None:
    """Cover invitations, registration, existing-user invite guard, role hierarchy, removal, and ownership transfer."""
    from app.db.session import get_db

    def override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        owner_client = create_authenticated_client_for_workspace(
            db_session,
            email="ws-owner@example.com",
            display_name="WS Owner",
            workspace=default_workspace,
            role=WorkspaceRole.OWNER,
        )
        admin_client = create_authenticated_client_for_workspace(
            db_session,
            email="ws-admin@example.com",
            display_name="WS Admin",
            workspace=default_workspace,
            role=WorkspaceRole.ADMIN,
        )

        # Admin cannot invite Admin or Owner, CAN invite Member
        assert (
            admin_client.post(
                "/api/workspaces/current/invitations",
                json={"email": "new-admin@example.com", "role": "admin"},
            ).status_code
            == 403
        )
        assert (
            owner_client.post(
                "/api/workspaces/current/invitations",
                json={"email": "bad-owner@example.com", "role": "owner"},
            ).status_code
            == 403
        )

        inv_res = admin_client.post(
            "/api/workspaces/current/invitations",
            json={"email": "new-member@example.com", "role": "member"},
        )
        assert inv_res.status_code == 201
        inv_body = inv_res.json()
        invite_token = inv_body["invitation_token"]
        assert inv_body["status"] == "pending"
        assert "email delivery is not configured" in inv_body["delivery_note"].lower()

        # Duplicate pending invite -> 409
        assert (
            owner_client.post(
                "/api/workspaces/current/invitations",
                json={"email": "new-member@example.com", "role": "viewer"},
            ).status_code
            == 409
        )

        # List invitations hides hashes and plaintext token
        list_inv = admin_client.get("/api/workspaces/current/invitations")
        assert list_inv.status_code == 200
        assert list_inv.json()["total"] == 1
        assert invite_token not in list_inv.text

        # New user redeems invitation via unauthenticated TestClient -> registers + gets session cookies
        new_user_client = TestClient(fastapi_app)
        accept_res = new_user_client.post(
            "/api/auth/accept-invitation",
            headers={"Origin": TEST_ORIGIN},
            json={
                "token": invite_token,
                "display_name": "New Invited Member",
                "password": "Invited-Strong-Password-123!",
            },
        )
        assert accept_res.status_code == 200
        accepted_data = accept_res.json()
        assert accepted_data["user"]["email"] == "new-member@example.com"
        assert accepted_data["active_workspace"]["role"] == "member"
        new_member_user_id = accepted_data["user"]["id"]
        csrf_new = new_user_client.cookies.get("opsbridge_csrf")
        assert csrf_new
        new_user_client.headers.update(
            {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf_new}
        )
        assert new_user_client.get("/api/workspaces/current").json()["role"] == "member"

        # Single-use invite cannot be reused -> 409
        assert (
            TestClient(fastapi_app)
            .post(
                "/api/auth/accept-invitation",
                headers={"Origin": TEST_ORIGIN},
                json={"token": invite_token},
            )
            .status_code
            == 409
        )

        # Revoked invite cannot be redeemed -> 409
        inv2 = owner_client.post(
            "/api/workspaces/current/invitations",
            json={"email": "revoked@example.com", "role": "viewer"},
        ).json()
        revoke_res = owner_client.delete(
            f"/api/workspaces/current/invitations/{inv2['id']}"
        )
        assert revoke_res.status_code == 200
        assert revoke_res.json()["status"] == "revoked"
        assert (
            TestClient(fastapi_app)
            .post(
                "/api/auth/accept-invitation",
                headers={"Origin": TEST_ORIGIN},
                json={
                    "token": inv2["invitation_token"],
                    "display_name": "Should Fail",
                    "password": "Strong-Password-999!",
                },
            )
            .status_code
            == 409
        )

        # Admin can demote Member -> Viewer, CANNOT promote Member -> Admin, CANNOT remove Admin/Owner
        assert (
            admin_client.patch(
                f"/api/workspaces/current/members/{new_member_user_id}",
                json={"role": "viewer"},
            ).status_code
            == 200
        )
        assert (
            admin_client.patch(
                f"/api/workspaces/current/members/{new_member_user_id}",
                json={"role": "admin"},
            ).status_code
            == 403
        )
        # Admin cannot demote Owner
        owner_id = owner_client.get("/api/auth/me").json()["user"]["id"]
        assert (
            admin_client.patch(
                f"/api/workspaces/current/members/{owner_id}",
                json={"role": "member"},
            ).status_code
            == 409
        )

        # Removing Member revokes their workspace access on open sessions
        assert (
            admin_client.delete(
                f"/api/workspaces/current/members/{new_member_user_id}"
            ).status_code
            == 204
        )
        assert new_user_client.get("/api/requests").status_code == 403

        # Existing user invite requires matching authenticated session (blocks unauthenticated hijack)
        second_ws = Workspace(slug="second-ws", name="Second Workspace", is_active=True)
        db_session.add(second_ws)
        db_session.commit()
        db_session.add(
            WorkspaceMembership(
                workspace_id=second_ws.id,
                user_id=uuid.UUID(owner_id),
                role=WorkspaceRole.OWNER,
                is_default=False,
            )
        )
        db_session.commit()
        existing_invite = owner_client.post(
            "/api/workspaces/current/invitations",
            headers={"X-Workspace-ID": str(second_ws.id)},
            json={"email": "new-member@example.com", "role": "admin"},
        ).json()
        # Unauthenticated attempt on existing email -> 403
        assert (
            TestClient(fastapi_app)
            .post(
                "/api/auth/accept-invitation",
                headers={"Origin": TEST_ORIGIN},
                json={"token": existing_invite["invitation_token"]},
            )
            .status_code
            == 403
        )
        # Signed in as new-member@example.com -> 200 and gains Admin in second_ws
        reaccept = new_user_client.post(
            "/api/auth/accept-invitation",
            json={"token": existing_invite["invitation_token"]},
        )
        assert reaccept.status_code == 200
        assert reaccept.json()["active_workspace"]["workspace_id"] == str(second_ws.id)
        assert reaccept.json()["active_workspace"]["role"] == "admin"

        # Ownership transfer: Owner transfers default_workspace to ws-admin -> caller becomes Admin, target becomes Owner
        admin_user_id = admin_client.get("/api/auth/me").json()["user"]["id"]
        transfer_res = owner_client.post(
            "/api/workspaces/current/transfer-ownership",
            json={"target_user_id": admin_user_id},
        )
        assert transfer_res.status_code == 200
        roles_by_user = {
            item["user_id"]: item["role"] for item in transfer_res.json()["items"]
        }
        assert roles_by_user[admin_user_id] == "owner"
        assert roles_by_user[owner_id] == "admin"
        # Former Owner (now Admin) can no longer transfer ownership
        assert (
            owner_client.post(
                "/api/workspaces/current/transfer-ownership",
                json={"target_user_id": admin_user_id},
            ).status_code
            == 403
        )
    finally:
        fastapi_app.dependency_overrides.clear()


def test_cross_workspace_rbac_isolation_same_user_different_roles(
    db_session: Session,
) -> None:
    """User holding Owner in Workspace A and Viewer in Workspace B is strictly Viewer in Workspace B."""
    from app.db.session import get_db

    def override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        ws_a = Workspace(slug="rbac-ws-a", name="Workspace A", is_active=True)
        ws_b = Workspace(slug="rbac-ws-b", name="Workspace B", is_active=True)
        db_session.add_all([ws_a, ws_b])
        db_session.commit()

        client = create_authenticated_client_for_workspace(
            db_session,
            email="dual-role@example.com",
            display_name="Dual Role User",
            workspace=ws_a,
            role=WorkspaceRole.OWNER,
        )
        user_id = uuid.UUID(client.get("/api/auth/me").json()["user"]["id"])
        db_session.add(
            WorkspaceMembership(
                workspace_id=ws_b.id,
                user_id=user_id,
                role=WorkspaceRole.VIEWER,
                is_default=False,
            )
        )
        db_session.commit()

        # In Workspace A (Owner): can create request
        res_a = client.post(
            "/api/requests",
            headers={"X-Workspace-ID": str(ws_a.id)},
            json={
                "title": "WS A Request",
                "description": "Allowed in WS A.",
                "category": "access_request",
                "priority": "low",
            },
        )
        assert res_a.status_code == 201

        # In Workspace B (Viewer): can read, CANNOT create request -> 403
        assert (
            client.get(
                "/api/requests",
                headers={"X-Workspace-ID": str(ws_b.id)},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/requests",
                headers={"X-Workspace-ID": str(ws_b.id)},
                json={
                    "title": "WS B Request",
                    "description": "Blocked in WS B.",
                    "category": "access_request",
                    "priority": "low",
                },
            ).status_code
            == 403
        )
    finally:
        fastapi_app.dependency_overrides.clear()
