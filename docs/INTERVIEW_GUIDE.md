# OpsBridge AI — Technical Interview Guide

## Elevator Pitches
- **30-Second:** OpsBridge AI is a human-in-the-loop AI operations platform built with FastAPI, React, LangGraph, Gemini, and PostgreSQL/pgvector. It analyzes IT requests, grounds recommendations in internal policy docs, enforces independent Admin approval, and logs simulated tool executions to immutable audit tables.
- **2-Minute:** Walk through the lifecycle: Request intake → Gemini analysis & pgvector RAG → 6-node LangGraph recommendation → Separation of Duties blocking requester self-approval → Independent Admin approval binding exact tool arguments → Idempotent execution → PostgreSQL append-only audit triggers.
- **5-Minute:** Deep-dive into composite `(workspace_id, id)` foreign keys, opaque `HttpOnly` cookie + CSRF auth, `rate_limit_buckets`, `unknown_outcome` handling, and 130 backend + 40 frontend tests.

## Core Technical Q&A
- **Why LangGraph?** Explicit state, deterministic conditional routing on failures, and persisted evidence/citation outputs rather than opaque single-shot prompts.
- **Why pgvector?** Keeps relational operational records, embeddings (`1536` dims), and workspace FKs in one transactional PostgreSQL database.
- **How is self-approval prevented?** Server-side check compares `actor.user_id` against `request.created_by_user_id` / `approval.created_by_user_id` and returns `403 self_approval_forbidden`.
- **How are audit logs protected?** PostgreSQL `BEFORE UPDATE OR DELETE` triggers raise exceptions on any tamper attempt.
- **Current limitations?** Tool handlers (`provision_test_access`, `check_user_access`) are simulated; external email/WhatsApp are disabled by default; historical `Reviewer` role is currently merged into `Member`.
