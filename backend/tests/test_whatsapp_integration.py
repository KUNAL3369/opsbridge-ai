"""OPS-010D: Optional GoWA WhatsApp adapter, health check, controlled tool, and security tests."""

import logging
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.service import create_user, create_workspace_for_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app as fastapi_app
from app.models.auth import Workspace, WorkspaceMembership, WorkspaceRole
from app.models.execution import ExecutionStatus, ToolExecution
from app.models.notifications import NotificationDeliveryStatus
from app.notifications.whatsapp_providers import (
    DisabledWhatsAppProvider,
    GowaWhatsAppProvider,
    is_valid_phone,
    mask_phone,
    normalize_phone,
)
from tests.conftest import create_authenticated_client_for_workspace
from tests.test_approvals import _create_request, _create_workflow_run


def test_gowa_adapter_phone_helpers_auth_errors_disconnection_and_timeout_ambiguity(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify disabled default, phone normalization/masking, auth failures, device status, and timeouts."""
    caplog.set_level(logging.INFO)
    assert normalize_phone("+1 (555) 123-4567") == "15551234567"
    assert is_valid_phone("15551234567") is True
    assert is_valid_phone("123") is False
    assert mask_phone("15551234567") == "15*******67"

    disabled = DisabledWhatsAppProvider()
    assert disabled.is_configured() is False
    assert disabled.send_message(phone_e164="15551234567", message="test").status == NotificationDeliveryStatus.DISABLED
    assert disabled.check_device_health().reachable is False

    gowa_settings = Settings(
        app_env="test",
        whatsapp_provider="gowa",
        gowa_base_url="http://gowa-internal:3000",
        gowa_username="opsbridge",
        gowa_password="gowa-secret-password-99",
        gowa_device_id="ops-shared-device",
    )

    # 1) Invalid phone fails without HTTP call
    def should_not_call(_req: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP transport should not be called for invalid phone")

    gowa_invalid = GowaWhatsAppProvider(
        gowa_settings,
        transport=httpx.MockTransport(should_not_call),
    )
    bad_phone_res = gowa_invalid.send_message(phone_e164="abc", message="Hi")
    assert bad_phone_res.status == NotificationDeliveryStatus.FAILED
    assert bad_phone_res.failure_category == "invalid_phone_number"

    # 2) Health check reports connected / disconnected cleanly
    def health_disconnected_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path == "/devices/ops-shared-device/status":
            return httpx.Response(
                200,
                json={"results": {"is_connected": True, "is_logged_in": False}},
            )
        return httpx.Response(404)

    health_res = GowaWhatsAppProvider(
        gowa_settings,
        transport=httpx.MockTransport(health_disconnected_handler),
    ).check_device_health()
    assert health_res.reachable is True
    assert health_res.connected is True
    assert health_res.logged_in is False

    # 3) Provider auth failure (401)
    auth_fail = GowaWhatsAppProvider(
        gowa_settings,
        transport=httpx.MockTransport(lambda _r: httpx.Response(401)),
    ).send_message(phone_e164="+15551234567", message="Test alert")
    assert auth_fail.status == NotificationDeliveryStatus.FAILED
    assert auth_fail.failure_category == "gowa_auth_failed"

    # 4) Timeout during send -> unknown_outcome
    def timeout_handler(_r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("GoWA read timeout")

    timeout_res = GowaWhatsAppProvider(
        gowa_settings,
        transport=httpx.MockTransport(timeout_handler),
    ).send_message(phone_e164="+15551234567", message="Test alert")
    assert timeout_res.status == NotificationDeliveryStatus.UNKNOWN_OUTCOME
    assert timeout_res.failure_category == "gowa_timeout_ambiguous"
    assert "gowa-secret-password-99" not in caplog.text
    assert "15551234567" not in caplog.text


def test_whatsapp_tools_disabled_allowlist_binding_health_and_no_public_gowa_routes(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce disabled default, zero unauth /api/gowa routes, allowlists, exact binding, and workspace isolation."""
    owner = create_user(
        db_session,
        email="wa-owner@example.com",
        display_name="WA Owner",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    admin_req = create_user(
        db_session,
        email="wa-admin@example.com",
        display_name="WA Admin",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws_sum = create_workspace_for_user(db_session, user=owner, name="WA WS", slug="wa-ws")
    other_ws_sum = create_workspace_for_user(
        db_session, user=owner, name="Other WA WS", slug="wa-other-ws"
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
    other_workspace = db_session.get(Workspace, other_ws_sum.workspace_id)
    assert workspace is not None and other_workspace is not None

    req = _create_request(db_session, workspace_id=workspace.id)
    req.created_by_user_id = admin_req.id
    db_session.commit()
    wf = _create_workflow_run(db_session, request_id=req.id, workspace_id=workspace.id)

    http_calls: list[str] = []

    class FakeGowaProvider:
        provider_name = "gowa"

        def is_configured(self) -> bool:
            return True

        def check_device_health(self):
            http_calls.append("health")
            from app.notifications.whatsapp_providers import WhatsAppHealthResult

            return WhatsAppHealthResult(
                reachable=True,
                connected=True,
                logged_in=True,
                provider="gowa",
                device_configured=True,
            )

        def send_message(self, *, phone_e164: str, message: str):
            http_calls.append(f"send:{phone_e164}")
            from app.notifications.whatsapp_providers import WhatsAppDeliveryResult

            return WhatsAppDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider="gowa",
                phone_masked=mask_phone(phone_e164),
                provider_message_id="wa_msg_001",
            )

    monkeypatch.setattr(
        "app.execution.tools.get_whatsapp_provider",
        lambda _s: FakeGowaProvider(),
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
            # Confirm zero unauthenticated GoWA device/QR pairing routes exist!
            assert owner_client.get("/api/gowa/devices/qr").status_code == 404
            assert owner_client.get("/api/gowa/health").status_code == 404

            # Disabled by default -> zero provider calls
            disabled_exec = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-disabled-1"},
                json={
                    "tool_name": "send_whatsapp_ops_alert",
                    "arguments": {
                        "phone_e164": "15551234567",
                        "message": "Disabled test",
                        "severity": "info",
                    },
                },
            )
            assert disabled_exec.status_code == 409
            assert disabled_exec.json()["error_code"] == "tool_disabled"
            assert http_calls == []

            # Enable globally & on workspace WA policy with strict allowlist
            settings = get_settings()
            monkeypatch.setattr(settings, "whatsapp_provider", "gowa")
            monkeypatch.setattr(settings, "tools_external_whatsapp_enabled", True)
            policy_res = owner_client.patch(
                "/api/workspaces/current/integrations",
                json={
                    "external_whatsapp_enabled": True,
                    "allowed_whatsapp_phones": ["+15551234567"],
                    "daily_whatsapp_limit": 5,
                },
            )
            assert policy_res.status_code == 200

            # Read-only health check passes in enabled workspace, blocked in unenabled workspace
            health_ok = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-health-1"},
                json={"tool_name": "check_whatsapp_device_health", "arguments": {}},
            )
            assert health_ok.status_code == 201
            assert health_ok.json()["output_payload"]["logged_in"] is True
            assert "qr" not in str(health_ok.json()).lower()

            other_req = _create_request(db_session, workspace_id=other_workspace.id)
            other_health = owner_client.post(
                f"/api/requests/{other_req.id}/executions",
                headers={
                    "Idempotency-Key": "wa-other-health-1",
                    "X-Workspace-ID": str(other_workspace.id),
                },
                json={"tool_name": "check_whatsapp_device_health", "arguments": {}},
            )
            assert other_health.status_code == 409
            assert other_health.json()["error_code"] == "external_integration_disabled"

            # Create exact-bound WhatsApp approval
            wa_args = {
                "phone_e164": "15551234567",
                "message": "DB failover finished cleanly.",
                "severity": "warn",
            }
            created_app = admin_client.post(
                f"/api/requests/{req.id}/approvals",
                json={
                    "workflow_run_id": str(wf.id),
                    "proposed_tool_name": "send_whatsapp_ops_alert",
                    "proposed_arguments": wa_args,
                },
            )
            assert created_app.status_code == 201
            app_id = created_app.json()["id"]
            assert (
                owner_client.post(
                    f"/api/approvals/{app_id}/approve",
                    json={"comment": "Approved exact WA message"},
                ).status_code
                == 200
            )

            # Unauthorized phone blocked cleanly
            unauth_phone = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-unallowlisted-1"},
                json={
                    "tool_name": "send_whatsapp_ops_alert",
                    "approval_id": app_id,
                    "arguments": {**wa_args, "phone_e164": "15559999999"},
                },
            )
            assert unauth_phone.status_code == 403
            assert unauth_phone.json()["error_code"] == "recipient_not_allowlisted"

            # Tampered approved message blocked cleanly
            tampered_msg = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-tamper-msg-1"},
                json={
                    "tool_name": "send_whatsapp_ops_alert",
                    "approval_id": app_id,
                    "arguments": {**wa_args, "message": "Modified message!"},
                },
            )
            assert tampered_msg.status_code == 409
            assert tampered_msg.json()["error_code"] == "approval_binding_mismatch"

            # Exact approved payload executes once and replays idempotently
            ok_wa = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-exact-1"},
                json={
                    "tool_name": "send_whatsapp_ops_alert",
                    "approval_id": app_id,
                    "arguments": wa_args,
                },
            )
            assert ok_wa.status_code == 201
            assert ok_wa.json()["status"] == "succeeded"
            assert ok_wa.json()["output_payload"]["phone_masked"] == "15*******67"

            replay_wa = owner_client.post(
                f"/api/requests/{req.id}/executions",
                headers={"Idempotency-Key": "wa-exact-1"},
                json={
                    "tool_name": "send_whatsapp_ops_alert",
                    "approval_id": app_id,
                    "arguments": wa_args,
                },
            )
            assert replay_wa.status_code == 200
            assert http_calls.count("send:15551234567") == 1
    finally:
        fastapi_app.dependency_overrides.clear()


def test_gowa_fails_closed_without_credentials_and_in_production_settings():
    """Explicitly enabled GoWA must reject missing Basic Auth credentials."""
    import pytest
    from pydantic import ValidationError

    no_auth_settings = Settings(
        app_env="test",
        whatsapp_provider="gowa",
        gowa_base_url="http://gowa-internal:3000",
        gowa_device_id="ops-shared-device",
    )
    provider = GowaWhatsAppProvider(no_auth_settings)
    assert provider.is_configured() is False
    health = provider.check_device_health()
    assert health.failure_category == "missing_gowa_configuration"
    send_res = provider.send_message(phone_e164="15551234567", message="Should not send")
    assert send_res.status.value == "failed"
    assert send_res.failure_category == "missing_gowa_configuration"

    with pytest.raises(ValidationError, match="gowa_base_url, gowa_username, and gowa_password"):
        Settings(
            app_env="production",
            session_cookie_secure=True,
            postgres_password="strong_prod_password_12345",
            cors_origins="https://ops.example.com",
            allowed_hosts="ops.example.com",
            auth_rate_limit_backend="postgres",
            whatsapp_provider="gowa",
            gowa_base_url="http://gowa:3000",
        )
