"""Authentication, session management, and workspace membership service (OPS-009A)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import re
import uuid

from sqlalchemy import asc, desc, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.schemas import (
    AuthSessionResponse,
    UserSummary,
    WorkspaceMembershipSummary,
    normalize_email,
    validate_workspace_slug,
)
from app.auth.security import (
    RateLimitBackendError,
    generate_opaque_token,
    hash_password,
    hash_token,
    login_ip_rate_limiter,
    needs_rehash,
    postgres_rate_limiter,
    verify_dummy_password,
    verify_password,
)
from app.core.config import Settings
from app.models.auth import (
    PasswordRecoveryToken,
    User,
    UserSession,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)

_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9]+")


class AuthServiceError(Exception):
    """Structured error carrying HTTP status and machine-readable error_code."""

    def __init__(self, *, status_code: int, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


class InvalidCredentialsError(AuthServiceError):
    """Generic credential error avoiding account enumeration across unknown/locked/bad-pass."""

    def __init__(self, detail: str = "Invalid email or password.") -> None:
        super().__init__(
            status_code=401,
            error_code="invalid_credentials",
            detail=detail,
        )


class SessionRequiredError(AuthServiceError):
    """Raised when a valid active server-side session cookie is missing or expired."""

    def __init__(self, detail: str = "Authentication required.") -> None:
        super().__init__(
            status_code=401,
            error_code="authentication_required",
            detail=detail,
        )


class RateLimitExceededError(AuthServiceError):
    """Raised when requests exceed configured throttling thresholds."""

    def __init__(
        self,
        detail: str = "Too many login attempts. Please try again later.",
        *,
        retry_after_seconds: int = 60,
    ) -> None:
        super().__init__(
            status_code=429,
            error_code="rate_limit_exceeded",
            detail=detail,
        )
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class RateLimitServiceUnavailableError(AuthServiceError):
    """Fail-closed 503 raised when the shared PostgreSQL rate limiter is unavailable."""

    def __init__(
        self,
        detail: str = "Authentication throttling is temporarily unavailable. Please retry shortly.",
        *,
        retry_after_seconds: int = 60,
    ) -> None:
        super().__init__(
            status_code=503,
            error_code="rate_limiter_unavailable",
            detail=detail,
        )
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class CsrfValidationError(AuthServiceError):
    """Raised when Origin or CSRF token validation fails on state-changing requests."""

    def __init__(self, detail: str = "CSRF or origin validation failed.") -> None:
        super().__init__(
            status_code=403,
            error_code="csrf_validation_failed",
            detail=detail,
        )


class WorkspaceAccessError(AuthServiceError):
    """Raised when user lacks persisted membership in the requested active workspace."""

    def __init__(self, detail: str = "Workspace not found or access denied.") -> None:
        super().__init__(
            status_code=403,
            error_code="workspace_access_denied",
            detail=detail,
        )


class PermissionDeniedError(AuthServiceError):
    """Raised when an authenticated workspace member lacks the required RBAC permission."""

    def __init__(
        self,
        detail: str = "You do not have permission to perform this action.",
        *,
        error_code: str = "permission_denied",
    ) -> None:
        super().__init__(
            status_code=403,
            error_code=error_code,
            detail=detail,
        )


class SelfApprovalForbiddenError(PermissionDeniedError):
    """Raised when a requester attempts to approve their own operational request."""

    def __init__(
        self,
        detail: str = "Separation of duties violation: the requester cannot approve their own request.",
    ) -> None:
        super().__init__(detail=detail, error_code="self_approval_forbidden")


class WorkspaceConflictError(AuthServiceError):
    """Raised on workspace/member/invitation invariant conflicts (409)."""

    def __init__(
        self,
        detail: str,
        *,
        error_code: str = "workspace_conflict",
    ) -> None:
        super().__init__(
            status_code=409,
            error_code=error_code,
            detail=detail,
        )


class InvitationValidationError(AuthServiceError):
    """Raised when an invitation token or registration payload is invalid/expired."""

    def __init__(
        self,
        detail: str,
        *,
        status_code: int = 422,
        error_code: str = "invalid_invitation",
    ) -> None:
        super().__init__(
            status_code=status_code,
            error_code=error_code,
            detail=detail,
        )


class PasswordPolicyError(AuthServiceError):
    """Raised when a new password violates password complexity or reuse policy."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            status_code=422,
            error_code="password_policy_violation",
            detail=detail,
        )


class UserAlreadyExistsError(AuthServiceError):
    """Raised when attempting to create a duplicate user email."""

    def __init__(self, detail: str = "A user with this email already exists.") -> None:
        super().__init__(
            status_code=409,
            error_code="user_already_exists",
            detail=detail,
        )


class WorkspaceSlugConflictError(AuthServiceError):
    """Raised when attempting to create a workspace with an existing slug."""

    def __init__(self, detail: str = "Workspace slug is already in use.") -> None:
        super().__init__(
            status_code=409,
            error_code="workspace_slug_conflict",
            detail=detail,
        )


@dataclass
class AuthenticatedSessionContext:
    """Resolved authenticated user, server-side session, and active workspace memberships."""

    user: User
    session: UserSession
    workspaces: list[WorkspaceMembershipSummary]
    active_workspace: WorkspaceMembershipSummary | None


def validate_new_password(plain_password: str, *, min_length: int) -> str:
    """Validate password length and non-blank constraints without mutating characters."""
    if not isinstance(plain_password, str) or len(plain_password) < min_length:
        raise PasswordPolicyError(
            f"Password must be at least {min_length} characters long."
        )
    if len(plain_password) > 256:
        raise PasswordPolicyError("Password cannot exceed 256 characters.")
    if not plain_password.strip():
        raise PasswordPolicyError("Password cannot consist solely of whitespace.")
    return plain_password


def _derive_slug(name: str, explicit_slug: str | None) -> str:
    if explicit_slug is not None:
        return validate_workspace_slug(explicit_slug)
    raw_slug = _SLUG_SANITIZE_RE.sub("-", name.strip().lower()).strip("-")
    if len(raw_slug) < 2:
        raw_slug = f"ws-{uuid.uuid4().hex[:8]}"
    return validate_workspace_slug(raw_slug[:80].strip("-"))


def get_user_workspace_memberships(
    db: Session,
    *,
    user_id: uuid.UUID,
) -> list[WorkspaceMembershipSummary]:
    """Load persisted active workspace memberships for a user ordered deterministically."""
    stmt = (
        select(WorkspaceMembership, Workspace)
        .join(Workspace, WorkspaceMembership.workspace_id == Workspace.id)
        .where(
            WorkspaceMembership.user_id == user_id,
            Workspace.is_active.is_(True),
        )
        .order_by(
            desc(WorkspaceMembership.is_default),
            asc(Workspace.created_at),
            asc(Workspace.id),
        )
    )
    rows = db.execute(stmt).all()
    return [
        WorkspaceMembershipSummary(
            workspace_id=workspace.id,
            workspace_slug=workspace.slug,
            workspace_name=workspace.name,
            role=membership.role,
            is_default=membership.is_default,
        )
        for membership, workspace in rows
    ]


def resolve_workspace_membership(
    db: Session,
    *,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> WorkspaceMembershipSummary:
    """Verify persisted membership for an active workspace or raise WorkspaceAccessError."""
    stmt = (
        select(WorkspaceMembership, Workspace)
        .join(Workspace, WorkspaceMembership.workspace_id == Workspace.id)
        .where(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.workspace_id == workspace_id,
            Workspace.is_active.is_(True),
        )
    )
    row = db.execute(stmt).first()
    if row is None:
        raise WorkspaceAccessError()
    membership, workspace = row
    return WorkspaceMembershipSummary(
        workspace_id=workspace.id,
        workspace_slug=workspace.slug,
        workspace_name=workspace.name,
        role=membership.role,
        is_default=membership.is_default,
    )


def _build_session_response(
    user: User,
    memberships: list[WorkspaceMembershipSummary],
    active_workspace_id: uuid.UUID | None,
) -> tuple[AuthSessionResponse, WorkspaceMembershipSummary | None]:
    active_summary = next(
        (m for m in memberships if m.workspace_id == active_workspace_id),
        None,
    )
    if active_summary is None and memberships:
        active_summary = memberships[0]
    resolved_id = active_summary.workspace_id if active_summary is not None else None
    return (
        AuthSessionResponse(
            user=UserSummary.model_validate(user),
            active_workspace_id=resolved_id,
            active_workspace=active_summary,
            workspaces=memberships,
        ),
        active_summary,
    )


def _issue_session_record(
    db: Session,
    *,
    user_id: uuid.UUID,
    active_workspace_id: uuid.UUID | None,
    settings: Settings,
    client_ip: str | None,
    user_agent: str | None,
    now: datetime,
) -> tuple[UserSession, str, str]:
    raw_session_token = generate_opaque_token()
    raw_csrf_token = generate_opaque_token()
    session_record = UserSession(
        user_id=user_id,
        active_workspace_id=active_workspace_id,
        token_hash=hash_token(raw_session_token),
        csrf_token_hash=hash_token(raw_csrf_token),
        expires_at=now + timedelta(hours=settings.session_absolute_ttl_hours),
        last_seen_at=now,
        revoked_at=None,
        ip_address=(client_ip or "")[:64] or None,
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(session_record)
    return session_record, raw_session_token, raw_csrf_token


def create_user(
    db: Session,
    *,
    email: str,
    display_name: str,
    password: str,
    min_password_length: int,
    is_active: bool = True,
) -> User:
    """Create a user with normalized email and Argon2id password hash."""
    clean_email = normalize_email(email)
    clean_name = display_name.strip()
    if not clean_name:
        raise AuthServiceError(
            status_code=422,
            error_code="invalid_display_name",
            detail="Display name must not be empty.",
        )
    validate_new_password(password, min_length=min_password_length)

    user = User(
        email=clean_email,
        display_name=clean_name[:120],
        password_hash=hash_password(password),
        is_active=is_active,
        password_updated_at=datetime.now(UTC),
    )
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise UserAlreadyExistsError() from exc
    except SQLAlchemyError:
        db.rollback()
        raise
    return user


def create_workspace_for_user(
    db: Session,
    *,
    user: User,
    name: str,
    slug: str | None = None,
    session: UserSession | None = None,
) -> WorkspaceMembershipSummary:
    """Create a workspace and assign the creating authenticated user as Owner."""
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise AuthServiceError(
            status_code=422,
            error_code="invalid_workspace_name",
            detail="Workspace name must be at least 2 characters.",
        )
    resolved_slug = _derive_slug(clean_name, slug)
    existing_memberships = get_user_workspace_memberships(db, user_id=user.id)
    is_first = len(existing_memberships) == 0

    workspace = Workspace(
        slug=resolved_slug,
        name=clean_name[:120],
        is_active=True,
        created_by_user_id=user.id,
    )
    try:
        db.add(workspace)
        db.flush()
        membership = WorkspaceMembership(
            workspace_id=workspace.id,
            user_id=user.id,
            role=WorkspaceRole.OWNER,
            is_default=is_first,
        )
        db.add(membership)
        if session is not None and session.active_workspace_id is None:
            session.active_workspace_id = workspace.id
        db.commit()
        db.refresh(workspace)
        db.refresh(membership)
    except IntegrityError as exc:
        db.rollback()
        raise WorkspaceSlugConflictError() from exc
    except SQLAlchemyError:
        db.rollback()
        raise

    return WorkspaceMembershipSummary(
        workspace_id=workspace.id,
        workspace_slug=workspace.slug,
        workspace_name=workspace.name,
        role=membership.role,
        is_default=membership.is_default,
    )


def enforce_rate_limit(
    db: Session,
    *,
    settings: Settings,
    scope: str,
    raw_key: str,
    limit: int,
    window_seconds: int,
    detail: str = "Too many attempts. Please try again later.",
) -> None:
    """Enforce shared PostgreSQL rate limiting (or memory mode in non-prod dev/unit tests)."""
    is_prod = settings.app_env.strip().lower() == "production"
    if not is_prod and settings.auth_rate_limit_backend == "memory":
        decision = login_ip_rate_limiter.check_and_record_decision(
            f"{scope}:{raw_key}",
            limit=limit,
            window_seconds=window_seconds,
        )
    else:
        try:
            decision = postgres_rate_limiter.check_and_record(
                db.get_bind(),
                scope=scope,
                raw_key=raw_key,
                limit=limit,
                window_seconds=window_seconds,
                cleanup_interval_seconds=settings.auth_rate_limit_cleanup_interval_seconds,
            )
        except RateLimitBackendError as exc:
            raise RateLimitServiceUnavailableError(retry_after_seconds=60) from exc

    if not decision.allowed:
        raise RateLimitExceededError(
            detail=detail,
            retry_after_seconds=decision.retry_after_seconds,
        )


def authenticate_and_create_session(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    client_ip: str | None,
    user_agent: str | None,
    existing_raw_session_token: str | None = None,
) -> tuple[AuthSessionResponse, str, str]:
    """Authenticate user with non-blocking Argon2id, row-locked state transitions, and rotation."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    enforce_rate_limit(
        db,
        settings=settings,
        scope="login_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many login attempts. Please try again later.",
    )

    clean_email = email.strip().lower()
    now = datetime.now(UTC)

    # Phase 1: Unlocked snapshot read so Argon2id never holds a DB row lock.
    snapshot = db.execute(
        select(
            User.id,
            User.password_hash,
            User.is_active,
            User.locked_until,
            User.password_updated_at,
        ).where(User.email == clean_email)
    ).first()
    # Close read snapshot transaction before running CPU-intensive Argon2id.
    db.rollback()

    if snapshot is None:
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    snapshot_user_id, snapshot_pw_hash, snapshot_active, snapshot_locked_until, snapshot_pw_updated_at = (
        snapshot
    )
    if not snapshot_active or (
        snapshot_locked_until is not None and snapshot_locked_until > now
    ):
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    # Phase 2: Perform Argon2id verification (and optional rehash) outside database locks.
    password_ok = verify_password(password, snapshot_pw_hash)
    rehashed_pw = (
        hash_password(password)
        if password_ok and needs_rehash(snapshot_pw_hash)
        else None
    )

    # Phase 3: Short row-locked critical section with consistent User -> UserSession lock order.
    locked_now = datetime.now(UTC)
    user = db.scalars(
        select(User).where(User.id == snapshot_user_id).with_for_update()
    ).first()
    if user is None or not user.is_active:
        db.rollback()
        raise InvalidCredentialsError()
    if user.locked_until is not None and user.locked_until > locked_now:
        db.rollback()
        raise InvalidCredentialsError()

    # Reject stale-password attempts if a concurrent password change/reset committed in between.
    if (
        user.password_hash != snapshot_pw_hash
        or user.password_updated_at != snapshot_pw_updated_at
    ):
        db.rollback()
        raise InvalidCredentialsError()

    if not password_ok:
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.auth_max_failed_attempts:
            user.locked_until = locked_now + timedelta(
                minutes=settings.auth_lockout_minutes
            )
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
        raise InvalidCredentialsError()

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = locked_now
    if rehashed_pw is not None:
        user.password_hash = rehashed_pw

    if existing_raw_session_token:
        old_hash = hash_token(existing_raw_session_token)
        db.execute(
            update(UserSession)
            .where(
                UserSession.token_hash == old_hash,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=locked_now)
        )

    memberships = get_user_workspace_memberships(db, user_id=user.id)
    initial_workspace_id = memberships[0].workspace_id if memberships else None

    _, raw_session_token, raw_csrf_token = _issue_session_record(
        db,
        user_id=user.id,
        active_workspace_id=initial_workspace_id,
        settings=settings,
        client_ip=client_ip,
        user_agent=user_agent,
        now=locked_now,
    )
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise

    response, _ = _build_session_response(user, memberships, initial_workspace_id)
    return response, raw_session_token, raw_csrf_token


def resolve_authenticated_session(
    db: Session,
    *,
    raw_session_token: str | None,
    settings: Settings,
) -> AuthenticatedSessionContext:
    """Resolve and validate an active opaque server-side session token."""
    if not raw_session_token or not raw_session_token.strip():
        raise SessionRequiredError()

    token_digest = hash_token(raw_session_token.strip())
    row = db.execute(
        select(UserSession, User)
        .join(User, UserSession.user_id == User.id)
        .where(UserSession.token_hash == token_digest)
    ).first()
    if row is None:
        raise SessionRequiredError()

    session_record, user = row
    now = datetime.now(UTC)

    if session_record.revoked_at is not None:
        raise SessionRequiredError()
    if session_record.expires_at <= now:
        raise SessionRequiredError()
    idle_deadline = session_record.last_seen_at + timedelta(
        minutes=settings.session_idle_ttl_minutes
    )
    if idle_deadline <= now:
        raise SessionRequiredError()
    if not user.is_active:
        raise SessionRequiredError()

    memberships = get_user_workspace_memberships(db, user_id=user.id)
    valid_ids = {m.workspace_id for m in memberships}
    resolved_workspace_id = session_record.active_workspace_id
    needs_commit = False

    if resolved_workspace_id not in valid_ids:
        resolved_workspace_id = memberships[0].workspace_id if memberships else None
        session_record.active_workspace_id = resolved_workspace_id
        needs_commit = True

    if (now - session_record.last_seen_at).total_seconds() >= 60:
        session_record.last_seen_at = now
        needs_commit = True

    if needs_commit:
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise

    active_summary = next(
        (m for m in memberships if m.workspace_id == resolved_workspace_id),
        None,
    )
    return AuthenticatedSessionContext(
        user=user,
        session=session_record,
        workspaces=memberships,
        active_workspace=active_summary,
    )


def logout_session(db: Session, *, session_record: UserSession) -> None:
    """Immediately revoke the current server-side session."""
    session_record.revoked_at = datetime.now(UTC)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def switch_active_workspace(
    db: Session,
    *,
    auth_ctx: AuthenticatedSessionContext,
    workspace_id: uuid.UUID,
) -> AuthSessionResponse:
    """Switch the active workspace on the current session after verifying membership."""
    membership = resolve_workspace_membership(
        db,
        user_id=auth_ctx.user.id,
        workspace_id=workspace_id,
    )
    auth_ctx.session.active_workspace_id = membership.workspace_id
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    response, _ = _build_session_response(
        auth_ctx.user,
        auth_ctx.workspaces,
        membership.workspace_id,
    )
    return response


def change_password_and_rotate_session(
    db: Session,
    *,
    auth_ctx: AuthenticatedSessionContext,
    current_password: str,
    new_password: str,
    settings: Settings,
    client_ip: str | None,
    user_agent: str | None,
) -> tuple[str, str]:
    """Verify current password, lock User row, rehash with Argon2id, revoke sessions, and rotate."""
    user_id = auth_ctx.user.id
    snapshot_pw_hash = auth_ctx.user.password_hash
    active_workspace_id = auth_ctx.session.active_workspace_id

    if not verify_password(current_password, snapshot_pw_hash):
        raise InvalidCredentialsError("Current password is incorrect.")

    validate_new_password(new_password, min_length=settings.auth_password_min_length)
    if new_password == current_password:
        raise PasswordPolicyError(
            "New password must differ from your current password."
        )

    # Compute expensive Argon2id hash before taking row lock.
    new_password_hash = hash_password(new_password)
    now = datetime.now(UTC)

    # Lock User row first (consistent lock order: User -> UserSession) to serialize against logins.
    user = db.scalars(
        select(User).where(User.id == user_id).with_for_update()
    ).first()
    if (
        user is None
        or not user.is_active
        or user.password_hash != snapshot_pw_hash
    ):
        db.rollback()
        raise InvalidCredentialsError("Current password is incorrect.")

    user.password_hash = new_password_hash
    user.password_updated_at = now
    user.failed_login_attempts = 0
    user.locked_until = None

    # Revoke every active session for this user (including the pre-rotation session).
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    _, raw_session_token, raw_csrf_token = _issue_session_record(
        db,
        user_id=user.id,
        active_workspace_id=active_workspace_id,
        settings=settings,
        client_ip=client_ip,
        user_agent=user_agent,
        now=now,
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return raw_session_token, raw_csrf_token


def build_auth_session_response(
    auth_ctx: AuthenticatedSessionContext,
) -> AuthSessionResponse:
    """Serialize an AuthenticatedSessionContext into AuthSessionResponse."""
    response, _ = _build_session_response(
        auth_ctx.user,
        auth_ctx.workspaces,
        auth_ctx.active_workspace.workspace_id if auth_ctx.active_workspace else None,
    )
    return response


class RecoveryTokenInvalidError(AuthServiceError):
    """Raised when a password recovery token is missing, invalid, revoked, used, or expired."""

    def __init__(
        self,
        detail: str = "Password recovery link is invalid or has expired.",
    ) -> None:
        super().__init__(
            status_code=400,
            error_code="invalid_recovery_token",
            detail=detail,
        )


def request_password_recovery(
    db: Session,
    *,
    email: str,
    settings: Settings,
    client_ip: str | None,
) -> None:
    """Initiate self-service email password recovery with rate limiting and enumeration resistance."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    clean_email = email.strip().lower()

    enforce_rate_limit(
        db,
        settings=settings,
        scope="pw_recovery_req_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many password recovery requests. Please try again later.",
    )
    enforce_rate_limit(
        db,
        settings=settings,
        scope="pw_recovery_req_acct",
        raw_key=clean_email,
        limit=settings.auth_recovery_rate_limit_attempts,
        window_seconds=settings.auth_recovery_rate_limit_window_seconds,
        detail="Too many password recovery requests. Please try again later.",
    )

    user = db.scalars(
        select(User)
        .where(User.email == clean_email, User.is_active.is_(True))
        .with_for_update()
    ).first()
    if user is None:
        # Preserve generic enumeration-resistant behavior without leaking existence.
        db.rollback()
        return

    now = datetime.now(UTC)
    db.execute(
        update(PasswordRecoveryToken)
        .where(
            PasswordRecoveryToken.user_id == user.id,
            PasswordRecoveryToken.purpose == "password_recovery",
            PasswordRecoveryToken.consumed_at.is_(None),
            PasswordRecoveryToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    raw_token = generate_opaque_token()
    recovery = PasswordRecoveryToken(
        user_id=user.id,
        purpose="password_recovery",
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=settings.auth_recovery_token_ttl_minutes),
        requested_ip=ip_key[:64],
    )
    try:
        db.add(recovery)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    # Dispatch recovery email strictly post-commit; never expose failures or raw tokens.
    try:
        from app.notifications.email_providers import get_email_provider
        from app.notifications.interfaces import EmailPayload
        from app.notifications.templates import build_password_recovery_email

        provider = get_email_provider(settings)
        _, subject, body = build_password_recovery_email(
            frontend_base_url=settings.normalized_frontend_base_url,
            raw_token=raw_token,
            ttl_minutes=settings.auth_recovery_token_ttl_minutes,
        )
        provider.send_email(
            EmailPayload(
                to_email=user.email,
                subject=subject,
                text_body=body,
                idempotency_key=f"opsbridge-pwreset-{recovery.id}",
            )
        )
    except Exception:
        pass


def reset_password_with_token(
    db: Session,
    *,
    token: str,
    new_password: str,
    settings: Settings,
    client_ip: str | None,
) -> None:
    """Validate token & policy, update Argon2id hash atomically, and revoke all user sessions."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    enforce_rate_limit(
        db,
        settings=settings,
        scope="pw_recovery_verify_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many password reset attempts. Please try again later.",
    )

    validate_new_password(new_password, min_length=settings.auth_password_min_length)
    # Run Argon2id outside DB row locks
    new_password_hash = hash_password(new_password)

    token_digest = hash_token(token)
    now = datetime.now(UTC)

    # Consistent lock ordering: PasswordRecoveryToken -> User -> UserSession
    token_row = db.scalars(
        select(PasswordRecoveryToken)
        .where(
            PasswordRecoveryToken.token_hash == token_digest,
            PasswordRecoveryToken.purpose == "password_recovery",
        )
        .with_for_update()
    ).first()
    if (
        token_row is None
        or token_row.consumed_at is not None
        or token_row.revoked_at is not None
        or token_row.expires_at <= now
    ):
        db.rollback()
        raise RecoveryTokenInvalidError()

    user = db.scalars(
        select(User)
        .where(User.id == token_row.user_id)
        .with_for_update()
    ).first()
    if user is None or not user.is_active:
        db.rollback()
        raise RecoveryTokenInvalidError()

    token_row.consumed_at = now
    db.execute(
        update(PasswordRecoveryToken)
        .where(
            PasswordRecoveryToken.user_id == user.id,
            PasswordRecoveryToken.id != token_row.id,
            PasswordRecoveryToken.consumed_at.is_(None),
            PasswordRecoveryToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    user.password_hash = new_password_hash
    user.password_updated_at = now
    user.failed_login_attempts = 0
    user.locked_until = None

    # Revoke every active session so stale sessions or parallel logins cannot survive.
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
