# Codebase Intelligence

This repository is being migrated to a production-oriented, multi-source agentic RAG architecture.

## Current migration status

- Legacy Express/Vite application and its Node project manifests have been removed.
- FastAPI skeleton is under `apps/api`; Next.js shell is under `apps/client`.
- Docker Compose includes API, worker, client, Postgres, Redis, and RabbitMQ.
- Initial migration and basic health endpoints are present.
- Phase 1 Gemini dense retrieval and independent judging are implemented, but the
  40-question baseline is blocked by Gemini HTTP 429 on the judge.
- Phases 2–5 implement AST-aware code ingestion, hybrid retrieval, a symbol/call
  graph, and opt-in public GitHub issue, pull-request, comment, commit, and changed-file
  history indexing/search. Provider-backed quality evaluation remains deferred.
- Phase 6 adds a bounded LangGraph workflow, tenant-scoped read-only tools,
  conversation memory, citation verification, and SSE progress.
- Phase 7 adds JWT access tokens, rotating/revocable refresh cookies, CSRF/CORS
  protections, Redis auth rate limiting, tenant membership checks, and protected
  repository, history, conversation, feedback, and chat endpoints. The
  `20261030_auth` migration is applied; legacy data remains under the unowned
  `default` tenant.
- Phase 8 adds the authenticated Next.js workspace: repository onboarding with
  polling, SSE chat, citations and cited-line source viewer, trace, feedback,
  themes, responsive navigation, and Playwright coverage (9 passing tests).
- Phase 9 adds readiness/metrics instrumentation, the demo runner, Compose
  health checks, the client container, Makefile targets, and CI. Phase 9 local
  validation passed: 87 backend tests, Ruff, mypy, client ESLint/typecheck/build, Playwright,
  Compose config, and Alembic. API, worker, and client images built; API/worker
  readiness and the client `/login` page passed in standalone containers against
  the Docker dependencies. The full Compose stack has not yet been run in this
  final validation.
- Current providers are Mistral `mistral-embed` at 1,024 dimensions for
  retrieval embeddings and Gemini `gemini-3.1-flash-lite` for chat generation and
  judging. `gemini-2.5-flash` is retired for new API users. The latest live
  BlogApplication E2E completed ingestion in 20.58 s and chat in 75.38 s with 2
  citations and recorded usage (`13,496` input / `405` output tokens). The
  backend suite now totals 107 tests.

## Quick demo

With the API and ingestion worker running against the configured Postgres,
Redis, and RabbitMQ services:

```powershell
.\.venv\Scripts\python.exe infra\scripts\demo.py --api-url http://localhost:8000
```

The script registers a demo account, indexes the public
`Mahender069/BlogApplication` repository, polls to completion, and prints the
elapsed onboarding time. A local run completed onboarding in 10.61 s.

For the full local RAG/chat check, start the API and worker, run the E2E, and
stop both services in one command:

```powershell
.\.venv\Scripts\python.exe infra\scripts\run_live_e2e.py
```

That runner authenticates, indexes the repository through the worker, streams a
grounded Gemini answer, verifies the cited source, reloads the conversation,
submits feedback, and removes the E2E repository by default; the temporary
account remains. Use `infra\scripts\e2e_gemini.py` directly when the API and
worker are already running. Both timings are single local measurements, not
production-capacity claims.

## Validation commands

```powershell
# Backend
cd apps/api
..\..\.venv\Scripts\python.exe -m ruff check app tests
..\..\.venv\Scripts\python.exe -m ruff format --check app tests
..\..\.venv\Scripts\python.exe -m mypy app
..\..\.venv\Scripts\python.exe -m pytest -q

# Client
cd apps/client
npm run lint
npm run typecheck
npm run build
npm run test:e2e
```

## Local development

Create and activate the Python 3.11 virtual environment in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e "apps/api[dev]"
docker compose up --build
```

Then use:

- API: http://localhost:8000
- Client: http://localhost:3000
- RabbitMQ UI: http://localhost:15673
- Postgres: localhost:55432
- Redis: localhost:6380

## Current acceptance notes

This is not yet a production-ready retrieval system or LangGraph agent. Authenticated
public GitHub code/history ingestion is tenant-scoped; private repositories are not
accepted. The production API requires a `JWT_SECRET_KEY` of at least 32 UTF-8 bytes
and an explicit `ALLOWED_ORIGINS` list. See [`docs/SECURITY.md`](docs/SECURITY.md)
for token policy, source limits, and remaining controls.

## Evaluation

The fixture dataset and runner are documented in [`eval/README.md`](eval/README.md).
The Phase 1 baseline is intentionally not fabricated: see [`docs/RESULTS.md`](docs/RESULTS.md)
for the Gemini quota blocker and live smoke-test results. Configuration A-F
comparative quality remains unmeasured even though live Gemini chat is now
verified. Ingestion boundaries and known limitations are documented in
[`docs/SECURITY.md`](docs/SECURITY.md).
