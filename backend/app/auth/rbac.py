"""Centralized Role-Based Access Control (RBAC) policy for OpsBridge AI (OPS-009C)."""

import enum

from app.models.auth import WorkspaceRole


class Permission(str, enum.Enum):
    """Granular workspace-scoped permissions enforced server-side."""

    REQUEST_READ = "request:read"
    REQUEST_CREATE = "request:create"
    REQUEST_UPDATE = "request:update"
    REQUEST_ANALYZE = "request:analyze"

    KNOWLEDGE_READ = "knowledge:read"
    KNOWLEDGE_SEARCH = "knowledge:search"
    KNOWLEDGE_UPLOAD = "knowledge:upload"
    KNOWLEDGE_DELETE = "knowledge:delete"

    WORKFLOW_READ = "workflow:read"
    WORKFLOW_RUN = "workflow:run"

    APPROVAL_READ = "approval:read"
    APPROVAL_CREATE = "approval:create"
    APPROVAL_DECIDE = "approval:decide"
    APPROVAL_CANCEL = "approval:cancel"

    TOOL_READ = "tool:read"
    EXECUTION_READ = "execution:read"
    EXECUTION_RUN_READ_ONLY = "execution:run_read_only"
    EXECUTION_RUN_WRITE = "execution:run_write"
    EXECUTION_RUN_EXTERNAL_WRITE = "execution:run_external_write"
    EXECUTION_RECOVER = "execution:recover"

    WORKSPACE_SETTINGS_UPDATE = "workspace:settings_update"
    WORKSPACE_INTEGRATIONS_MANAGE = "workspace:integrations_manage"
    WORKSPACE_MEMBER_READ = "workspace:member_read"
    WORKSPACE_MEMBER_MANAGE = "workspace:member_manage"
    WORKSPACE_INVITE_MANAGE = "workspace:invite_manage"
    WORKSPACE_TRANSFER_OWNER = "workspace:transfer_owner"


_VIEWER_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.REQUEST_READ,
        Permission.KNOWLEDGE_READ,
        Permission.KNOWLEDGE_SEARCH,
        Permission.WORKFLOW_READ,
        Permission.APPROVAL_READ,
        Permission.TOOL_READ,
        Permission.EXECUTION_READ,
    }
)

_MEMBER_PERMISSIONS: frozenset[Permission] = _VIEWER_PERMISSIONS | frozenset(
    {
        Permission.REQUEST_CREATE,
        Permission.REQUEST_UPDATE,
        Permission.REQUEST_ANALYZE,
        Permission.KNOWLEDGE_UPLOAD,
        Permission.WORKFLOW_RUN,
        Permission.APPROVAL_CREATE,
        Permission.APPROVAL_CANCEL,
        Permission.EXECUTION_RUN_READ_ONLY,
        Permission.WORKSPACE_MEMBER_READ,
    }
)

_ADMIN_PERMISSIONS: frozenset[Permission] = _MEMBER_PERMISSIONS | frozenset(
    {
        Permission.KNOWLEDGE_DELETE,
        Permission.APPROVAL_DECIDE,
        Permission.EXECUTION_RUN_WRITE,
        Permission.EXECUTION_RUN_EXTERNAL_WRITE,
        Permission.EXECUTION_RECOVER,
        Permission.WORKSPACE_MEMBER_MANAGE,
        Permission.WORKSPACE_INVITE_MANAGE,
    }
)

_OWNER_PERMISSIONS: frozenset[Permission] = _ADMIN_PERMISSIONS | frozenset(
    {
        Permission.WORKSPACE_SETTINGS_UPDATE,
        Permission.WORKSPACE_INTEGRATIONS_MANAGE,
        Permission.WORKSPACE_TRANSFER_OWNER,
    }
)

ROLE_PERMISSIONS: dict[WorkspaceRole, frozenset[Permission]] = {
    WorkspaceRole.VIEWER: _VIEWER_PERMISSIONS,
    WorkspaceRole.MEMBER: _MEMBER_PERMISSIONS,
    WorkspaceRole.ADMIN: _ADMIN_PERMISSIONS,
    WorkspaceRole.OWNER: _OWNER_PERMISSIONS,
}


def get_permissions_for_role(role: WorkspaceRole) -> frozenset[Permission]:
    """Return immutable permission set granted to a workspace role."""
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: WorkspaceRole, permission: Permission) -> bool:
    """Return True if the workspace role holds the required permission."""
    return permission in get_permissions_for_role(role)
