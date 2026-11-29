# OpsBridge AI

**Human-in-the-Loop Operations Copilot** — modular monolith (`OPS-001` through `OPS-005`).

> **Security notice:** This MVP is a single-workspace local development system without authentication or RBAC yet. Do not expose it publicly without adding access controls.

## Repository Structure

```text
opsbridge-ai/
├── backend/
│   ├── app/
│   │   ├── ai/
│   │   │   ├── providers/
│   │   │   │   └── openai.py
│   │   │   ├── base.py
│   │   │   ├── prompts.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   ├── knowledge.py
│   │   │   │   └── requests.py
│   │   │   └── health.py
│   │   ├── core/
│   │   │   └── config.py
│   │   ├── db/
│   │   │   ├── base.py
│   │   │   └── session.py
│   │   ├── knowledge/
│   │   │   ├── chunking.py
│   │   │   ├── embeddings.py
│   │   │   ├── extraction.py
│   │   │   ├── retrieval.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   ├── models/
│   │   │   ├── knowledge.py
│   │   │   └── request.py
│   │   ├── schemas/
│   │   │   └── request.py
│   │   ├── services/
│   │   │   └── request.py
│   │   └── main.py
│   ├── migrations/
│   │   ├── versions/
│   │   │   ├── 54a5528b8365_baseline.py
│   │   │   ├── 511afb2f1ab2_create_requests_table.py
│   │   │   ├── 1f23be65a349_add_ai_analysis_fields_to_requests.py
│   │   │   └── 8b4c9e2a1d10_add_knowledge_base_pgvector.py
│   │   └── env.py
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_ai_analysis.py
│   │   ├── test_db.py
│   │   ├── test_health.py
│   │   ├── test_knowledge.py
│   │   └── test_requests.py
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── uv.lock
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/
│   │   │   ├── client.ts
│   │   │   ├── knowledge.ts
│   │   │   └── requests.ts
│   │   ├── components/
│   │   │   ├── Layout.tsx
│   │   │   └── StatusBadge.tsx
│   │   ├── pages/
│   │   │   ├── CreateRequestPage.tsx
│   │   │   ├── HomePage.tsx
│   │   │   ├── Knowledge.test.tsx
│   │   │   ├── KnowledgePage.tsx
│   │   │   ├── NotFoundPage.tsx
│   │   │   ├── RequestDetailPage.tsx
│   │   │   ├── Requests.test.tsx
│   │   │   └── RequestsPage.tsx
│   │   ├── test/
│   │   │   └── setup.ts
│   │   ├── types/
│   │   │   ├── knowledge.ts
│   │   │   └── request.ts
│   │   ├── App.tsx
│   │   ├── App.test.tsx
│   │   ├── index.css
│   │   └── main.tsx
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   └── vite.config.ts
├── .env.example
├── .gitignore
├── docker-compose.yml
└── README.md
```

## Prerequisites

- Python 3.11+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ and `npm`
- Docker and Docker Compose (with `pgvector/pgvector:pg16` for PostgreSQL + `pgvector`)

## Environment Configuration

Copy `.env.example` (or `frontend/.env.example`) to `.env` / `frontend/.env.local` if you want to override local defaults. Do not commit `.env` or real secrets.

By default, local PostgreSQL binds to `127.0.0.1:5434` (`POSTGRES_PORT=5434`) to avoid colliding with any host PostgreSQL service on port `5432`.

### AI / LLM Configuration (Server-Side Only)

To enable live AI request analysis (`POST /api/requests/{request_id}/analyze`) and the LangGraph operations assistant workflow (`POST /api/requests/{request_id}/workflow`), configure the following in `.env`:

- `LLM_PROVIDER=openai` (or `gemini` using Google's OpenAI-compatible endpoint)
- `LLM_MODEL=<your-text-generation-model>` (must be set explicitly; embedding models are rejected and no model is silently selected)
- `LLM_API_KEY=<your-llm-api-key>` (strictly separate from `EMBEDDING_API_KEY`; never expose to `frontend/` or commit to Git)
- `LLM_BASE_URL=` (optional custom OpenAI-compatible endpoint; defaults automatically to `https://generativelanguage.googleapis.com/v1beta/openai/` when `LLM_PROVIDER=gemini`)
- `LLM_TIMEOUT_SECONDS=30`
- `LLM_MAX_RETRIES=2`
- `LLM_MAX_INPUT_CHARS=6000`

### Knowledge Base & Embedding Configuration (Server-Side Only)

To enable live document embedding and semantic search, configure the following in `.env`:

- `EMBEDDING_PROVIDER=openai` (or `gemini` using Google's OpenAI-compatible endpoint)
- `EMBEDDING_MODEL=text-embedding-3-small` (or `gemini-embedding-001` for Gemini)
- `EMBEDDING_API_KEY=<your-api-key>` (never expose to `frontend/` or commit to Git)
- `EMBEDDING_BASE_URL=` (optional custom OpenAI-compatible endpoint; defaults automatically to Gemini's OpenAI-compatible URL when `EMBEDDING_PROVIDER=gemini`)
- `EMBEDDING_DIMENSIONS=1536`
- `EMBEDDING_BATCH_SIZE=32`
- `EMBEDDING_TIMEOUT_SECONDS=30`
- `EMBEDDING_MAX_RETRIES=2`
- `KNOWLEDGE_STORAGE_DIR=storage/knowledge` (local storage directory; gitignored)
- `KNOWLEDGE_MAX_FILE_SIZE_BYTES=10485760` (10 MB default upload limit)
- `KNOWLEDGE_CHUNK_SIZE_TOKENS=800`
- `KNOWLEDGE_CHUNK_OVERLAP_TOKENS=120`
- `KNOWLEDGE_SEARCH_TOP_K_DEFAULT=5`
- `KNOWLEDGE_SEARCH_TOP_K_MAX=20`
- `KNOWLEDGE_SEARCH_MIN_SIMILARITY=0.0`

**Embedding Model & Dimension Lock-in:** The `knowledge_chunks.embedding` column is fixed at `VECTOR(1536)` with an HNSW cosine index, and the first successful indexing operation persists the active `(embedding_provider, embedding_model, embedding_dimensions)` in `knowledge_index_metadata`. Subsequent ingestion and retrieval requests reject any mismatch with HTTP `409 Conflict` so vectors from different embedding models or dimensions are never silently mixed.

**Failed Processing & File/DB Consistency:** If extraction, chunking, or embedding fails after a file passes pre-upload validation, the `knowledge_documents` row is preserved with `processing_status = "failed"` and `processing_error`, and the uploaded file is retained locally for inspection or cleanup via `DELETE /api/knowledge/documents/{document_id}`. Document deletion uses staged two-phase file removal inside the database transaction so DB rows and local files cannot silently diverge.

**Tokenizer Cache (`tiktoken`):** Chunking uses `tiktoken` (`cl100k_base`). If running in an air-gapped environment, pre-populate `TIKTOKEN_CACHE_DIR` with the cached `cl100k_base` encoding file so no runtime network fetch is needed.

## Database (PostgreSQL + `pgvector` + Docker Compose)

Start the PostgreSQL (`pgvector`) container with persistent storage (`opsbridge-db-data` volume):

```bash
docker compose up -d
docker compose ps
```

Create the isolated test database (`opsbridge_test`) if not already created:

```bash
docker exec opsbridge-db psql -U opsbridge -d opsbridge -c "CREATE DATABASE opsbridge_test;"
```

Stop or restart PostgreSQL:

```bash
docker compose restart postgres
docker compose down
```

## Backend (FastAPI + SQLAlchemy 2.x + Alembic + `uv`)

Dependencies are managed independently in `backend/pyproject.toml` and `backend/uv.lock`.

```bash
cd backend
uv sync
```

Run database migrations (enables `pgvector` and creates all tables):

```bash
uv run alembic upgrade head
uv run alembic current
```

Start the FastAPI server:

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Available endpoints:

- `GET /` — application identification
- `GET /health` — application liveness check (does not query the database)
- `GET /health/ready` — database readiness check (`200 OK` when PostgreSQL responds to `SELECT 1`, `503 Service Unavailable` when unreachable)
- `POST /api/requests` — submit a new operational request
- `GET /api/requests` — list requests with `page`, `page_size`, `status`, `category`, `priority`, and `search`
- `GET /api/requests/{request_id}` — retrieve a single request by UUID
- `PATCH /api/requests/{request_id}` — update safe fields and enforce request lifecycle status transitions
- `POST /api/requests/{request_id}/analyze` — run structured AI understanding on a request without altering operational fields
- `POST /api/requests/{request_id}/workflow` — run the OPS-006 LangGraph recommendation workflow (request understanding, RAG retrieval, evidence evaluation, recommendation generation) and persist the run to `request_workflow_runs` with `human_review_required=true`
- `GET /api/requests/{request_id}/workflow` — retrieve the latest persisted workflow run for a request (`404` when request does not exist or no workflow run exists yet)
- `POST /api/requests/{request_id}/approvals` — create a `pending` human approval pinned 1:1 to an eligible completed workflow run (`UNIQUE(workflow_run_id)`; blocked for terminal requests or ineligible recommendations)
- `GET /api/requests/{request_id}/approvals` — list human approval requests for a request
- `GET /api/approvals/{approval_id}` — retrieve approval details, pinned workflow recommendation/sources, and immutable `approval_audit_logs`
- `POST /api/approvals/{approval_id}/approve` — record a one-time human approval decision
- `POST /api/approvals/{approval_id}/reject` — record a one-time human rejection decision (requires non-empty comment)
- `POST /api/approvals/{approval_id}/cancel` — cancel a `pending` approval before a human decision is recorded
- `GET /api/tools` — list registered simulated operations tools and strict I/O schemas (`read_only` vs `simulated_write`)
- `GET /api/tools/{tool_name}` — inspect metadata and JSON schemas for one registered tool
- `POST /api/requests/{request_id}/executions` — execute a registered simulated tool (requires `Idempotency-Key` header; enforces approval verification and one-time consumption for `simulated_write` tools)
- `GET /api/requests/{request_id}/executions` — list persisted tool executions for a request
- `GET /api/executions/{execution_id}` — retrieve execution details and immutable `execution_audit_logs`
- `POST /api/executions/{execution_id}/mark-interrupted` — manually mark a stale `running` execution as `interrupted` after operator confirmation that no process remains active
- `POST /api/knowledge/documents` — upload, extract, chunk, embed, and store a PDF, DOCX, or TXT document
- `GET /api/knowledge/documents` — list uploaded knowledge documents with pagination and optional `status` filter
- `GET /api/knowledge/documents/{document_id}` — retrieve metadata and processing status for a document
- `DELETE /api/knowledge/documents/{document_id}` — delete a document, cascade-delete its chunks, and remove its local file
- `POST /api/knowledge/search` — perform semantic cosine similarity search with source attribution (`document_id`, `filename`, `chunk_id`, `chunk_index`, `page_number`, `similarity`)

Run backend tests (uses isolated `opsbridge_test` database and leaves `opsbridge` development data untouched):

```bash
uv run pytest -v
```

## Frontend (React + TypeScript + Vite + Tailwind CSS)

Dependencies are managed independently in `frontend/package.json` and `frontend/package-lock.json`.

```bash
cd frontend
npm install
```

Start the Vite development server:

```bash
npm run dev
```

Frontend routes:

- `/` — Home
- `/requests` — Requests list with search, filters, and pagination
- `/requests/new` — Create Request form
- `/requests/{id}` — Request Detail, AI Analysis section, AI Operations Assistant (LangGraph workflow), Human Approval review & audit history, Controlled Tool Execution (simulated), and lifecycle update form
- `/knowledge` — Knowledge Base document upload, management, and semantic search

### Controlled Tool Execution & Safety Boundaries (OPS-008)

- **Simulated Local Tools Only**: Registered tools (`check_user_access`, `provision_test_access`, `reset_test_password`) are synchronous, deterministic local simulations with no external API calls, real account provisioning, credential generation, shell execution, or unenforceable cancellation timeouts.
- **Risk-Based Authorization & One-Time Consumption**: `read_only` tools execute without consuming approvals while persisting full `ToolExecution` (`approval_id = NULL`) and audit trails; `simulated_write` tools enforce 14 backend checks, require an `approved` decision, and consume the approval atomically once (`UNIQUE(approval_id)`).
- **Client-Managed Idempotency**: `POST /api/requests/{request_id}/executions` requires an `Idempotency-Key` header validated against a canonical SHA-256 request fingerprint (`uq_tool_executions_idempotency_key`), allowing safe replay even if the parent request later closes.
- **Manual Interrupted Recovery**: Stale `running` executions (`EXECUTION_STALE_AFTER_SECONDS=300` default) require explicit operator verification (`confirm_process_inactive=true`) before marking `interrupted`; consumed approvals remain spent.
- **Unverified Operator Attribution**: Operator labels (`executed_by`, `operator_name`) remain unverified (`identity_verified: false`) until authentication/RBAC is added.

### Human Approval & Future Execution Boundaries (OPS-007 / OPS-008)

- **One Approval Per Workflow Run**: `approval_requests` enforces `UNIQUE(workflow_run_id)` at the PostgreSQL level. Reconsidering a `rejected`, `cancelled`, or `superseded` recommendation requires executing a new workflow run.
- **Immutable Audit History**: `approval_audit_logs` is strictly append-only (`BEFORE UPDATE OR DELETE` PostgreSQL trigger + `ON DELETE RESTRICT` foreign keys).
- **Single-Workspace MVP Attribution**: Authentication and RBAC are not yet enabled; `created_by` and `decided_by` are unverified self-reported operator labels (`identity_verified: false`).
- **OPS-008 Controlled Execution Prerequisite**: Before executing an approved recommendation in OPS-008, execution services MUST verify that the approval remains `approved`, references the exact eligible workflow run, and has not already been consumed.

Run frontend tests, linter, and production build:

```bash
npm test
npm run lint
npm run build
```

## Connecting a GitHub Repository

This repository is initialized locally on branch `main`. To create and push to a GitHub repository after authenticating:

```bash
gh repo create opsbridge-ai --private --source=. --remote=origin
git add .
git commit -m "feat(ops-005): implement knowledge base and pgvector RAG foundation"
git push -u origin main
```

Or create an empty `opsbridge-ai` repository on GitHub and connect it manually:

```bash
git remote add origin <your-github-repo-url>
git add .
git commit -m "feat(ops-005): implement knowledge base and pgvector RAG foundation"
git push -u origin main
```
