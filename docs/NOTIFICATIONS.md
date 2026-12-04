# OpsBridge AI — Email Infrastructure & Notifications (OPS-010B)

## 1. Provider Abstraction (`app/notifications/`)

Supported `EMAIL_PROVIDER` modes (configured server-side via environment variables):
- `disabled` (default): `DisabledEmailProvider` records a `disabled` delivery status without attempting external network I/O. Manual out-of-band link sharing remains fully functional.
- `smtp`: `SmtpEmailProvider` uses Python stdlib `smtplib` (`STARTTLS` on port `587` or implicit `SMTP_SSL` on port `465`).
- `resend`: `ResendEmailProvider` uses synchronous `httpx.Client` against `RESEND_API_BASE_URL` (HTTPS enforced outside `APP_ENV=test`) with `EMAIL_API_KEY`.

No external email credentials are committed or seeded; live external SMTP/Resend delivery must be verified in staging with real deployment credentials.

## 2. Workspace Invitation Delivery & Reissue

- Invitations (`POST /api/workspaces/current/invitations`) store only hashed invitation tokens (`token_hash`) and commit before attempting email dispatch.
- Email dispatch status (`disabled`, `pending`, `processing`, `accepted_by_provider`, `failed`, `unknown_outcome`) is recorded in `notification_deliveries` (`e2f5a9b3c820`) without leaking raw invitation tokens into logs or error summaries, distinguishing provider acceptance from guaranteed inbox delivery.
- If `EMAIL_PROVIDER=disabled` or delivery fails, Owners/Admins still receive the single-use `accept_url` fallback on creation/reissue and can click **Reissue & Resend** (`POST /api/workspaces/current/invitations/{invitation_id}/reissue`), which rotates the invitation token and dispatches a fresh email.

## 3. Operational Event Notifications & Member Preferences

Workspace members control their workspace-scoped notification preferences via:
- `GET /api/workspaces/current/notification-preferences`
- `PATCH /api/workspaces/current/notification-preferences`

HTTP preference flags exposed for workspace members:
- `email_enabled`
- `approval_events_enabled`
- `execution_events_enabled`

(`NotificationPreference` also includes server-managed opt-in WhatsApp columns `whatsapp_enabled`, `whatsapp_phone_e164`, and `whatsapp_verified_at`, disabled by default behind `NOTIFICATIONS_OPERATIONAL_WHATSAPP_ENABLED=false` and `WHATSAPP_PROVIDER=disabled`.)

Dispatch hooks run **after** operational database commits for approval submitted/approved/rejected and execution completed/failed/unknown_outcome events; notification failures are recorded in `notification_deliveries` and never roll back or break approval/execution transactions.

## 4. Log & Payload Redaction

`app/core/observability.py::redact_sensitive_text` redacts `token=`, `otp=`, cookies, Bearer tokens, and API key patterns from structured logs, and invitation/recovery links are built from server-configured `EMAIL_FRONTEND_BASE_URL` rather than request `Host` headers.
