"""Post-commit notification dispatch, deduplication, and preference management."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.rbac import Permission, has_permission
from app.core.config import Settings
from app.models.auth import User, Workspace, WorkspaceInvitation, WorkspaceMembership, WorkspaceRole
from app.models.notifications import (
    NotificationChannel,
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationPreference,
    WorkspaceIntegrationPolicy,
)
from app.notifications.email_providers import get_email_provider
from app.notifications.interfaces import EmailPayload, mask_email
from app.notifications.templates import (
    build_operational_event_email,
    build_workspace_invitation_email,
)
from app.notifications.whatsapp_providers import (
    get_whatsapp_provider,
    mask_phone,
    normalize_phone,
)

logger = logging.getLogger("opsbridge.notifications.service")

_MAX_OPERATIONAL_RECIPIENTS = 10


def _claim_or_skip_delivery(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    notification_type: str,
    channel: NotificationChannel,
    template_id: str,
    event_key: str,
    recipient_masked: str,
    provider: str,
    initial_status: NotificationDeliveryStatus,
    correlation_id: uuid.UUID | None,
) -> NotificationDelivery | None:
    """Insert deduplicated delivery claim row cleanly; returns None on duplicate event_key."""
    record = NotificationDelivery(
        workspace_id=workspace_id,
        notification_type=notification_type,
        channel=channel,
        template_id=template_id,
        event_key=event_key,
        recipient_masked=recipient_masked,
        provider=provider,
        delivery_status=initial_status,
        attempt_count=1,
        correlation_id=correlation_id,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    except IntegrityError:
        db.rollback()
        return None


def deliver_workspace_invitation_email(
    db: Session,
    *,
    settings: Settings,
    invitation: WorkspaceInvitation,
    workspace_name: str,
    inviter_name: str,
    raw_token: str,
    correlation_id: uuid.UUID | None = None,
    expires_in_hours: int = 72,
) -> NotificationDelivery | None:
    """Send invitation email strictly after invitation commit; never breaks invitation state."""
    event_key = f"workspace_invitation:{invitation.id}"
    recipient_masked = mask_email(invitation.email)

    try:
        provider = get_email_provider(settings)
        template_id, subject, body = build_workspace_invitation_email(
            frontend_base_url=settings.normalized_frontend_base_url,
            workspace_name=workspace_name,
            inviter_name=inviter_name,
            role_label=invitation.role.value.capitalize(),
            raw_token=raw_token,
            expires_in_hours=expires_in_hours,
        )
        initial_status = (
            NotificationDeliveryStatus.DISABLED
            if provider.provider_name == "disabled"
            else NotificationDeliveryStatus.PROCESSING
        )
        record = _claim_or_skip_delivery(
            db,
            workspace_id=invitation.workspace_id,
            notification_type="workspace_invitation",
            channel=NotificationChannel.EMAIL,
            template_id=template_id,
            event_key=event_key,
            recipient_masked=recipient_masked,
            provider=provider.provider_name,
            initial_status=initial_status,
            correlation_id=correlation_id,
        )
        if record is None:
            return db.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.workspace_id == invitation.workspace_id,
                    NotificationDelivery.event_key == event_key,
                )
            ).first()

        result = provider.send_email(
            EmailPayload(
                to_email=invitation.email,
                subject=subject,
                text_body=body,
                idempotency_key=f"opsbridge-invite-{invitation.id}",
            )
        )
        record.delivery_status = result.status
        record.provider = result.provider
        record.provider_message_id = result.provider_message_id
        record.failure_category = result.failure_category
        db.commit()
        db.refresh(record)
        return record
    except Exception as exc:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass
        logger.warning(
            "invitation_notification_dispatch_failed",
            extra={
                "workspace_id": str(invitation.workspace_id),
                "invitation_id": str(invitation.id),
                "error_type": exc.__class__.__name__,
            },
        )
        return None


def _resolve_operational_recipients(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    event_category: str,
    target_user_ids: list[uuid.UUID] | None = None,
    required_permission: Permission | None = None,
    exclude_user_id: uuid.UUID | None = None,
) -> list[User]:
    stmt = (
        select(User, WorkspaceMembership, NotificationPreference)
        .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
        .outerjoin(
            NotificationPreference,
            (NotificationPreference.workspace_id == WorkspaceMembership.workspace_id)
            & (NotificationPreference.user_id == User.id),
        )
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            User.is_active.is_(True),
        )
    )
    if target_user_ids is not None:
        if not target_user_ids:
            return []
        stmt = stmt.where(User.id.in_(list(dict.fromkeys(target_user_ids))))

    rows = db.execute(stmt).all()
    eligible: list[User] = []
    seen_ids: set[uuid.UUID] = set()
    for user, membership, pref in rows:
        if user.id in seen_ids:
            continue
        if exclude_user_id is not None and user.id == exclude_user_id:
            continue
        if required_permission is not None and not has_permission(
            membership.role, required_permission
        ):
            continue
        if pref is not None:
            if not pref.email_enabled:
                continue
            if event_category == "approval" and not pref.approval_events_enabled:
                continue
            if event_category == "execution" and not pref.execution_events_enabled:
                continue
        seen_ids.add(user.id)
        eligible.append(user)
        if len(eligible) >= _MAX_OPERATIONAL_RECIPIENTS:
            break
    return eligible


def dispatch_operational_event_notifications(
    db: Session,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    event_type: str,
    event_category: str,
    entity_id: uuid.UUID,
    request_id: uuid.UUID,
    request_title: str,
    status_label: str,
    summary_note: str | None = None,
    target_user_ids: list[uuid.UUID] | None = None,
    required_permission: Permission | None = None,
    exclude_user_id: uuid.UUID | None = None,
    correlation_id: uuid.UUID | None = None,
) -> list[NotificationDelivery]:
    """Post-commit operational event email & optional WhatsApp fan-out with dedup and isolation."""
    deliveries: list[NotificationDelivery] = []
    try:
        email_enabled_globally = (
            settings.notifications_operational_emails_enabled
            and get_email_provider(settings).provider_name != "disabled"
        )
        wa_provider = get_whatsapp_provider(settings)
        wa_enabled_globally = (
            settings.notifications_operational_whatsapp_enabled
            and wa_provider.provider_name != "disabled"
        )
        if not email_enabled_globally and not wa_enabled_globally:
            return []

        workspace = db.scalars(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.is_active.is_(True),
            )
        ).first()
        if workspace is None:
            return []

        if email_enabled_globally:
            provider = get_email_provider(settings)
            recipients = _resolve_operational_recipients(
                db,
                workspace_id=workspace_id,
                event_category=event_category,
                target_user_ids=target_user_ids,
                required_permission=required_permission,
                exclude_user_id=exclude_user_id,
            )
            if recipients:
                template_id, subject, body = build_operational_event_email(
                    frontend_base_url=settings.normalized_frontend_base_url,
                    event_type=event_type,
                    workspace_name=workspace.name,
                    request_title=request_title,
                    request_id=str(request_id),
                    status_label=status_label,
                    summary_note=summary_note,
                )

                for recipient in recipients:
                    event_key = f"{event_type}:{entity_id}:{recipient.id}"
                    record = _claim_or_skip_delivery(
                        db,
                        workspace_id=workspace_id,
                        notification_type=event_type,
                        channel=NotificationChannel.EMAIL,
                        template_id=template_id,
                        event_key=event_key,
                        recipient_masked=mask_email(recipient.email),
                        provider=provider.provider_name,
                        initial_status=NotificationDeliveryStatus.PROCESSING,
                        correlation_id=correlation_id,
                    )
                    if record is None:
                        continue

                    result = provider.send_email(
                        EmailPayload(
                            to_email=recipient.email,
                            subject=subject,
                            text_body=body,
                            idempotency_key=f"opsbridge-evt-{event_type}-{entity_id}-{recipient.id}",
                        )
                    )
                    record.delivery_status = result.status
                    record.provider = result.provider
                    record.provider_message_id = result.provider_message_id
                    record.failure_category = result.failure_category
                    db.commit()
                    db.refresh(record)
                    deliveries.append(record)

        if wa_enabled_globally:
            policy = db.scalars(
                select(WorkspaceIntegrationPolicy).where(
                    WorkspaceIntegrationPolicy.workspace_id == workspace_id
                )
            ).first()
            if policy is not None and policy.external_whatsapp_enabled:
                allowed_phones = {
                    normalize_phone(str(p))
                    for p in (policy.allowed_whatsapp_phones or [])
                    if str(p).strip()
                }
                wa_stmt = (
                    select(User, WorkspaceMembership, NotificationPreference)
                    .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
                    .join(
                        NotificationPreference,
                        (NotificationPreference.workspace_id == WorkspaceMembership.workspace_id)
                        & (NotificationPreference.user_id == User.id),
                    )
                    .where(
                        WorkspaceMembership.workspace_id == workspace_id,
                        User.is_active.is_(True),
                        NotificationPreference.whatsapp_enabled.is_(True),
                        NotificationPreference.whatsapp_phone_e164.is_not(None),
                    )
                )
                if target_user_ids is not None:
                    if not target_user_ids:
                        wa_rows = []
                    else:
                        wa_stmt = wa_stmt.where(
                            User.id.in_(list(dict.fromkeys(target_user_ids)))
                        )
                        wa_rows = db.execute(wa_stmt).all()
                else:
                    wa_rows = db.execute(wa_stmt).all()

                wa_count = 0
                for user, membership, pref in wa_rows:
                    if exclude_user_id is not None and user.id == exclude_user_id:
                        continue
                    if required_permission is not None and not has_permission(
                        membership.role, required_permission
                    ):
                        continue
                    if event_category == "approval" and not pref.approval_events_enabled:
                        continue
                    if event_category == "execution" and not pref.execution_events_enabled:
                        continue
                    clean_phone = normalize_phone(pref.whatsapp_phone_e164 or "")
                    if not clean_phone or (
                        pref.whatsapp_verified_at is None
                        and clean_phone not in allowed_phones
                    ):
                        continue
                    if clean_phone not in allowed_phones:
                        continue
                    event_key = f"{event_type}:{entity_id}:{user.id}:whatsapp"
                    record = _claim_or_skip_delivery(
                        db,
                        workspace_id=workspace_id,
                        notification_type=event_type,
                        channel=NotificationChannel.WHATSAPP,
                        template_id=f"{event_type}_wa_v1",
                        event_key=event_key,
                        recipient_masked=mask_phone(clean_phone),
                        provider=wa_provider.provider_name,
                        initial_status=NotificationDeliveryStatus.PROCESSING,
                        correlation_id=correlation_id,
                    )
                    if record is None:
                        continue
                    wa_text = (
                        f"[OpsBridge AI | {workspace.name}] {status_label}: "
                        f"{request_title[:100]}"
                    )
                    wa_res = wa_provider.send_message(
                        phone_e164=clean_phone,
                        message=wa_text,
                    )
                    record.delivery_status = wa_res.status
                    record.provider = wa_res.provider
                    record.provider_message_id = wa_res.provider_message_id
                    record.failure_category = wa_res.failure_category
                    db.commit()
                    db.refresh(record)
                    deliveries.append(record)
                    wa_count += 1
                    if wa_count >= _MAX_OPERATIONAL_RECIPIENTS:
                        break
    except Exception as exc:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass
        logger.warning(
            "operational_notification_dispatch_failed",
            extra={
                "workspace_id": str(workspace_id),
                "event_type": event_type,
                "entity_id": str(entity_id),
                "error_type": exc.__class__.__name__,
            },
        )
    return deliveries


def get_or_update_member_notification_preferences(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    email_enabled: bool | None = None,
    approval_events_enabled: bool | None = None,
    execution_events_enabled: bool | None = None,
) -> NotificationPreference:
    """Read or update the signed-in member's workspace-scoped notification preferences."""
    pref = db.scalars(
        select(NotificationPreference).where(
            NotificationPreference.workspace_id == workspace_id,
            NotificationPreference.user_id == user_id,
        )
    ).first()
    if pref is None:
        pref = NotificationPreference(
            workspace_id=workspace_id,
            user_id=user_id,
            email_enabled=True if email_enabled is None else email_enabled,
            approval_events_enabled=(
                True if approval_events_enabled is None else approval_events_enabled
            ),
            execution_events_enabled=(
                True if execution_events_enabled is None else execution_events_enabled
            ),
        )
        db.add(pref)
        db.commit()
        db.refresh(pref)
        return pref

    changed = False
    if email_enabled is not None and pref.email_enabled != email_enabled:
        pref.email_enabled = email_enabled
        changed = True
    if (
        approval_events_enabled is not None
        and pref.approval_events_enabled != approval_events_enabled
    ):
        pref.approval_events_enabled = approval_events_enabled
        changed = True
    if (
        execution_events_enabled is not None
        and pref.execution_events_enabled != execution_events_enabled
    ):
        pref.execution_events_enabled = execution_events_enabled
        changed = True
    if changed:
        db.commit()
        db.refresh(pref)
    return pref
