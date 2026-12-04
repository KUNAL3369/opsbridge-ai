"""Workspace administration, RBAC member management, ownership transfer, and invitations (OPS-009C)."""

from datetime import UTC, datetime, timedelta
import uuid

from sqlalchemy import asc, desc, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import ActorContext
from app.auth.rbac import get_permissions_for_role
from app.auth.schemas import (
    AuthSessionResponse,
    WorkspaceCurrentResponse,
    WorkspaceIntegrationPolicyResponse,
    WorkspaceInvitationCreatedResponse,
    WorkspaceInvitationResponse,
    WorkspaceMemberResponse,
    normalize_email,
    validate_workspace_slug,
)
from app.auth.security import generate_opaque_token, hash_password, hash_token
from app.auth.service import (
    AuthServiceError,
    InvitationValidationError,
    PermissionDeniedError,
    WorkspaceAccessError,
    WorkspaceConflictError,
    WorkspaceSlugConflictError,
    _build_session_response,
    _issue_session_record,
    enforce_rate_limit,
    get_user_workspace_memberships,
    validate_new_password,
)
from app.core.config import Settings, get_settings
from app.core.observability import get_current_correlation_uuid
from app.models.auth import (
    User,
    UserSession,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)
from app.models.notifications import (
    NotificationDelivery,
    NotificationDeliveryStatus,
    WorkspaceIntegrationPolicy,
)
from app.notifications.service import deliver_workspace_invitation_email

_ROLE_SORT_PRIORITY: dict[WorkspaceRole, int] = {
    WorkspaceRole.OWNER: 0,
    WorkspaceRole.ADMIN: 1,
    WorkspaceRole.MEMBER: 2,
    WorkspaceRole.VIEWER: 3,
}

_INVITATION_DELIVERY_NOTE = (
    "Email delivery is not configured in this deployment; copy and share this "
    "invitation token securely out-of-band. It will not be shown again."
)


def _build_invitation_delivery_note(delivery: NotificationDelivery | None) -> str:
    if (
        delivery is None
        or delivery.delivery_status == NotificationDeliveryStatus.DISABLED
    ):
        return _INVITATION_DELIVERY_NOTE
    if delivery.delivery_status == NotificationDeliveryStatus.ACCEPTED_BY_PROVIDER:
        return (
            f"Invitation email accepted by provider '{delivery.provider}'. "
            "You may still share the one-time token manually if needed; it will not be shown again."
        )
    if delivery.delivery_status == NotificationDeliveryStatus.UNKNOWN_OUTCOME:
        return (
            f"Email provider '{delivery.provider}' timed out with an uncertain outcome "
            f"({delivery.failure_category or 'timeout'}). Share the one-time token manually or reissue if unreceived."
        )
    return (
        f"Email delivery via provider '{delivery.provider}' failed "
        f"({delivery.failure_category or 'delivery_failed'}). Share the one-time token manually or reissue."
    )


def _derive_invitation_status(
    inv: WorkspaceInvitation,
    *,
    now: datetime,
) -> str:
    if inv.revoked_at is not None:
        return "revoked"
    if inv.accepted_at is not None:
        return "accepted"
    if inv.expires_at <= now:
        return "expired"
    return "pending"


def _to_invitation_response(
    inv: WorkspaceInvitation,
    *,
    now: datetime | None = None,
    delivery: NotificationDelivery | None = None,
) -> WorkspaceInvitationResponse:
    ts = now or datetime.now(UTC)
    return WorkspaceInvitationResponse(
        id=inv.id,
        workspace_id=inv.workspace_id,
        email=inv.email,
        role=inv.role,
        invited_by_user_id=inv.invited_by_user_id,
        expires_at=inv.expires_at,
        accepted_at=inv.accepted_at,
        revoked_at=inv.revoked_at,
        status=_derive_invitation_status(inv, now=ts),
        delivery_status=(
            delivery.delivery_status.value if delivery is not None else "disabled"
        ),
        delivery_provider=(
            delivery.provider if delivery is not None else "disabled"
        ),
        delivery_failure_category=(
            delivery.failure_category if delivery is not None else None
        ),
        created_at=inv.created_at,
    )


def _load_invitation_deliveries(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    invitations: list[WorkspaceInvitation],
) -> dict[str, NotificationDelivery]:
    if not invitations:
        return {}
    event_keys = [f"workspace_invitation:{inv.id}" for inv in invitations]
    rows = db.scalars(
        select(NotificationDelivery).where(
            NotificationDelivery.workspace_id == workspace_id,
            NotificationDelivery.event_key.in_(event_keys),
        )
    ).all()
    return {row.event_key: row for row in rows}


def get_current_workspace_details(
    db: Session,
    *,
    actor: ActorContext,
) -> WorkspaceCurrentResponse:
    """Return active workspace metadata alongside the authenticated user's role & permissions."""
    ws = db.scalars(
        select(Workspace).where(
            Workspace.id == actor.workspace_id,
            Workspace.is_active.is_(True),
        )
    ).first()
    if ws is None:
        raise WorkspaceAccessError("Workspace is inactive or no longer exists.")
    perms = sorted(perm.value for perm in get_permissions_for_role(actor.role))
    return WorkspaceCurrentResponse(
        workspace_id=ws.id,
        workspace_slug=ws.slug,
        workspace_name=ws.name,
        is_active=ws.is_active,
        role=actor.role,
        is_default=actor.is_default,
        permissions=perms,
    )


def update_current_workspace(
    db: Session,
    *,
    actor: ActorContext,
    name: str | None = None,
    slug: str | None = None,
) -> WorkspaceCurrentResponse:
    """Update active workspace name/slug (Owner only) under row lock."""
    ws = db.scalars(
        select(Workspace)
        .where(
            Workspace.id == actor.workspace_id,
            Workspace.is_active.is_(True),
        )
        .with_for_update()
    ).first()
    if ws is None:
        raise WorkspaceAccessError("Workspace is inactive or no longer exists.")

    if name is not None:
        clean_name = name.strip()
        if len(clean_name) < 2:
            raise AuthServiceError(
                status_code=422,
                error_code="invalid_workspace_name",
                detail="Workspace name must be at least 2 characters.",
            )
        ws.name = clean_name[:120]

    if slug is not None:
        clean_slug = validate_workspace_slug(slug)
        if clean_slug != ws.slug:
            existing_slug = db.scalars(
                select(Workspace.id).where(
                    Workspace.slug == clean_slug,
                    Workspace.id != ws.id,
                )
            ).first()
            if existing_slug is not None:
                raise WorkspaceSlugConflictError()
            ws.slug = clean_slug

    try:
        db.commit()
        db.refresh(ws)
    except IntegrityError as exc:
        db.rollback()
        raise WorkspaceSlugConflictError() from exc
    except SQLAlchemyError:
        db.rollback()
        raise

    perms = sorted(perm.value for perm in get_permissions_for_role(actor.role))
    return WorkspaceCurrentResponse(
        workspace_id=ws.id,
        workspace_slug=ws.slug,
        workspace_name=ws.name,
        is_active=ws.is_active,
        role=actor.role,
        is_default=actor.is_default,
        permissions=perms,
    )


def list_workspace_members(
    db: Session,
    *,
    workspace_id: uuid.UUID,
) -> tuple[list[WorkspaceMemberResponse], int]:
    """List persisted members of the active workspace ordered by role and join date."""
    stmt = (
        select(WorkspaceMembership, User)
        .join(User, WorkspaceMembership.user_id == User.id)
        .where(WorkspaceMembership.workspace_id == workspace_id)
        .order_by(asc(WorkspaceMembership.created_at), asc(User.email))
    )
    rows = db.execute(stmt).all()
    items = [
        WorkspaceMemberResponse(
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            is_active=user.is_active,
            role=membership.role,
            is_default=membership.is_default,
            joined_at=membership.created_at,
        )
        for membership, user in rows
    ]
    items.sort(key=lambda m: (_ROLE_SORT_PRIORITY.get(m.role, 99), m.joined_at, m.email))
    return items, len(items)


def update_workspace_member_role(
    db: Session,
    *,
    actor: ActorContext,
    target_user_id: uuid.UUID,
    new_role: WorkspaceRole,
) -> WorkspaceMemberResponse:
    """Update a member's RBAC role while protecting Owner hierarchy and last Owner."""
    if new_role == WorkspaceRole.OWNER:
        raise PermissionDeniedError(
            "Owner role cannot be assigned directly; use transfer-ownership."
        )

    target_row = db.execute(
        select(WorkspaceMembership, User)
        .join(User, WorkspaceMembership.user_id == User.id)
        .where(
            WorkspaceMembership.workspace_id == actor.workspace_id,
            WorkspaceMembership.user_id == target_user_id,
        )
        .with_for_update()
    ).first()
    if target_row is None:
        raise AuthServiceError(
            status_code=404,
            error_code="member_not_found",
            detail="Target member was not found in this workspace.",
        )

    target_membership, target_user = target_row

    if target_membership.role == WorkspaceRole.OWNER:
        raise WorkspaceConflictError(
            "Workspace Owner cannot be demoted via member role update; use transfer-ownership.",
            error_code="cannot_modify_owner",
        )

    if actor.role == WorkspaceRole.ADMIN and (
        target_membership.role == WorkspaceRole.ADMIN
        or new_role == WorkspaceRole.ADMIN
    ):
        raise PermissionDeniedError(
            "Only a workspace Owner may promote, demote, or modify Admin memberships."
        )

    target_membership.role = new_role
    try:
        db.commit()
        db.refresh(target_membership)
    except SQLAlchemyError:
        db.rollback()
        raise

    return WorkspaceMemberResponse(
        user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        is_active=target_user.is_active,
        role=target_membership.role,
        is_default=target_membership.is_default,
        joined_at=target_membership.created_at,
    )


def remove_workspace_member(
    db: Session,
    *,
    actor: ActorContext,
    target_user_id: uuid.UUID,
) -> None:
    """Remove a non-Owner member and clear their active_workspace_id on open sessions."""
    target_membership = db.scalars(
        select(WorkspaceMembership)
        .where(
            WorkspaceMembership.workspace_id == actor.workspace_id,
            WorkspaceMembership.user_id == target_user_id,
        )
        .with_for_update()
    ).first()
    if target_membership is None:
        raise AuthServiceError(
            status_code=404,
            error_code="member_not_found",
            detail="Target member was not found in this workspace.",
        )

    if target_membership.role == WorkspaceRole.OWNER:
        raise WorkspaceConflictError(
            "Cannot remove workspace Owner; transfer ownership first.",
            error_code="cannot_remove_owner",
        )

    if (
        actor.role == WorkspaceRole.ADMIN
        and target_membership.role == WorkspaceRole.ADMIN
    ):
        raise PermissionDeniedError(
            "Only a workspace Owner may remove an Admin member."
        )

    try:
        db.delete(target_membership)
        db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == target_user_id,
                UserSession.active_workspace_id == actor.workspace_id,
                UserSession.revoked_at.is_(None),
            )
            .values(active_workspace_id=None)
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def set_default_workspace(
    db: Session,
    *,
    actor: ActorContext,
) -> WorkspaceCurrentResponse:
    """Mark the active workspace as the caller's persisted default workspace."""
    memberships = list(
        db.scalars(
            select(WorkspaceMembership)
            .where(WorkspaceMembership.user_id == actor.user_id)
            .with_for_update()
        ).all()
    )
    target = next(
        (m for m in memberships if m.workspace_id == actor.workspace_id),
        None,
    )
    if target is None:
        raise WorkspaceAccessError("Workspace membership not found.")

    for m in memberships:
        m.is_default = m.workspace_id == actor.workspace_id

    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    updated_actor = ActorContext(
        user_id=actor.user_id,
        email=actor.email,
        display_name=actor.display_name,
        workspace_id=actor.workspace_id,
        workspace_slug=actor.workspace_slug,
        workspace_name=actor.workspace_name,
        role=actor.role,
        is_default=True,
    )
    return get_current_workspace_details(db, actor=updated_actor)


def transfer_workspace_ownership(
    db: Session,
    *,
    actor: ActorContext,
    target_user_id: uuid.UUID,
) -> tuple[list[WorkspaceMemberResponse], int]:
    """Atomically transfer Owner role to another active workspace member."""
    if actor.role != WorkspaceRole.OWNER:
        raise PermissionDeniedError("Only the workspace Owner may transfer ownership.")

    if target_user_id == actor.user_id:
        raise WorkspaceConflictError(
            "Ownership transfer target must be a different member.",
            error_code="invalid_transfer_target",
        )

    ws = db.scalars(
        select(Workspace)
        .where(
            Workspace.id == actor.workspace_id,
            Workspace.is_active.is_(True),
        )
        .with_for_update()
    ).first()
    if ws is None:
        raise WorkspaceAccessError("Workspace is inactive or no longer exists.")

    rows = db.execute(
        select(WorkspaceMembership, User)
        .join(User, WorkspaceMembership.user_id == User.id)
        .where(
            WorkspaceMembership.workspace_id == actor.workspace_id,
            WorkspaceMembership.user_id.in_([actor.user_id, target_user_id]),
        )
        .with_for_update()
    ).all()
    by_user = {user.id: (membership, user) for membership, user in rows}
    if actor.user_id not in by_user or target_user_id not in by_user:
        raise AuthServiceError(
            status_code=404,
            error_code="member_not_found",
            detail="Ownership transfer target must already be a member of this workspace.",
        )

    caller_membership, _ = by_user[actor.user_id]
    target_membership, target_user = by_user[target_user_id]
    if caller_membership.role != WorkspaceRole.OWNER:
        raise PermissionDeniedError("Only the current Owner may transfer ownership.")
    if not target_user.is_active:
        raise WorkspaceConflictError(
            "Cannot transfer ownership to a deactivated user.",
            error_code="inactive_target_user",
        )

    caller_membership.role = WorkspaceRole.ADMIN
    target_membership.role = WorkspaceRole.OWNER
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return list_workspace_members(db, workspace_id=actor.workspace_id)


def create_workspace_invitation(
    db: Session,
    *,
    actor: ActorContext,
    email: str,
    role: WorkspaceRole,
    expires_in_hours: int = 72,
    settings: Settings | None = None,
) -> WorkspaceInvitationCreatedResponse:
    """Create a controlled single-use hashed invitation token and dispatch optional email."""
    if role == WorkspaceRole.OWNER:
        raise PermissionDeniedError(
            "Cannot invite a user directly as Owner; invite as Admin or Member and transfer ownership."
        )
    if actor.role == WorkspaceRole.ADMIN and role == WorkspaceRole.ADMIN:
        raise PermissionDeniedError(
            "Only a workspace Owner may invite new Admin users."
        )

    clean_email = normalize_email(email)
    existing_member = db.scalars(
        select(WorkspaceMembership.id)
        .join(User, WorkspaceMembership.user_id == User.id)
        .where(
            WorkspaceMembership.workspace_id == actor.workspace_id,
            User.email == clean_email,
        )
    ).first()
    if existing_member is not None:
        raise WorkspaceConflictError(
            f"User '{clean_email}' is already a member of this workspace.",
            error_code="already_workspace_member",
        )

    now = datetime.now(UTC)
    existing_pending = db.scalars(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.workspace_id == actor.workspace_id,
            WorkspaceInvitation.email == clean_email,
            WorkspaceInvitation.accepted_at.is_(None),
            WorkspaceInvitation.revoked_at.is_(None),
            WorkspaceInvitation.expires_at > now,
        )
    ).first()
    if existing_pending is not None:
        raise WorkspaceConflictError(
            f"An active pending invitation already exists for '{clean_email}'.",
            error_code="duplicate_pending_invitation",
        )

    raw_token = generate_opaque_token()
    inv = WorkspaceInvitation(
        workspace_id=actor.workspace_id,
        email=clean_email,
        role=role,
        token_hash=hash_token(raw_token),
        invited_by_user_id=actor.user_id,
        expires_at=now + timedelta(hours=expires_in_hours),
    )
    try:
        db.add(inv)
        db.commit()
        db.refresh(inv)
    except SQLAlchemyError:
        db.rollback()
        raise

    resolved_settings = settings or get_settings()
    delivery = deliver_workspace_invitation_email(
        db,
        settings=resolved_settings,
        invitation=inv,
        workspace_name=actor.workspace_name,
        inviter_name=actor.display_name,
        raw_token=raw_token,
        correlation_id=get_current_correlation_uuid(),
        expires_in_hours=expires_in_hours,
    )

    base = _to_invitation_response(inv, now=now, delivery=delivery)
    return WorkspaceInvitationCreatedResponse(
        **base.model_dump(),
        invitation_token=raw_token,
        delivery_note=_build_invitation_delivery_note(delivery),
    )


def reissue_workspace_invitation(
    db: Session,
    *,
    actor: ActorContext,
    invitation_id: uuid.UUID,
    expires_in_hours: int = 72,
    settings: Settings | None = None,
) -> WorkspaceInvitationCreatedResponse:
    """Revoke an unaccepted invitation and create+deliver a fresh single-use invitation token."""
    old_inv = db.scalars(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.workspace_id == actor.workspace_id,
        )
        .with_for_update()
    ).first()
    if old_inv is None:
        raise AuthServiceError(
            status_code=404,
            error_code="invitation_not_found",
            detail="Invitation was not found in this workspace.",
        )
    if old_inv.accepted_at is not None:
        raise WorkspaceConflictError(
            "Accepted invitations cannot be reissued.",
            error_code="invitation_already_accepted",
        )
    if old_inv.role == WorkspaceRole.ADMIN and actor.role != WorkspaceRole.OWNER:
        raise PermissionDeniedError(
            "Only a workspace Owner may reissue an Admin invitation."
        )

    now = datetime.now(UTC)
    if old_inv.revoked_at is None:
        old_inv.revoked_at = now

    raw_token = generate_opaque_token()
    new_inv = WorkspaceInvitation(
        workspace_id=actor.workspace_id,
        email=old_inv.email,
        role=old_inv.role,
        token_hash=hash_token(raw_token),
        invited_by_user_id=actor.user_id,
        expires_at=now + timedelta(hours=expires_in_hours),
    )
    try:
        db.add(new_inv)
        db.commit()
        db.refresh(new_inv)
    except SQLAlchemyError:
        db.rollback()
        raise

    resolved_settings = settings or get_settings()
    delivery = deliver_workspace_invitation_email(
        db,
        settings=resolved_settings,
        invitation=new_inv,
        workspace_name=actor.workspace_name,
        inviter_name=actor.display_name,
        raw_token=raw_token,
        correlation_id=get_current_correlation_uuid(),
        expires_in_hours=expires_in_hours,
    )

    base = _to_invitation_response(new_inv, now=now, delivery=delivery)
    return WorkspaceInvitationCreatedResponse(
        **base.model_dump(),
        invitation_token=raw_token,
        delivery_note=_build_invitation_delivery_note(delivery),
    )


def list_workspace_invitations(
    db: Session,
    *,
    workspace_id: uuid.UUID,
) -> tuple[list[WorkspaceInvitationResponse], int]:
    """List invitations issued for a workspace ordered newest-first (never exposes token_hash)."""
    rows = list(
        db.scalars(
            select(WorkspaceInvitation)
            .where(WorkspaceInvitation.workspace_id == workspace_id)
            .order_by(desc(WorkspaceInvitation.created_at), desc(WorkspaceInvitation.id))
        ).all()
    )
    deliveries = _load_invitation_deliveries(
        db,
        workspace_id=workspace_id,
        invitations=rows,
    )
    now = datetime.now(UTC)
    items = [
        _to_invitation_response(
            row,
            now=now,
            delivery=deliveries.get(f"workspace_invitation:{row.id}"),
        )
        for row in rows
    ]
    return items, len(items)


def revoke_workspace_invitation(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    invitation_id: uuid.UUID,
) -> WorkspaceInvitationResponse:
    """Revoke a pending workspace invitation before it is accepted."""
    inv = db.scalars(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if inv is None:
        raise AuthServiceError(
            status_code=404,
            error_code="invitation_not_found",
            detail="Invitation was not found in this workspace.",
        )
    if inv.accepted_at is not None:
        raise WorkspaceConflictError(
            "Accepted invitations cannot be revoked.",
            error_code="invitation_already_accepted",
        )
    if inv.revoked_at is not None:
        raise WorkspaceConflictError(
            "Invitation has already been revoked.",
            error_code="invitation_already_revoked",
        )

    now = datetime.now(UTC)
    inv.revoked_at = now
    try:
        db.commit()
        db.refresh(inv)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _to_invitation_response(inv, now=now)


def accept_workspace_invitation(
    db: Session,
    *,
    token: str,
    display_name: str | None,
    password: str | None,
    authenticated_user: User | None,
    authenticated_session: UserSession | None,
    settings: Settings,
    client_ip: str | None,
    user_agent: str | None,
) -> tuple[AuthSessionResponse, tuple[str, str] | None]:
    """Accept a single-use workspace invitation either for an existing signed-in user or new user."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    enforce_rate_limit(
        db,
        settings=settings,
        scope="invite_accept_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many invitation attempts. Please try again later.",
    )
    token_digest = hash_token(token)
    inv = db.scalars(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.token_hash == token_digest)
        .with_for_update()
    ).first()
    if inv is None:
        raise InvitationValidationError(
            "Invitation token is invalid or unrecognized.",
            status_code=404,
            error_code="invalid_invitation",
        )

    now = datetime.now(UTC)
    if inv.revoked_at is not None:
        raise InvitationValidationError(
            "Invitation has been revoked.",
            status_code=409,
            error_code="invitation_revoked",
        )
    if inv.accepted_at is not None:
        raise InvitationValidationError(
            "Invitation has already been accepted.",
            status_code=409,
            error_code="invitation_already_accepted",
        )
    if inv.expires_at <= now:
        raise InvitationValidationError(
            "Invitation has expired.",
            status_code=422,
            error_code="invitation_expired",
        )

    workspace = db.scalars(
        select(Workspace).where(
            Workspace.id == inv.workspace_id,
            Workspace.is_active.is_(True),
        )
    ).first()
    if workspace is None:
        raise WorkspaceAccessError("Target workspace is inactive or no longer exists.")

    existing_user = db.scalars(
        select(User).where(User.email == inv.email)
    ).first()

    issued_tokens: tuple[str, str] | None = None
    target_user: User

    if existing_user is not None:
        if not existing_user.is_active:
            raise WorkspaceAccessError("User account is inactive.")
        if authenticated_user is None or authenticated_user.id != existing_user.id:
            raise InvitationValidationError(
                "An account already exists for this invited email. Sign in as that user to accept.",
                status_code=403,
                error_code="invitation_requires_matching_session",
            )
        target_user = existing_user
        existing_membership = db.scalars(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.user_id == target_user.id,
            )
        ).first()
        if existing_membership is not None:
            raise WorkspaceConflictError(
                "You are already a member of this workspace.",
                error_code="already_workspace_member",
            )
        has_any_membership = db.scalars(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.user_id == target_user.id
            )
        ).first()
        db.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=target_user.id,
                role=inv.role,
                is_default=(has_any_membership is None),
            )
        )
        inv.accepted_at = now
        inv.accepted_by_user_id = target_user.id
        if authenticated_session is not None:
            authenticated_session.active_workspace_id = workspace.id
    else:
        if not display_name or not display_name.strip():
            raise InvitationValidationError(
                "display_name is required when registering from an invitation."
            )
        if not password:
            raise InvitationValidationError(
                "password is required when registering from an invitation."
            )
        validate_new_password(password, min_length=settings.auth_password_min_length)
        target_user = User(
            email=inv.email,
            display_name=display_name.strip()[:120],
            password_hash=hash_password(password),
            is_active=True,
            password_updated_at=now,
            last_login_at=now,
        )
        db.add(target_user)
        db.flush()
        db.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=target_user.id,
                role=inv.role,
                is_default=True,
            )
        )
        inv.accepted_at = now
        inv.accepted_by_user_id = target_user.id
        _, raw_session_token, raw_csrf_token = _issue_session_record(
            db,
            user_id=target_user.id,
            active_workspace_id=workspace.id,
            settings=settings,
            client_ip=client_ip,
            user_agent=user_agent,
            now=now,
        )
        issued_tokens = (raw_session_token, raw_csrf_token)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WorkspaceConflictError(
            "Invitation could not be accepted due to concurrent state change."
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        raise

    memberships = get_user_workspace_memberships(db, user_id=target_user.id)
    response_body, _ = _build_session_response(
        target_user,
        memberships,
        workspace.id,
    )
    return _build_session_response_for_accept(
        response_body, issued_tokens
    ) if False else (response_body, issued_tokens)


def get_workspace_integration_policy(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    settings: Settings,
) -> WorkspaceIntegrationPolicyResponse:
    """Return workspace integration enablement/allowlist policy (safe default disabled)."""
    policy = db.scalars(
        select(WorkspaceIntegrationPolicy).where(
            WorkspaceIntegrationPolicy.workspace_id == workspace_id
        )
    ).first()
    if policy is None:
        return WorkspaceIntegrationPolicyResponse(
            workspace_id=workspace_id,
            external_email_enabled=False,
            allowed_email_domains=[],
            allowed_email_recipients=[],
            daily_email_limit=25,
            server_email_provider=settings.email_provider,
            server_external_email_enabled=settings.tools_external_email_enabled,
            external_whatsapp_enabled=False,
            allowed_whatsapp_phones=[],
            daily_whatsapp_limit=25,
            server_whatsapp_provider=settings.whatsapp_provider,
            server_external_whatsapp_enabled=settings.tools_external_whatsapp_enabled,
        )
    return WorkspaceIntegrationPolicyResponse(
        workspace_id=policy.workspace_id,
        external_email_enabled=policy.external_email_enabled,
        allowed_email_domains=list(policy.allowed_email_domains or []),
        allowed_email_recipients=list(policy.allowed_email_recipients or []),
        daily_email_limit=policy.daily_email_limit,
        server_email_provider=settings.email_provider,
        server_external_email_enabled=settings.tools_external_email_enabled,
        external_whatsapp_enabled=policy.external_whatsapp_enabled,
        allowed_whatsapp_phones=list(policy.allowed_whatsapp_phones or []),
        daily_whatsapp_limit=policy.daily_whatsapp_limit,
        server_whatsapp_provider=settings.whatsapp_provider,
        server_external_whatsapp_enabled=settings.tools_external_whatsapp_enabled,
    )


def update_workspace_integration_policy(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    settings: Settings,
    external_email_enabled: bool | None = None,
    allowed_email_domains: list[str] | None = None,
    allowed_email_recipients: list[str] | None = None,
    daily_email_limit: int | None = None,
    external_whatsapp_enabled: bool | None = None,
    allowed_whatsapp_phones: list[str] | None = None,
    daily_whatsapp_limit: int | None = None,
) -> WorkspaceIntegrationPolicyResponse:
    """Create or update Owner-managed workspace external integration policy."""
    policy = db.scalars(
        select(WorkspaceIntegrationPolicy)
        .where(WorkspaceIntegrationPolicy.workspace_id == workspace_id)
        .with_for_update()
    ).first()
    if policy is None:
        policy = WorkspaceIntegrationPolicy(
            workspace_id=workspace_id,
            external_email_enabled=bool(external_email_enabled),
            allowed_email_domains=list(allowed_email_domains or []),
            allowed_email_recipients=list(allowed_email_recipients or []),
            daily_email_limit=daily_email_limit if daily_email_limit is not None else 25,
            external_whatsapp_enabled=bool(external_whatsapp_enabled),
            allowed_whatsapp_phones=list(allowed_whatsapp_phones or []),
            daily_whatsapp_limit=(
                daily_whatsapp_limit if daily_whatsapp_limit is not None else 25
            ),
        )
        db.add(policy)
    else:
        if external_email_enabled is not None:
            policy.external_email_enabled = external_email_enabled
        if allowed_email_domains is not None:
            policy.allowed_email_domains = list(allowed_email_domains)
        if allowed_email_recipients is not None:
            policy.allowed_email_recipients = list(allowed_email_recipients)
        if daily_email_limit is not None:
            policy.daily_email_limit = daily_email_limit
        if external_whatsapp_enabled is not None:
            policy.external_whatsapp_enabled = external_whatsapp_enabled
        if allowed_whatsapp_phones is not None:
            policy.allowed_whatsapp_phones = list(allowed_whatsapp_phones)
        if daily_whatsapp_limit is not None:
            policy.daily_whatsapp_limit = daily_whatsapp_limit
    try:
        db.commit()
        db.refresh(policy)
    except SQLAlchemyError:
        db.rollback()
        raise
    return WorkspaceIntegrationPolicyResponse(
        workspace_id=policy.workspace_id,
        external_email_enabled=policy.external_email_enabled,
        allowed_email_domains=list(policy.allowed_email_domains or []),
        allowed_email_recipients=list(policy.allowed_email_recipients or []),
        daily_email_limit=policy.daily_email_limit,
        server_email_provider=settings.email_provider,
        server_external_email_enabled=settings.tools_external_email_enabled,
        external_whatsapp_enabled=policy.external_whatsapp_enabled,
        allowed_whatsapp_phones=list(policy.allowed_whatsapp_phones or []),
        daily_whatsapp_limit=policy.daily_whatsapp_limit,
        server_whatsapp_provider=settings.whatsapp_provider,
        server_external_whatsapp_enabled=settings.tools_external_whatsapp_enabled,
    )
