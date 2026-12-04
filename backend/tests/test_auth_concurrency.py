"""OPS-010A: PostgreSQL auth concurrency, shared rate limiting, and trusted proxy tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import threading

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.dependencies import extract_client_ip
from app.auth.security import (
    PostgresRateLimiter,
    SlidingWindowRateLimiter,
    derive_bucket_key,
    hash_password,
    postgres_rate_limiter,
)
from app.auth.service import (
    AuthenticatedSessionContext,
    InvalidCredentialsError,
    RateLimitExceededError,
    RateLimitServiceUnavailableError,
    authenticate_and_create_session,
    change_password_and_rotate_session,
    create_user,
    create_workspace_for_user,
)
from app.core.config import Settings, get_settings
from app.models.auth import RateLimitBucket, User, UserSession


def _make_local_settings(
    *,
    auth_ip_rate_limit_attempts: int = 50,
    auth_max_failed_attempts: int = 5,
    trusted_proxy_cidrs: str = "",
) -> Settings:
    return Settings(
        app_env="test",
        auth_rate_limit_backend="postgres",
        auth_ip_rate_limit_attempts=auth_ip_rate_limit_attempts,
        auth_ip_rate_limit_window_seconds=300,
        auth_max_failed_attempts=auth_max_failed_attempts,
        auth_lockout_minutes=15,
        trusted_proxy_cidrs=trusted_proxy_cidrs,
    )


def test_concurrent_failed_logins_do_not_lose_increments_and_enforce_lockout(
    db_session: Session,
    test_engine: Engine,
) -> None:
    """Concurrent wrong-password logins across separate connections increment atomically and lock out."""
    settings = _make_local_settings(
        auth_ip_rate_limit_attempts=100,
        auth_max_failed_attempts=5,
    )
    user = create_user(
        db_session,
        email="race-lockout@example.com",
        display_name="Race User",
        password="Correct-Password-99!",
        min_password_length=12,
    )
    create_workspace_for_user(db_session, user=user, name="Race WS", slug="race-ws")

    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    barrier = threading.Barrier(4)

    def attempt_bad_login() -> str:
        with SessionFactory() as local_db:
            barrier.wait(timeout=10)
            try:
                authenticate_and_create_session(
                    local_db,
                    email="race-lockout@example.com",
                    password="Wrong-Password-123!",
                    settings=settings,
                    client_ip="198.51.100.10",
                    user_agent="pytest-thread",
                )
            except InvalidCredentialsError:
                return "rejected"
            return "unexpected_ok"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: attempt_bad_login(), range(4)))
    assert results == ["rejected"] * 4

    db_session.expire_all()
    persisted = db_session.get(User, user.id)
    assert persisted is not None
    assert persisted.failed_login_attempts == 4
    assert persisted.locked_until is None

    # 5th failure crosses threshold cleanly and triggers lockout
    with pytest.raises(InvalidCredentialsError):
        authenticate_and_create_session(
            db_session,
            email="race-lockout@example.com",
            password="Wrong-Password-123!",
            settings=settings,
            client_ip="198.51.100.10",
            user_agent="pytest",
        )
    db_session.expire_all()
    persisted = db_session.get(User, user.id)
    assert persisted is not None
    assert persisted.failed_login_attempts == 5
    assert persisted.locked_until is not None

    # Even with correct password while locked, login stays blocked
    with pytest.raises(InvalidCredentialsError):
        authenticate_and_create_session(
            db_session,
            email="race-lockout@example.com",
            password="Correct-Password-99!",
            settings=settings,
            client_ip="198.51.100.10",
            user_agent="pytest",
        )


def test_password_change_racing_with_stale_login_prevents_surviving_session(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An in-flight login verifying an old password cannot mint a session after password change commits."""
    settings = _make_local_settings(auth_ip_rate_limit_attempts=50)
    old_pw = "Original-Strong-Pass-11!"
    new_pw = "Rotated-Strong-Pass-22!"
    user = create_user(
        db_session,
        email="race-pw@example.com",
        display_name="Race PW User",
        password=old_pw,
        min_password_length=12,
    )
    create_workspace_for_user(db_session, user=user, name="PW WS", slug="pw-ws")

    # Establish an initial authenticated session to perform change_password_and_rotate_session
    _, sess_tok, _ = authenticate_and_create_session(
        db_session,
        email="race-pw@example.com",
        password=old_pw,
        settings=settings,
        client_ip="198.51.100.20",
        user_agent="session-1",
    )
    session_row = db_session.scalars(
        select(UserSession).where(UserSession.user_id == user.id)
    ).first()
    assert session_row is not None
    assert sess_tok

    in_argon2 = threading.Event()
    allow_commit_phase = threading.Event()

    import app.auth.service as auth_service_mod

    orig_verify = auth_service_mod.verify_password

    def pausing_verify(plain: str, pw_hash: str) -> bool:
        ok = orig_verify(plain, pw_hash)
        # Only pause inside the concurrent login attempt using old_pw
        if plain == old_pw and threading.current_thread().name.startswith("ThreadPoolExecutor"):
            in_argon2.set()
            allow_commit_phase.wait(timeout=10)
        return ok

    monkeypatch.setattr(auth_service_mod, "verify_password", pausing_verify)

    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    login_outcome: list[str] = []

    def stale_login_worker() -> None:
        with SessionFactory() as thread_db:
            try:
                authenticate_and_create_session(
                    thread_db,
                    email="race-pw@example.com",
                    password=old_pw,
                    settings=settings,
                    client_ip="198.51.100.21",
                    user_agent="stale-thread",
                )
                login_outcome.append("succeeded")
            except InvalidCredentialsError:
                login_outcome.append("rejected")

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(stale_login_worker)
        assert in_argon2.wait(timeout=10)

        # Password change commits while the concurrent login finished verifying the OLD password!
        auth_ctx = AuthenticatedSessionContext(
            user=user,
            session=session_row,
            workspaces=[],
            active_workspace=None,
        )
        rotated_tok, _ = change_password_and_rotate_session(
            db_session,
            auth_ctx=auth_ctx,
            current_password=old_pw,
            new_password=new_pw,
            settings=settings,
            client_ip="198.51.100.22",
            user_agent="pw-changer",
        )
        assert rotated_tok != sess_tok

        # Release stale login into Phase 3 FOR UPDATE check
        allow_commit_phase.set()
        future.result(timeout=10)

    assert login_outcome == ["rejected"]
    db_session.expire_all()
    active_sessions = db_session.scalars(
        select(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
    ).all()
    # Only the rotated session created by change_password_and_rotate_session survives
    assert len(active_sessions) == 1
    assert active_sessions[0].ip_address == "198.51.100.22"


def test_argon2_verification_does_not_hold_user_row_lock(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirm User row lock is NOT held while Argon2id password verification runs."""
    settings = _make_local_settings(auth_ip_rate_limit_attempts=50)
    user = create_user(
        db_session,
        email="nonblocking@example.com",
        display_name="Nonblocking",
        password="Correct-Password-88!",
        min_password_length=12,
    )

    entered_verify = threading.Event()
    release_verify = threading.Event()
    import app.auth.service as auth_service_mod

    orig_verify = auth_service_mod.verify_password

    def slow_verify(plain: str, pw_hash: str) -> bool:
        entered_verify.set()
        release_verify.wait(timeout=10)
        return orig_verify(plain, pw_hash)

    monkeypatch.setattr(auth_service_mod, "verify_password", slow_verify)
    SessionFactory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def run_login() -> None:
        with SessionFactory() as local_db:
            authenticate_and_create_session(
                local_db,
                email="nonblocking@example.com",
                password="Correct-Password-88!",
                settings=settings,
                client_ip="198.51.100.30",
                user_agent="slow-argon2",
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(run_login)
        assert entered_verify.wait(timeout=10)
        # Another DB connection can acquire FOR UPDATE NOWAIT cleanly while Argon2id runs
        with test_engine.begin() as conn:
            locked = conn.execute(
                text("SELECT id FROM users WHERE id = :uid FOR UPDATE NOWAIT"),
                {"uid": user.id},
            ).scalar_one()
            assert locked == user.id
        release_verify.set()
        fut.result(timeout=10)


def test_shared_postgres_rate_limiter_across_instances_and_cleanup(
    test_engine: Engine,
    db_session: Session,
) -> None:
    """Independent PostgresRateLimiter instances and DB engines share throttling state and purge expired buckets."""
    second_engine = create_engine(test_engine.url, pool_pre_ping=True)
    limiter_worker_a = PostgresRateLimiter()
    limiter_worker_b = PostgresRateLimiter()
    try:
        # Simulate alternating multi-worker / multi-instance hits on separate engines
        for idx in range(4):
            target_limiter = limiter_worker_a if idx % 2 == 0 else limiter_worker_b
            target_engine = test_engine if idx % 2 == 0 else second_engine
            decision = target_limiter.check_and_record(
                target_engine,
                scope="login_ip",
                raw_key="203.0.113.55",
                limit=4,
                window_seconds=120,
            )
            assert decision.allowed is True

        blocked = limiter_worker_b.check_and_record(
            second_engine,
            scope="login_ip",
            raw_key="203.0.113.55",
            limit=4,
            window_seconds=120,
        )
        assert blocked.allowed is False
        assert blocked.retry_after_seconds >= 1

        # Raw IP PII is never persisted directly inside bucket_key
        stored_key = derive_bucket_key("login_ip", "203.0.113.55")
        assert "203.0.113.55" not in stored_key
        row = db_session.get(RateLimitBucket, stored_key)
        assert row is not None

        # Expired buckets reset cleanly and are purged to keep storage bounded
        db_session.add(
            RateLimitBucket(
                bucket_key="login_ip:stale-expired-bucket",
                scope="login_ip",
                window_started_at=datetime.now(UTC) - timedelta(hours=2),
                hit_count=3,
                expires_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        db_session.commit()
        deleted = limiter_worker_a.purge_expired(test_engine)
        assert deleted == 1
        assert db_session.get(RateLimitBucket, "login_ip:stale-expired-bucket") is None

        # Past-expiration window for existing key resets back to hit_count = 1
        future_ts = datetime.now(UTC) + timedelta(seconds=300)
        reset_decision = limiter_worker_a.check_and_record(
            test_engine,
            scope="login_ip",
            raw_key="203.0.113.55",
            limit=4,
            window_seconds=120,
            now=future_ts,
        )
        assert reset_decision.allowed is True
        assert reset_decision.current_hits == 1
    finally:
        second_engine.dispose()


def test_memory_rate_limiter_bounds_keys_and_postgres_limiter_fails_closed(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-memory fallback evicts stale keys and shared limiter fails closed (503) on DB errors."""
    mem_limiter = SlidingWindowRateLimiter(max_keys=5)
    for i in range(12):
        assert mem_limiter.check_and_record(
            f"ip-{i}",
            limit=2,
            window_seconds=60,
        )
    assert len(mem_limiter._events) <= 5

    # Simulate PostgreSQL outage -> must fail closed with 503 + Retry-After, never silently bypass
    def _raise_backend_error(*_args, **_kwargs):
        from app.auth.security import RateLimitBackendError

        raise RateLimitBackendError("down")

    monkeypatch.setattr(postgres_rate_limiter, "check_and_record", _raise_backend_error)
    settings = _make_local_settings()
    with pytest.raises(RateLimitServiceUnavailableError) as exc_info:
        authenticate_and_create_session(
            db_session,
            email="anyone@example.com",
            password="AnyPassword-123!",
            settings=settings,
            client_ip="203.0.113.77",
            user_agent="pytest",
        )
    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after_seconds >= 1


def test_login_and_invitation_429_include_retry_after_and_fail_closed_response(
    unauthenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rate limit and backend unavailability responses return 429/503 with Retry-After header."""
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_ip_rate_limit_attempts", 3)
    for idx in range(3):
        res = unauthenticated_client.post(
            "/api/auth/login",
            json={"email": f"u{idx}@example.com", "password": "WrongPassword-99!"},
            headers={"Origin": "http://localhost:5173"},
        )
        assert res.status_code == 401

    limited = unauthenticated_client.post(
        "/api/auth/login",
        json={"email": "u4@example.com", "password": "WrongPassword-99!"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert limited.status_code == 429
    assert limited.json()["error_code"] == "rate_limit_exceeded"
    assert int(limited.headers["Retry-After"]) >= 1

    # Invitation acceptance also shares throttling protections
    for idx in range(3):
        inv_res = unauthenticated_client.post(
            "/api/auth/accept-invitation",
            json={"token": f"bogus-invitation-token-{idx}"},
            headers={"Origin": "http://localhost:5173"},
        )
        assert inv_res.status_code == 404

    inv_limited = unauthenticated_client.post(
        "/api/auth/accept-invitation",
        json={"token": "bogus-invitation-token-blocked"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert inv_limited.status_code == 429
    assert int(inv_limited.headers["Retry-After"]) >= 1


def test_trusted_proxy_ip_extraction_prevents_spoofing_and_supports_ipv6() -> None:
    """Reject spoofed headers from untrusted peers and resolve multi-hop IPv4/IPv6 proxy chains."""
    untrusted_settings = _make_local_settings(trusted_proxy_cidrs="")
    spoof_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.5"),
        headers={"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8"},
    )
    assert extract_client_ip(spoof_req, untrusted_settings) == "198.51.100.5"

    # Untrusted peer cannot spoof even when trusted_proxy_cidrs is populated for internal Nginx
    proxy_settings = _make_local_settings(
        trusted_proxy_cidrs="10.0.0.0/8, 172.16.0.0/12, fd00::/8"
    )
    direct_spoof = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.99"),
        headers={"X-Forwarded-For": "127.0.0.1"},
    )
    assert extract_client_ip(direct_spoof, proxy_settings) == "203.0.113.99"

    # Trusted multi-hop IPv4 proxy strips trusted hops right-to-left (client spoof + CDN + Nginx)
    multi_hop_v4 = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"X-Forwarded-For": "9.9.9.9, 198.51.100.44, 10.1.2.3"},
    )
    assert extract_client_ip(multi_hop_v4, proxy_settings) == "198.51.100.44"

    # Trusted IPv6 proxy chain resolves client IPv6 cleanly
    multi_hop_v6 = SimpleNamespace(
        client=SimpleNamespace(host="fd00::10"),
        headers={"X-Forwarded-For": "2001:db8::42, fd00::2"},
    )
    assert extract_client_ip(multi_hop_v6, proxy_settings) == "2001:db8::42"

    # Production config rejects memory backend and wildcard trusted proxy CIDRs
    base_prod = {
        "APP_ENV": "production",
        "POSTGRES_PASSWORD": "Strong-Prod-Password-1!",
        "DATABASE_URL": "postgresql+psycopg://opsbridge:Strong-Prod-Password-1!@db:5432/opsbridge",
        "CORS_ORIGINS": "https://ops.example.com",
        "ALLOWED_HOSTS": "ops.example.com",
        "SESSION_COOKIE_SECURE": True,
    }
    with pytest.raises(ValidationError, match="auth_rate_limit_backend"):
        Settings(**{**base_prod, "AUTH_RATE_LIMIT_BACKEND": "memory"})
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(**{**base_prod, "TRUSTED_PROXY_CIDRS": "0.0.0.0/0"})
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(**{**base_prod, "TRUSTED_PROXY_CIDRS": "::/0"})
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(**{**base_prod, "TRUSTED_PROXY_CIDRS": "*"})
