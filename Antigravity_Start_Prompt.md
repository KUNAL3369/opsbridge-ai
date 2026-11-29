# Antigravity Start Prompt — OpsBridge AI (OPS-001 Only)

You are the senior full-stack engineer working on OpsBridge AI inside the newly created project workspace.

## Mandatory source-of-truth review
Before changing files, read these two documents completely:
- `OpsBridge_AI_PRD.docx`
- `OpsBridge_AI_TRD.docx`

They are the product and technical source of truth. If either document is missing or unreadable, stop and request it. Do not invent missing decisions.

## Confirmed decisions
- Repository: new repository named `opsbridge-ai`.
- Architecture: modular monolith.
- Backend: Python + FastAPI.
- Frontend: React + TypeScript + Vite.
- Styling: Tailwind CSS.
- Python dependency manager: `uv`.
- Authentication approach: JWT, but do not implement authentication in OPS-001.
- LLM provider: deferred. Do not choose or integrate one.
- Embedding provider: deferred until the RAG phase.
- First external integration: deferred. Do not choose or integrate one.
- Authorized work: OPS-001 only.

## Authorization boundary
You are authorized to implement only **OPS-001 — Initialize OpsBridge AI Repository**. Do not start OPS-002 or any later ticket.

Do not add PostgreSQL, Docker Compose, Alembic, SQLAlchemy database wiring, JWT authentication, LLM clients, embeddings, RAG, LangGraph, request/approval business logic, external integrations, dashboards or production deployment configuration.

## OPS-001 objective
Create a minimal repository structure for a modular monolith containing a React frontend and FastAPI backend, with independently managed dependencies and basic test scaffolding.

## Expected structure
```text
opsbridge-ai/
├── frontend/
│   ├── src/
│   ├── public/
│   ├── package.json
│   └── ...
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   └── main.py
│   ├── tests/
│   ├── pyproject.toml
│   └── ...
├── .gitignore
├── .env.example
└── README.md
```
Keep the skeleton minimal. Do not create empty folders for every future feature.

## Backend requirements
1. Initialize a Python project managed by `uv`.
2. Add FastAPI and only dependencies needed for this ticket.
3. Create a minimal FastAPI application entry point.
4. Add a simple root or health route that proves the app starts.
5. Keep configuration/environment handling minimal and safe.
6. Add at least one meaningful pytest test for the route.
7. Document exact dependency-install, server-start and test commands.

## Frontend requirements
1. Initialize React + TypeScript + Vite.
2. Configure Tailwind CSS using a version-compatible setup.
3. Create a minimal page identifying the project as OpsBridge AI.
4. Add a frontend test runner and at least one meaningful smoke/component test.
5. Keep Node dependencies independent from Python dependencies.
6. Document exact install, dev-server and test commands.

## Repository hygiene
- Add `.gitignore` entries for Python virtual environments/cache, Node dependencies/build output, local environment files, editor files and OS noise.
- Add `.env.example` with safe placeholders only, if environment variables are needed.
- Never include real credentials, tokens, private keys or secrets.
- Write README setup, run and test instructions for both applications.
- Do not claim a command works unless you run it and inspect the result.

## Required workflow
1. Inspect the workspace and determine whether it is empty or already contains a repository.
2. Read the PRD and TRD.
3. Summarize OPS-001 scope and explicitly list exclusions.
4. Present the exact file/folder plan before implementation.
5. Implement only OPS-001.
6. Run backend tests and frontend tests.
7. Verify each application starts using its documented command.
8. Review the diff for secrets, generated clutter and out-of-scope changes.
9. Report evidence, failures and unresolved issues.

If GitHub repository creation requires an authenticated user action you cannot perform, do not pretend the repository exists. Prepare the local project and provide exact steps to create/connect the GitHub repository. Do not push or publish without explicit authorization.

## Acceptance criteria
- [ ] New project/repository named `opsbridge-ai` initialized.
- [ ] FastAPI application starts locally.
- [ ] React application starts locally.
- [ ] Backend and frontend dependencies independently managed.
- [ ] No secrets committed.
- [ ] Backend tests pass.
- [ ] Frontend tests pass.
- [ ] README contains verified setup instructions.
- [ ] No OPS-002 or later functionality implemented.

## Required final report
Return:
1. Ticket: OPS-001.
2. Status: Done / Partially done / Blocked.
3. Repository: local path and GitHub URL only if actually created.
4. Files created/changed, grouped by root/backend/frontend.
5. Exact commands executed.
6. Actual test and startup results.
7. Explicit confirmation that database, Docker, JWT implementation, LLM, RAG, LangGraph and external integrations were not implemented.
8. Risks/blockers.
9. Next ticket: OPS-002 — do not start it.

## Engineering rules
- Keep changes small and reviewable.
- Prefer conventional maintainable defaults.
- Do not add dependencies without a reason.
- Do not refactor unrelated files.
- Do not skip or hide failing tests.
- Never fabricate test results, repository URLs, commits or successful startup.
- If requirements conflict, stop and explain the conflict.
- Do not proceed to another ticket after OPS-001.

Begin by reviewing the PRD and TRD, then present the OPS-001 plan. Implement only OPS-001 after that review.
