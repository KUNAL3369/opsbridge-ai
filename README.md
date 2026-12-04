# OpsBridge AI

A governed agentic AI platform for IT operations that transforms operational requests into policy-grounded recommendations, routes sensitive actions through human approval and records controlled execution outcomes.

---

## Product Demo

### Product Overview — 25 seconds

A short animated introduction to OpsBridge AI, showcasing policy-grounded AI recommendations, human approval, controlled execution and auditable outcomes using actual application screenshots.

[![OpsBridge AI Product Overview (0:25)](docs/assets/demos/brag-thumbnail.png)](docs/assets/demos/opsbridge-ai-brag.mp4)

### Technical Walkthrough — 2 minutes 45 seconds

A detailed caption-led walkthrough of the working application, covering operational request intake, RAG retrieval, LangGraph orchestration, human approval, simulated tool execution and audit history.

[![OpsBridge AI Technical Walkthrough (2:45)](docs/assets/demos/technical-thumbnail.png)](docs/assets/demos/opsbridge-ai-technical-v2.mp4)

> Infrastructure execution is simulated. External notification integrations are disabled by default.

---

## Application Overview

![OpsBridge AI Operations Overview](docs/assets/overview-dark.png)

---

## Problem Statement

Internal IT and platform engineering teams spend significant time triaging repetitive access, incident, and change requests across scattered policy documents. Allowing an LLM to execute infrastructure changes directly without authorization is unsafe, while manual triage lacks consistent policy grounding and auditability.

OpsBridge AI separates **advisory AI reasoning** from **human authorization** and **controlled tool execution** inside workspace-isolated boundaries.

---

## Representative Operational Scenario

1. **Request Intake:** A workspace `Member` submits an operational request (for example, temporary 2-hour read-only replica access for incident `INC-402`).
2. **Policy-Grounded RAG Retrieval:** The backend embeds the request (`gemini-embedding-001`, 1536 dimensions) and retrieves relevant workspace SOP chunks from PostgreSQL `pgvector` using cosine similarity.
3. **LangGraph Advisory Analysis:** A 6-node LangGraph pipeline produces a structured summary, suggested category/priority, evidence evaluation, and a recommended tool action with cited policy chunks.
4. **Human Approval Gate:** Because requesters cannot self-approve (server-side Separation of Duties), an independent workspace `Admin` or `Owner` reviews the recommendation and approves or rejects the exact bound tool name, risk tier, and arguments.
5. **Simulated Execution & Audit Trail:** Execution runs against simulated operational tools with idempotency protection, and every approval and execution transition is recorded in append-only, tamper-resistant PostgreSQL audit tables protected by `UPDATE`/`DELETE` triggers.

---

## Core Capabilities

- **Workspace Isolation:** Multi-tenant workspace boundaries enforced at both the FastAPI dependency layer (`X-Workspace-ID`) and PostgreSQL composite foreign-key layer.
- **4-Role RBAC & Separation of Duties:** `Owner`, `Admin`, `Member`, and `Viewer` roles enforced server-side; requesters cannot approve their own requests.
- **Policy-Grounded RAG:** PDF, DOCX, and TXT SOP ingestion, chunking, 1536-dim embeddings, and workspace-scoped `pgvector` similarity search with source citations.
- **Deterministic LangGraph Orchestration:** 6 conditional nodes (`load_request` → `understand_request` → `retrieve_knowledge` → `evaluate_evidence` → `generate_recommendation` → `persist_workflow_run`) producing strictly advisory outputs.
- **Approval Argument Binding & Idempotency:** Approvals bind exact tool parameters; simulated write tools require an unconsumed approval and enforce idempotency keys.
- **Authentication & Hardening:** Argon2id password hashing, opaque `HttpOnly` session cookies, CSRF double-submit tokens, and PostgreSQL-backed rate limiting.

---

## System Architecture

```text
React 19 UI (HttpOnly Cookie + CSRF + X-Workspace-ID)
  │
  ▼
FastAPI API Layer (RBAC + PostgreSQL Rate Limiting)
  │
  ├──► Gemini LLM + pgvector RAG (1536-dim policy retrieval)
  │
  ▼
LangGraph Workflow (6 conditional nodes → advisory recommendation)
  │
  ▼
Human Approval Gate (Admin/Owner only; self-approval blocked)
  │
  ▼
Controlled Tool Execution (Idempotency key + simulated/external kill switches)
  │
  ▼
PostgreSQL Audit Logs (append-only / tamper-resistant triggers)
```

![OpsBridge AI System Architecture](docs/assets/architecture-overview.png)

---

## AI Workflow

1. `load_request` — Loads workspace-scoped request context.
2. `understand_request` — Extracts structured intent, category, and priority via Gemini.
3. `retrieve_knowledge` — Queries workspace `pgvector` index for relevant policy chunks.
4. `evaluate_evidence` — Scores policy sufficiency and flags missing evidence.
5. `generate_recommendation` — Produces an advisory action recommendation with citations.
6. `persist_workflow_run` — Saves the workflow run, citations, and node trace to PostgreSQL.

---

## Technology Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS v4, Lucide React |
| **Backend** | FastAPI, Python 3.12+, SQLAlchemy 2, Alembic, Pydantic Settings |
| **AI & Orchestration** | LangGraph, Gemini (`gemini-flash-lite-latest`, `gemini-embedding-001`) |
| **Database** | PostgreSQL 16 + `pgvector` |
| **Security** | Argon2id, opaque session cookies, CSRF double-submit, PostgreSQL audit triggers |
| **Containerization** | Docker Compose (`Dockerfile`, `nginx.conf`) — local dev & container builds verified |

---

## Security and Governance

- **Append-Only Audit Protection:** PostgreSQL triggers block `UPDATE` and `DELETE` operations on `approval_audit_logs` and `execution_audit_logs` under standard application roles.
- **Kill Switches by Default:** `TOOLS_EXTERNAL_EMAIL_ENABLED` and `TOOLS_EXTERNAL_WHATSAPP_ENABLED` default to `false`; `EMAIL_PROVIDER` and `WHATSAPP_PROVIDER` default to `disabled`.
- **Historical RBAC Trade-Off:** The earlier `Reviewer` role was consolidated into `Member` during workspace isolation hardening (documented in [Security Model](docs/SECURITY_MODEL.md) and [Design Decisions](docs/DESIGN_DECISIONS.md)).

---

## Automated Testing

Latest verified local regression baseline:

- **Backend (`pytest`):** 130 passed
- **Frontend (`vitest`):** 40 passed
- **Total Automated Tests:** 170 passed
- **Frontend Lint (`oxlint`):** 0 errors
- **Production Frontend Build:** Passed (`104.42 kB` gzipped JS bundle)
- **Docker Compose:** Configuration validated

CI workflows in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) run with `LLM_PROVIDER=mock`, `EMBEDDING_PROVIDER=mock`, and external providers disabled so no live API keys are required.

---

## Quick Start

### 1. Start PostgreSQL with `pgvector`

```bash
git clone https://github.com/KUNAL3369/opsbridge-ai.git
cd opsbridge-ai
docker compose up -d
```

### 2. Configure environment and run backend

```bash
cp .env.example .env
# Set DATABASE_URL and GEMINI_API_KEY in .env (email and WhatsApp stay disabled by default)

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Run frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` and complete the initial Owner bootstrap flow (or review [Quickstart](docs/QUICKSTART.md) and [Configuration](docs/CONFIGURATION.md)).

---

## Technical Documentation

- **Visual Gallery:** [Screenshot & Architecture Gallery](docs/GALLERY.md)
- **Architecture & AI:** [Architecture Overview](docs/ARCHITECTURE.md) · [AI Workflow](docs/AI_WORKFLOW.md) · [Design Decisions](docs/DESIGN_DECISIONS.md)
- **API & Data:** [API Reference](docs/API.md) · [Database Schema & Triggers](docs/DATABASE.md)
- **Security & Governance:** [Security Policy](SECURITY.md) · [Security Model](docs/SECURITY_MODEL.md) · [AI Governance](docs/AI_GOVERNANCE.md) · [Threat Model](docs/THREAT_MODEL.md)
- **Setup & Operations:** [Quickstart](docs/QUICKSTART.md) · [Configuration](docs/CONFIGURATION.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)
- **Portfolio & Interviews:** [Portfolio Summary](docs/PORTFOLIO_SUMMARY.md) · [Engineering Case Study](docs/CASE_STUDY.md) · [Interview Guide](docs/INTERVIEW_GUIDE.md)

---

## Known Limitations

- **Simulated Infrastructure Execution:** Tool execution operates against simulated internal handlers rather than live cloud/IAM infrastructure.
- **External Integrations Disabled by Default:** Email and WhatsApp adapters are included as gated integrations and remain off unless explicitly configured.
- **Local Portfolio Scope:** Built and verified as a local-first engineering portfolio system; not commercially certified or deployed to production cloud infrastructure.
- **Role Consolidation:** `Reviewer` is currently consolidated into `Member` (with Separation of Duties enforced per request).

---

## Media Credits

- **Background Music (`opsbridge-ai-brag.mp4`):** *"Happy Beats / Business Moves (Vol. 1)"* (`happy-beats-business-moves-vol-1-by-ende-dot-app.mp3`) by **Sascha Ende** ([ende.app](https://ende.app/en)), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Adapted (trimmed and faded to 25 seconds) for the product overview video.
- **Sound Effects (`opsbridge-ai-brag.mp4`):** `bong_001.ogg` and `click_001.ogg` by **Kenney** ([kenney.nl](https://kenney.nl/)), licensed under **CC0 1.0** (Public Domain).
