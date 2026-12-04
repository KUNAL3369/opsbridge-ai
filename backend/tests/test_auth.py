from collections.abc import Generator
from datetime import UTC, datetime, timedelta
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import security as auth_security
from app.auth.bootstrap import bootstrap_initial_owner, main as bootstrap_main
from app.auth.dependencies import get_workspace_membership_context
from app.auth.security import hash_token, login_ip_rate_limiter, postgres_rate_limiter, verify_password
from app.auth.service import (
    AuthServiceError,
    WorkspaceAccessError,
    create_user,
    create_workspace_for_user,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app as fastapi_app, create_app
from app.models.auth import User, UserSession, Workspace, WorkspaceMembership, WorkspaceRole

TRUSTED_ORIGIN = "http://localhost:5173"
STRONG_PASSWORD = "Correct-Horse-Battery-99!"
SECOND_PASSWORD = "Updated-Secure-Phrase-42!"


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> Generator[None, None, None]:
    login_ip_rate_limiter.reset()
    yield
    login_ip_rate_limiter.reset()


@pytest.fixture
def auth_client(unauthenticated_client: TestClient) -> Generator[TestClient, None, None]:
    yield unauthenticated_client
    fastapi_app.dependency_overrides.clear()


def _login(
    client: TestClient,
    *,
    email: str,
    password: str,
    origin: str | None = TRUSTED_ORIGIN,
):
    headers = {"Origin": origin} if origin is not None else {}
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=headers,
    )


def test_user_creation_argon2id_hashing_and_bootstrap_cli(db_session: Session) -> None:
    user, slug = bootstrap_initial_owner(
        db_session,
        email="Owner@Example.com",
        display_name="Initial Owner",
        password=STRONG_PASSWORD,
        workspace_name="Primary Ops",
        workspace_slug="primary-ops",
    )
    assert user.email == "owner@example.com"
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(STRONG_PASSWORD, user.password_hash)
    assert not verify_password("wrong-password", user.password_hash)
    assert slug == "primary-ops"

    membership = db_session.scalars(
        select(WorkspaceMembership).where(WorkspaceMembership.user_id == user.id)
    ).first()
    assert membership is not None
    assert membership.role == WorkspaceRole.OWNER
    assert membership.is_default is True

    # Bootstrap strictly refuses to run once any user exists
    with pytest.raises(RuntimeError, match="already exists"):
        bootstrap_initial_owner(
            db_session,
            email="second@example.com",
            display_name="Second",
            password=STRONG_PASSWORD,
        )

    # CLI refuses execution without explicit password source when stdin is non-interactive
    exit_code = bootstrap_main(
        ["--email", "cli@example.com", "--display-name", "CLI Owner"]
    )
    assert exit_code == 1


def test_login_opaque_sessions_cookie_flags_and_production_settings(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = create_user(
        db_session,
        email="alice@example.com",
        display_name="Alice Ops",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )
    ws = create_workspace_for_user(db_session, user=user, name="Alpha Ops", slug="alpha-ops")

    # Unauthenticated /api/auth/me returns 401
    assert auth_client.get("/api/auth/me").status_code == 401

    login_res = _login(auth_client, email="ALICE@example.com", password=STRONG_PASSWORD)
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["user"]["email"] == "alice@example.com"
    assert "password_hash" not in body["user"]
    assert body["active_workspace_id"] == str(ws.workspace_id)
    assert body["active_workspace"]["role"] == "owner"

    set_cookies = login_res.headers.get_list("set-cookie")
    session_cookie_header = next(h for h in set_cookies if h.startswith("opsbridge_session="))
    csrf_cookie_header = next(h for h in set_cookies if h.startswith("opsbridge_csrf="))
    assert "HttpOnly" in session_cookie_header
    assert "SameSite=lax" in session_cookie_header
    assert "HttpOnly" not in csrf_cookie_header

    raw_session_token = auth_client.cookies.get("opsbridge_session")
    raw_csrf_token = auth_client.cookies.get("opsbridge_csrf")
    assert raw_session_token and raw_csrf_token

    # Raw token is never persisted in DB; only SHA-256 digests are stored
    persisted = db_session.scalars(
        select(UserSession).where(UserSession.user_id == user.id)
    ).all()
    assert len(persisted) == 1
    assert persisted[0].token_hash != raw_session_token
    assert persisted[0].token_hash == hash_token(raw_session_token)
    assert persisted[0].csrf_token_hash == hash_token(raw_csrf_token)

    # /api/auth/me works cleanly
    me_res = auth_client.get("/api/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["user"]["id"] == str(user.id)

    # Re-login rotates the session and revokes the previous session row
    relogin_res = _login(auth_client, email="alice@example.com", password=STRONG_PASSWORD)
    assert relogin_res.status_code == 200
    new_session_token = auth_client.cookies.get("opsbridge_session")
    assert new_session_token != raw_session_token
    db_session.expire_all()
    old_row = db_session.scalars(
        select(UserSession).where(UserSession.token_hash == hash_token(raw_session_token))
    ).first()
    assert old_row is not None and old_row.revoked_at is not None

    # Production settings enforce Secure cookies and explicit DB/CORS/Host settings
    prod_settings = Settings(
        app_env="production",
        postgres_password="Prod-Strong-DB-Password-99!",
        database_url="postgresql+psycopg://opsbridge:Prod-Strong-DB-Password-99!@db:5432/opsbridge",
    )
    assert prod_settings.effective_session_cookie_secure is True
    with pytest.raises(ValueError, match="session_cookie_secure"):
        Settings(
            app_env="production",
            session_cookie_secure=False,
            postgres_password="Prod-Strong-DB-Password-99!",
            database_url="postgresql+psycopg://opsbridge:Prod-Strong-DB-Password-99!@db:5432/opsbridge",
        )

    # Production app response emits Secure flag on session & CSRF cookies
    prod_app = create_app()
    prod_app.dependency_overrides[get_db] = lambda: db_session
    prod_app.dependency_overrides[get_settings] = lambda: prod_settings
    with TestClient(prod_app, base_url="https://testserver") as https_client:
        prod_login = _login(
            https_client,
            email="alice@example.com",
            password=STRONG_PASSWORD,
        )
        assert prod_login.status_code == 200
        for cookie_hdr in prod_login.headers.get_list("set-cookie"):
            assert "Secure" in cookie_hdr


def test_unknown_user_timing_mitigation_lockout_and_no_enumeration(
    auth_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = create_user(
        db_session,
        email="bob@example.com",
        display_name="Bob Operator",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )

    dummy_calls = 0
    orig_dummy = auth_security.verify_dummy_password

    def _counting_dummy(pw: str) -> None:
        nonlocal dummy_calls
        dummy_calls += 1
        orig_dummy(pw)

    monkeypatch.setattr("app.auth.service.verify_dummy_password", _counting_dummy)

    # 1) Unknown email executes dummy Argon2id verification & returns generic 401
    unknown_res = _login(auth_client, email="nobody@example.com", password=STRONG_PASSWORD)
    assert unknown_res.status_code == 401
    assert unknown_res.json() == {
        "detail": "Invalid email or password.",
        "error_code": "invalid_credentials",
    }
    assert dummy_calls == 1

    # 2) Wrong password triggers lockout after auth_max_failed_attempts (default 5),
    #    always returning the exact same 401 payload to prevent account/lock enumeration
    for _ in range(5):
        wrong_res = _login(auth_client, email="bob@example.com", password="WrongPassword-123!")
        assert wrong_res.status_code == 401
        assert wrong_res.json() == unknown_res.json()

    db_session.expire_all()
    refreshed = db_session.get(User, user.id)
    assert refreshed is not None
    assert refreshed.failed_login_attempts == 5
    assert refreshed.locked_until is not None

    # 3) Even the CORRECT password is rejected identically while locked, running dummy verification
    locked_res = _login(auth_client, email="bob@example.com", password=STRONG_PASSWORD)
    assert locked_res.status_code == 401
    assert locked_res.json() == unknown_res.json()
    assert dummy_calls == 2

    # 4) Inactive user gets identical 401 response without revealing account status
    refreshed.locked_until = None
    refreshed.failed_login_attempts = 0
    refreshed.is_active = False
    db_session.commit()

    inactive_res = _login(auth_client, email="bob@example.com", password=STRONG_PASSWORD)
    assert inactive_res.status_code == 401
    assert inactive_res.json() == unknown_res.json()
    assert dummy_calls == 3

    # 5) IP rate limit triggers 429 after 20 attempts in window
    login_ip_rate_limiter.reset()
    postgres_rate_limiter.reset(db_session.get_bind())
    for i in range(20):
        res = _login(auth_client, email=f"probe{i}@example.com", password="WrongPassword-123!")
        assert res.status_code == 401
    throttled = _login(auth_client, email="probe99@example.com", password="WrongPassword-123!")
    assert throttled.status_code == 429
    assert throttled.json()["error_code"] == "rate_limit_exceeded"


def test_csrf_origin_validation_logout_revocation_and_inactive_rejection(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = create_user(
        db_session,
        email="carol@example.com",
        display_name="Carol Reviewer",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )
    ws = create_workspace_for_user(db_session, user=user, name="Carol WS", slug="carol-ws")

    # Cross-origin login attempt is blocked
    bad_login_origin = _login(
        auth_client,
        email="carol@example.com",
        password=STRONG_PASSWORD,
        origin="https://evil.attacker",
    )
    assert bad_login_origin.status_code == 403
    assert bad_login_origin.json()["error_code"] == "csrf_validation_failed"

    ok_login = _login(auth_client, email="carol@example.com", password=STRONG_PASSWORD)
    assert ok_login.status_code == 200
    csrf = auth_client.cookies.get("opsbridge_csrf")
    assert csrf

    # Missing Origin rejected
    no_origin = auth_client.post(
        "/api/auth/workspace",
        json={"workspace_id": str(ws.workspace_id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert no_origin.status_code == 403

    # Untrusted Origin rejected even with valid CSRF token
    evil_origin = auth_client.post(
        "/api/auth/workspace",
        json={"workspace_id": str(ws.workspace_id)},
        headers={"Origin": "https://evil.attacker", "X-CSRF-Token": csrf},
    )
    assert evil_origin.status_code == 403

    # Missing CSRF header rejected even with trusted Origin
    no_csrf = auth_client.post(
        "/api/auth/workspace",
        json={"workspace_id": str(ws.workspace_id)},
        headers={"Origin": TRUSTED_ORIGIN},
    )
    assert no_csrf.status_code == 403

    # Mismatched CSRF header rejected
    bad_csrf = auth_client.post(
        "/api/auth/workspace",
        json={"workspace_id": str(ws.workspace_id)},
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": "forged-token"},
    )
    assert bad_csrf.status_code == 403

    # Inactive user invalidates already-issued session immediately
    user.is_active = False
    db_session.commit()
    assert auth_client.get("/api/auth/me").status_code == 401

    user.is_active = True
    db_session.commit()
    assert auth_client.get("/api/auth/me").status_code == 200

    # Logout revokes session immediately and rejects replay of the old cookie
    old_session_cookie = auth_client.cookies.get("opsbridge_session")
    assert old_session_cookie
    logout_res = auth_client.post(
        "/api/auth/logout",
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert logout_res.status_code == 200
    assert logout_res.json() == {"logged_out": True}
    assert auth_client.get("/api/auth/me").status_code == 401

    # Manually replaying the revoked cookie still yields 401
    auth_client.cookies.set("opsbridge_session", old_session_cookie)
    assert auth_client.get("/api/auth/me").status_code == 401


def test_workspace_membership_enforcement_and_creation_policy(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    alice = create_user(
        db_session,
        email="alice-ws@example.com",
        display_name="Alice",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )
    bob = create_user(
        db_session,
        email="bob-ws@example.com",
        display_name="Bob",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )
    ws_alice = create_workspace_for_user(db_session, user=alice, name="Alice Team", slug="alice-team")
    ws_bob = create_workspace_for_user(db_session, user=bob, name="Bob Team", slug="bob-team")

    _login(auth_client, email="alice-ws@example.com", password=STRONG_PASSWORD)
    csrf = auth_client.cookies.get("opsbridge_csrf")
    assert csrf

    # Alice can create a second workspace and automatically becomes its Owner
    created_ws = auth_client.post(
        "/api/workspaces",
        json={"name": "Alice Security Ops"},
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert created_ws.status_code == 201
    ws2 = created_ws.json()
    assert ws2["workspace_slug"] == "alice-security-ops"
    assert ws2["role"] == "owner"

    # Alice can switch to her new workspace
    switched = auth_client.post(
        "/api/auth/workspace",
        json={"workspace_id": ws2["workspace_id"]},
        headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert switched.status_code == 200
    assert switched.json()["active_workspace_id"] == ws2["workspace_id"]

    # Alice CANNOT switch to Bob's workspace or random UUID
    for forbidden_ws_id in [str(ws_bob.workspace_id), str(uuid.uuid4())]:
        denied = auth_client.post(
            "/api/auth/workspace",
            json={"workspace_id": forbidden_ws_id},
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "workspace_access_denied"

    # Direct dependency check rejects spoofed X-Workspace-ID header
    session_row = db_session.scalars(
        select(UserSession).where(UserSession.user_id == alice.id)
    ).first()
    assert session_row is not None
    me_res = auth_client.get("/api/auth/me")
    assert me_res.status_code == 200
    from app.auth.service import resolve_authenticated_session

    auth_ctx = resolve_authenticated_session(
        db_session,
        raw_session_token=auth_client.cookies.get("opsbridge_session"),
        settings=get_settings(),
    )
    resolved_own = get_workspace_membership_context(
        x_workspace_id=str(ws_alice.workspace_id),
        auth_ctx=auth_ctx,
        db=db_session,
    )
    assert resolved_own.workspace_id == ws_alice.workspace_id

    with pytest.raises(WorkspaceAccessError):
        get_workspace_membership_context(
            x_workspace_id=str(ws_bob.workspace_id),
            auth_ctx=auth_ctx,
            db=db_session,
        )


def test_password_change_revokes_other_sessions_and_rotates_current_session(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = create_user(
        db_session,
        email="dave@example.com",
        display_name="Dave Admin",
        password=STRONG_PASSWORD,
        min_password_length=12,
    )
    create_workspace_for_user(db_session, user=user, name="Dave Ops", slug="dave-ops")

    # Simulate two concurrent sessions for Dave (browser 1 & browser 2)
    _login(auth_client, email="dave@example.com", password=STRONG_PASSWORD)
    token_1 = auth_client.cookies.get("opsbridge_session")
    csrf_1 = auth_client.cookies.get("opsbridge_csrf")
    assert token_1 and csrf_1

    with TestClient(fastapi_app) as client_2:
        fastapi_app.dependency_overrides[get_db] = lambda: db_session
        login_2 = _login(client_2, email="dave@example.com", password=STRONG_PASSWORD)
        assert login_2.status_code == 200
        token_2 = client_2.cookies.get("opsbridge_session")
        assert token_2 and token_2 != token_1

        # Password change on session 1 with wrong current password fails 401
        bad_pw = auth_client.post(
            "/api/auth/change-password",
            json={
                "current_password": "WrongCurrentPassword-1!",
                "new_password": SECOND_PASSWORD,
            },
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf_1},
        )
        assert bad_pw.status_code == 401

        # Valid password change succeeds, rotates session 1, and revokes session 2 + old token_1
        ok_pw = auth_client.post(
            "/api/auth/change-password",
            json={
                "current_password": STRONG_PASSWORD,
                "new_password": SECOND_PASSWORD,
            },
            headers={"Origin": TRUSTED_ORIGIN, "X-CSRF-Token": csrf_1},
        )
        assert ok_pw.status_code == 200
        assert ok_pw.json() == {"password_updated": True, "sessions_rotated": True}

        rotated_token_1 = auth_client.cookies.get("opsbridge_session")
        rotated_csrf_1 = auth_client.cookies.get("opsbridge_csrf")
        assert rotated_token_1 and rotated_token_1 != token_1
        assert rotated_csrf_1 and rotated_csrf_1 != csrf_1

        # Rotated session 1 works
        assert auth_client.get("/api/auth/me").status_code == 200
        # Session 2 is immediately revoked!
        assert client_2.get("/api/auth/me").status_code == 401

        # Old token_1 is also revoked (verified via isolated uncookied client)
        with TestClient(fastapi_app) as replay_client:
            replay_client.cookies.set("opsbridge_session", token_1)
            assert replay_client.get("/api/auth/me").status_code == 401

        # Old password no longer works; new password works
        assert (
            _login(auth_client, email="dave@example.com", password=STRONG_PASSWORD).status_code
            == 401
        )
        assert (
            _login(auth_client, email="dave@example.com", password=SECOND_PASSWORD).status_code
            == 200
        )

    # Idle/expired session rejected cleanly
    db_session.expire_all()
    latest_session = db_session.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    ).first()
    assert latest_session is not None
    latest_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert auth_client.get("/api/auth/me").status_code == 401
