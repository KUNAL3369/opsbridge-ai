from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import get_db
from app.main import app

client = TestClient(app)


def test_read_root_returns_service_info() -> None:
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "OpsBridge AI"
    assert data["status"] == "ok"


def test_health_check_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "OpsBridge AI"


def test_settings_parse_cors_origins() -> None:
    settings = Settings(cors_origins="http://localhost:5173, http://127.0.0.1:5173")
    assert settings.cors_origins_list == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_readiness_check_returns_ready_when_database_is_reachable() -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "ok"
    assert data["service"] == "OpsBridge AI"


def test_readiness_check_returns_503_and_liveness_stays_ok_when_db_fails(
    monkeypatch,
) -> None:
    def failing_check(_db: Session) -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def fake_get_db() -> Generator[object, None, None]:
        yield object()

    app.dependency_overrides[get_db] = fake_get_db
    monkeypatch.setattr("app.api.health.check_database_connection", failing_check)
    try:
        liveness_response = client.get("/health")
        assert liveness_response.status_code == 200
        assert liveness_response.json()["status"] == "ok"

        readiness_response = client.get("/health/ready")
        assert readiness_response.status_code == 503
        data = readiness_response.json()
        assert data["status"] == "not_ready"
        assert data["database"] == "unavailable"
        assert "postgresql" not in str(data).lower()
    finally:
        app.dependency_overrides.clear()
