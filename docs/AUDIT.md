# Repository Audit

**Scope:** Phase 0 discovery only. This document describes the checked-in repository and the supplied target specification; it does not certify runtime behavior. No application code, dependencies, database, or runtime configuration were changed during the audit.

## Executive summary

The repository is a small TypeScript proof of concept. It contains an Express API, a separate TypeScript RabbitMQ worker, a Vite/React single-page client, Prisma schema, and a PostgreSQL/pgvector initialization script. The application has a basic GitHub crawler, chunking, embedding, dense and full-text retrieval, reciprocal-rank fusion, and an LLM-based answer/groundedness loop. Tests cover some of those paths, but no evaluation runner, production identity/authorization, or operational deployment of the application exists.

It does **not** currently meet the required target architecture: backend API and worker code are Node.js/Express/TypeScript rather than Python 3.11/FastAPI/LangGraph; the client is Vite rather than Next.js; there are no SQLAlchemy models or Alembic migrations; Compose starts only infrastructure; and tenant-aware accounts and repository ownership are absent. The TypeScript implementation can inform a staged behavior migration, but the final running backend must be Python-only as specified.

## Repository structure

```text
/
├── docker-compose.yml
├── package.json, package-lock.json, tsconfig.json, vitest.config.ts
├── frontend/
│   ├── package.json, package-lock.json, vite.config.ts, vitest.config.ts
│   └── src/{App.tsx, App.test.tsx, main.tsx, styles.css, test-setup.ts}
├── prisma/{schema.prisma, setup.sql}
├── src/
│   ├── index.ts, types.ts, worker.ts, worker-entry.ts
│   ├── agent/{graph.ts,nodes/*}
│   ├── eval/{generateQA.ts,metrics.ts}
│   ├── ingestion/{chunker.ts,crawler.ts,jobs.ts,producer.ts}
│   ├── lib/{geminiClient.ts,mistralClient.ts,prisma.ts,rabbitmq.ts,redis.ts}
│   └── retrieval/{dense.ts,embed.ts,hybrid.ts,rrf.ts,sparse.ts}
└── tests/{e2e,integration,setup,unit}/*.test.ts
```

No `README.md`, `docs/`, `CHANGELOG.md`, `.env.example`, Python manifest, frontend TypeScript config, Dockerfile, CI workflow, or committed migration directory was found. There is an ignored, untracked local `.env`; its contents were deliberately not read. Both npm lockfiles are present. The root lockfile's root package dependency list includes `groq-sdk`, which is absent from the root `package.json` dependency list, so manifest/lock consistency should be checked during migration.

## Current implementation by subsystem

| Subsystem | Current state and reusable parts | Gaps / migration notes |
|---|---|---|
| HTTP API | `src/index.ts` defines Express `/health`, `/query`, `/ingest`, and `/ingest/:jobId`. Express JSON parsing and basic input checks exist. | Express is explicitly disallowed in the final backend. Routes combine HTTP handling, orchestration, logging, and ingestion workflow. No auth, response schemas, request IDs, API versioning, readiness, or SSE. Reimplement routes in FastAPI with controller/service/repository boundaries. |
| Agent / LLM | `src/agent/graph.ts` routes between chat, compute placeholder, and factual retrieval; `src/agent/nodes/*` contains intent classification, direct response, answer generation, and LLM groundedness check. Generation context has simple character limits. | This is conditional procedural flow, not LangGraph, a planner, a multi-hop agent, a tool system, or durable trace. No streaming, claim-level verification, authorization-aware tools, robust citation validation, or explicit configurable execution budgets. Retrieved text is interpolated into prompts without a defined untrusted-data policy. |
| Repository ingestion | `src/ingestion/crawler.ts` uses Octokit to read GitHub tree/blob contents and open issues/comments. `src/ingestion/chunker.ts` provides Markdown section chunking and fixed sliding windows. | Only a fixed extension allow-list is handled; root-level files are filtered out by the crawler's tree predicate. No `.gitignore` processing, ZIP support, file-size/binary/secret filtering, AST parsing, private-token encryption, repository ownership, commit-delta processing, or source permission model. The crawler retrieves issues only in `open` state. |
| Queue / worker | `src/ingestion/producer.ts`, `src/lib/rabbitmq.ts`, and `src/worker.ts` provide a durable `ingestion` queue, persistent individual chunk messages, one-message prefetch, embedding, and DB writes. A separate TypeScript worker entry point exists. | No configured retry queue, bounded exponential retry/redelivery policy, or dead-letter queue. Worker failures are acknowledged and jobs marked failed; this prevents poison-message loops but drops retryable jobs. Queue publication does not use publisher confirms. API also starts a worker in its own process. Jobs live only in an in-memory Map (`src/ingestion/jobs.ts`), not durable storage; no cancellation or robust progress protocol. Rebuild as Python worker and durable job lifecycle. |
| Persistence / schema | `prisma/schema.prisma` defines a minimal `Chunk`; `prisma/setup.sql` enables pgvector and creates `chunks`, generated `tsvector`, GIN, source/path, repo URL, and HNSW indexes. `src/lib/prisma.ts` provides a cached client. | No Alembic/SQLAlchemy, versioned migrations, repository/user/document/edge/conversation/trace tables, tenant keys, or transactional lifecycle. SQL-only fields such as `repo_url` and index definitions are not fully represented in Prisma schema. Embeddings use fixed `vector(1024)` with no persisted model identity. HNSW/GIN exist but are not evaluated. |
| Retrieval | `src/retrieval/dense.ts`, `sparse.ts`, `rrf.ts`, and `hybrid.ts` implement vector cosine retrieval, English PostgreSQL full-text search, and RRF; repository URL can be used as an optional filter. | No owner/tenant enforcement or language/path filters. Keyword retrieval is plain `plainto_tsquery`, with no identifier-oriented strategy. There is no reranker, source/score provenance beyond a single score, ranking regression evaluation, or retrieval cache invalidation. `hybridRetrieve` embeds the same query twice (one result is unused) and couples both dense and sparse retrieval to one call. |
| Embedding / providers | `src/lib/geminiClient.ts` provides Gemini text generation. `src/lib/mistralClient.ts` provides Mistral embeddings, and `src/retrieval/embed.ts` caches query embeddings. A fixed-size check occurs in `src/worker.ts`. | No shared provider interfaces, Gemini embedding implementation, provider selection/fallback policy, batching/timeouts/standardized retries, model/dimension metadata, or comparison guard across vector spaces. A Mistral 429 silently switches to deterministic pseudo-embeddings; those are not semantically comparable to provider vectors and can contaminate the index. Cache identity does not include model/version. |
| Redis | `src/lib/redis.ts` supplies TTL cache helpers and optional cache-failure fallback. It is used for embeddings and generated answers. | No rate limiting or coordination. Redis errors are intentionally swallowed for cache reads/writes; this is acceptable only for explicitly optional cache operations. Keys use query/content hashes or base64 and lack model/repository versioning; answer cache invalidation and authorization scope are not established. |
| Frontend | `frontend/src/App.tsx` provides a simple repository URL form, ingestion progress polling, question submission, answer display, sources, and retrieved-chunk previews. CSS is in `frontend/src/styles.css`; one component test file exists. | Vite SPA, not Next.js App Router. No auth, repository list/dashboard, conversation state, streaming SSE, citation line navigation/code viewer, feedback, trace panel, API type generation, schema validation, design system, or theme support. Some client logging includes complete query/repository information and response payloads. |
| Evaluation | `src/eval/metrics.ts` has precision@k, recall@k, and MRR; unit tests exercise them. `src/eval/generateQA.ts` returns two static example strings. | No JSONL schema/dataset, fixture repository, CLI runner/configuration A, nDCG, answer/faithfulness/citation/refusal metrics, latency/token/cost capture, LLM-judge rubric, ablations, baseline file, or results report. Current metrics do not address no-reference/unanswerable handling. |
| Authentication / tenancy | None found. `/ingest` accepts a GitHub token in request data or uses a server environment token. Repository filtering is by supplied URL only. | No accounts, sessions/tokens, ownership checks, CSRF/CORS policy, private token encryption, per-user limits, audit/deletion policy, upload controls, or tenant-aware query predicates. This is a release blocker, not a feature that can safely be inferred from the current API. |
| Deployment / configuration | `docker-compose.yml` runs PostgreSQL/pgvector, Redis, and RabbitMQ with health checks and a persistent Postgres volume. Root package scripts cover TypeScript build/dev/test and Vite. | No API/client/worker services, Dockerfiles, readiness endpoints, dependency readiness for app services, environment template, secrets configuration, or graceful orchestration. Compose contains development credentials and publishes infrastructure ports. `docker compose up --build` cannot currently start the application. No CI config found. |
| Tests / quality | Vitest has unit, integration, and e2e test files; integration/e2e setup uses Testcontainers for PostgreSQL and RabbitMQ. Tests exist for chunking, prompt sizing, basic metrics, RRF, retrieval, ingestion, API, and agent behavior. Root TypeScript compiler has `strict: true`. | Frontend tests are configured separately and excluded by root Vitest; no frontend `tsconfig`, lint, format, Python tests, mypy/Ruff, migrations tests, CI, security tests, performance baselines, or evaluation gates. Testcontainers requires a working Docker runtime; no test command was executed in this read-only audit. |

## Reusable behavior and locations

- GitHub API integration and basic code/docs/issues fetching: `src/ingestion/crawler.ts`.
- Existing chunking behavior and tests as migration comparison material: `src/ingestion/chunker.ts`, `tests/unit/chunker.test.ts`.
- RabbitMQ message flow and worker lifecycle patterns: `src/ingestion/producer.ts`, `src/worker.ts`, `src/lib/rabbitmq.ts`, `tests/integration/ingestion.test.ts`.
- PostgreSQL pgvector/full-text SQL and retrieval tests: `src/retrieval/{dense,sparse,rrf,hybrid}.ts`, `prisma/setup.sql`, `tests/integration/retrieval.test.ts`.
- Gemini and Mistral API usage (subject to verified SDK docs and replacement provider contracts): `src/lib/geminiClient.ts`, `src/lib/mistralClient.ts`.
- Existing minimal agent prompt and groundedness behavior as evaluation/migration references: `src/agent/`.
- React interaction/status concepts and component tests: `frontend/src/App.tsx`, `frontend/src/App.test.tsx`.
- Existing Testcontainers integration setup and baseline fixtures: `tests/setup/`.

These are references for behavior and test cases, not a reason to retain a Node API or maintain parallel production business logic.

## Architectural conflicts and required migrations

1. **Backend replacement:** The only API, worker, providers, retrieval, agent, and evaluation code is TypeScript. Establish `apps/api` as Python 3.11 FastAPI with Pydantic v2, SQLAlchemy 2 async persistence, Alembic, LangGraph, provider interfaces, and Python workers. The final API must not route through Express/Node. Existing endpoints need documented compatibility/migration mapping during transition.
2. **Frontend replacement:** Move the Vite SPA into `apps/client` as Next.js App Router. Keep business logic and authoritative auth/API handling in FastAPI; the Next app should call FastAPI directly, not proxy requests through route handlers. Generate or derive typed client contracts from OpenAPI.
3. **Persistence migration:** Replace Prisma bootstrap/schema management with SQLAlchemy models and Alembic migrations. Preserve PostgreSQL, pgvector, full-text capability, existing content where needed, and verify model dimensions before conversion/re-embedding. Add tenant ownership and normalized repositories/documents/chunks/jobs/traces as justified by phase scope.
4. **Queue semantics:** Replace the TypeScript producer/worker with Python shared modules and worker processes. Introduce explicit retries, backoff, dead-lettering, idempotency, durable progress, and readiness; do not treat container startup as service readiness.
5. **Compatibility:** Existing frontend talks to `/query` and `/ingest`, and stores a selected URL in UI state. Preserve the essential ingest/query path behind compatible FastAPI endpoints or a controlled UI/API cutover, then migrate to repository IDs, auth, SSE, and richer UI in the later phases.
6. **Security:** Current URL-only filtering is not authorization. Tenant constraints must live in repository queries and tools. Establish cookie/token, CSRF, CORS, token encryption, secret filtering, logging, deletion, and prompt-injection policy before implementing affected endpoints.
7. **Evaluation-first sequencing:** Existing metric helpers cannot prove retrieval quality. Create a fixed evidence-labeled fixture dataset and a working A baseline before AST chunking, reranking, graph, or agent enhancements are treated as quality improvements.

## Security, reliability, testing, and performance gaps

- No identity, authorization, tenant isolation, ownership-based retrieval, or secure private repository credential lifecycle.
- Repository URL, query, file path, and error details are logged in places; `runAgent` logs full query values. Minimize/redact user inputs and avoid logging source content/tokens.
- Prompt contexts are assembled from repository content without strong separation/instruction policy. No prompt-injection tests or read-only capability boundary.
- Pseudo-random local embedding fallback after provider rate limiting can create semantically invalid vectors while appearing successful. Remove success-shaped fallback and isolate vector namespaces by provider/model/version/dimensions.
- In-memory job state is lost on API restart; worker errors acknowledge the message without a retry/DLQ strategy; no publisher confirms or durable job reconciliation.
- No AST parsing, `.gitignore`/secret exclusion, file limits, binary handling, upload defense, incremental indexing, or safe GitHub token encryption.
- Cache keys/retention/invalidation are not tied to repository version, model version, or auth scope. Cache correctness and cross-tenant safety need explicit design.
- No production readiness endpoints, structured request-scoped logging, tracing, rate limiting, CI, or deployment secret strategy. Development credentials are embedded in Compose and Testcontainers setup; replace Compose defaults with documented local-only placeholders/overrides and never publish real secrets.
- No performance or evaluation measurements. Existing integration/e2e tests depend on Docker/Testcontainers and external model APIs are mocked selectively; no complete suite was run for this audit.

## Requirement-by-requirement gap analysis

| Requirement area | Current evidence | Gap / audit status |
|---|---|---|
| Python 3.11 + FastAPI single backend | Express API in `src/index.ts`; Node worker | **Absent; blocking architecture migration.** |
| LangGraph and layered controllers/services/repositories/models/schemas/core | Procedural TS conditional flow; direct DB/retrieval helper calls | **Absent.** No Python layers or DI. |
| Pydantic v2, SQLAlchemy 2.x async, Alembic | Prisma only | **Absent.** |
| PostgreSQL, pgvector, FTS | Docker pgvector, vector/tsvector table and indexes | **Partial.** Useful persistence backend; no migrations or model identity/tenant schema. |
| Redis cache/rate limiting | TTL wrappers for embedding/answer cache | **Partial.** No throttling, safe ownership boundaries, complete invalidation. |
| RabbitMQ ingestion jobs | Chunk messages, single durable queue and worker | **Partial.** No bounded retry/DLQ/idempotency guarantees or durable job records. |
| Gemini primary, Mistral fallback and common provider contracts | Gemini generation, Mistral embeddings | **Partial and semantically unsafe fallback behavior.** No configurable common interfaces or true embedding fallback contract. |
| Tree-sitter AST ingestion TS/JS/Python | Fixed-size chunking for TS/JS/Python | **Absent.** |
| Next.js App Router, strict TS, Tailwind, accessible components | React/Vite SPA, plain CSS, no frontend tsconfig | **Absent; client migration required.** |
| Direct typed client to FastAPI and SSE | Vite proxy to Express; JSON fetch | **Absent.** |
| Secure authentication integration and documented cookie/token/CSRF/CORS/session policy | None | **Absent; design must precede auth implementation.** |
| Multi-source code/docs/issues/PR/commit history | GitHub files/docs and open issues/comments | **Partial.** No PRs, commit history, normalized documents, permission retention. |
| Sources: public/private GitHub, ZIP | GitHub URL and token input/server token | **Partial.** No ZIP, no authorization, token encryption, ignore/secret filtering. |
| Secret exclusion, safe source handling | No filters | **Absent.** |
| Chunk metadata incl. line ranges, hashes, commits, parser/chunker versions, embedding identity | file path/language/source and generic metadata | **Mostly absent.** |
| Dense + full text + RRF hybrid retrieval | Present in TS | **Partial implementation exists.** No rerank, rich filters, source scoring, model-safe vector selection, or reliable evaluation. |
| Symbol/dependency graph | None | **Absent.** |
| Agent memory/planning/routing/retrieval/grading/synthesis/verification and approved tools | Small intent and groundedness flow; compute tool is placeholder | **Mostly absent.** No bounded LangGraph, read-only authorized tools, trace persistence. |
| SSE event protocol and cancellation | JSON response only | **Absent.** |
| Accounts, required endpoints, ownership and deletion | No auth/repository/conversation resources | **Absent.** |
| Modern chat UI, citations, code viewer, feedback, trace, repository dashboard | Basic ingest/query form and source/chunk display | **Partial/mostly absent.** |
| Evaluation A-F, fixed 40-question fixture, metrics and reports | Three retrieval metrics and two static example strings | **Absent.** No valid baseline or reported scores. |
| Compose API/client/worker/Postgres/Redis/RabbitMQ, readiness and health | Infrastructure services only; DB/Redis/MQ health checks | **Partial.** Application services and app readiness/dependency wiring absent. |
| CI, Python/TypeScript quality gates, tests per phase | Vitest config and tests | **Partial.** No workflow or Python scope exists. |
| Operational requirements / security review / results | None | **Absent.** |

## Audit limits

- This review examined all repository-tracked source/config/test files and the repository inventory, but not `node_modules`, the ignored `.env`, or generated/binary content.
- No credentials were opened or copied. No packages were installed, migrations run, tests/builds executed, or application code modified.
- Findings describe checked-in code, not verified live service behavior. The local Compose stack was not started.
