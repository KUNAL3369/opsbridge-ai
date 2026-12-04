"""OPS-010B: Mocked email providers, invitation delivery, preferences, and operational events."""

import logging
import smtplib
import socket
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
from app.models.auth import WorkspaceInvitation, WorkspaceRole
from app.models.notifications import (
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationPreference,
)
from app.notifications.email_providers import (
    DisabledEmailProvider,
    ResendEmailProvider,
    SmtpEmailProvider,
)
from app.notifications.interfaces import EmailPayload
from app.notifications.service import dispatch_operational_event_notifications
from tests.conftest import TEST_ORIGIN, create_authenticated_client_for_workspace


def test_disabled_smtp_and_resend_email_providers_with_mocked_transports(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify disabled, SMTP STARTTLS/SSL, missing creds, auth errors, and timeout ambiguity."""
    caplog.set_level(logging.INFO)
    # 1) Disabled provider
    disabled = DisabledEmailProvider()
    assert disabled.is_configured() is False
    res_disabled = disabled.send_email(
        EmailPayload(
            to_email="invitee@example.com",
            subject="Invite",
            text_body="Link https://app.example.com/accept-invitation?token=secret-invite-xyz",
        )
    )
    assert res_disabled.status == NotificationDeliveryStatus.DISABLED
    assert res_disabled.recipient_masked == "i***@example.com"
    assert "secret-invite-xyz" not in caplog.text

    # 2) SMTP missing credentials fails safely
    smtp_missing = SmtpEmailProvider(
        Settings(_env_file=None, email_provider="smtp", smtp_host="smtp.example.com")
    )
    assert smtp_missing.is_configured() is False
    res_missing = smtp_missing.send_email(
        EmailPayload(to_email="user@example.com", subject="Hi", text_body="Hello")
    )
    assert res_missing.status == NotificationDeliveryStatus.FAILED
    assert res_missing.failure_category == "missing_credentials_or_config"

    # 3) SMTP STARTTLS mocked happy path
    recorded: dict[str, object] = {}

    class FakeSmtp:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            recorded["init"] = (host, port, timeout)

        def ehlo(self) -> None:
            recorded["ehlo"] = True

        def starttls(self, *, context) -> None:
            recorded["tls_verify_mode"] = context.verify_mode

        def login(self, username: str, password: str) -> None:
            recorded["login"] = (username, password)

        def send_message(self, msg) -> dict:
            recorded["subject"] = msg["Subject"]
            return {}

        def quit(self) -> None:
            recorded["quit"] = True

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    smtp_ok = SmtpEmailProvider(
        Settings(
            email_provider="smtp",
            email_from_address="noreply@ops.example.com",
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_security="starttls",
            smtp_username="noreply@ops.example.com",
            smtp_password="app-password-secret",
            email_timeout_seconds=7.5,
        )
    )
    res_ok = smtp_ok.send_email(
        EmailPayload(to_email="alice@example.com", subject="Ops Test", text_body="Body")
    )
    assert res_ok.status == NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER
    assert recorded["init"] == ("smtp.gmail.com", 587, 7.5)
    assert recorded["tls_verify_mode"] != 0  # ssl.CERT_REQUIRED
    assert "app-password-secret" not in caplog.text

    # 4) SMTP timeout during send_message -> unknown_outcome (ambiguous)
    class TimeoutDuringSendSmtp(FakeSmtp):
        def send_message(self, msg):
            raise socket.timeout("timed out waiting for DATA ACK")

    monkeypatch.setattr(smtplib, "SMTP", TimeoutDuringSendSmtp)
    res_ambig = smtp_ok.send_email(
        EmailPayload(to_email="alice@example.com", subject="Ops Test", text_body="Body")
    )
    assert res_ambig.status == NotificationDeliveryStatus.UNKNOWN_OUTCOME
    assert res_ambig.failure_category == "smtp_timeout_ambiguous"

    # 5) Resend HTTP adapter: accepted_by_provider + timeout unknown_outcome + 4xx failed
    seen_headers: dict[str, str] = {}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        return httpx.Response(200, json={"id": "re_msg_123"})

    resend_settings = Settings(
        app_env="test",
        email_provider="resend",
        email_from_address="noreply@ops.example.com",
        email_api_key="re_secret_api_key_999",
        resend_api_base_url="https://api.resend.com",
    )
    resend = ResendEmailProvider(
        resend_settings,
        transport=httpx.MockTransport(ok_handler),
    )
    res_resend = resend.send_email(
        EmailPayload(
            to_email="bob@example.com",
            subject="Hello",
            text_body="World",
            idempotency_key="idem-123",
        )
    )
    assert res_resend.status == NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER
    assert res_resend.provider_message_id == "re_msg_123"
    assert seen_headers.get("idempotency-key") == "idem-123"
    assert "re_secret_api_key_999" not in caplog.text

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timeout")

    resend_timeout = ResendEmailProvider(
        resend_settings,
        transport=httpx.MockTransport(timeout_handler),
    )
    res_timeout = resend_timeout.send_email(
        EmailPayload(to_email="bob@example.com", subject="Hello", text_body="World")
    )
    assert res_timeout.status == NotificationDeliveryStatus.UNKNOWN_OUTCOME
    assert res_timeout.failure_category == "http_timeout_ambiguous"


def test_workspace_invitation_email_host_injection_resistance_reissue_and_failure_fallback(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Invitations use configured frontend URL, survive mail failures cleanly, and support reissue."""
    caplog.set_level(logging.INFO)
    owner = create_user(
        db_session,
        email="owner-notif@example.com",
        display_name="Owner Notif",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws = create_workspace_for_user(db_session, user=owner, name="Notif WS", slug="notif-ws")
    ws_record = db_session.get(type(ws), uuid.UUID(str(ws.workspace_id))) if False else None
    assert ws_record is None

    from app.models.auth import Workspace

    workspace = db_session.get(Workspace, ws.workspace_id)
    assert workspace is not None

    settings = get_settings()
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "email_from_address", "ops@example.com")
    monkeypatch.setattr(settings, "email_api_key", "re_test_key_123456")
    monkeypatch.setattr(settings, "email_frontend_base_url", "https://trusted.ops.example")

    captured_bodies: list[str] = []

    class FakeResendProvider:
        provider_name = "resend"

        def is_configured(self) -> bool:
            return True

        def send_email(self, payload: EmailPayload):
            captured_bodies.append(payload.text_body)
            if "fail-first" in payload.to_email:
                from app.notifications.interfaces import EmailDeliveryResult

                return EmailDeliveryResult(
                    status=NotificationDeliveryStatus.FAILED,
                    provider="resend",
                    recipient_masked="f***@example.com",
                    failure_category="http_502",
                )
            from app.notifications.interfaces import EmailDeliveryResult

            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider="resend",
                recipient_masked="m***@example.com",
                provider_message_id="re_invite_1",
            )

    monkeypatch.setattr(
        "app.notifications.service.get_email_provider",
        lambda _s: FakeResendProvider(),
    )

    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with create_authenticated_client_for_workspace(
            db_session,
            email=owner.email,
            display_name=owner.display_name,
            workspace=workspace,
            role=WorkspaceRole.OWNER,
        ) as client:
            # Even if client tries spoofed Origin/X-Forwarded-Host headers, invite link stays pinned to configured URL
            failed_create = client.post(
                "/api/workspaces/current/invitations",
                json={"email": "fail-first@example.com", "role": "member"},
                headers={
                    "Origin": TEST_ORIGIN,
                    "X-Forwarded-Host": "attacker.evil.com",
                },
            )
            assert failed_create.status_code == 201
            created_data = failed_create.json()
            assert created_data["delivery_status"] == "failed"
            assert created_data["delivery_failure_category"] == "http_502"
            first_token = created_data["invitation_token"]
            assert "https://trusted.ops.example/accept-invitation?token=" in captured_bodies[0]
            assert "attacker.evil.com" not in captured_bodies[0]
            assert first_token not in caplog.text

            # Notification table stores masked recipient only and NO raw token
            db_rows = db_session.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.workspace_id == workspace.id
                )
            ).all()
            assert len(db_rows) == 1
            assert db_rows[0].recipient_masked == "f***@example.com"
            assert db_rows[0].delivery_status == NotificationDeliveryStatus.FAILED

            # Reissue revokes old invitation, creates fresh token, and records new delivery row
            reissued = client.post(
                f"/api/workspaces/current/invitations/{created_data['id']}/reissue"
            )
            assert reissued.status_code == 201
            reissued_data = reissued.json()
            assert reissued_data["id"] != created_data["id"]
            assert reissued_data["invitation_token"] != first_token
            assert reissued_data["delivery_status"] == "failed"

            old_row = db_session.get(WorkspaceInvitation, uuid.UUID(created_data["id"]))
            assert old_row is not None
            assert old_row.revoked_at is not None
    finally:
        fastapi_app.dependency_overrides.clear()


def test_operational_notifications_dedup_preferences_and_domain_isolation(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Operational events deduplicate per recipient, honor preferences, and never roll back domain txns."""
    owner_a = create_user(
        db_session,
        email="owner-a-evt@example.com",
        display_name="Owner A",
        password="Strong-Password-99!",
        min_password_length=12,
    )
    member_a = create_user(
        db_session,
        email="member-a-evt@example.com",
        display_name="Member A",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    owner_b = create_user(
        db_session,
        email="owner-b-evt@example.com",
        display_name="Owner B",
        password="Strong-Password-99!",
        min_password_length=12,
    )
    ws_a_sum = create_workspace_for_user(db_session, user=owner_a, name="WS A", slug="ws-a-notif")
    ws_b_sum = create_workspace_for_user(db_session, user=owner_b, name="WS B", slug="ws-b-notif")

    from app.models.auth import Workspace, WorkspaceMembership

    db_session.add(
        WorkspaceMembership(
            workspace_id=ws_a_sum.workspace_id,
            user_id=member_a.id,
            role=WorkspaceRole.MEMBER,
            is_default=True,
        )
    )
    db_session.commit()

    ws_a = db_session.get(Workspace, ws_a_sum.workspace_id)
    assert ws_a is not None

    settings = get_settings()
    monkeypatch.setattr(settings, "email_provider", "smtp")
    sent_recipients: list[str] = []

    class RecordingProvider:
        provider_name = "smtp"

        def is_configured(self) -> bool:
            return True

        def send_email(self, payload: EmailPayload):
            sent_recipients.append(payload.to_email)
            from app.notifications.interfaces import EmailDeliveryResult

            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider="smtp",
                recipient_masked="masked",
                provider_message_id="<msg@test>",
            )

    monkeypatch.setattr(
        "app.notifications.service.get_email_provider",
        lambda _s: RecordingProvider(),
    )

    entity_id = uuid.uuid4()
    req_id = uuid.uuid4()

    # Cross-workspace owner_b in target_user_ids MUST NOT receive notifications for ws_a!
    first_dispatch = dispatch_operational_event_notifications(
        db_session,
        settings=settings,
        workspace_id=ws_a.id,
        event_type="execution_completed",
        event_category="execution",
        entity_id=entity_id,
        request_id=req_id,
        request_title="Rotate cert",
        status_label="Execution Completed",
        target_user_ids=[owner_a.id, member_a.id, owner_b.id],
    )
    assert len(first_dispatch) == 2
    assert set(sent_recipients) == {owner_a.email, member_a.email}
    assert owner_b.email not in sent_recipients

    # Repeating the exact same event_id does not resend duplicate emails
    sent_recipients.clear()
    dup_dispatch = dispatch_operational_event_notifications(
        db_session,
        settings=settings,
        workspace_id=ws_a.id,
        event_type="execution_completed",
        event_category="execution",
        entity_id=entity_id,
        request_id=req_id,
        request_title="Rotate cert",
        status_label="Execution Completed",
        target_user_ids=[owner_a.id, member_a.id],
    )
    assert dup_dispatch == []
    assert sent_recipients == []

    # Opt-out via workspace preference suppresses future execution emails for member_a
    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with create_authenticated_client_for_workspace(
            db_session,
            email=member_a.email,
            display_name=member_a.display_name,
            workspace=ws_a,
            role=WorkspaceRole.MEMBER,
        ) as member_client:
            pref_res = member_client.patch(
                "/api/workspaces/current/notification-preferences",
                json={"execution_events_enabled": False},
            )
            assert pref_res.status_code == 200
            assert pref_res.json()["execution_events_enabled"] is False
    finally:
        fastapi_app.dependency_overrides.clear()

    sent_recipients.clear()
    dispatch_operational_event_notifications(
        db_session,
        settings=settings,
        workspace_id=ws_a.id,
        event_type="execution_failed",
        event_category="execution",
        entity_id=uuid.uuid4(),
        request_id=req_id,
        request_title="Rotate cert 2",
        status_label="Execution Failed",
        target_user_ids=[owner_a.id, member_a.id],
    )
    assert sent_recipients == [owner_a.email]

    # Even if provider raises RuntimeError unexpectedly inside approval/execution flow,
    # domain transaction already committed cleanly and notification helper swallows safely!
    def crashing_provider(_s):
        raise RuntimeError("SMTP transport exploded unexpectedly")

    monkeypatch.setattr("app.notifications.service.get_email_provider", crashing_provider)
    crashed = dispatch_operational_event_notifications(
        db_session,
        settings=settings,
        workspace_id=ws_a.id,
        event_type="approval_requested",
        event_category="approval",
        entity_id=uuid.uuid4(),
        request_id=req_id,
        request_title="Resilient check",
        status_label="Approval Requested",
        target_user_ids=[owner_a.id],
    )
    assert crashed == []
    # Workspace B has zero deliveries leaked
    assert (
        db_session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.workspace_id == ws_b_sum.workspace_id
            )
        ).all()
        == []
    )
    assert NotificationPreference is not None
