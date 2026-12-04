# OpsBridge AI — Configuration Reference

See `.env.example` for all supported environment variables.

| Variable | Default / Example | Notes |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://...` | Must point to PostgreSQL 16 + `pgvector`; default dev password is rejected when `APP_ENV=production`. |
| `LLM_PROVIDER` | `gemini` / `mock` | Uses Gemini OpenAI-compatible endpoint (`gemini-flash-lite-latest`). |
| `EMBEDDING_PROVIDER` | `gemini` / `mock` | Must produce **1536-dim** vectors (`gemini-embedding-001`) matching `knowledge_index_metadata`. |
| `EMAIL_PROVIDER` | `disabled` | Set to `smtp` or `resend` only when intentionally testing email delivery. |
| `WHATSAPP_PROVIDER` | `disabled` | Optional GoWA integration (`docker-compose.whatsapp.yml`). |
| `TOOLS_EXTERNAL_EMAIL_ENABLED` | `false` | Server-side kill switch for `send_ops_email`. |
| `TOOLS_EXTERNAL_WHATSAPP_ENABLED` | `false` | Server-side kill switch for `send_whatsapp_ops_alert`. |
| `CORS_ORIGINS` / `AUTH_ALLOWED_ORIGINS` | `http://localhost:5173` | Must match the frontend origin exactly for CSRF and cookie auth. |
