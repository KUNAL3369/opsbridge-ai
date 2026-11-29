"""Authentication, session management, and MVP workspace creation endpoints (OPS-009A)."""

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    clear_auth_cookies,
    extract_client_ip,
    get_current_session,
    require_authenticated_mutation,
    set_auth_cookies,
    verify_request_origin,
)
from app.auth.schemas import (
    AuthSessionResponse,
    ChangePasswordRequest,
    LoginRequest,
    LogoutResponse,
    PasswordChangeResponse,
    WorkspaceCreateRequest,
    WorkspaceMembershipSummary,
    WorkspaceSwitchRequest,
)
from app.auth.service import (
    AuthServiceError,
    AuthenticatedSessionContext,
    authenticate_and_create_session,
    build_auth_session_response,
    change_password_and_rotate_session,
    create_workspace_for_user,
    logout_session,
    switch_active_workspace,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["auth"])


def auth_error_response(exc: AuthServiceError) -> JSONResponse:
    """Serialize structured authentication/CSRF/workspace error payloads."""
    headers = (
        {"WWW-Authenticate": "Cookie"}
        if exc.status_code == status.HTTP_401_UNAUTHORIZED
        else None
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error_code": exc.error_code,
        },
        headers=headers,
    )


@router.post(
    "/auth/login",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate user credentials and issue an HttpOnly opaque session cookie",
)
def login_endpoint(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Validate email/password with constant-time failure handling and rotate any prior session."""
    verify_request_origin(request, settings, require_header=False)
    existing_token = request.cookies.get(settings.session_cookie_name)
    session_response, raw_session_token, raw_csrf_token = (
        authenticate_and_create_session(
            db,
            email=payload.email,
            password=payload.password,
            settings=settings,
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("User-Agent"),
            existing_raw_session_token=existing_token,
        )
    )
    set_auth_cookies(
        response,
        raw_session_token=raw_session_token,
        raw_csrf_token=raw_csrf_token,
        settings=settings,
    )
    return session_response


@router.post(
    "/auth/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke the active server-side session and clear session cookies",
)
def logout_endpoint(
    response: Response,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LogoutResponse:
    """Immediately revoke the active session in PostgreSQL and clear cookies."""
    logout_session(db, session_record=auth_ctx.session)
    clear_auth_cookies(response, settings=settings)
    return LogoutResponse(logged_out=True)


@router.get(
    "/auth/me",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Return the authenticated user, active workspace, and memberships",
)
def get_me_endpoint(
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
) -> AuthSessionResponse:
    """Return current session identity and persisted workspace memberships."""
    return build_auth_session_response(auth_ctx)


@router.post(
    "/auth/workspace",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Switch the active workspace on the current authenticated session",
)
def switch_workspace_endpoint(
    payload: WorkspaceSwitchRequest,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    """Validate persisted membership before updating active_workspace_id."""
    return switch_active_workspace(
        db,
        auth_ctx=auth_ctx,
        workspace_id=payload.workspace_id,
    )


@router.post(
    "/auth/change-password",
    response_model=PasswordChangeResponse,
    status_code=status.HTTP_200_OK,
    summary="Update current user's password, revoke prior sessions, and rotate active session",
)
def change_password_endpoint(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PasswordChangeResponse:
    """Verify current password, rehash with Argon2id, revoke all prior sessions, and rotate."""
    raw_session_token, raw_csrf_token = change_password_and_rotate_session(
        db,
        auth_ctx=auth_ctx,
        current_password=payload.current_password,
        new_password=payload.new_password,
        settings=settings,
        client_ip=extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    set_auth_cookies(
        response,
        raw_session_token=raw_session_token,
        raw_csrf_token=raw_csrf_token,
        settings=settings,
    )
    return PasswordChangeResponse(password_updated=True, sessions_rotated=True)


@router.get(
    "/workspaces",
    response_model=list[WorkspaceMembershipSummary],
    status_code=status.HTTP_200_OK,
    summary="List active workspaces where the current user holds persisted membership",
)
def list_my_workspaces_endpoint(
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
) -> list[WorkspaceMembershipSummary]:
    """Return workspaces scoped strictly to the authenticated user's memberships."""
    return auth_ctx.workspaces


@router.post(
    "/workspaces",
    response_model=WorkspaceMembershipSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new workspace and assign the creating user as initial Owner",
)
def create_workspace_endpoint(
    payload: WorkspaceCreateRequest,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
) -> WorkspaceMembershipSummary:
    """MVP workspace creation policy: authenticated user creates workspace as Owner."""
    return create_workspace_for_user(
        db,
        user=auth_ctx.user,
        name=payload.name,
        slug=payload.slug,
        session=auth_ctx.session,
    )
