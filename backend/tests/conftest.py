from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app as fastapi_app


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
                "TRUNCATE TABLE user_sessions, workspace_memberships, workspaces, users, execution_audit_logs, tool_executions, approval_audit_logs, approval_requests, request_workflow_runs, knowledge_chunks, knowledge_documents, knowledge_index_metadata, requests"
            )
        )

    session = SessionTesting()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def request_client(db_session: Session) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the isolated opsbridge_test session."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(fastapi_app) as client:
            yield client
    finally:
        fastapi_app.dependency_overrides.clear()
