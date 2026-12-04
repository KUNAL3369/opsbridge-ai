# OpsBridge AI — Engineering Design Decisions

| Decision | Chosen Approach | Alternatives Considered | Trade-Offs & Limitations |
|---|---|---|---|
| **Application Topology** | FastAPI modular monolith | Microservices | Simpler transactions, composite FKs, and local dev; horizontal scaling requires splitting later if needed. |
| **Vector Storage** | PostgreSQL 16 + `pgvector` | Pinecone / Qdrant / Milvus | Single transactional DB for relational data + 1536-dim embeddings; lower ops overhead at moderate scale. |
| **Workflow Engine** | LangGraph 6-node state graph | Direct single-shot LLM prompt | Explicit state, conditional error routing, and persisted citations; adds slight latency vs single call. |
| **Governance Gate** | Mandatory human approval + SoD | Autonomous LLM tool calling | Prevents unauthorized changes and prompt-injected tool abuse; requires human latency for writes. |
| **Browser Auth** | Opaque server-side `HttpOnly` cookies | Stateless JWT in `localStorage` | Enables instant session revocation on password reset/logout and avoids XSS token theft; requires DB lookup per request. |
| **Rate Limiting** | PostgreSQL `rate_limit_buckets` | Redis / in-memory dict | Shared across workers without adding Redis infra; slightly higher DB write load under heavy traffic. |
| **Tool Execution** | Simulated handlers + kill switches | Live cloud IAM / SMTP by default | Safe portfolio demonstration with zero accidental external side effects; real connectors must be explicitly enabled. |
