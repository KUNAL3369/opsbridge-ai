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
    verify_csrf_token,
    verify_request_origin,
)
from app.auth.otp import (
    OtpFeatureDisabledError,
    issue_otp_challenge,
    verify_otp_challenge,
)
from app.auth.schemas import (
    AcceptInvitationRequest,
    AuthSessionResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    LogoutResponse,
    PasswordChangeResponse,
    PhoneOtpChallengeResponse,
    PhoneOtpEnrollRequest,
    PhoneOtpVerifyRequest,
    PhoneOtpVerifyResponse,
    ResetPasswordRequest,
    ResetPasswordResponse,
    WorkspaceCreateRequest,
    WorkspaceMembershipSummary,
    WorkspaceSwitchRequest,
)
from app.auth.security import verify_password
from app.auth.service import (
    AuthServiceError,
    AuthenticatedSessionContext,
    InvalidCredentialsError,
    SessionRequiredError,
    authenticate_and_create_session,
    build_auth_session_response,
    change_password_and_rotate_session,
    create_workspace_for_user,
    logout_session,
    request_password_recovery,
    reset_password_with_token,
    resolve_authenticated_session,
    switch_active_workspace,
)
from datetime import UTC, datetime
from sqlalchemy import select
from app.models.auth import User
from app.notifications.whatsapp_providers import (
    get_whatsapp_provider,
    mask_phone,
    normalize_phone,
)
from app.auth.workspace_admin import accept_workspace_invitation
from app.core.config import Settings, get_settings
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["auth"])


def auth_error_response(exc: AuthServiceError) -> JSONResponse:
    """Serialize structured authentication/CSRF/workspace error payloads."""
    headers: dict[str, str] = {}
    if exc.status_code == status.HTTP_401_UNAUTHORIZED:
        headers["WWW-Authenticate"] = "Cookie"
    retry_after = getattr(exc, "retry_after_seconds", None)
    if isinstance(retry_after, int) and retry_after > 0:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error_code": exc.error_code,
        },
        headers=headers or None,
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
            client_ip=extract_client_ip(request, settings),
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
        client_ip=extract_client_ip(request, settings),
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


@router.post(
    "/auth/accept-invitation",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Redeem a controlled workspace invitation token",
)
def accept_invitation_endpoint(
    payload: AcceptInvitationRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Redeem an invitation either as a new user registration or signed-in existing user."""
    verify_request_origin(request, settings, require_header=False)
    current_ctx: AuthenticatedSessionContext | None = None
    raw_token = request.cookies.get(settings.session_cookie_name)
    if raw_token:
        try:
            current_ctx = resolve_authenticated_session(
                db,
                raw_session_token=raw_token,
                settings=settings,
            )
        except SessionRequiredError:
            current_ctx = None

    if current_ctx is not None:
        verify_request_origin(request, settings, require_header=True)
        verify_csrf_token(request, current_ctx, settings)

    session_response, issued_tokens = accept_workspace_invitation(
        db,
        token=payload.token,
        display_name=payload.display_name,
        password=payload.password,
        authenticated_user=current_ctx.user if current_ctx is not None else None,
        authenticated_session=current_ctx.session if current_ctx is not None else None,
        settings=settings,
        client_ip=extract_client_ip(request, settings),
        user_agent=request.headers.get("User-Agent"),
    )
    if issued_tokens is not None:
        raw_session_token, raw_csrf_token = issued_tokens
        set_auth_cookies(
            response,
            raw_session_token=raw_session_token,
            raw_csrf_token=raw_csrf_token,
            settings=settings,
        )
    return session_response


@router.post(
    "/auth/forgot-password",
    response_model=ForgotPasswordResponse,
    status_code=status.HTTP_200_OK,
    summary="Request an email password recovery link (generic response prevents enumeration)",
)
def forgot_password_endpoint(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ForgotPasswordResponse:
    """Rate-limit and initiate self-service email password recovery cleanly."""
    verify_request_origin(request, settings, require_header=False)
    request_password_recovery(
        db,
        email=payload.email,
        settings=settings,
        client_ip=extract_client_ip(request, settings),
    )
    return ForgotPasswordResponse(
        accepted=True,
        message=(
            "If an active account matches that email address, password recovery instructions have been processed."
        ),
    )


@router.post(
    "/auth/reset-password",
    response_model=ResetPasswordResponse,
    status_code=status.HTTP_200_OK,
    summary="Complete password recovery with a single-use token and revoke all sessions",
)
def reset_password_endpoint(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ResetPasswordResponse:
    """Validate recovery token, update Argon2id password hash, and revoke active sessions."""
    verify_request_origin(request, settings, require_header=False)
    reset_password_with_token(
        db,
        token=payload.token,
        new_password=payload.new_password,
        settings=settings,
        client_ip=extract_client_ip(request, settings),
    )
    clear_auth_cookies(response, settings=settings)
    return ResetPasswordResponse(password_reset=True, sessions_revoked=True)


@router.post(
    "/auth/otp/phone/enroll",
    response_model=PhoneOtpChallengeResponse,
    status_code=status.HTTP_200_OK,
    summary="Experimental disabled-by-default WhatsApp phone verification enrollment",
)
def enroll_phone_otp_endpoint(
    payload: PhoneOtpEnrollRequest,
    request: Request,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PhoneOtpChallengeResponse:
    """Require reauthentication and send an HMAC-protected WhatsApp OTP when explicitly enabled."""
    if (
        not settings.experimental_whatsapp_otp_enabled
        or settings.whatsapp_provider != "gowa"
    ):
        raise OtpFeatureDisabledError(
            "Experimental WhatsApp OTP verification is disabled in this deployment."
        )
    if not verify_password(payload.current_password, auth_ctx.user.password_hash):
        raise InvalidCredentialsError("Current password is incorrect.")

    challenge, raw_otp = issue_otp_challenge(
        db,
        user=auth_ctx.user,
        purpose="phone_enrollment",
        channel="whatsapp",
        destination_raw=payload.phone_e164,
        settings=settings,
        client_ip=extract_client_ip(request, settings),
    )
    wa_provider = get_whatsapp_provider(settings)
    result = wa_provider.send_message(
        phone_e164=normalize_phone(payload.phone_e164),
        message=(
            f"OpsBridge AI verification code: {raw_otp}. "
            f"Valid for {settings.otp_ttl_seconds // 60} minutes. Never share this code."
        ),
    )
    return PhoneOtpChallengeResponse(
        challenge_id=challenge.id,
        destination_masked=challenge.destination_masked,
        expires_at=challenge.expires_at,
        delivery_status=result.status.value,
    )


@router.post(
    "/auth/otp/phone/verify",
    response_model=PhoneOtpVerifyResponse,
    status_code=status.HTTP_200_OK,
    summary="Experimental disabled-by-default WhatsApp OTP verification completion",
)
def verify_phone_otp_endpoint(
    payload: PhoneOtpVerifyRequest,
    request: Request,
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PhoneOtpVerifyResponse:
    """Verify HMAC-bound OTP challenge and record verified user phone ownership."""
    if (
        not settings.experimental_whatsapp_otp_enabled
        or settings.whatsapp_provider != "gowa"
    ):
        raise OtpFeatureDisabledError(
            "Experimental WhatsApp OTP verification is disabled in this deployment."
        )
    clean_phone = normalize_phone(payload.phone_e164)
    challenge = verify_otp_challenge(
        db,
        challenge_id=payload.challenge_id,
        expected_user_id=auth_ctx.user.id,
        expected_purpose="phone_enrollment",
        otp_code=payload.otp_code,
        settings=settings,
        client_ip=extract_client_ip(request, settings),
    )
    if challenge.destination_masked != mask_phone(clean_phone):
        raise InvalidCredentialsError("Phone number does not match verification challenge.")

    locked_user = db.scalars(
        select(User).where(User.id == auth_ctx.user.id).with_for_update()
    ).first()
    if locked_user is not None:
        locked_user.phone_e164 = clean_phone
        locked_user.phone_verified_at = datetime.now(UTC)
        db.commit()
    return PhoneOtpVerifyResponse(
        phone_verified=True,
        phone_masked=mask_phone(clean_phone),
    )
