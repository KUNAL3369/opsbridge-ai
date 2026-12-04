# OpsBridge AI — Engineering Case Study

## 1. Problem & Why a Chatbot Is Insufficient
Internal IT operations requests (access grants, incidents, configuration changes) require policy compliance, tenant isolation, and auditable accountability. A stateless LLM chatbot cannot enforce workspace boundaries, prevent self-approval, bind exact tool arguments, or guarantee execution idempotency.

## 2. Solution Architecture
OpsBridge AI is a FastAPI + React 19 modular monolith backed by PostgreSQL 16 + `pgvector` and LangGraph:
- **Grounded RAG:** Policy documents (PDF/DOCX/TXT) are chunked and embedded (`1536` dims) in `knowledge_chunks`, retrieved per-workspace via cosine similarity.
- **6-Node LangGraph Pipeline:** `load_request` → `understand_request` → `retrieve_knowledge` → `evaluate_evidence` → `generate_recommendation` → `persist_workflow_run`, with conditional error short-circuiting.
- **Human Governance:** Separation of Duties blocks self-approval (`403 self_approval_forbidden`), binds approved tool arguments, and requires an `Idempotency-Key` for execution.
- **Immutable Audit Trail:** PostgreSQL triggers block `UPDATE` and `DELETE` on `approval_audit_logs` and `execution_audit_logs`.

## 3. Key Engineering Challenges Solved
1. **Multi-Tenant Isolation:** Added `workspace_id NOT NULL` and composite `(workspace_id, id)` foreign keys across 8 operational tables without breaking existing audit triggers.
2. **Test `.env` Isolation:** Isolated unit tests (`Settings(_env_file=None)`) so local SMTP credentials in `.env` do not leak into mocked provider tests.
3. **External Execution Ambiguity:** Added `unknown_outcome` state and manual recovery guards so timed-out external writes are never blindly retried.
