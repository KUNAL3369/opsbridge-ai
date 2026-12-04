# OpsBridge AI — Troubleshooting

- **PostgreSQL port timeout on Windows (e.g., `127.0.0.1:5434`):** If Docker Desktop's WSL2 engine stops or drops port forwarding, run `wsl --shutdown` in PowerShell, restart Docker Desktop, and verify `Test-NetConnection 127.0.0.1 -Port 5434` succeeds before starting FastAPI.
- **CORS / CSRF errors (`csrf_validation_failed`):** Ensure `CORS_ORIGINS` and `AUTH_ALLOWED_ORIGINS` match the exact browser origin (`http://localhost:5173` vs `http://127.0.0.1:5173`).
- **Embedding dimension mismatch:** `knowledge_index_metadata` enforces `1536` dimensions. Ensure `EMBEDDING_DIMENSIONS=1536` matches your configured embedding model.
- **Production Docker `migrate` fails on default password:** `APP_ENV=production` rejects `opsbridge_dev_password`. Set a strong `POSTGRES_PASSWORD` / `DATABASE_URL` before running `docker-compose.prod.yml`.
