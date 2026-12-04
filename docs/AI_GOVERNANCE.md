# OpsBridge AI — AI Governance Model

1. **Advisory AI Boundary:** Gemini analysis and LangGraph workflow runs (`RequestWorkflowRun`) are strictly advisory. They never mutate operational request status, create approvals, or execute tools.
2. **Evidence Grounding:** LangGraph `evaluate_evidence` explicitly classifies retrieved pgvector chunks as `sufficient`, `conflicting`, or `insufficient` and surfaces `cited_source_chunk_ids` for human inspection. Similarity scores indicate vector proximity, not factual truth.
3. **Human Authorization & Binding:** `ApprovalRequest` binds `workflow_run_id`, `bound_tool_name`, `bound_tool_risk`, and `bound_arguments`. An independent `Admin` or `Owner` (never the creator) must approve before any write execution.
4. **Execution Guardrails:** Write executions consume the approval atomically, require an `Idempotency-Key`, and respect server-side kill switches + workspace recipient allowlists/quotas.
5. **Immutable Audit Trail:** `approval_audit_logs` and `execution_audit_logs` record verified actor identity and are protected against `UPDATE`/`DELETE` by PostgreSQL triggers.
