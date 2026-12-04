import logging
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import check_database_connection, get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


def _check_knowledge_storage_writable(storage_dir: str) -> tuple[bool, str]:
    target = Path(storage_dir)
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / f".ready-probe-{uuid.uuid4().hex}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True, "ok"
    except OSError as exc:
        return False, f"unavailable ({exc.__class__.__name__})"


def _inspect_schema_revision(db: Session) -> str:
    try:
        row = db.execute(
            text(
                "SELECT version_num FROM alembic_version LIMIT 1"
            )
        ).first()
        return str(row[0]) if row and row[0] else "empty"
    except SQLAlchemyError:
        # Test suites using Base.metadata.create_all may not create alembic_version
        db.rollback()
        return "metadata_managed"


@router.get("/health")
def health_check() -> dict[str, str]:
    """Return service liveness metadata without checking external dependencies."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
    }


@router.get("/health/ready")
def readiness_check(db: Session = Depends(get_db)) -> JSONResponse:
    """Return readiness after verifying PostgreSQL, schema revision, and storage writability."""
    settings = get_settings()

    try:
        check_database_connection(db)
        db_ok = True
        schema_rev = _inspect_schema_revision(db)
    except SQLAlchemyError as exc:
        logger.error("Database readiness check failed: %s", exc.__class__.__name__)
        db_ok = False
        schema_rev = "unknown"

    storage_ok, storage_status = _check_knowledge_storage_writable(
        settings.knowledge_storage_dir
    )
    if not storage_ok:
        logger.error("Knowledge storage readiness check failed: %s", storage_status)

    checks = {
        "database": "ok" if db_ok else "unavailable",
        "knowledge_storage": storage_status,
        "schema_revision": schema_rev,
        "llm_configured": bool(settings.llm_provider and settings.llm_api_key),
        "embedding_configured": bool(
            settings.embedding_provider and settings.embedding_api_key
        ),
    }

    if not db_ok or not storage_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": checks["database"],
                "service": settings.app_name,
                "environment": settings.app_env,
                "checks": checks,
                "detail": "One or more critical readiness checks failed.",
            },
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ready",
            "database": "ok",
            "service": settings.app_name,
            "environment": settings.app_env,
            "checks": checks,
        },
    )
