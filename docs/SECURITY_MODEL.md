# OpsBridge AI — Security Model & RBAC Matrix

## Implemented Security Controls
- **Passwords & Sessions:** Argon2id hashing (`time_cost=3`, `memory_cost=65536`, `parallelism=2`), opaque 256-bit session tokens stored as SHA-256 digests in `user_sessions`, `HttpOnly` cookies, and automatic session revocation on password change/reset.
- **CSRF & Origin Protection:** Double-submit `X-CSRF-Token` matching `opsbridge_csrf` cookie + `Origin`/`Referer` validation against `AUTH_ALLOWED_ORIGINS`.
- **Rate Limiting & Lockout:** PostgreSQL-backed `rate_limit_buckets` (fail-closed) + per-user `failed_login_attempts` / `locked_until`.
- **Workspace Isolation:** Server-enforced `X-Workspace-ID` membership checks + composite foreign keys `(workspace_id, id)` in PostgreSQL.
- **RBAC (`backend/app/auth/rbac.py`):** Four roles (`owner`, `admin`, `member`, `viewer`).

## Historical RBAC Migration Assessment (`OPS-009C`)

Earlier architecture defined 5 roles (`Owner`, `Admin`, `Operator`, `Reviewer`, `Viewer`). During `OPS-009C`, `Operator` and `Reviewer` were consolidated into `Member`:

| Capability | Historical `Reviewer` | Current `Member` | Impact |
|---|---|---|---|
| Read requests, knowledge, workflows, approvals, executions | Yes | Yes | Unchanged |
| `approval:decide` (Approve/Reject) | Yes (proposed) | **No** (Admin/Owner only) | **Tightened** — prevents Member self/peer approval |
| `request:create`, `request:update`, `workflow:run`, `knowledge:upload` | No | **Yes** | **Expanded** — former Reviewers gained contributor permissions |
| `execution:run_write`, `execution:run_external_write` | No | **No** (Admin/Owner only) | Unchanged |

**Governance Decision:** Separation of Duties (SoD) and write-execution safety remain intact because `approval:decide` and write executions are restricted to `Admin`/`Owner` and self-approval is blocked (`403 self_approval_forbidden`). Re-introducing a dedicated read-plus-decide `Reviewer` role (without `request:create`) should be evaluated before multi-team production deployment.
