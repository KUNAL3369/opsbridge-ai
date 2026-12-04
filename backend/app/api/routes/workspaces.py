"""Workspace & member administration routes enforcing OPS-009C RBAC."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    ActorContext,
    get_workspace_membership_context,
    get_workspace_mutation_context,
    require_permission,
)
from app.auth.rbac import Permission
from app.auth.schemas import (
    NotificationPreferenceResponse,
    NotificationPreferenceUpdateRequest,
    WorkspaceCurrentResponse,
    WorkspaceIntegrationPolicyResponse,
    WorkspaceIntegrationPolicyUpdateRequest,
    WorkspaceInvitationCreatedResponse,
    WorkspaceInvitationCreateRequest,
    WorkspaceInvitationListResponse,
    WorkspaceInvitationResponse,
    WorkspaceMemberListResponse,
    WorkspaceMemberResponse,
    WorkspaceMemberRoleUpdateRequest,
    WorkspaceMembershipSummary,
    WorkspaceTransferOwnershipRequest,
    WorkspaceUpdateRequest,
)
from app.auth.service import AuthenticatedSessionContext
from app.auth.dependencies import get_current_session, require_authenticated_mutation
from app.auth.workspace_admin import (
    create_workspace_invitation,
    get_current_workspace_details,
    get_workspace_integration_policy,
    list_workspace_invitations,
    list_workspace_members,
    reissue_workspace_invitation,
    remove_workspace_member,
    revoke_workspace_invitation,
    set_default_workspace,
    transfer_workspace_ownership,
    update_current_workspace,
    update_workspace_integration_policy,
    update_workspace_member_role,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.notifications.service import get_or_update_member_notification_preferences

router = APIRouter(prefix="/api/workspaces/current", tags=["workspace-admin"])


@router.get(
    "",
    response_model=WorkspaceCurrentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get active workspace details, caller role, and permissions",
)
def get_current_workspace_endpoint(
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceCurrentResponse:
    """Return active workspace metadata and server-derived permission list."""
    return get_current_workspace_details(db, actor=actor)


@router.patch(
    "",
    response_model=WorkspaceCurrentResponse,
    status_code=status.HTTP_200_OK,
    summary="Update active workspace name or slug (Owner only)",
)
def update_current_workspace_endpoint(
    payload: WorkspaceUpdateRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_SETTINGS_UPDATE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceCurrentResponse:
    """Update workspace metadata inside the active tenant boundary."""
    return update_current_workspace(
        db,
        actor=actor,
        name=payload.name,
        slug=payload.slug,
    )


@router.post(
    "/default",
    response_model=WorkspaceCurrentResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark the active workspace as the current user's default workspace",
)
def set_default_workspace_endpoint(
    actor: ActorContext = Depends(
        require_permission(Permission.REQUEST_READ, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceCurrentResponse:
    """Set active workspace as the authenticated caller's default membership."""
    return set_default_workspace(db, actor=actor)


@router.get(
    "/members",
    response_model=WorkspaceMemberListResponse,
    status_code=status.HTTP_200_OK,
    summary="List active workspace members and their RBAC roles",
)
def list_workspace_members_endpoint(
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_MEMBER_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceMemberListResponse:
    """Return persisted members for the active workspace."""
    items, total = list_workspace_members(db, workspace_id=actor.workspace_id)
    return WorkspaceMemberListResponse(items=items, total=total)


@router.patch(
    "/members/{user_id}",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a workspace member's RBAC role",
)
def update_workspace_member_role_endpoint(
    user_id: uuid.UUID,
    payload: WorkspaceMemberRoleUpdateRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_MEMBER_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceMemberResponse:
    """Update a non-Owner member's role following Owner/Admin hierarchy rules."""
    return update_workspace_member_role(
        db,
        actor=actor,
        target_user_id=user_id,
        new_role=payload.role,
    )


@router.delete(
    "/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a non-Owner member from the active workspace",
)
def remove_workspace_member_endpoint(
    user_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_MEMBER_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> Response:
    """Remove persisted workspace membership and clear open session active_workspace_id."""
    remove_workspace_member(db, actor=actor, target_user_id=user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/transfer-ownership",
    response_model=WorkspaceMemberListResponse,
    status_code=status.HTTP_200_OK,
    summary="Transfer workspace Owner role to another active member (Owner only)",
)
def transfer_ownership_endpoint(
    payload: WorkspaceTransferOwnershipRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_TRANSFER_OWNER, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceMemberListResponse:
    """Atomically transfer Owner privileges and demote previous Owner to Admin."""
    items, total = transfer_workspace_ownership(
        db,
        actor=actor,
        target_user_id=payload.target_user_id,
    )
    return WorkspaceMemberListResponse(items=items, total=total)


@router.post(
    "/invitations",
    response_model=WorkspaceInvitationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a controlled single-use workspace invitation token",
)
def create_invitation_endpoint(
    payload: WorkspaceInvitationCreateRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_INVITE_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkspaceInvitationCreatedResponse:
    """Create a hashed invitation token and optionally dispatch invitation email."""
    return create_workspace_invitation(
        db,
        actor=actor,
        email=payload.email,
        role=payload.role,
        expires_in_hours=payload.expires_in_hours,
        settings=settings,
    )


@router.post(
    "/invitations/{invitation_id}/reissue",
    response_model=WorkspaceInvitationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Revoke a pending invitation and issue a fresh token + email delivery",
)
def reissue_invitation_endpoint(
    invitation_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_INVITE_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkspaceInvitationCreatedResponse:
    """Reissue an unaccepted invitation cleanly with a new hashed token."""
    return reissue_workspace_invitation(
        db,
        actor=actor,
        invitation_id=invitation_id,
        settings=settings,
    )


@router.get(
    "/notification-preferences",
    response_model=NotificationPreferenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get active user's workspace notification preferences",
)
def get_notification_preferences_endpoint(
    ws: WorkspaceMembershipSummary = Depends(get_workspace_membership_context),
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> NotificationPreferenceResponse:
    """Return active workspace notification preferences for the signed-in user."""
    pref = get_or_update_member_notification_preferences(
        db,
        workspace_id=ws.workspace_id,
        user_id=auth_ctx.user.id,
    )
    return NotificationPreferenceResponse(
        workspace_id=pref.workspace_id,
        user_id=pref.user_id,
        email_enabled=pref.email_enabled,
        approval_events_enabled=pref.approval_events_enabled,
        execution_events_enabled=pref.execution_events_enabled,
    )


@router.patch(
    "/notification-preferences",
    response_model=NotificationPreferenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Update active user's workspace notification preferences",
)
def update_notification_preferences_endpoint(
    payload: NotificationPreferenceUpdateRequest,
    ws: WorkspaceMembershipSummary = Depends(get_workspace_mutation_context),
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
) -> NotificationPreferenceResponse:
    """Update workspace-scoped email/event notification preferences for the signed-in user."""
    pref = get_or_update_member_notification_preferences(
        db,
        workspace_id=ws.workspace_id,
        user_id=auth_ctx.user.id,
        email_enabled=payload.email_enabled,
        approval_events_enabled=payload.approval_events_enabled,
        execution_events_enabled=payload.execution_events_enabled,
    )
    return NotificationPreferenceResponse(
        workspace_id=pref.workspace_id,
        user_id=pref.user_id,
        email_enabled=pref.email_enabled,
        approval_events_enabled=pref.approval_events_enabled,
        execution_events_enabled=pref.execution_events_enabled,
    )


@router.get(
    "/integrations",
    response_model=WorkspaceIntegrationPolicyResponse,
    status_code=status.HTTP_200_OK,
    summary="Read workspace external integration policy and recipient allowlists",
)
def get_integrations_policy_endpoint(
    actor: ActorContext = Depends(
        require_permission(Permission.TOOL_READ, mutation=False)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkspaceIntegrationPolicyResponse:
    """Return workspace external-tool enablement, allowlists, and server flag status."""
    return get_workspace_integration_policy(
        db,
        workspace_id=actor.workspace_id,
        settings=settings,
    )


@router.patch(
    "/integrations",
    response_model=WorkspaceIntegrationPolicyResponse,
    status_code=status.HTTP_200_OK,
    summary="Update workspace external integration enablement, allowlists, and quota (Owner only)",
)
def update_integrations_policy_endpoint(
    payload: WorkspaceIntegrationPolicyUpdateRequest,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_INTEGRATIONS_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkspaceIntegrationPolicyResponse:
    """Update workspace external-tool policy (server credentials remain isolated server-side)."""
    return update_workspace_integration_policy(
        db,
        workspace_id=actor.workspace_id,
        settings=settings,
        external_email_enabled=payload.external_email_enabled,
        allowed_email_domains=payload.allowed_email_domains,
        allowed_email_recipients=payload.allowed_email_recipients,
        daily_email_limit=payload.daily_email_limit,
        external_whatsapp_enabled=payload.external_whatsapp_enabled,
        allowed_whatsapp_phones=payload.allowed_whatsapp_phones,
        daily_whatsapp_limit=payload.daily_whatsapp_limit,
    )


@router.get(
    "/invitations",
    response_model=WorkspaceInvitationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List workspace invitations without exposing token hashes",
)
def list_invitations_endpoint(
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_INVITE_MANAGE, mutation=False)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceInvitationListResponse:
    """Return active and historical workspace invitations."""
    items, total = list_workspace_invitations(db, workspace_id=actor.workspace_id)
    return WorkspaceInvitationListResponse(items=items, total=total)


@router.delete(
    "/invitations/{invitation_id}",
    response_model=WorkspaceInvitationResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke a pending workspace invitation",
)
def revoke_invitation_endpoint(
    invitation_id: uuid.UUID,
    actor: ActorContext = Depends(
        require_permission(Permission.WORKSPACE_INVITE_MANAGE, mutation=True)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceInvitationResponse:
    """Revoke an unaccepted invitation inside the active workspace."""
    return revoke_workspace_invitation(
        db,
        workspace_id=actor.workspace_id,
        invitation_id=invitation_id,
    )
