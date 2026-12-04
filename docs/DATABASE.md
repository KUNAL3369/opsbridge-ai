# OpsBridge AI — Database Schema & Migrations

- **Engine:** PostgreSQL 16 with `pgvector` extension (`1536`-dimensional `VECTOR(1536)` embeddings in `knowledge_chunks`).
- **Migrations:** Alembic (`backend/migrations/versions/`), current head **`i6d9e3f7a260`**.

## Entity Relationship Overview

```mermaid
erDiagram
  workspaces ||--o{ workspace_memberships : has
  users ||--o{ workspace_memberships : belongs_to
  workspaces ||--o{ requests : owns
  workspaces ||--o{ knowledge_documents : owns
  knowledge_documents ||--o{ knowledge_chunks : contains
  requests ||--o{ request_workflow_runs : triggers
  request_workflow_runs ||--o{ approval_requests : binds
  approval_requests ||--o{ approval_audit_logs : logs
  requests ||--o{ tool_executions : runs
  tool_executions ||--o{ execution_audit_logs : logs
```

## Key Integrity & Security Guarantees

1. **Workspace Isolation:** All operational tables (`requests`, `knowledge_documents`, `knowledge_chunks`, `request_workflow_runs`, `approval_requests`, `approval_audit_logs`, `tool_executions`, `execution_audit_logs`) enforce `workspace_id NOT NULL` with composite foreign keys `(workspace_id, parent_id)` preventing cross-workspace references.
2. **Cluster-Wide Index Metadata:** `knowledge_index_metadata` remains cluster-wide to enforce a consistent embedding dimension (`1536`) across the deployment.
3. **Immutable Audit Triggers:** PostgreSQL `BEFORE UPDATE OR DELETE` triggers on `approval_audit_logs` and `execution_audit_logs` raise exceptions on any tamper attempt.
4. **Execution-Approval Consistency (`i6d9e3f7a260`):** Composite and null-safe checks ensure `execution_audit_logs.approval_id` matches `tool_executions.approval_id`.
