# Changelog

## Unreleased

- Switched retrieval embeddings to Mistral `mistral-embed` at 1,024 dimensions
  while keeping Gemini for chat generation and judging. Ingestion now records
  embedding model, dimension, chunk count, and token usage; code search uses
  hybrid Mistral query embeddings with a sparse fallback.
- Updated the Gemini generation model to `gemini-3.1-flash-lite` after
  `gemini-2.5-flash` returned HTTP 404 for the current API key. The provider-
  recommended `gemini-3.8-flash` returned HTTP 503/high-demand responses and
  timeouts during validation, while `gemini-3.1-flash-lite` passed direct JSON
  and streaming checks.
- Added `infra/scripts/run_live_e2e.py` to start the local API and worker, run
  the live RAG/chat E2E, and stop both services. A live BlogApplication run
  completed ingestion in 20.58 s (132 entries, 127 chunks), answered with 2
  citations in 75.38 s, persisted the conversation and feedback, and recorded
  13,496 input / 405 output tokens. An earlier run of the same check returned
  insufficient evidence after four search steps, so the lite model remains a
  run-to-run reliability limitation.
- Backend validation now totals 107 tests; Ruff lint/format and mypy pass.
- Selected Gemini as the chat provider. Added `GeminiAgentRuntime` with
  structured plan/grade/answer/verify calls, bounded context, JSON extraction,
  one repair attempt, aggregated token/cost usage, and API lifespan wiring.
  `/chat/stream` now uses Gemini when `GEMINI_API_KEY` is set and still returns
  503 when it is absent. Persisted provider/model/token/cost fields are emitted
  in the SSE answer event and stored in `agent_usage`.
- Hardened Gemini calls with a 2,048-token answer budget, `thinkingBudget: 0`,
  output-limit detection, and provider `retryDelay` handling for 429/5xx
  responses. Added a bounded sparse-retrieval substring fallback for
  natural-language queries that do not match PostgreSQL plain-text search.
- Added 10 Gemini runtime unit tests, 1 Gemini-to-LangGraph/chat integration test,
  2 provider retry-delay tests, and 2 sparse-fallback tests; the backend suite
  now totals 102 tests, with Ruff and mypy passing.
- Verified the live backend end to end with Gemini `gemini-2.5-flash` and the real
  public `Mahender069/BlogApplication` repository: ingestion completed in 8.39 s
  (132 entries, 110 files, 127 chunks), chat completed in 11.64 s with 2
  citations, 5,399 input / 288 output tokens, persisted conversation and feedback,
  and a valid cited source fragment. The E2E repository was removed afterward;
  the database is back to 152 legacy chunks.
- Added `infra/scripts/e2e_gemini.py` to automate live authentication, ingestion,
  SSE chat, citation/source verification, conversation reload, feedback, and
  cleanup.
- Added Phase 0 FastAPI application skeleton under `apps/api`.
- Added Next.js client shell under `apps/client`.
- Updated Compose setup for API, worker, client, Postgres, Redis, and RabbitMQ.
- Added basic health checks and migration scaffolding.
- Added the 40-question evaluation fixture and JSONL dataset, schema validation,
  deterministic retrieval metrics, and an API-backed configuration A runner.
- Added Phase 1 fixture-only Gemini dense retrieval, grounded answer generation,
  citation mapping, and independent LLM judging with model/usage metadata.
- Live fixture-index and query smoke tests succeeded. The full 40-question run is
  blocked by Gemini HTTP 429 at the independent judge; no baseline metrics are claimed.
- Started approved Phase 2 work with AI-provider integration deferred: added
  Tree-sitter AST chunking, safe local/ZIP processing, public GitHub and ZIP upload
  sources, repository/job/chunk persistence, incremental updates, and bounded RabbitMQ retries.
- Added streaming ZIP upload limit and cleanup tests, a large-AST regression
  test, and recorded a synthetic-only 50k-line stress result. The user waived
  the 50k-line target for this phase.
- Applied the Alembic chain to the existing Docker PostgreSQL database, preserving
  all 152 legacy chunks, embeddings, and full-text values; verified live incremental
  persistence, full ZIP-upload-to-worker integration, and RabbitMQ retry/DLQ behavior.
  Fixed Alembic URL password handling and RabbitMQ retry exchange access found
  during these integration checks.
- Measured user-provided BlogApplication ingestion at 4,741 eligible source lines
  (110 files, 127 chunks); the user waived the 50k-line target for now.
- Ran BlogApplication through live GitHub enqueue, RabbitMQ worker, and Docker
  PostgreSQL: 110 files indexed into 127 chunks, 22 skipped, job completed.
  Removed the temporary test records afterward and verified all 152 legacy
  chunks remained. The user also waived provider-backed Configuration B for this
  phase; provider work remains deferred.
- Added Phase 3 sparse/full-text and model/dimension-scoped dense retrieval,
  reciprocal-rank fusion, deterministic reranking, repository-versioned result
  caching, a Redis adapter, and PostgreSQL retrieval indexes. Applied the
  retrieval migration to Docker PostgreSQL without losing legacy embeddings;
  verified sparse, 768/1024-dimensional dense, hybrid, filter, and Redis cache
  behavior. C/D provider-dependent quality measurements remain deferred.
- Added Phase 4 Tree-sitter graph extraction for definitions, imports, and calls;
  versioned symbol/edge tables; incremental graph replacement and stale-version
  reindexing; and tenant-scoped bounded symbol/caller/callee/expansion queries.
  Verified graph persistence and queries on Docker PostgreSQL. Dynamic resolution
  and D/E comparative evaluation remain documented limitations.
- Evaluated the follow-up Microsoft VS Code archive: 25,850 entries and 324 MB
  expanded; safely rejected by the existing archive limits before indexing.
- Removed the legacy Express/Vite backend and frontend source trees, Prisma files,
  TypeScript tests, root Node project manifests, and root Node dependency tree as
  explicitly requested.
- Added Phase 5 opt-in public GitHub history ingestion for issues, pull requests,
  issue/review comments, commits, and changed-file metadata, with tenant-aware
  normalized persistence, idempotent updates, incomplete-snapshot-safe pruning,
  secret/path checks, and PostgreSQL full-text search with citations. Code and
  history writes commit atomically; unavailable repositories have stored code,
  graph, and history removed from retrieval. Private repositories remain
  unsupported and production routes remain disabled pending Phase 7 auth.
- Applied `20261029_history` to Docker PostgreSQL and verified live FTS search,
  citations/file links, cleanup, and preservation of existing chunk rows and
  embedding vectors. Added mocked connector and SQLite persistence/worker tests.
  Agent-driven history reasoning and provider-dependent evaluation remain
  deferred to their later phases/provider decision.
- Added Phase 6 provider-neutral LangGraph orchestration with typed read-only
  code/history/graph tools, bounded planning and repair loops, evidence grading,
  citation verification, conversation memory, SSE progress/answer events, and
  retention-aware trace/evidence/usage persistence. Applied `20261029_agent` to
  Docker PostgreSQL and verified live persistence/expiry cleanup without changing
  legacy chunks or vectors. The runtime has no selected provider; chat returns
  503 until the user makes the final provider decision. F evaluation remains
  deferred and no model quality/latency/cost metrics are claimed.
- Added Phase 7 authentication with Argon2id passwords, short-lived HS256 access
  tokens, rotating hashed refresh-token families with reuse revocation, CSRF and
  Origin checks, allow-listed credentialed CORS, and Redis-backed auth rate
  limits. Added users, tenants, memberships, feedback, protected tenant-scoped
  repository/conversation/history/chat APIs, repository deletion/cache
  invalidation, and a migration that preserves legacy tenant data without
  assigning it to new accounts.
- Applied `20261030_auth` to Docker PostgreSQL after a pre-migration backup;
  verified all 152 legacy chunks and vectors remained and the database head is
  `20261030_auth`. Fixed a live registration foreign-key ordering defect by
  flushing tenant, user, and membership inserts in dependency order, with a
  foreign-key-enforcing regression test. Auth and tenant-isolation checks passed;
  the backend suite now totals 87 tests.
- Added the Phase 8 authenticated Next.js workspace with responsive navigation,
  repository onboarding and polling, SSE chat, citation chips, cited-line source
  viewer, trace, feedback, themes, conversation resume, and error/empty states.
  Added Playwright coverage for auth, onboarding, streaming, citations,
  feedback, provider 503 behavior, accessibility, and mobile navigation; 9 tests
  pass against a production build. Fixed light-theme contrast, theme-toggle
  naming, and a repository-form reset race found during validation.
- Added Phase 9 bounded ingestion-duration metrics, request IDs, readiness
  checks, `infra/scripts/demo.py`, Compose health checks, a non-root multi-stage
  client image, Makefile targets, and CI for backend/frontend/evaluation checks
  and Compose validation.
- Measured local repository onboarding end-to-end at 10.61 s for the public
  BlogApplication repository (132 entries, 110 files, 127 chunks), within the
  180 s target for that environment. Chat generation was not yet available during
  Phase 9; the later Gemini integration is recorded above. A-F comparative
  quality metrics remain unmeasured.
- Disabled the unauthenticated Phase 1 `/query` fixture route in production, with
  a regression test, so it cannot consume provider resources outside development.
- Recorded the open frontend dependency-hardening blocker: `npm audit --omit=dev`
  reports a critical Next.js 14.2.35 advisory set and high-severity PostCSS/Zod
  advisories whose available fixes require breaking major upgrades.
- Phase 9 local validation: 87 backend tests, 10 evaluation-harness tests, Ruff
  check/format, mypy, client ESLint/typecheck/build, 9 Playwright tests,
  `docker compose config -q`, and Alembic head `20261030_auth`. API, worker, and
  client images built from runtime-only dependencies; API/worker readiness and
  the client `/login` page passed in standalone containers against Docker
  dependencies. The full Compose stack was not started, so Compose-wide
  networking and dependency ordering are not claimed.
- Final Gemini integration validation: 102 backend tests and 10 evaluation-harness
  tests passed; Ruff lint/format and mypy passed. A live Gemini/github E2E chat
  passed with persisted usage, citations, conversation, feedback, and a verified
  source fragment. A-F comparative quality remains unmeasured.
