# OpsBridge AI — API Reference

All workspace-scoped endpoints require an authenticated `HttpOnly` session cookie, `X-Workspace-ID` header (or default membership), and `X-CSRF-Token` + `Origin` on state-changing (`POST`, `PATCH`, `DELETE`) requests. Interactive OpenAPI docs are available at `/docs` when running locally.

## Endpoint Groups

| Group | Endpoints | Auth / Permission | Notes |
|---|---|---|---|
| **Health** | `GET /health`, `GET /health/ready` | Public | `/health/ready` runs `SELECT 1` against PostgreSQL. |
| **Auth** | `POST /api/auth/login`, `logout`, `refresh`, `change-password`, `forgot-password`, `reset-password`, `accept-invitation`, `GET /api/auth/me` | Public (login/recovery) / Session | Argon2id verification, rate-limited login, atomic session revocation on reset. |
| **Workspaces** | `GET/PATCH /api/workspaces/current`, `POST /default`, `GET/PATCH/DELETE /members`, `POST /transfer-ownership`, `GET/POST/DELETE /invitations`, `GET/PATCH /notification-preferences`, `GET/PATCH /integrations` | `workspace:*` RBAC | Owner-only for settings, integrations, and ownership transfer. |
| **Dashboard** | `GET /api/dashboard/summary` | `request:read` + per-metric checks | Unauthorized sections return `null` (never `0`). |
| **Requests** | `GET/POST /api/requests`, `GET/PATCH /api/requests/{id}`, `POST /api/requests/{id}/analyze` | `request:read/create/update/analyze` | Paginated search/filter; AI analysis is advisory only. |
| **Knowledge** | `GET/POST /api/knowledge/documents`, `GET/DELETE /documents/{id}`, `POST /search` | `knowledge:read/upload/delete/search` | Workspace-isolated pgvector cosine search. |
| **Workflows** | `GET /api/workflows`, `POST/GET /api/requests/{id}/workflow` | `workflow:read/run` | Bounded pagination (`limit <= 100`). |
| **Approvals** | `GET /api/approvals`, `POST/GET /api/requests/{id}/approvals`, `GET /api/approvals/{id}`, `POST /approve`, `/reject`, `/cancel` | `approval:read/create/decide/cancel` | Server-enforced Separation of Duties (`403 self_approval_forbidden`). |
| **Executions** | `GET /api/tools`, `GET /api/executions`, `POST/GET /api/requests/{id}/executions`, `GET /api/executions/{id}`, `POST /mark-interrupted` | `tool:read`, `execution:read/run_*/recover` | Requires `Idempotency-Key`; write tools require unconsumed approval with bound arguments. |
| **Audit** | `GET /api/audit-logs` | Independent `approval:read` & `execution:read` | Merges only authorized sources chronologically. |
