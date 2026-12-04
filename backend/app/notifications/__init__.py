"""Notification delivery infrastructure package for OpsBridge AI."""

from app.notifications.email_providers import (
    DisabledEmailProvider,
    ResendEmailProvider,
    SmtpEmailProvider,
    get_email_provider,
)
from app.notifications.interfaces import (
    EmailDeliveryResult,
    EmailPayload,
    EmailProvider,
    build_frontend_action_url,
    mask_email,
)
from app.notifications.service import (
    deliver_workspace_invitation_email,
    dispatch_operational_event_notifications,
    get_or_update_member_notification_preferences,
)

__all__ = [
    "DisabledEmailProvider",
    "EmailDeliveryResult",
    "EmailPayload",
    "EmailProvider",
    "ResendEmailProvider",
    "SmtpEmailProvider",
    "build_frontend_action_url",
    "deliver_workspace_invitation_email",
    "dispatch_operational_event_notifications",
    "get_email_provider",
    "get_or_update_member_notification_preferences",
    "mask_email",
]
