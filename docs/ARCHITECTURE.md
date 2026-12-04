# OpsBridge AI — System Architecture

OpsBridge AI is a **modular monolith** built with a React 19 + TypeScript frontend, a FastAPI backend, LangGraph workflow orchestration, Gemini LLM/embeddings, and PostgreSQL 16 with `pgvector`.

## System Architecture

```mermaid
flowchart LR
  UI["React 19 + Vite UI"] -->|"HttpOnly Cookie + X-CSRF-Token + X-Workspace-ID"| API["FastAPI Modular Monolith"]
  API -->|"Auth / RBAC / Rate Limit"| PG["PostgreSQL 16 + pgvector"]
  API -->|"Advisory Analysis"| GEM["Gemini LLM (gemini-flash-lite-latest)"]
  API -->|"1536-dim Embeddings"| EMB["Gemini Embeddings (gemini-embedding-001)"]
  API -->|"6-Node Orchestration"| LG["LangGraph Workflow"]
  LG --> PG
  LG --> GEM
  API -->|"Simulated / Kill-Switched Tools"| TOOLS["Tool Execution Registry"]
  TOOLS -->|"Append-Only Triggers"| PG
```

## Workspace Authorization Boundaries

1. Every authenticated request resolves the user from an opaque SHA-256-hashed `HttpOnly` session cookie (`user_sessions`).
2. Workspace-scoped endpoints require `X-Workspace-ID` (or fall back to the user's default workspace membership) and verify an active `WorkspaceMembership` row.
3. Mutations enforce double-submit `X-CSRF-Token` matching `opsbridge_csrf` cookie plus `Origin`/`Referer` allowlist validation.
4. All operational tables carry `workspace_id NOT NULL` and composite foreign keys `(workspace_id, id)` so child records cannot reference parents in another workspace.

## Authentication & Session Lifecycle

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as FastAPI Auth
  participant DB as PostgreSQL
  U->>A: POST /api/auth/login (email, password)
  A->>DB: Check rate_limit_buckets & verify Argon2id hash
  A->>DB: Insert user_sessions (SHA-256 token_hash)
  A-->>U: Set HttpOnly session cookie + opsbridge_csrf cookie
  U->>A: POST /api/requests (X-CSRF-Token + X-Workspace-ID)
  A->>DB: Validate session, CSRF, membership & RBAC permission
  A-->>U: 201 Created
```
