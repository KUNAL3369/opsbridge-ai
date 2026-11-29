from app.api.routes.approvals import router as approvals_router
from app.api.routes.auth import router as auth_router
from app.api.routes.executions import router as executions_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.requests import router as requests_router
from app.api.routes.workflow import router as workflow_router

__all__ = [
    "approvals_router",
    "auth_router",
    "executions_router",
    "knowledge_router",
    "requests_router",
    "workflow_router",
]
