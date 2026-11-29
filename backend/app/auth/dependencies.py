"""FastAPI dependencies for session authentication, CSRF, Origin checks, and workspace resolution."""

from urllib.parse import urlparse
import uuid

from fastapi import Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.auth.schemas import WorkspaceMembershipSummary
from app.auth.security import constant_time_equals, hash_token
from app.auth.service import (
    AuthenticatedSessionContext,
    CsrfValidationError,
    WorkspaceAccessError,
    resolve_authenticated_session,
    resolve_workspace_membership,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db


def _normalize_origin(raw_url: str | None) -> str | None:
    if not raw_url:
        return None
    cleaned = raw_url.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def extract_client_ip(request: Request) -> str | None:
    """Return the remote client IP without blindly trusting arbitrary proxy chains."""
    if request.client and request.client.host:
        return request.client.host
    return None


def verify_request_origin(
    request: Request,
    settings: Settings,
    *,
    require_header: bool,
) -> None:
    """Verify Origin (or Referer fallback) matches configured allowed origins."""
    raw_origin = request.headers.get("Origin")
    raw_referer = request.headers.get("Referer")

    if raw_origin is not None:
        normalized = _normalize_origin(raw_origin)
    elif raw_referer is not None:
        normalized = _normalize_origin(raw_referer)
    else:
        if require_header:
            raise CsrfValidationError(
                "Missing Origin or Referer header on state-changing request."
            )
        return

    if normalized is None or normalized not in settings.effective_allowed_origins:
        raise CsrfValidationError("Request origin is not permitted.")


def verify_csrf_token(
    request: Request,
    auth_ctx: AuthenticatedSessionContext,
    settings: Settings,
) -> None:
    """Validate double-submit CSRF cookie and header against the session's bound CSRF hash."""
    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    csrf_header = request.headers.get(settings.csrf_header_name)
    if not csrf_cookie or not csrf_header:
        raise CsrfValidationError("Missing CSRF token cookie or header.")
    if not constant_time_equals(csrf_cookie, csrf_header):
        raise CsrfValidationError("CSRF cookie and header mismatch.")
    if not constant_time_equals(
        hash_token(csrf_header),
        auth_ctx.session.csrf_token_hash,
    ):
        raise CsrfValidationError("CSRF token is invalid for the active session.")


def set_auth_cookies(
    response: Response,
    *,
    raw_session_token: str,
    raw_csrf_token: str,
    settings: Settings,
) -> None:
    """Attach HttpOnly opaque session cookie and readable double-submit CSRF cookie."""
    secure = settings.effective_session_cookie_secure
    max_age = settings.session_absolute_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=raw_csrf_token,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )


def clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    """Clear session and CSRF cookies from the client browser."""
    secure = settings.effective_session_cookie_secure
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=secure,
        samesite=settings.session_cookie_samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        secure=secure,
        samesite=settings.session_cookie_samesite,
    )


def get_current_session(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedSessionContext:
    """Authenticate the caller via server-side opaque session cookie."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    return resolve_authenticated_session(
        db,
        raw_session_token=raw_token,
        settings=settings,
    )


def require_authenticated_mutation(
    request: Request,
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedSessionContext:
    """Require valid session, strict Origin match, and bound CSRF token on mutations."""
    verify_request_origin(request, settings, require_header=True)
    verify_csrf_token(request, auth_ctx, settings)
    return auth_ctx


def get_workspace_membership_context(
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-ID"),
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> WorkspaceMembershipSummary:
    """Resolve and verify active workspace membership, never trusting unverified headers."""
    if x_workspace_id is not None and x_workspace_id.strip():
        try:
            requested_id = uuid.UUID(x_workspace_id.strip())
        except ValueError as exc:
            raise WorkspaceAccessError("Invalid X-Workspace-ID header.") from exc
        return resolve_workspace_membership(
            db,
            user_id=auth_ctx.user.id,
            workspace_id=requested_id,
        )

    if auth_ctx.active_workspace is None:
        raise WorkspaceAccessError("User does not belong to any active workspace.")
    return auth_ctx.active_workspace
