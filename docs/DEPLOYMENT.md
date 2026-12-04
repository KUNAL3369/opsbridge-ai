# OpsBridge AI — Controlled Deployment & Operations Guide (OPS-009E – OPS-010E)

## 1. Architecture & Security Posture

OpsBridge AI runs as a modular monolith:
- **PostgreSQL 16 + pgvector (`pgvector/pgvector:pg16`)**: Persistent storage for users, opaque hashed sessions, `rate_limit_buckets`, `password_recovery_tokens`, `otp_challenges`, multi-tenant workspaces, requests, knowledge documents/chunks, LangGraph workflows, exact-bound human approvals, simulated and policy-gated external executions, notification deliveries/preferences, and trigger-enforced append-only audit logs.
- **FastAPI Backend (`backend/`)**: Enforces server-side opaque session authentication (`HttpOnly` cookie), double-submit CSRF + strict `Origin` validation on all mutations, four-role workspace RBAC (`Owner`, `Admin`, `Member`, `Viewer`), composite foreign-key tenant isolation, separation of duties + exact-intent binding on `external_write` approvals, and redacted JSON logging with `X-Correlation-ID` propagation.
- **React + Vite SPA (`frontend/`)**: Served statically behind Nginx (`frontend/Dockerfile`) in production, applying edge request throttling on `/api/auth/` and routing `/api/` and `/health` upstream to the backend.
- **Optional Internal GoWA Service ([docker-compose.whatsapp.yml](file:///d:/opsbridge-ai/docker-compose.whatsapp.yml))**: Separated from core [docker-compose.prod.yml](file:///d:/opsbridge-ai/docker-compose.prod.yml) so core production builds and startups never require GoWA credentials. When explicitly layered via `docker compose -f docker-compose.prod.yml -f docker-compose.whatsapp.yml`, runs pinned `ghcr.io/aldinokemal/go-whatsapp-web-multidevice:v9.5.0` on the internal Docker network only (`APP_UI_ENABLED=false`, `MCP_ENABLED=false`, no host port publication) and fails closed if `GOWA_BASIC_AUTH`, `GOWA_USERNAME`, or `GOWA_PASSWORD` are unset.

## 2. Production Configuration Checklist

When `APP_ENV=production`, `app.core.config.Settings` refuses startup if any of the following hold:
1. `SESSION_COOKIE_SECURE=false` (production cookies must remain HTTPS-only).
2. `AUTH_RATE_LIMIT_BACKEND` is not `postgres` (in-memory throttling is banned in production).
3. `TRUSTED_PROXY_CIDRS` contains wildcard `*`, `0.0.0.0/0`, or `::/0`.
4. `CORS_ORIGINS` is empty or contains `*`.
5. `ALLOWED_HOSTS` is empty or contains `*`.
6. `POSTGRES_PASSWORD` or `DATABASE_URL` still contains a development placeholder password (such as `change-me-local-postgres-password`).
7. `SESSION_COOKIE_SAMESITE=none` without secure cookies.
8. `EXPERIMENTAL_WHATSAPP_OTP_ENABLED=true` without `OTP_HMAC_SECRET` (>= 32 characters).

Ensure every deployment configures:
- Strong unique `POSTGRES_PASSWORD` in `.env.prod` (never committed to Git).
- Explicit `CORS_ORIGINS`, `AUTH_ALLOWED_ORIGINS`, and `EMAIL_FRONTEND_BASE_URL` (for example `https://ops.example.com`).
- Explicit `ALLOWED_HOSTS` including both the public hostname and internal healthcheck host if required (for example `ops.example.com,backend,127.0.0.1`).
- Explicit `TRUSTED_PROXY_CIDRS` covering only your trusted reverse proxy / load balancer IPs or subnets (IPv4 or IPv6 CIDR notation).
- TLS termination at your reverse proxy / load balancer forwarding `Host`, `X-Forwarded-For`, and `X-Forwarded-Proto: https`.

## 3. Production Container Startup (`docker-compose.prod.yml`)

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

Startup sequence handled by Compose:
1. `postgres` starts and passes `pg_isready`.
2. `migrate` executes `alembic upgrade head` once and exits `0`.
3. `backend` starts Uvicorn (`--workers 2`, non-root `appuser`) and waits for `/health/ready`.
4. `frontend` builds the production bundle and starts Nginx on `127.0.0.1:8080` (front with TLS reverse proxy).

## 4. Initial Owner Bootstrap (No Hardcoded Passwords)

On a freshly migrated database with zero users, run the explicit bootstrap CLI inside the `backend` container or `backend/` directory:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod exec backend \
  .venv/bin/python -m app.auth.bootstrap \
  --email owner@example.com \
  --display-name "Platform Owner" \
  --workspace-name "Operations" \
  --workspace-slug "default"
```

The CLI refuses to run once any user already exists. To onboard additional members without external email delivery, Owners or Admins generate controlled single-use hashed invitation tokens under **Workspace -> Controlled Invitations** (`POST /api/workspaces/current/invitations`) and share each token out-of-band.

## 5. Multi-Worker Rate Limiting & Account Lockout Behavior

- **Shared PostgreSQL Rate Limiting (`rate_limit_buckets`, default `AUTH_RATE_LIMIT_BACKEND=postgres`)**: IP, account-login, invitation-acceptance, and password-recovery throttling state is stored transactionally in PostgreSQL using atomic `INSERT ... ON CONFLICT DO UPDATE` fixed-window upserts over SHA-256 hashed bucket keys (`auth.security.PostgresRateLimiter`) and enforced across all Uvicorn workers. If PostgreSQL is unavailable during a rate-limited auth operation, the limiter fails closed with HTTP `503`.
- **Trusted Proxy IP Extraction (`extract_client_ip`)**: `X-Forwarded-For` is walked right-to-left, stripping only hops belonging to `TRUSTED_PROXY_CIDRS` and rejecting untrusted spoofed left-side headers. `TRUSTED_PROXY_CIDRS` defaults to empty (using direct peer `request.client.host`).
- **Nginx Edge Rate Limiting (`frontend/nginx.conf`)**: Provides an additional defense-in-depth `limit_req_zone` layer (`auth_limit`) on `/api/auth/` returning HTTP `429` before excessive traffic reaches Uvicorn workers.
- **Shared Account Lockout (`users.failed_login_attempts`, `users.locked_until`)**: Account-level lockout (`AUTH_MAX_FAILED_ATTEMPTS=5`, `AUTH_LOCKOUT_MINUTES=15`) uses short transactional row locking (`SELECT ... FOR UPDATE`) separated from off-lock Argon2id password verification so concurrent logins cannot race stale password hashes or lose failed-attempt increments.

## 6. Observability & Readiness Probes

- **Liveness**: `GET /health` returns HTTP `200` without external dependencies.
- **Readiness**: `GET /health/ready` checks PostgreSQL connectivity (`SELECT 1`), Alembic revision inspection, and writable `KNOWLEDGE_STORAGE_DIR`; returns HTTP `503` if PostgreSQL or document storage is unavailable.
- **Correlation IDs (`X-Correlation-ID`)**: Every HTTP response returns `X-Correlation-ID`. Incoming UUID headers are preserved; otherwise a new UUIDv4 is bound and propagated into structured JSON logs, `request_workflow_runs.correlation_id`, and `tool_executions.correlation_id`.
- **Log Redaction**: `JsonLogFormatter` strips cookies, CSRF headers, `Authorization` Bearer tokens, passwords, and API keys matching `sk-*` / `AIza*`.

## 7. Backup & Restore Procedures

### PostgreSQL Backup (`pg_dump`)

```bash
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U opsbridge -Fc -d opsbridge > backup_$(date +%Y%m%d_%H%M%S).dump
```

### Knowledge Storage Volume Backup

Back up the `opsbridge-prod-knowledge-data` Docker volume alongside your database dump so stored document files stay synchronized with `knowledge_documents` rows.

### PostgreSQL Restore (`pg_restore`)

Stop `backend` before restoring so active sessions/workers do not mutate tables concurrently:

```bash
docker compose -f docker-compose.prod.yml stop backend
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_restore -U opsbridge -d opsbridge --clean --if-exists < backup_file.dump
docker compose -f docker-compose.prod.yml run --rm migrate
docker compose -f docker-compose.prod.yml start backend
```
