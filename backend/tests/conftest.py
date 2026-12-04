from collections.abc import Generator
import os
import uuid

# Ensure automated tests never send real external emails or WhatsApp messages from local .env
os.environ["EMAIL_PROVIDER"] = "disabled"
os.environ["WHATSAPP_PROVIDER"] = "disabled"
os.environ["TOOLS_EXTERNAL_EMAIL_ENABLED"] = "false"
os.environ["TOOLS_EXTERNAL_WHATSAPP_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.auth.dependencies import ActorContext
from app.auth.security import hash_password, login_ip_rate_limiter, postgres_rate_limiter
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app as fastapi_app
from app.models.auth import User, Workspace, WorkspaceMembership, WorkspaceRole

TEST_ORIGIN = "http://localhost:5173"
_PREHASHED_TEST_PASSWORD = hash_password("Test-Suite-Password-99!")


def ensure_default_workspace(db: Session) -> Workspace:
    """Create or fetch the deterministic default test workspace inside opsbridge_test."""
    ws = db.scalars(select(Workspace).where(Workspace.slug == "default")).first()
    if ws is None:
        ws = Workspace(
            slug="default",
            name="Default Test Workspace",
            is_active=True,
        )
        db.add(ws)
        db.commit()
        db.refresh(ws)
    return ws


def create_authenticated_client_for_workspace(
    db_session: Session,
    *,
    email: str,
    display_name: str,
    workspace: Workspace,
    role: WorkspaceRole = WorkspaceRole.OWNER,
) -> TestClient:
    """Create an active user, bind workspace membership, and log in via TestClient."""
    user = db_session.scalars(select(User).where(User.email == email.lower())).first()
    if user is None:
        user = User(
            email=email.lower(),
            display_name=display_name,
            password_hash=_PREHASHED_TEST_PASSWORD,
            is_active=True,
        )
        db_session.add(user)
        db_session.flush()

    membership = db_session.scalars(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace.id,
            WorkspaceMembership.user_id == user.id,
        )
    ).first()
    if membership is None:
        db_session.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=user.id,
                role=role,
                is_default=True,
            )
        )
    db_session.commit()

    login_ip_rate_limiter.reset()
    postgres_rate_limiter.reset(db_session.get_bind())
    client = TestClient(fastapi_app)
    res = client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "Test-Suite-Password-99!"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert res.status_code == 200, res.text
    csrf_token = client.cookies.get("opsbridge_csrf")
    assert csrf_token
    client.headers.update(
        {
            "Origin": TEST_ORIGIN,
            "X-CSRF-Token": csrf_token,
            "X-Workspace-ID": str(workspace.id),
        }
    )
    return client


def create_actor_context_for_workspace(
    db_session: Session,
    *,
    email: str,
    display_name: str,
    workspace: Workspace,
    role: WorkspaceRole = WorkspaceRole.OWNER,
) -> ActorContext:
    """Ensure a persisted User + WorkspaceMembership exists and build a verified ActorContext."""
    user = db_session.scalars(select(User).where(User.email == email.lower())).first()
    if user is None:
        user = User(
            email=email.lower(),
            display_name=display_name,
            password_hash=_PREHASHED_TEST_PASSWORD,
            is_active=True,
        )
        db_session.add(user)
        db_session.flush()

    membership = db_session.scalars(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace.id,
            WorkspaceMembership.user_id == user.id,
        )
    ).first()
    if membership is None:
        membership = WorkspaceMembership(
            workspace_id=workspace.id,
            user_id=user.id,
            role=role,
            is_default=True,
        )
        db_session.add(membership)
    db_session.commit()
    return ActorContext(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        workspace_id=workspace.id,
        workspace_slug=workspace.slug,
        workspace_name=workspace.name,
        role=membership.role,
        is_default=membership.is_default,
    )


def _verify_safe_test_database_url() -> str:
    """Validate that tests target opsbridge_test and never the development database."""
    settings = get_settings()
    dev_url = make_url(settings.effective_database_url)
    test_url = make_url(settings.effective_test_database_url)

    if not test_url.database:
        raise RuntimeError("Test database URL must specify a database name.")
    if test_url.database != "opsbridge_test":
        raise RuntimeError(
            f"Refusing destructive test setup against '{test_url.database}'; "
            "expected 'opsbridge_test'."
        )
    if test_url.database == dev_url.database:
        raise RuntimeError(
            "Test database name matches development database name; aborting."
        )
    return settings.effective_test_database_url


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    """Provide an isolated PostgreSQL engine targeting opsbridge_test with pgvector."""
    safe_url = _verify_safe_test_database_url()
    engine = create_engine(safe_url, pool_pre_ping=True)

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        ext = conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one_or_none()
        if ext != "vector":
            raise RuntimeError("pgvector extension is not available in opsbridge_test.")

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    """Yield an isolated database session and clean all tables between tests."""
    SessionTesting = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE otp_challenges, password_recovery_tokens, workspace_integration_policies, notification_preferences, notification_deliveries, rate_limit_buckets, workspace_invitations, user_sessions, workspace_memberships, workspaces, users, execution_audit_logs, tool_executions, approval_audit_logs, approval_requests, request_workflow_runs, knowledge_chunks, knowledge_documents, knowledge_index_metadata, requests"
            )
        )

    session = SessionTesting()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def default_workspace(db_session: Session) -> Workspace:
    """Ensure the default test workspace exists for isolated single-workspace tests."""
    return ensure_default_workspace(db_session)


@pytest.fixture()
def unauthenticated_client(db_session: Session) -> Generator[TestClient, None, None]:
    """Provide an unauthenticated FastAPI TestClient wired to opsbridge_test."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(fastapi_app) as client:
            yield client
    finally:
        fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def request_client(
    db_session: Session,
    default_workspace: Workspace,
) -> Generator[TestClient, None, None]:
    """Provide an authenticated TestClient scoped to default_workspace with CSRF/Origin."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        with create_authenticated_client_for_workspace(
            db_session,
            email=f"test-owner-{uuid.uuid4().hex[:8]}@example.com",
            display_name="Test Owner",
            workspace=default_workspace,
            role=WorkspaceRole.OWNER,
        ) as client:
            yield client
    finally:
        fastapi_app.dependency_overrides.clear()
