# OpsBridge AI — Threat Model

| Threat | Implemented Mitigation | Residual Risk / Future Mitigation |
|---|---|---|
| **Cross-workspace data access** | `X-Workspace-ID` membership dependency + composite `(workspace_id, id)` FKs | Add automated RLS policies in PostgreSQL for defense-in-depth |
| **Prompt injection via uploaded docs** | AI output is advisory only; human approval + exact argument binding required before write execution | Add content sanitization / prompt-injection classifier on ingestion |
| **Untrusted LLM tool arguments** | Pydantic schema validation + exact `bound_arguments` matching against approved record | Restrict free-text arguments further with per-workspace templates |
| **Self-approval / Privilege escalation** | Server-side `403 self_approval_forbidden` + RBAC `require_permission` | Consider splitting `Reviewer` from `Member` if non-creator reviewers shouldn't create requests |
| **Duplicate / Replay execution** | Single-use approval consumption + `Idempotency-Key` uniqueness per workspace | External provider timeouts (`unknown_outcome`) still require manual operator reconciliation |
| **Credential leakage / Session theft** | Argon2id, `HttpOnly` opaque cookies, SHA-256 token hashes, log redaction | Enforce HTTPS (`AUTH_COOKIE_SECURE=true`) behind TLS reverse proxy in cloud |
| **Malicious file uploads** | 10 MB limit, PDF/DOCX/TXT validation, SHA-256 deduplication | Add malware/AV scanning before public multi-tenant hosting |
