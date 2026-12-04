# OpsBridge AI — Development & Testing

## Running Tests
- **Backend (`pytest`):**
  ```bash
  cd backend
  uv run pytest -q
  ```
  *(Note: if your local `.env` has `EMAIL_PROVIDER=smtp`, run with `EMAIL_PROVIDER=disabled` or ensure unit tests isolate `Settings(_env_file=None)`.)*
- **Frontend (`vitest`, `oxlint`, `tsc`, `vite build`):**
  ```bash
  cd frontend
  npm run test
  npm run lint
  npm run build
  ```

## Code Conventions
- Backend routes live in `backend/app/api/routes/`; RBAC permissions live in `backend/app/auth/rbac.py`.
- Frontend UI primitives live in `frontend/src/components/ui/` using CSS custom properties in `frontend/src/index.css` for Light/Dark theming.
