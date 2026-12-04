"""OPS-010E: Password recovery, HMAC OTP challenges, concurrency, and security tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import logging
import threading
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.otp import (
    OtpChallengeError,
    issue_otp_challenge,
    verify_otp_challenge,
)
from app.auth.security import hash_token, postgres_rate_limiter, verify_password
from app.auth.service import (
    InvalidCredentialsError,
    RecoveryTokenInvalidError,
    authenticate_and_create_session,
    create_user,
    create_workspace_for_user,
    reset_password_with_token,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app as fastapi_app
from app.models.auth import (
    OtpChallenge,
    PasswordRecoveryToken,
    User,
    UserSession,
    Workspace,
    WorkspaceRole,
)
from app.models.notifications import NotificationDeliveryStatus
from app.notifications.interfaces import EmailDeliveryResult, EmailPayload
from tests.conftest import TEST_ORIGIN, create_authenticated_client_for_workspace


def test_email_password_recovery_enumeration_resistance_expiry_reuse_and_session_revocation(
    db_session: Session,
    unauthenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify generic responses, host-header resistance, token expiry/reuse, and session revocation."""
    caplog.set_level(logging.INFO)
    old_pw = "Initial-Recovery-Pass-11!"
    new_pw = "Recovered-Strong-Pass-22!"

    user = create_user(
        db_session,
        email="recover-me@example.com",
        display_name="Recover User",
        password=old_pw,
        min_password_length=12,
    )
    create_workspace_for_user(db_session, user=user, name="Rec WS", slug="rec-ws")

    sent_emails: list[EmailPayload] = []

    class RecordingProvider:
        provider_name = "resend"

        def is_configured(self) -> bool:
            return True

        def send_email(self, payload: EmailPayload) -> EmailDeliveryResult:
            sent_emails.append(payload)
            return EmailDeliveryResult(
                status=NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER,
                provider="resend",
                recipient_masked="r***@example.com",
                provider_message_id="re_rec_1",
            )

    settings = get_settings()
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "email_from_address", "noreply@ops.example.com")
    monkeypatch.setattr(settings, "email_api_key", "re_rec_secret")
    monkeypatch.setattr(settings, "email_frontend_base_url", "https://trusted.ops.example")
    monkeypatch.setattr(
        "app.notifications.email_providers.get_email_provider",
        lambda _s: RecordingProvider(),
    )

    # Create active login session before password recovery
    login_res = unauthenticated_client.post(
        "/api/auth/login",
        json={"email": user.email, "password": old_pw},
        headers={"Origin": TEST_ORIGIN},
    )
    assert login_res.status_code == 200
    assert unauthenticated_client.get("/api/auth/me").status_code == 200

    # 1) Non-existent email returns identical generic 200 response and sends no email
    unknown_res = unauthenticated_client.post(
        "/api/auth/forgot-password",
        json={"email": "nobody-here@example.com"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert unknown_res.status_code == 200
    assert sent_emails == []

    # 2) Valid user receives recovery email with server-configured URL (ignoring X-Forwarded-Host)
    known_res = unauthenticated_client.post(
        "/api/auth/forgot-password",
        json={"email": user.email},
        headers={"Origin": TEST_ORIGIN, "X-Forwarded-Host": "evil.attacker.com"},
    )
    assert known_res.status_code == 200
    assert known_res.json() == unknown_res.json()
    assert len(sent_emails) == 1
    assert "https://trusted.ops.example/reset-password?token=" in sent_emails[0].text_body
    assert "evil.attacker.com" not in sent_emails[0].text_body

    raw_token = sent_emails[0].text_body.split("token=")[1].splitlines()[0].strip()
    assert raw_token not in caplog.text

    # Only hash is persisted in PostgreSQL
    token_row = db_session.scalars(
        select(PasswordRecoveryToken).where(PasswordRecoveryToken.user_id == user.id)
    ).first()
    assert token_row is not None
    assert token_row.token_hash == hash_token(raw_token)
    assert token_row.token_hash != raw_token

    # Weak password rejected cleanly without consuming token
    weak_res = unauthenticated_client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "short"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert weak_res.status_code == 422

    # 3) Valid reset succeeds, updates Argon2id hash, revokes sessions, does NOT auto-login
    reset_ok = unauthenticated_client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": new_pw},
        headers={"Origin": TEST_ORIGIN},
    )
    assert reset_ok.status_code == 200
    assert reset_ok.json() == {"password_reset": True, "sessions_revoked": True}

    # Prior active session is immediately revoked
    assert unauthenticated_client.get("/api/auth/me").status_code == 401

    # Token reuse fails cleanly
    reuse_res = unauthenticated_client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "Another-Password-33!"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert reuse_res.status_code == 400
    assert reuse_res.json()["error_code"] == "invalid_recovery_token"

    # Expired token fails cleanly
    expired_raw = "expired-recovery-token-value-123456"
    db_session.add(
        PasswordRecoveryToken(
            user_id=user.id,
            purpose="password_recovery",
            token_hash=hash_token(expired_raw),
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    )
    db_session.commit()
    expired_res = unauthenticated_client.post(
        "/api/auth/reset-password",
        json={"token": expired_raw, "new_password": "Another-Password-33!"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert expired_res.status_code == 400


def test_concurrent_recovery_token_consumption_and_reset_vs_login_race(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only one concurrent recovery attempt consumes a token, and stale logins cannot survive reset."""
    settings = Settings(
        app_env="test",
        auth_rate_limit_backend="postgres",
        auth_ip_rate_limit_attempts=100,
    )
    old_pw = "Race-Initial-Pass-11!"
    new_pw = "Race-Reset-Pass-22!"
    user = create_user(
        db_session,
        email="race-recover@example.com",
        display_name="Race Recover",
        password=old_pw,
        min_password_length=12,
    )
    raw_token = "concurrent-recovery-token-abcdef-123456"
    db_session.add(
        PasswordRecoveryToken(
            user_id=user.id,
            purpose="password_recovery",
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
        )
    )
    db_session.commit()

    # Race 1: two concurrent reset calls with same token
    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    barrier = threading.Barrier(2)

    def reset_worker(idx: int) -> str:
        with SessionFactory() as local_db:
            barrier.wait(timeout=10)
            try:
                reset_password_with_token(
                    local_db,
                    token=raw_token,
                    new_password=f"{new_pw}{idx}",
                    settings=settings,
                    client_ip=f"198.51.100.{50 + idx}",
                )
                return "reset_ok"
            except RecoveryTokenInvalidError:
                return "token_rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reset_worker, [1, 2]))
    assert sorted(outcomes) == ["reset_ok", "token_rejected"]

    # Race 2: login verifying old_pw pauses in Argon2id while recovery reset commits
    # Reset user password back to old_pw cleanly for second race check
    db_session.expire_all()
    user_row = db_session.get(User, user.id)
    assert user_row is not None
    raw_token_2 = "second-recovery-token-abcdef-987654"
    db_session.add(
        PasswordRecoveryToken(
            user_id=user.id,
            purpose="password_recovery",
            token_hash=hash_token(raw_token_2),
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
        )
    )
    db_session.commit()

    winner_pw = f"{new_pw}1" if outcomes[0] == "reset_ok" else f"{new_pw}2"
    in_verify = threading.Event()
    resume_verify = threading.Event()
    import app.auth.service as auth_service_mod

    orig_verify = auth_service_mod.verify_password

    def pausing_verify(plain: str, pw_hash: str) -> bool:
        ok = orig_verify(plain, pw_hash)
        if plain == winner_pw and threading.current_thread().name.startswith("ThreadPoolExecutor"):
            in_verify.set()
            resume_verify.wait(timeout=10)
        return ok

    monkeypatch.setattr(auth_service_mod, "verify_password", pausing_verify)
    stale_login_result: list[str] = []

    def stale_login() -> None:
        with SessionFactory() as local_db:
            try:
                authenticate_and_create_session(
                    local_db,
                    email=user.email,
                    password=winner_pw,
                    settings=settings,
                    client_ip="198.51.100.88",
                    user_agent="race-login",
                )
                stale_login_result.append("ok")
            except InvalidCredentialsError:
                stale_login_result.append("rejected")

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(stale_login)
        assert in_verify.wait(timeout=10)
        reset_password_with_token(
            db_session,
            token=raw_token_2,
            new_password="Brand-New-Reset-Pass-99!",
            settings=settings,
            client_ip="198.51.100.89",
        )
        resume_verify.set()
        fut.result(timeout=10)

    assert stale_login_result == ["rejected"]
    db_session.expire_all()
    surviving = db_session.scalars(
        select(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
    ).all()
    assert surviving == []


def test_otp_hmac_security_attempts_cooldown_concurrency_and_disabled_whatsapp_default(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify HMAC OTP verifier, attempt/cooldown limits, concurrent replay block, and disabled WA default."""
    owner = create_user(
        db_session,
        email="otp-user@example.com",
        display_name="OTP User",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    other_user = create_user(
        db_session,
        email="otp-other@example.com",
        display_name="Other OTP",
        password="Test-Suite-Password-99!",
        min_password_length=12,
    )
    ws_sum = create_workspace_for_user(db_session, user=owner, name="OTP WS", slug="otp-ws")
    workspace = db_session.get(Workspace, ws_sum.workspace_id)
    assert workspace is not None

    # 1) Experimental WhatsApp OTP endpoints stay disabled by default
    fastapi_app.dependency_overrides[get_db] = lambda: db_session
    try:
        with create_authenticated_client_for_workspace(
            db_session,
            email=owner.email,
            display_name=owner.display_name,
            workspace=workspace,
            role=WorkspaceRole.OWNER,
        ) as client:
            res_disabled = client.post(
                "/api/auth/otp/phone/enroll",
                json={
                    "phone_e164": "+15551234567",
                    "current_password": "Test-Suite-Password-99!",
                },
            )
            assert res_disabled.status_code == 409
            assert res_disabled.json()["error_code"] == "otp_feature_disabled"

            # Enable experimental OTP in test settings + verify wrong current password fails 401
            settings = get_settings()
            monkeypatch.setattr(settings, "experimental_whatsapp_otp_enabled", True)
            monkeypatch.setattr(settings, "whatsapp_provider", "gowa")
            monkeypatch.setattr(settings, "otp_hmac_secret", "super-secret-hmac-key-for-tests-32-chars")
            bad_reauth = client.post(
                "/api/auth/otp/phone/enroll",
                json={
                    "phone_e164": "+15551234567",
                    "current_password": "WrongPassword-99!",
                },
            )
            assert bad_reauth.status_code == 401
    finally:
        fastapi_app.dependency_overrides.clear()

    # 2) Direct OTP primitives: cooldown, cross-account block, attempt limit, concurrent verify
    otp_settings = Settings(
        app_env="test",
        auth_rate_limit_backend="postgres",
        auth_ip_rate_limit_attempts=100,
        otp_hmac_secret="another-strong-hmac-secret-32-chars-min",
        otp_max_attempts=3,
        otp_cooldown_seconds=60,
    )
    postgres_rate_limiter.reset(test_engine)

    ch1, raw_otp1 = issue_otp_challenge(
        db_session,
        user=owner,
        purpose="phone_enrollment",
        channel="whatsapp",
        destination_raw="+15551234567",
        settings=otp_settings,
        client_ip="198.51.100.1",
    )
    assert len(raw_otp1) == 6
    assert ch1.otp_verifier_hmac != raw_otp1

    # Save primitive UUIDs before multithreaded workers so SQLAlchemy never lazy-loads across threads
    ch1_id = ch1.id
    owner_id = owner.id
    other_user_id = other_user.id

    # Resend cooldown triggers 429
    with pytest.raises(OtpChallengeError) as cool_exc:
        issue_otp_challenge(
            db_session,
            user=owner,
            purpose="phone_enrollment",
            channel="whatsapp",
            destination_raw="+15551234567",
            settings=otp_settings,
            client_ip="198.51.100.1",
        )
    assert cool_exc.value.error_code == "otp_cooldown_active"

    # Cross-account & cross-purpose reuse rejected
    with pytest.raises(OtpChallengeError):
        verify_otp_challenge(
            db_session,
            challenge_id=ch1_id,
            expected_user_id=other_user_id,
            expected_purpose="phone_enrollment",
            otp_code=raw_otp1,
            settings=otp_settings,
            client_ip="198.51.100.2",
        )
    with pytest.raises(OtpChallengeError):
        verify_otp_challenge(
            db_session,
            challenge_id=ch1_id,
            expected_user_id=owner_id,
            expected_purpose="other_purpose",
            otp_code=raw_otp1,
            settings=otp_settings,
            client_ip="198.51.100.2",
        )

    # Concurrent OTP verification allows at most ONE winner
    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    barrier = threading.Barrier(2)

    def otp_worker(idx: int) -> str:
        with SessionFactory() as local_db:
            barrier.wait(timeout=10)
            try:
                verify_otp_challenge(
                    local_db,
                    challenge_id=ch1_id,
                    expected_user_id=owner_id,
                    expected_purpose="phone_enrollment",
                    otp_code=raw_otp1,
                    settings=otp_settings,
                    client_ip=f"198.51.100.{10 + idx}",
                )
                return "verified"
            except OtpChallengeError:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        otp_outcomes = list(pool.map(otp_worker, [1, 2]))
    assert sorted(otp_outcomes) == ["rejected", "verified"]

    # Wrong OTP increments attempt_count and revokes at max_attempts=3
    otp_settings_nocool = Settings(
        app_env="test",
        auth_rate_limit_backend="postgres",
        auth_ip_rate_limit_attempts=100,
        otp_hmac_secret="another-strong-hmac-secret-32-chars-min",
        otp_max_attempts=3,
        otp_cooldown_seconds=15,
    )
    # Age ch1 created_at beyond cooldown
    persisted_ch1 = db_session.get(OtpChallenge, ch1_id)
    assert persisted_ch1 is not None
    persisted_ch1.created_at = datetime.now(UTC) - timedelta(seconds=120)
    db_session.commit()

    ch2, raw_otp2 = issue_otp_challenge(
        db_session,
        user=owner,
        purpose="phone_enrollment",
        channel="whatsapp",
        destination_raw="+15551234567",
        settings=otp_settings_nocool,
        client_ip="198.51.100.3",
    )
    wrong_otp = "000000" if raw_otp2 != "000000" else "999999"
    for _ in range(3):
        with pytest.raises(OtpChallengeError):
            verify_otp_challenge(
                db_session,
                challenge_id=ch2.id,
                expected_user_id=owner.id,
                expected_purpose="phone_enrollment",
                otp_code=wrong_otp,
                settings=otp_settings_nocool,
                client_ip="198.51.100.4",
            )
    # Correct OTP now blocked after max attempts reached!
    with pytest.raises(OtpChallengeError):
        verify_otp_challenge(
            db_session,
            challenge_id=ch2.id,
            expected_user_id=owner.id,
            expected_purpose="phone_enrollment",
            otp_code=raw_otp2,
            settings=otp_settings_nocool,
            client_ip="198.51.100.4",
        )
