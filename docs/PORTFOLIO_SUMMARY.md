# OpsBridge AI — Portfolio Summary & Résumé Reference

## Project Description

OpsBridge AI is a governed agentic AI platform for IT operations that transforms unstructured operational requests into policy-grounded recommendations, routes sensitive actions through human approval, and records controlled execution outcomes in append-only PostgreSQL audit logs.

## Problem Solved

IT and platform teams face repetitive operational triage across scattered policy documents while direct LLM tool execution introduces unacceptable security and compliance risks. OpsBridge AI separates advisory AI reasoning from human authorization and simulated controlled execution inside multi-tenant workspace boundaries.

## Engineering Approach & Architecture Summary

- **Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS v4.
- **Backend:** FastAPI, Python 3.12+, SQLAlchemy 2, Alembic, Pydantic Settings.
- **AI & RAG:** 6-node deterministic LangGraph pipeline (`load_request` → `understand_request` → `retrieve_knowledge` → `evaluate_evidence` → `generate_recommendation` → `persist_workflow_run`) paired with Gemini (`gemini-flash-lite-latest`, `gemini-embedding-001`) and PostgreSQL `pgvector` (1536-dim cosine similarity).
- **Governance & Security:** Workspace isolation (`X-Workspace-ID` + composite FKs), 4-role RBAC (`Owner`, `Admin`, `Member`, `Viewer`), Separation of Duties (blocking self-approval), exact approval argument binding, execution idempotency keys, Argon2id + opaque `HttpOnly` session cookies + CSRF double-submit, PostgreSQL rate limiting, and `UPDATE`/`DELETE` triggers on audit tables.

## Verified Test Results

- **Backend (`pytest`):** 130 passed
- **Frontend (`vitest`):** 40 passed
- **Total:** 170 automated tests passed
- **Lint & Build:** `oxlint` 0 errors; Vite production build `104.42 kB` gzipped JS
- **Docker Compose:** Configuration validated

## Current Limitations

- Tool execution is simulated (`TOOLS_EXTERNAL_EMAIL_ENABLED=false`, `TOOLS_EXTERNAL_WHATSAPP_ENABLED=false` by default).
- Local-first portfolio architecture; not deployed to production cloud or commercially certified.
- Historical `Reviewer` role consolidated into `Member` with request-level Separation of Duties.

## Recommended Demonstration Assets

- **Primary Promotional Video (25s):** [opsbridge-ai-brag.mp4](assets/demos/opsbridge-ai-brag.mp4) ([thumbnail](assets/demos/brag-thumbnail.png))
- **Technical Walkthrough (2m 45s):** [opsbridge-ai-technical-v2.mp4](assets/demos/opsbridge-ai-technical-v2.mp4) ([thumbnail](assets/demos/technical-thumbnail.png))
- **Recommended Screenshots:** `overview-dark.png`, `requests.png`, `workflows.png`, `knowledge-base.png`, `audit-history.png`, `architecture-overview.png`

---

## Recruiter-Facing Description (67 words)

OpsBridge AI is a governed agentic AI platform built with FastAPI, React 19, LangGraph, Gemini, and PostgreSQL (`pgvector`). It automates IT operations triage by grounding unstructured requests in internal policy documents, generating advisory action plans, and enforcing human-in-the-loop approval before simulated execution. Designed with multi-tenant workspace isolation, server-side RBAC, Separation of Duties, and tamper-resistant audit logging, it demonstrates production-minded AI safety and full-stack engineering.

## Technical Portfolio Description (168 words)

OpsBridge AI addresses the operational risk of unchecked LLM tool execution in enterprise IT workflows by decoupling advisory AI reasoning from human authorization and execution. Built on FastAPI, SQLAlchemy 2, and PostgreSQL 16 with `pgvector`, the backend ingests SOP documents into 1536-dimensional embeddings and executes a deterministic 6-node LangGraph workflow (`load_request`, `understand_request`, `retrieve_knowledge`, `evaluate_evidence`, `generate_recommendation`, `persist_workflow_run`) to produce policy-cited recommendations. Multi-tenant workspace boundaries are enforced via `X-Workspace-ID` dependencies and composite foreign keys, alongside 4-role RBAC (`Owner`, `Admin`, `Member`, `Viewer`) and server-side Separation of Duties that prevents requesters from self-approving. Approved actions bind exact tool names, risk tiers, and arguments, executing through idempotency-guarded simulated handlers while database triggers block `UPDATE` and `DELETE` on `approval_audit_logs` and `execution_audit_logs`. Verified with 130 `pytest` and 40 `vitest` tests, `oxlint`, and a 104.42 kB gzipped React 19 + TypeScript build.

## Résumé Bullet Points

- Built **OpsBridge AI**, a governed multi-tenant AI operations platform using **FastAPI**, **React 19**, **TypeScript**, **LangGraph**, **Gemini**, and **PostgreSQL + pgvector**.
- Implemented a **6-node LangGraph workflow** with conditional routing and workspace-scoped 1536-dim `pgvector` RAG retrieval to generate policy-cited advisory recommendations.
- Engineered **server-side RBAC**, **Separation of Duties** (blocking self-approval), **exact approval argument binding**, **execution idempotency**, and **append-only PostgreSQL audit triggers**.
- Verified system reliability across **170 automated tests** (130 `pytest`, 40 `vitest`), zero `oxlint` errors, Docker Compose validation, and a `104.42 kB` gzipped production bundle.
