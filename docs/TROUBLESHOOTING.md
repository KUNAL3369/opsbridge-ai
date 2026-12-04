# OpsBridge AI — Troubleshooting

- **PostgreSQL port timeout on Windows (e.g., `127.0.0.1:5434`):** If Docker Desktop's WSL2 engine stops or drops port forwarding, run `wsl --shutdown` in PowerShell, restart Docker Desktop, and verify `Test-NetConnection 127.0.0.1 -Port 5434` succeeds before starting FastAPI.
- **CORS / CSRF errors (`csrf_validation_failed`):** Ensure `CORS_ORIGINS` and `AUTH_ALLOWED_ORIGINS` match the exact browser origin (`http://localhost:5173` vs `http://127.0.0.1:5173`).
- **Embedding dimension mismatch:** `knowledge_index_metadata` enforces `1536` dimensions. Ensure `EMBEDDING_DIMENSIONS=1536` matches your configured embedding model.
- **Production Docker `migrate` fails on placeholder password:** `APP_ENV=production` rejects placeholder values such as `change-me-local-postgres-password`. Set a strong `POSTGRES_PASSWORD` / `DATABASE_URL` before running `docker-compose.prod.yml`.
- **Rotating an existing local PostgreSQL role password without deleting data:** Changing `POSTGRES_PASSWORD` in `.env` does not update an already-initialized Docker volume. First back up with `docker exec opsbridge-db pg_dump -U opsbridge -Fc opsbridge > backup.dump`, then run `ALTER USER opsbridge WITH PASSWORD '<new-password>';` via `docker exec -i opsbridge-db psql -U opsbridge -d opsbridge`, and update `.env` consistently.
