"""FastAPI dependencies for session authentication, CSRF, Origin checks, and workspace resolution."""

from collections.abc import Callable
from dataclasses import dataclass
import ipaddress
from urllib.parse import urlparse
import uuid

from fastapi import Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.auth.rbac import Permission, has_permission
from app.auth.schemas import WorkspaceMembershipSummary
from app.auth.security import constant_time_equals, hash_token
from app.auth.service import (
    AuthenticatedSessionContext,
    CsrfValidationError,
    PermissionDeniedError,
    WorkspaceAccessError,
    resolve_authenticated_session,
    resolve_workspace_membership,
)
from app.core.config import Settings, get_settings
from app.core.observability import bind_actor_context
from app.db.session import get_db
from app.models.auth import WorkspaceRole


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


def _parse_ip_address(
    raw_value: str | None,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw_value:
        return None
    candidate = raw_value.strip()
    if not candidate:
        return None
    # Handle [IPv6]:port or IPv4:port formatting conservatively.
    if candidate.startswith("["):
        end_bracket = candidate.find("]")
        if end_bracket != -1:
            candidate = candidate[1:end_bracket]
    elif candidate.count(":") == 1 and "." in candidate:
        candidate = candidate.split(":", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _is_trusted_proxy(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
    trusted_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    return any(addr in network for network in trusted_networks)


def extract_client_ip(
    request: Request,
    settings: Settings | None = None,
) -> str | None:
    """Resolve client IP, trusting forwarded headers strictly from trusted proxy CIDRs."""
    peer_raw = request.client.host if request.client and request.client.host else None
    if not peer_raw:
        return None
    peer_ip = _parse_ip_address(peer_raw)
    if peer_ip is None:
        return peer_raw.strip() or None

    resolved_settings = settings or get_settings()
    trusted_networks = resolved_settings.trusted_proxy_networks
    if not trusted_networks or not _is_trusted_proxy(peer_ip, trusted_networks):
        return str(peer_ip)

    raw_xff = request.headers.get("X-Forwarded-For")
    if raw_xff:
        hops = [part.strip() for part in raw_xff.split(",") if part.strip()]
        # Walk right-to-left through trusted reverse-proxy hops.
        for hop in reversed(hops):
            hop_ip = _parse_ip_address(hop)
            if hop_ip is None:
                # Reject malformed spoofed XFF chains by falling back conservatively.
                break
            if not _is_trusted_proxy(hop_ip, trusted_networks):
                return str(hop_ip)

    raw_real_ip = request.headers.get("X-Real-IP")
    real_ip = _parse_ip_address(raw_real_ip)
    if real_ip is not None and not _is_trusted_proxy(real_ip, trusted_networks):
        return str(real_ip)

    return str(peer_ip)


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


def _resolve_workspace_from_header_or_active(
    *,
    x_workspace_id: str | None,
    auth_ctx: AuthenticatedSessionContext,
    db: Session,
) -> WorkspaceMembershipSummary:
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


def get_workspace_membership_context(
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-ID"),
    auth_ctx: AuthenticatedSessionContext = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> WorkspaceMembershipSummary:
    """Resolve and verify active workspace membership for read-only requests."""
    return _resolve_workspace_from_header_or_active(
        x_workspace_id=x_workspace_id,
        auth_ctx=auth_ctx,
        db=db,
    )


def get_workspace_mutation_context(
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-ID"),
    auth_ctx: AuthenticatedSessionContext = Depends(require_authenticated_mutation),
    db: Session = Depends(get_db),
) -> WorkspaceMembershipSummary:
    """Enforce session, strict Origin, bound CSRF token, and persisted workspace membership."""
    return _resolve_workspace_from_header_or_active(
        x_workspace_id=x_workspace_id,
        auth_ctx=auth_ctx,
        db=db,
    )


@dataclass(frozen=True)
class ActorContext:
    """Server-verified identity and workspace RBAC context resolved from session + DB."""

    user_id: uuid.UUID
    email: str
    display_name: str
    workspace_id: uuid.UUID
    workspace_slug: str
    workspace_name: str
    role: WorkspaceRole
    is_default: bool

    @property
    def actor_label(self) -> str:
        """Canonical verified actor display snapshot truncated cleanly to 120 chars."""
        return f"{self.display_name} ({self.email})"[:120]


def require_permission(
    permission: Permission,
    *,
    mutation: bool = True,
) -> Callable[..., ActorContext]:
    """Build a FastAPI dependency enforcing auth, workspace isolation, and RBAC permission."""
    ws_dep = (
        get_workspace_mutation_context
        if mutation
        else get_workspace_membership_context
    )
    auth_dep = require_authenticated_mutation if mutation else get_current_session

    def _dependency(
        ws: WorkspaceMembershipSummary = Depends(ws_dep),
        auth_ctx: AuthenticatedSessionContext = Depends(auth_dep),
    ) -> ActorContext:
        if not has_permission(ws.role, permission):
            raise PermissionDeniedError(
                f"Role '{ws.role.value}' lacks required permission '{permission.value}'."
            )
        bind_actor_context(workspace_id=ws.workspace_id, actor_user_id=auth_ctx.user.id)
        return ActorContext(
            user_id=auth_ctx.user.id,
            email=auth_ctx.user.email,
            display_name=auth_ctx.user.display_name,
            workspace_id=ws.workspace_id,
            workspace_slug=ws.workspace_slug,
            workspace_name=ws.workspace_name,
            role=ws.role,
            is_default=ws.is_default,
        )

    return _dependency
