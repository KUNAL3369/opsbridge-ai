# OpsBridge AI — Quickstart Guide

## Prerequisites
- **Python 3.12+** (`uv` recommended)
- **Node.js 22+** (`npm`)
- **Docker Desktop** (for PostgreSQL 16 + `pgvector`)
- **Gemini API Key** (optional for mocked tests; required for live AI analysis and 1536-dim embeddings)

## 1. Start PostgreSQL (`pgvector`)
```bash
docker compose up -d
```

## 2. Configure Environment
```bash
cp .env.example .env
# Edit .env: set DATABASE_URL and GEMINI_API_KEY (keep email/WhatsApp disabled for local dev)
```

## 3. Migrate & Bootstrap Owner
```bash
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.auth.bootstrap --email owner@opsbridge.local --display-name "Local Owner" --workspace-name "Default Workspace" --password-stdin
```

## 4. Start Backend & Frontend
```bash
# Terminal 1 (backend)
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 (frontend)
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`, sign in, upload a policy document in **Knowledge Base**, create a request, run **AI Analysis** and **LangGraph Workflow**, request **Human Approval**, approve with a second Admin/Owner user, execute `provision_test_access` (simulated), and inspect **Audit History**.
