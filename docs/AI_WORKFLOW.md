# OpsBridge AI — AI Workflow & RAG Pipeline

OpsBridge AI separates **advisory AI** from **human authorization** and **controlled tool execution**.

## LangGraph Workflow (`backend/app/workflow/graph.py`)

The workflow executes 6 deterministic nodes with conditional short-circuiting on failure:

```mermaid
flowchart TD
  START((Start)) --> load["1. load_request"]
  load -->|"ok"| understand["2. understand_request (Gemini)"]
  load -->|"error"| persist["6. persist_workflow_run"]
  understand -->|"ok"| retrieve["3. retrieve_knowledge (pgvector)"]
  understand -->|"error"| persist
  retrieve -->|"ok"| evaluate["4. evaluate_evidence"]
  retrieve -->|"error"| persist
  evaluate -->|"ok"| recommend["5. generate_recommendation (Gemini)"]
  evaluate -->|"error"| persist
  recommend --> persist --> END((End))
```

- **Advisory Only:** `RequestWorkflowRun` produces `evidence_status` (`sufficient`, `conflicting`, `insufficient`) and `recommendation_status` (`recommended`, `escalate_review`, `needs_more_info`), plus `cited_source_chunk_ids`. It never modifies request status or triggers tools.

## Knowledge Ingestion & Retrieval

1. **Ingestion:** `POST /api/knowledge/documents` validates PDF/DOCX/TXT (max 10 MB), extracts text, chunks content, and embeds chunks into 1536-dimensional vectors (`gemini-embedding-001`) stored in `knowledge_chunks` alongside `knowledge_index_metadata`.
2. **Retrieval:** Cosine distance (`<=>`) search is strictly filtered by `workspace_id` and completed document status. Similarity scores reflect vector proximity, not factual certainty.

## Human Approval & Controlled Execution Sequence

```mermaid
sequenceDiagram
  participant M as Member (Requester)
  participant A as Admin/Owner (Approver)
  participant API as FastAPI Governance
  participant DB as PostgreSQL
  M->>API: POST /api/requests/{id}/approvals
  API->>DB: Bind workflow_run_id, tool_name, tool_risk, arguments
  M->>API: POST /api/approvals/{id}/approve
  API-->>M: 403 self_approval_forbidden
  A->>API: POST /api/approvals/{id}/approve
  API->>DB: Update approval + append immutable approval_audit_logs
  A->>API: POST /api/requests/{id}/executions (Idempotency-Key)
  API->>DB: Verify unconsumed approval & bound arguments -> execute simulated tool
  API->>DB: Append immutable execution_audit_logs
```

- **Simulated vs External:** `provision_test_access` (`simulated_write`) and `check_user_access` (`read_only`) are simulated local handlers. External tools (`send_ops_email`, `send_whatsapp_ops_alert`) are guarded by server-side kill switches (`false` by default) and workspace allowlists.
