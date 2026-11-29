from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.health import router as health_router
from app.api.routes.approvals import router as approvals_router
from app.api.routes.auth import auth_error_response, router as auth_router
from app.api.routes.executions import router as executions_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.requests import router as requests_router
from app.api.routes.workflow import router as workflow_router
from app.auth.service import AuthServiceError
from app.core.config import get_settings


def create_app() -> FastAPI:
    """Create and configure the OpsBridge AI FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(requests_router)
    application.include_router(knowledge_router)
    application.include_router(workflow_router)
    application.include_router(approvals_router)
    application.include_router(executions_router)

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
