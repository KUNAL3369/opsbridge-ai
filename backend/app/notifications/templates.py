"""Plain-text transactional notification templates free of sensitive payload data."""

from app.notifications.interfaces import build_frontend_action_url


def build_workspace_invitation_email(
    *,
    frontend_base_url: str,
    workspace_name: str,
    inviter_name: str,
    role_label: str,
    raw_token: str,
    expires_in_hours: int,
) -> tuple[str, str, str]:
    """Return (template_id, subject, plain_text_body) for a workspace invitation."""
    accept_url = build_frontend_action_url(
        frontend_base_url,
        "/accept-invitation",
        token=raw_token,
    )
    subject = f"Invitation to join {workspace_name} on OpsBridge AI"
    body = (
        f"Hello,\n\n"
        f"{inviter_name} has invited you to join workspace '{workspace_name}' "
        f"on OpsBridge AI with role '{role_label}'.\n\n"
        f"Accept your invitation using this single-use link (expires in {expires_in_hours} hours):\n"
        f"{accept_url}\n\n"
        f"If you did not expect this invitation, you can safely ignore this message.\n"
    )
    return "workspace_invitation_v1", subject, body


def build_operational_event_email(
    *,
    frontend_base_url: str,
    event_type: str,
    workspace_name: str,
    request_title: str,
    request_id: str,
    status_label: str,
    summary_note: str | None = None,
) -> tuple[str, str, str]:
    """Build safe plain-text operational alert without tool args, documents, or secrets."""
    detail_url = build_frontend_action_url(
        frontend_base_url,
        f"/requests/{request_id}",
    )
    subject = f"[{workspace_name}] OpsBridge AI: {status_label} — {request_title[:80]}"
    note_line = f"Details: {summary_note}\n" if summary_note else ""
    body = (
        f"Workspace: {workspace_name}\n"
        f"Event: {event_type}\n"
        f"Request: {request_title[:140]}\n"
        f"Status: {status_label}\n"
        f"{note_line}\n"
        f"Review in OpsBridge AI:\n{detail_url}\n"
    )
    return f"{event_type}_v1", subject, body


def build_password_recovery_email(
    *,
    frontend_base_url: str,
    raw_token: str,
    ttl_minutes: int,
) -> tuple[str, str, str]:
    """Return (template_id, subject, plain_text_body) for self-service email password recovery."""
    reset_url = build_frontend_action_url(
        frontend_base_url,
        "/reset-password",
        token=raw_token,
    )
    subject = "OpsBridge AI password recovery"
    body = (
        f"Hello,\n\n"
        f"We received a request to reset the password for your OpsBridge AI account.\n\n"
        f"Use this single-use link to set a new password (expires in {ttl_minutes} minutes):\n"
        f"{reset_url}\n\n"
        f"If you did not request a password reset, you can ignore this message and your password will remain unchanged.\n"
    )
    return "password_recovery_v1", subject, body
