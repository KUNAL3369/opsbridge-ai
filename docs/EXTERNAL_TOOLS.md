# OpsBridge AI — Controlled External Tool Execution (OPS-010C, OPS-010D)

## 1. Risk Tiers & RBAC

Tool definitions live in `app/execution/registry.py`:
- `read_only`:
  - `check_user_access` (simulated diagnostic check)
  - `check_whatsapp_device_health` (GoWA device/session probe; never returns QR codes or secrets)
  - Allowed roles: `Member`, `Admin`, `Owner` (`requires_approval=False`).
- `simulated_write`:
  - `provision_test_access`
  - `reset_test_password`
  - Allowed roles: `Admin`, `Owner` (`requires_approval=True`, separation of duties enforced).
- `external_write`:
  - `send_ops_email` (`TOOLS_EXTERNAL_EMAIL_ENABLED=false` by default)
  - `send_whatsapp_ops_alert` (`TOOLS_EXTERNAL_WHATSAPP_ENABLED=false` by default)
  - Allowed roles: `Admin`, `Owner` via `Permission.EXECUTION_RUN_EXTERNAL_WRITE` (`requires_approval=True`, exact-argument approval binding required).

## 2. Exact Intent Binding for External Writes

When submitting or approving an `external_write` operation:
1. `app/services/approval.py::create_approval_for_workflow` canonicalizes `(tool_name, target_payload)` and computes `bound_intent_fingerprint` (`app/execution/tools.py::compute_approval_intent_fingerprint`).
2. `approval_requests` (`f3a6b0c4d930`) stores `bound_tool_name`, `bound_tool_risk`, `bound_arguments`, `bound_provider_identity`, and `bound_intent_fingerprint`.
3. Only `Admin` or `Owner` may approve, and the requester cannot approve their own request (`403 self_approval_forbidden`), nor can legacy approvals without verified actor identity (`identity_verified = false`) satisfy external-write gates.
4. At execution time (`app/execution/service.py`), the server verifies an approved, unconsumed, matching binding (`bound_tool_name`, `bound_intent_fingerprint`) inside the workspace before dispatching any outbound call.

## 3. Workspace Integration Policies & Quotas

Workspace `Owner`s govern outbound tool limits via:
- `GET /api/workspaces/current/integrations`
- `PATCH /api/workspaces/current/integrations`

Stored in `workspace_integration_policies` (`f3a6b0c4d930`, expanded in `g4b7c1d5e040`):
- `external_email_enabled` (bool, default `false`)
- `allowed_email_domains` (allowlisted recipient domains)
- `allowed_email_recipients` (exact allowlisted email addresses)
- `daily_email_limit` (`1..1000`, default `25`)
- `external_whatsapp_enabled` (bool, default `false`)
- `allowed_whatsapp_phones` (exact E.164 phone numbers)
- `daily_whatsapp_limit` (`1..1000`, default `25`)

Both the global environment kill switch (`TOOLS_EXTERNAL_EMAIL_ENABLED` / `TOOLS_EXTERNAL_WHATSAPP_ENABLED`) **and** the workspace policy toggle, allowlist check, and daily quota check must pass before any outbound call occurs.

## 4. Ambiguous Outbound Timeouts (`unknown_outcome`)

If an external provider call times out or raises an ambiguous transport failure after dispatch may have started:
- `tool_executions.status` transitions to `unknown_outcome` (never automatically retried as a duplicate send).
- `execution_audit_logs` records an `unknown_outcome` immutable audit event.
- The UI surfaces a reconciliation alert (`ExecutionSection.tsx`) instructing operators to verify the external provider before creating any follow-up execution.
