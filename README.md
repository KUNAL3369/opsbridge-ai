<div align="center">

# 🛡️ OpsBridge AI

**A governed agentic AI platform for IT operations with policy-grounded RAG, human approval gates, and tamper-resistant audit logs.**

Built to simulate how platform engineering teams triage IT operations requests using `pgvector` policy retrieval, a 6-node LangGraph advisory pipeline, and server-enforced Separation of Duties.

![React 19](https://img.shields.io/badge/React%2019-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind%20CSS%20v4-38B2AC?style=for-the-badge&logo=tailwind-css&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Python](https://img.shields.io/badge/Python%203.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%20%2B%20pgvector-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C1C1C?style=for-the-badge)
![Docker](https://img.shields.io/badge/Docker%20Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)

</div>

---

## ⚡ Try It Right Now

Watch the recorded product demos below, or run the full stack locally with Docker Compose.

| Demo | Duration | Preview |
|---|---|---|
| 🎬 **Product Overview** | 0:25 | [![OpsBridge AI Product Overview (0:25)](docs/assets/demos/brag-thumbnail.png)](docs/assets/demos/opsbridge-ai-brag.mp4) |
| 🛠️ **Technical Walkthrough** | 2:45 | [![OpsBridge AI Technical Walkthrough (2:45)](docs/assets/demos/technical-thumbnail.png)](docs/assets/demos/opsbridge-ai-technical-v2.mp4) |

> **Note:** Infrastructure execution is simulated, and external email/WhatsApp integrations are disabled by default via kill switches.

---

## 🧠 The Problem It Solves

Internal IT and platform teams spend hours triaging repetitive access, incident, and change requests across scattered SOP documents. Letting an LLM execute infrastructure changes directly is unsafe, while manual triage lacks consistent policy grounding and auditability.

- Separates **advisory AI reasoning** from **human authorization** and **controlled tool execution**
- Grounds every recommendation in workspace-scoped SOP chunks via `pgvector` similarity search
- Enforces server-side **Separation of Duties** so requesters can never approve their own requests
- Records every approval and execution transition in append-only PostgreSQL audit tables

---

## 🔥 Key Highlights

- **Multi-Tenant Workspace Isolation:** Enforced at both the FastAPI dependency layer (`X-Workspace-ID`) and PostgreSQL composite foreign-key constraints.
- **6-Node Deterministic LangGraph Pipeline:** Runs `load_request` -> `understand_request` -> `retrieve_knowledge` -> `evaluate_evidence` -> `generate_recommendation` -> `persist_workflow_run` with fail-fast routing.
- **Approval Argument Binding & Idempotency:** Approvals bind exact tool names, risk tiers, and arguments; write tools require an unconsumed approval and idempotency key.
- **Security Hardening:** Argon2id password hashing, opaque `HttpOnly` session cookies, CSRF double-submit tokens, PostgreSQL-backed rate limiting, and `UPDATE`/`DELETE` audit-log triggers.
- **CI-Verified Test Suite:** 170 automated tests (130 `pytest` backend, 40 `vitest` frontend) plus `oxlint` and production build checks in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## ✨ Features

| Feature | Description |
|---|---|
| 📥 **Request Intake** | Submit operational requests (e.g., temporary replica access) scoped to a workspace |
| 📚 **Policy-Grounded RAG** | Ingest PDF, DOCX, and TXT SOPs into 1536-dim `pgvector` embeddings with citations |
| 🤖 **LangGraph Advisory Analysis** | Structured intent extraction, evidence sufficiency scoring, and tool recommendations |
| 🛡️ **Human Approval Gate** | 4-role RBAC (`Owner`, `Admin`, `Member`, `Viewer`); only `Admin`/`Owner` can approve |
| ⚙️ **Simulated Tool Execution** | Executes bound, approved actions against simulated handlers with idempotency protection |
| 📜 **Tamper-Resistant Audit Trail** | PostgreSQL triggers block `UPDATE` and `DELETE` on approval and execution audit logs |
| 🔔 **Gated Notifications** | Optional SMTP/Resend email and GoWA WhatsApp adapters, off by default |

---

## 🏗️ How It Works

```text
React 19 UI (HttpOnly Cookie + CSRF + X-Workspace-ID)
        │
        ▼
FastAPI API Layer (4-Role RBAC + PostgreSQL Rate Limiting)
        │
        ├──► Knowledge Base & pgvector RAG (1536-dim SOP retrieval)
        │
        ▼
LangGraph Workflow (6 nodes -> strictly advisory recommendation)
        │
        ▼
Human Approval Gate (Admin/Owner only; self-approval blocked)
        │
        ▼
Controlled Tool Execution (Idempotency key + external kill switches)
        │
        ▼
PostgreSQL Audit Logs (append-only UPDATE/DELETE triggers)
```

---

## 🧰 Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS v4, Lucide React |
| **Backend** | FastAPI, Python 3.11+, SQLAlchemy 2, Alembic, Pydantic Settings |
| **AI & Orchestration** | LangGraph, OpenAI-compatible LLM & embedding providers (Gemini / OpenAI / mock) |
| **Database** | PostgreSQL 16 + `pgvector` |
| **Security** | Argon2id, `HttpOnly` session cookies, CSRF double-submit, PostgreSQL audit triggers |
| **Containerization & CI** | Docker Compose, `uv`, GitHub Actions (`pytest`, `vitest`, `oxlint`) |

---

## 📸 Screenshots

### Operations Overview (Dark Mode)
![OpsBridge AI Operations Overview](docs/assets/overview-dark.png)

### System Architecture
![OpsBridge AI System Architecture](docs/assets/architecture-overview.png)

> See all views (Workflows, Requests, Knowledge Base, Audit History, Integrations) in the [Screenshot & Architecture Gallery](docs/GALLERY.md).

---

## 🚀 Run Locally

### 1. Clone and start PostgreSQL (`pgvector`)

```bash
git clone https://github.com/KUNAL3369/opsbridge-ai.git
cd opsbridge-ai
docker compose up -d
```

### 2. Configure environment and start the backend

```bash
cp .env.example .env
```

Update `.env` with your database and AI provider settings (email and WhatsApp stay disabled by default):

```env
POSTGRES_PASSWORD=your_secure_local_password
DATABASE_URL=postgresql+psycopg://opsbridge:your_secure_local_password@127.0.0.1:5434/opsbridge
LLM_PROVIDER=gemini
LLM_API_KEY=your_api_key_here
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=your_api_key_here
VITE_API_BASE_URL=http://localhost:8000
```

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) and complete the initial `Owner` bootstrap flow.

---

## 🎯 Why This Project Matters

- **Safe Agentic Boundaries:** Demonstrates how to pair LLM reasoning with deterministic LangGraph state machines so AI never holds unchecked execution authority.
- **Defense-in-Depth Multi-Tenancy:** Combines API-layer workspace checks (`X-Workspace-ID`) with PostgreSQL composite foreign keys and append-only audit triggers.
- **Honest Local-First Design:** Ships with mock/simulated execution handlers, default-off external kill switches (`TOOLS_EXTERNAL_EMAIL_ENABLED=false`), and zero-secret CI.

---

## 🔮 Planned Improvements

- [ ] Add live cloud IAM / Terraform tool adapters gated behind workspace approval policies
- [ ] Add Slack and webhook approval notifications for `Admin`/`Owner` reviewers
- [ ] Support per-workspace LLM and embedding provider configuration in the UI
- [ ] Add one-click cloud deployment manifests and hosted demo environment

---

## 📚 Docs & Media Credits

- **Docs:** [Architecture](docs/ARCHITECTURE.md) · [AI Workflow](docs/AI_WORKFLOW.md) · [API Reference](docs/API.md) · [Database & Triggers](docs/DATABASE.md) · [Security Model](docs/SECURITY_MODEL.md) · [Quickstart](docs/QUICKSTART.md)
- **Known Limitations:** Tool execution is simulated; external integrations are off by default; built as a local-first portfolio system.
- **Media Credits (`opsbridge-ai-brag.mp4`):** Music *"Happy Beats / Business Moves (Vol. 1)"* by **Sascha Ende** ([ende.app](https://ende.app/en), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), trimmed/faded to 25s); SFX `bong_001.ogg` and `click_001.ogg` by **Kenney** ([kenney.nl](https://kenney.nl/), CC0 1.0).

---

## 📬 Let's Connect

🟢 **Open to:** Applied AI Engineer · Forward Deployed Engineer (FDE) · LLM Applications · RAG & Agentic Workflows · AI Evaluation & Full-Stack AI Roles (FDE roles & Applied AI teams)

[![Portfolio](https://img.shields.io/badge/Portfolio-kunal3369.github.io-FF6B6B?style=for-the-badge&logo=google-chrome&logoColor=white)](https://kunal3369.github.io/kunal_portfolio/)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Kunal%20Prabhakar-0077B5?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/prabhakarkunal/)
[![Email](https://img.shields.io/badge/Email-kunal.prabhakar3082%40gmail.com-D14836?style=for-the-badge&logo=gmail&logoColor=white)](mailto:kunal.prabhakar3082@gmail.com)

---

<div align="center">

⭐ **Thanks for visiting — feel free to reach out via [email](mailto:kunal.prabhakar3082@gmail.com) or [LinkedIn](https://www.linkedin.com/in/prabhakarkunal/).**

</div>
