import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.api.health import router as health_router
from app.api.routes.approvals import router as approvals_router
from app.api.routes.auth import auth_error_response, router as auth_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.governance import router as governance_router
from app.api.routes.executions import router as executions_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.requests import router as requests_router
from app.api.routes.workflow import router as workflow_router
from app.api.routes.workspaces import router as workspaces_router
from app.auth.service import AuthServiceError
from app.core.config import get_settings
from app.core.observability import (
    configure_logging,
    reset_request_context,
    set_request_context,
)

access_logger = logging.getLogger("opsbridge.access")


def _resolve_correlation_id(raw_header: str | None) -> str:
    if raw_header:
        cleaned = raw_header.strip()
        try:
            return str(uuid.UUID(cleaned))
        except ValueError:
            pass
    return str(uuid.uuid4())


def create_app() -> FastAPI:
    """Create and configure the OpsBridge AI FastAPI application."""
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        json_format=settings.effective_log_json,
    )

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
    )

    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_hosts_list,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-CSRF-Token",
            "X-Workspace-ID",
            "Idempotency-Key",
            "X-Correlation-ID",
            "Authorization",
        ],
        expose_headers=["X-Correlation-ID"],
    )

    @application.middleware("http")
    async def observability_and_security_middleware(
        request: Request,
        call_next,
    ) -> Response:
        correlation_id = _resolve_correlation_id(
            request.headers.get("X-Correlation-ID")
        )
        ctx_tokens = set_request_context(correlation_id=correlation_id)
        start = time.perf_counter()

        try:
            content_type = (request.headers.get("Content-Type") or "").lower()
            content_length_raw = request.headers.get("Content-Length")
            if (
                content_length_raw
                and "multipart/form-data" not in content_type
            ):
                try:
                    content_length = int(content_length_raw)
                except ValueError:
                    content_length = -1
                if content_length > settings.max_json_body_bytes:
                    response: Response = JSONResponse(
                        status_code=413,
                        content={
                            "detail": "Request payload exceeds maximum allowed size.",
                            "error_code": "payload_too_large",
                        },
                    )
                    response.headers["X-Correlation-ID"] = correlation_id
                    return response

            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)

            response.headers["X-Correlation-ID"] = correlation_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault(
                "Referrer-Policy",
                "strict-origin-when-cross-origin",
            )
            response.headers.setdefault(
                "Permissions-Policy",
                "geolocation=(), microphone=(), camera=()",
            )
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
            if request.url.path.startswith("/api/"):
                response.headers.setdefault("Cache-Control", "no-store")
            if (
                settings.effective_session_cookie_secure
                and settings.hsts_max_age_seconds > 0
            ):
                response.headers.setdefault(
                    "Strict-Transport-Security",
                    f"max-age={settings.hsts_max_age_seconds}; includeSubDomains",
                )

            access_logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            return response
        finally:
            reset_request_context(ctx_tokens)

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(requests_router)
    application.include_router(knowledge_router)
    application.include_router(workflow_router)
    application.include_router(approvals_router)
    application.include_router(executions_router)
    application.include_router(workspaces_router)
    application.include_router(dashboard_router)
    application.include_router(governance_router)

    @application.exception_handler(AuthServiceError)
    def handle_auth_service_error(
        _request: Request,
        exc: AuthServiceError,
    ) -> JSONResponse:
        return auth_error_response(exc)

    @application.get("/", tags=["root"])
    def read_root() -> dict[str, str]:
        """Return basic application identification."""
        return {
            "name": settings.app_name,
            "status": "ok",
            "environment": settings.app_env,
        }

    return application


app = create_app()
