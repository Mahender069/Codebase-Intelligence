# Implementation Plan

**Status:** Phase 1 baseline remains blocked by Gemini HTTP 429 during independent judging; its gate was explicitly waived to proceed. Phases 2–9 are implemented and validated with the documented user waivers/limitations. Phase 7 implements JWT authentication, rotating refresh tokens, tenant-scoped APIs, feedback, and CORS/CSRF/rate-limit controls. Current providers are Mistral `mistral-embed` at 1,024 dimensions for retrieval embeddings and Gemini `gemini-3.1-flash-lite` for chat generation. `GeminiAgentRuntime` is wired when `GEMINI_API_KEY` is present, usage is persisted, and a live end-to-end chat against the public BlogApplication repository passed. Provider-dependent A-F comparative evaluation and embedding-cache validation remain unmeasured; no retrieval-quality or cost comparison is claimed. The user authorized completion of all remaining phases.

**Phase 1 update:** Fixture-backed Gemini embeddings, exact dense retrieval, grounded
answer generation, an independent LLM judge, and expanded tests are implemented. A
live provider smoke test successfully indexed the fixture and answered a query with
ranked chunks and a mapped citation. The full 40-question run stopped at the
independent judge after Gemini returned HTTP 429. Configuration A remains blocked;
no baseline values have been fabricated. See [`RESULTS.md`](./RESULTS.md).

**Phase 2 update:** Implemented Tree-sitter parsing and size-bounded AST chunking
for Python, JavaScript, TypeScript, JSX, and TSX; source/ZIP safety filters; public
GitHub URL validation and bounded archive fetching; repository/job/chunk models;
incremental chunk persistence; and a RabbitMQ retry/DLQ worker. The 55-test suite,
backend mypy, Compose configuration, clean-install and existing-database Alembic
migrations, and Ruff lint/format checks for Phase 2 code pass.

The existing Docker PostgreSQL database had a legacy `chunks` table and 152 rows
without an Alembic revision. The baseline migration now adopts that schema without
recreating or dropping the table, normalizes its UUID IDs and enum source type for
the new model, and retains existing embedding and full-text columns. The live
migration reached `20261029_ingestion`; all 152 rows, vectors, and full-text
values remained. A live persistence test verified insert, unchanged-file
preservation, changed-file replacement, deleted-file cleanup, and test-data
cleanup against that database. A live end-to-end Docker check also completed ZIP
upload, RabbitMQ publish/consume, PostgreSQL chunk persistence, job completion, and
staged-file cleanup; test data was removed and the 152 existing chunks remained.
Live RabbitMQ testing verified persistent publish, actual delayed retry redelivery,
failure-state callbacks, and dead-letter routing; it also found and fixed the retry
handler's incorrect channel access.

The user-provided
[`Mahender069/BlogApplication`](https://github.com/Mahender069/BlogApplication)
was measured through the public GitHub archive adapter: 4,741 eligible source
lines across 110 files, 127 chunks, 22 skipped non-source/generated files, 2.177
seconds to fetch and 0.115 seconds to index on the uncontrolled local host. The
archive was 252,659 bytes; no source files were saved. This repository is below
the 50k-line target. The user explicitly waived that size target for now and
selected this repository for Phase 2 live pipeline validation. The live public
GitHub run completed with 110 files indexed, 22 skipped, and 127 chunks
persisted; the temporary repository data was then removed and the legacy
152-chunk count was restored.

**Phase 3 update:** Added tenant/repository-scoped PostgreSQL dense and full-text
retrieval, identifier matching, dimension/model filtering, reciprocal-rank fusion,
stable ranking, a reranker interface and deterministic token-overlap reranker.
Result caching is versioned by repository revision/index time and scoped by
tenant, repository, query, filters, and embedding inputs; a Redis adapter is
available for service injection. The Docker PostgreSQL migration preserves legacy
vectors while enabling dimension-agnostic storage, FTS/trigram indexes, and
dimension-specific HNSW expression indexes for 768- and 1024-dimensional vectors.
Live checks exercised sparse search, both dense dimensions, hybrid filtering and
ranking, and a real Redis cache hit. The complete backend suite, Ruff, mypy, and
offline migration generation pass. The C/D retrieval evaluation and provider-backed
embedding-cache behavior are deferred and remain unmeasured; Gemini has since
been selected for chat. See [`RESULTS.md`](./RESULTS.md). No Recall@k, MRR,
nDCG, latency, or cost improvement is claimed. Phase 4's versioned AST graph
storage and bounded caller/callee services are also implemented and validated;
graph impact-quality comparison remains deferred because the D baseline was not
measured.

The follow-up candidate
[`microsoft/vscode`](https://github.com/microsoft/vscode) contains an estimated
4,771,565 eligible lines across 14,222 source files before secret filtering, but
its archive has 25,850 entries and expands to 324,244,907 bytes. The production
pipeline correctly rejects it at the 10,000-entry limit (and it would also exceed
the 100 MB expanded-size limit); it was not indexed. If the 50k-line target is
reinstated later, a representative benchmark must use a repository/subtree within
the current safety bounds or an explicitly approved limit change.

A synthetic workload of 50,000 generated TypeScript function lines across 10 files
indexed 10 files into 420 chunks in 2.5 seconds (about 20,001 lines/second), with
no skipped files. This was run on an uncontrolled local development host; memory
was not measured, and the synthetic workload does not satisfy the
representative-repository criterion if it is reinstated. A native Tree-sitter
source-position issue found during the stress run was fixed and covered by a
1,000-declaration regression test. Embedding providers and private GitHub
credentials remain deferred. The user explicitly waived both the 50k-line target
and Configuration B for this phase. No provider results are claimed; Phase 3
awaits explicit approval to continue.
Ruff lint passes for the backend; the pre-existing formatting discrepancy in
`apps/api/app/core/logging.py` remains outside the Phase 2 change scope.

**Migration cleanup:** The legacy `src/`, `frontend/`, `tests/`, and `prisma/` trees and
root Node manifests have been removed at the user's explicit request. The legacy root
`node_modules/` tree and generated validation caches were also removed. The local `.env`
was retained and not read or altered.

## Target architecture

```mermaid
flowchart LR
    Browser[Next.js App Router client] -->|Typed HTTP / SSE| API[FastAPI application]
    API --> Controllers[Controllers]
    Controllers --> Services[Services / LangGraph]
    Services --> Repos[Repositories]
    Repos --> PG[(PostgreSQL + pgvector + FTS)]
    Services --> Redis[(Redis cache / limits)]
    Services --> Providers[Gemini primary / Mistral fallback]
    Services --> MQ[RabbitMQ]
    MQ --> Worker[Python ingestion worker]
    Worker --> Services
    Worker --> PG
    Eval[Evaluation harness] --> Services
```

FastAPI is the sole business API and agent/SSE entry point. The Next.js app is a client only. LangGraph runs within FastAPI; Python workers reuse backend modules and consume RabbitMQ jobs. PostgreSQL is authoritative and tenant-aware. Redis is ephemeral. Retrieval stays independently callable by services, tools, and evaluation. Provider contracts track model identity and dimension so incompatible embedding spaces cannot be compared.

## Proposed monorepo structure

```text
/
├── apps/
│   ├── api/
│   │   ├── app/{main.py,api/v1,controllers,services,repositories,models,schemas,core,db,providers,ingestion,retrieval,agent,workers}
│   │   ├── migrations/versions/
│   │   ├── tests/{unit,integration}/
│   │   ├── pyproject.toml
│   │   └── Dockerfile
│   └── client/
│       ├── src/{app,components,features,hooks,lib,types}/
│       ├── public/, tests/
│       ├── package.json
│       ├── tsconfig.json
│       └── Dockerfile
├── packages/shared/{src,package.json}
├── eval/{fixtures,datasets,results,metrics,run.py}
├── infra/{docker,scripts}
├── docs/{AUDIT.md,PLAN.md,DECISIONS.md,RESULTS.md,SECURITY.md}
├── docker-compose.yml, .env.example, .gitignore, CHANGELOG.md, Makefile, README.md
└── .github/workflows/ci.yml
```

The directories are introduced as their phase requires them. Avoid duplicating `apps/`, creating another backend package, or implementing business logic in Next.js.

## Phased plan

File lists below are expected change surfaces, not permission to start ahead of the current approval gate. Additional files may be added when justified and documented; unrelated files should not be rewritten.

### Phase 0 — Foundations and monorepo migration

**Expected changes**

- **New `apps/api/`:** Python package and `app/main.py`; FastAPI routers/controllers for compatible health, query, and ingestion paths; service/repository/model/schema/core/db/provider/worker structure; typed settings; structured request-ID logging; exception handling; health/readiness endpoints; `pyproject.toml`; Alembic configuration, initial migration, and scoped tests.
- **New `apps/client/`:** Next App Router shell migrated from `frontend/src/App.tsx`; reusable UI from existing CSS/components where practical; typed API access to FastAPI; `package.json`, strict `tsconfig.json`, Tailwind/design tokens, accessible component baseline, tests, and Dockerfile.
- **New `packages/shared/`:** only if generated OpenAPI client/types require a shared package; generated contracts, not separately hand-maintained backend schemas.
- **New `infra/docker/` and root `Dockerfile`s as appropriate:** Python API/worker and Next client images.
- **Update root `docker-compose.yml`:** client, API, worker, Postgres/pgvector, Redis, RabbitMQ; dependency health/readiness, named volumes, service-specific environment, non-secret defaults.
- **New root `.env.example`, `Makefile`, `.github/workflows/ci.yml`, `README.md`, `CHANGELOG.md`; update `.gitignore`.**
- **Update `docs/PLAN.md`; add `docs/DECISIONS.md` before implementation decisions that affect compatibility/security.**
- **Migration compatibility:** retain old TypeScript source/client only as a temporary reference or staged cutover mechanism; remove Node API and gateway from the final runtime. No parallel Node business backend.

**Migration / compatibility / rollback**

- Baseline current endpoint payloads and available UI behaviors from the audit. Implement FastAPI equivalents and keep the client working through a deliberately scoped API contract while migrating.
- Preserve PostgreSQL and existing chunk data where practical; create an Alembic baseline/migration strategy after schema inspection, with backup/export and rollback instructions. Do not run destructive migrations without validating upgrade/downgrade on disposable/test DBs.
- Move the frontend only after FastAPI can serve the required contract. Ensure the final Compose topology has no Node API process.
- Select and document cookie/session, CSRF, CORS, and local development-origin policy before auth-related implementation. Do not assume the existing API supports authentication.

**Acceptance checks**

- `docker compose up --build` builds and starts all six required services; health/readiness distinguish live from ready and dependencies are checked.
- Alembic upgrade works on a clean Postgres+pgvector database; persistence tests verify the resulting schema.
- Next client can communicate directly with FastAPI; no Express/Node API gateway exists in deployment.
- Existing essential ingest/query functionality is retained or the migration path is explicit.
- API and worker shutdown cleanly; JSON logs redact sensitive values.
- Ruff, mypy for configured application scope, Python tests, TypeScript strict checks, frontend lint/tests, Compose checks, and CI pass.
- No secrets are committed; `.env.example` contains placeholders only.

### Phase 1 — Evaluation harness first

**Expected changes**

- **New `eval/fixtures/`:** small, owned fixture codebase with enough cross-file relationships to support evidence-grounded questions.
- **New `eval/datasets/`:** 40-question JSONL dataset plus schema validation; actual distribution includes at least 10 unanswerable and a meaningful multi-hop subset; question text must not contain answer evidence paths.
- **New `eval/metrics/`:** deterministic retrieval metrics (Recall@k, MRR, nDCG), citation/refusal accounting, and explicit sample/denominator handling.
- **New `eval/run.py` and config files:** root-runnable `python -m eval.run --config A --out results/`; A uses dense retrieval and size chunks only. Runner adapters reserve configurations B-F without coupling evaluator to LangGraph.
- **New `eval/results/baseline.json` and a Markdown table** only if configuration A actually completes; no synthetic baseline.
- **New `apps/api` fixture-only evaluation adapter and tests** for Gemini embeddings,
  exact cosine retrieval, grounded generation, and citation validation.
- **New `eval/judge.py`** for an independent LLM correctness and claim-support judge.
- **Phase 2 work in `apps/api/app/ingestion/`, `models/`, `repositories/`, `workers/`,
  `services/`, and `migrations/`:** safe source processing, AST chunk metadata,
  persistent job/chunk lifecycle, and bounded RabbitMQ delivery.
- **New `docs/SECURITY.md`** documenting ingestion controls and deferred risks.
- **Update `docs/RESULTS.md`, `README.md`, `CHANGELOG.md`, `docs/PLAN.md`; add dataset/runner tests under `eval/tests` or `apps/api/tests`.**

**Migration / compatibility / rollback**

- Keep evaluation dependencies separate from runtime where possible. Pin judge settings/rubric, seed, dataset version, and provider/model identity in each run output.
- Do not tune the dataset or score logic to achieve target scores. Preserve prior dataset versions if a correction is necessary and report the change.
- If A cannot run against a real fixture index, document the blocker and do not write baseline-shaped success data.

**Acceptance checks**

- Dataset records validate; distribution and evidence annotations are documented.
- The fixture and exact run command are documented.
- Configuration A runs end to end using actual Gemini fixture embeddings and stores real output in `eval/results/baseline.json`.
- Recall@k, MRR, nDCG, faithfulness claim-level inputs, citation accuracy, answer correctness rubric/judge settings, refusal accuracy, end-to-end/first-token latency, token usage, and estimated costs are explicitly measured or explicitly marked unavailable with denominators.
- Deterministic metric and integration tests pass; Markdown results table is generated from actual results.

### Phase 2 — Ingestion and AST-aware indexing

**Expected changes**

- **`apps/api/app/ingestion/`:** source adapters for public/private GitHub and ZIP; ignore/size/binary/lockfile/generated-file filters; secret detection; Tree-sitter parsing and AST chunking for TS/JS/Python with sliding-window fallback; contextual-line feature flag; file/commit/parser/chunker/provider metadata.
- **`apps/api/app/providers/`:** typed embedding interface and Gemini/Mistral implementations; batching, bounded retries/timeouts/rate-limit handling, safe provider selection, explicit model/dimension metadata; encrypted private-token service using approved key management.
- **`apps/api/app/models/`, `repositories/`, Alembic migrations:** repositories, ingestion jobs, chunks and embedding metadata; FTS/pgvector indexes and isolation keys.
- **`apps/api/app/workers/`:** Python RabbitMQ consumers, retry/backoff/DLQ configuration, idempotency, hash skip, safe cancellation, progress and incremental commit support.
- **`infra/docker/`, Compose service configuration, `.env.example`, `apps/api/tests/`** for worker and filtering tests; update API/client ingestion progress as needed.
- **`CHANGELOG.md`, `README.md`, `docs/SECURITY.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Schema migration keeps existing chunk records readable until a staged backfill/re-embedding is validated; never compare vectors from different model spaces.
- Keep old chunking metadata recognizable during transition, then backfill or reindex explicitly. Reindex before enabling new retrieval by default.
- Private token encryption key is configuration/secret-manager supplied; define rotation and recovery before accepting private tokens. Do not execute source code.

**Acceptance checks**

- Index the fixture and one representative 50k-line repository; publish measured timings/environment, counts, failures, and limits. A synthetic workload is useful regression evidence but does not meet this criterion.
- Change a file and verify only that file is reprocessed, apart from documented dependent metadata/graph work.
- Secret-exclusion, ignore rules, idempotency, retry/DLQ, and migration tests pass.
- Run configuration B against the same approved evaluation set; report actual results.

### Phase 3 — Hybrid retrieval and reranking

**Expected changes**

- **`apps/api/app/retrieval/`:** explicit dense, PostgreSQL full-text/identifier retrieval, filters, RRF, stable ordering, source type/score, reranking interface and selected implementation.
- **`apps/api/app/repositories/`:** explicit, tenant-scoped and testable vector/FTS SQL.
- **`apps/api/app/services/`:** retrieval orchestration independent of LangGraph; safe Redis embedding/result caching and invalidation on content changes.
- **`apps/api/tests/`, evaluation adapters/configs for C/D, `docs/RESULTS.md`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Preserve standalone dense retrieval as config A. Gate new hybrid/rerank paths through evaluation/configuration until evidence demonstrates acceptable quality and latency.
- Cache keys include query/model/repository/auth scope as applicable; invalidate affected content deterministically.

**Acceptance checks**

- Run C and D on the same dataset and environment as A; report Recall@k, MRR, nDCG, latency, cost, sample counts, and whether Recall@10 improves.
- Add regression thresholds only from observed and approved results.
- Tenant, filter, stable ranking, cache invalidation and reranker failure tests pass; trade-offs documented.
- C/D comparative quality and embedding-cache measurements remain deferred and unmeasured; they are not acceptance evidence and must be run before comparative claims.

### Phase 4 — Symbol and dependency graph

**Expected changes**

- **`apps/api/app/ingestion/` or dedicated graph extraction module:** parser-driven definitions/imports/calls and source-line metadata.
- **`apps/api/app/models/`, repositories, Alembic:** tenant/repository-scoped `edges` and appropriate indexes.
- **`apps/api/app/services/graph_service.py` and retrieval expansion:** `find_symbol`, `get_callers`, `get_callees`, and bounded graph expansion.
- **`apps/api/tests/`, config E adapter, `docs/RESULTS.md`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Graph is derived data, versioned and rebuildable from source; chunk retrieval remains available if graph extraction is unavailable.
- State supported resolution explicitly; do not imply completeness for dynamic imports, aliases, reflection, or unsupported languages.

**Acceptance checks**

- Graph extraction, cross-file imports/symbols, and source-line trace tests pass.
- Impact questions retrieve relevant callers/dependents; config E is measured against D on the same dataset.
- Document precision/coverage limitations and graph rebuild/rollback path.
- Provider-dependent D/E comparative metrics remain deferred and unmeasured; no graph quality improvement is claimed.

### Phase 5 — Multi-source knowledge ingestion — implemented; integrations deferred

**Expected changes**

- **`apps/api/app/ingestion/`:** issues, pull requests/comments, commits, changed-file relationships, incremental source updates and deletion handling.
- **`apps/api/app/models/`, schemas, repositories, migrations:** normalized tenant-aware documents, source IDs/URLs/times/authorship/access permissions and file links.
- **`apps/api/app/services/history.py` and repositories:** development-only tenant-scoped `search_history` with full-text ranking, citations, and changed-file links.
- **`apps/api/tests/`, `docs/SECURITY.md`, `README.md`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Reuse the established chunk/document pipeline and preserve source identity/access rules. Inaccessible/deleted sources must stop being retrievable; source refresh must be idempotent.
- Keep history retrieval optional when data is absent or not authorized.
- Private-source access remains unsupported until Phase 7 authentication/authorization. Public history is opt-in and bounded (50 issues/PRs, five PR file/review-comment sets, ten issue-comment threads, and ten commits per sync); incomplete snapshots do not prune their source types.

**Acceptance checks**

- Mocked connector tests cover issue/PR/comments/commits/files, malformed/404 responses, caps, secret filtering, and unsafe paths. Persistence tests cover idempotent updates and pruning only complete snapshots.
- Live Docker PostgreSQL migration, FTS history search, citations/file links, and cleanup pass without changing legacy chunks/vectors. Confirmed unavailable repositories have stored code, graph, and history content removed; production routes remain disabled until Phase 7 authorization.
- The history search endpoint returns source URLs and changed-file citations. Agent-driven "why changed?" synthesis is deferred to Phase 6; provider-dependent quality metrics remain unmeasured.

### Phase 6 — LangGraph agent — orchestration implemented; provider deferred

**Expected changes**

- **`apps/api/app/agent/`:** typed state, graph nodes for memory/router/planner/retriever/grader/synthesizer/verifier, prompts, routing, approved read-only tools, bounded repair.
- **`apps/api/app/services/`:** tool capabilities invoke retrieval/history/graph services; no SQL or business policy embedded in nodes.
- **`apps/api/app/api/v1/chat.py` and schemas:** FastAPI SSE event protocol with IDs/order/cancellation.
- **`apps/api/app/models/`, migrations, repositories:** retention-aware conversation/message/trace/evidence/usage persistence.
- **`apps/api/tests/`:** unit, security, SSE ordering/disconnect, failure, bounded-loop, trace persistence, prompt-injection cases.
- **`eval` config F and `docs/RESULTS.md`, `docs/SECURITY.md`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Preserve single-shot retrieval/answer as a fallback and evaluation comparator. Feature-gate the agent path and ensure it returns explicit insufficient evidence.
- Treat retrieved content as data, enforce ownership at every tool/repository boundary, never execute repository code, and cap steps/tools/tokens/retries/time.
- Trace persistence follows an explicit retention/privacy policy; cancellation on disconnect must stop model/tool work where possible.
- The runtime remains a provider-neutral protocol; the selected `GeminiAgentRuntime` is created in the API lifespan when `GEMINI_API_KEY` is present. `/chat/stream` returns 503 only when that runtime is absent.
- Conversations expire after 30 days and are physically cleaned when a new chat begins; evidence persistence stores citation metadata and excerpt hashes, not retrieved excerpt text. Gemini usage now records provider/model/input/output tokens and cost when price rates are configured.

**Acceptance checks**

- Tool selection, multi-hop planning, unanswerable/refusal, loop limits, citation integrity, failure and injection tests pass.
- SSE order and disconnect/cancellation behavior pass tests; full trace has tool/evidence/verifier/usage data.
- Workflow, bounded-loop, citation repair, cancellation, SSE ordering, retention, and trace persistence tests pass. Live Gemini generation passes a separate end-to-end check; F dataset comparative metrics remain unmeasured.

### Phase 7 — API, accounts, and security

**Implementation update:** JWT access tokens (15-minute default) and rotating
opaque refresh tokens (30-day default) are implemented. Refresh-token hashes,
families, reuse revocation, Argon2id password storage, user/tenant/membership
models, tenant-scoped repository and chat/history APIs, conversation lifecycle,
feedback, allow-listed credentialed CORS, CSRF/origin checks, and Redis-backed
auth rate limits are wired. Existing `default`-tenant data is preserved under a
legacy tenant and is not assigned to a new account. The `20261030_auth`
migration was applied to the live Docker database after a backup, preserving all
152 legacy chunks and vectors; the database head is `20261030_auth`. Auth,
tenant-isolation, and complete backend regression validation passed. A live
registration foreign-key ordering defect was found and fixed, with a
foreign-key-enforcing regression test. See
[`SECURITY.md`](./SECURITY.md) for key/cookie policy and limitations.

**Expected changes**

- **`apps/api/app/api/v1/`, controllers/services/schemas/repositories/models:** auth register/login, repos CRUD/reindex, conversations, feedback, chat SSE endpoint and OpenAPI contracts.
- **`apps/api/app/core/`:** selected password/session or JWT primitives, CSRF/CORS policy, rate limiting/usage counters, redaction, upload/input limits.
- **Alembic migrations and tenant-isolation/auth/deletion tests.**
- **`apps/client` typed OpenAPI client, Zod forms, auth lifecycle and protected repository views.**
- **`docs/DECISIONS.md`, `docs/SECURITY.md`, `.env.example`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Choose and document JWT versus server-managed sessions, cookie flags, CSRF, CORS origins, token expiry/rotation, and key management before endpoint implementation. Local development uses a documented origin model; production secrets are external.
- Migrate anonymous legacy records only with an explicit ownership policy; otherwise keep them unavailable to authenticated tenants rather than assigning ownership implicitly.
- Deletion removes or schedules purge of chunks/vectors/edges/documents/caches/traces consistent with retention requirements, and is retryable/auditable.

**Acceptance checks**

- Authn/authz, tenant isolation, token storage/encryption, CSRF/CORS, rate limits, secret exclusion, input/upload limits, OpenAPI and complete deletion tests pass.
- Every repository query and approved tool enforces ownership; no authorization relies solely on route guards.

### Phase 8 — Modern Next.js UI

**Implementation update:** The authenticated Next.js workspace is implemented:
responsive repository/conversation/job navigation, repository onboarding,
dashboard and detail views, SSE chat with partial streams, citation chips, cited-
line source viewer, trace, feedback, themes, and loading/empty/error states.
Playwright covers auth, onboarding, polling, streaming, citations, feedback,
conversation resume, provider 503 behavior, axe checks, and mobile navigation;
all 9 tests pass against a production build. Repository onboarding was measured
at 10.61 s locally, within the under-three-minute target. The later Gemini
integration is documented below and in [`RESULTS.md`](./RESULTS.md).

**Expected changes**

- **`apps/client/src/app/`, `components/`, `features/`, `hooks/`, `lib/`, `types/`:** sidebar repository/conversation navigation, chat and SSE, citation chips, source viewer at cited lines, trace, feedback, dashboard/progress/errors, themes and responsive states.
- **`apps/client/tests/`:** Playwright flows for repository onboarding, query streaming and citation navigation; accessibility/responsive checks.
- **API-generated types/client, Tailwind design tokens and accessible component primitives.**
- **`README.md`, `CHANGELOG.md`, `docs/PLAN.md`.**

**Migration / compatibility / rollback**

- Keep the client a presentation layer and communicate directly with FastAPI. Move the old Vite UI only as needed to preserve validated behavior; do not carry forward untyped contracts or proxy routes.
- Release interactive features progressively; maintain useful partial-stream, timeout, empty, loading and error states.

**Acceptance checks**

- Playwright covers add repository, ask, stream response, and open citation; auth/tenant isolation respected.
- Accessibility and responsive checks are recorded.
- Measure the demo repository end-to-end under a stated environment; report whether the under-three-minute target is met.

### Phase 9 — Hardening and final deliverables

**Implementation update:** Added bounded ingestion-duration metrics, request IDs,
readiness checks, the demo runner at `infra/scripts/demo.py`, Compose health
checks, a non-root multi-stage client image, Makefile targets, and CI covering
Python checks/tests/eval tests, frontend checks/build/Playwright, and Compose
configuration. Final local checks passed: 107 backend tests, Ruff, mypy, client
ESLint/typecheck/build, 9 Playwright tests, Compose config validation, and
Alembic head `20261030_auth`. The API, worker, and client images built; API and
worker readiness passed against Docker PostgreSQL/Redis/RabbitMQ, and the client
served `/login` in a standalone container. The full Compose stack was not started,
so Compose-wide networking/dependency ordering is not claimed. Live Gemini chat
against the real BlogApplication repository passed; A-F comparative quality
remains unmeasured. The Next.js/PostCSS/Zod advisories reported by `npm audit`
remain an open dependency-hardening blocker pending breaking major upgrades.

**Expected changes**

- **`eval/` and `docs/RESULTS.md`:** final A-F comparative report, worst-question failure analysis, judge limitations, dataset version and reproducible commands.
- **`apps/api/app/core/` and service instrumentation:** request/indexing latency, first-token, tokens/cost, tool/retrieval counts, provider fallback/errors, queue/DLQ, termination reasons, DB/cache indicators with sensitive data redacted.
- **`README.md`, `docs/DECISIONS.md`, `docs/SECURITY.md`, `docs/PLAN.md`, `CHANGELOG.md`; CI, Compose and security checks.**
- **Demo seed/procedure under `infra/scripts/` or documented commands.**

**Migration / compatibility / rollback**

- Pin and record evaluation settings and environment; do not change scoring/data silently. Keep prior output for comparable historical runs.
- Ensure operational instrumentation is bounded, redacted, privacy-aware, and removable/disableable if it affects latency.
- Document restore/backup, migration downgrade or forward-fix policy, secret rotation, and rollback of deployment images.

**Acceptance checks**

- Full configured tests, CI, Compose startup/readiness, Alembic, and security review pass; every unavailable check or configuration is an explicit blocker.
- A-F execute against the same approved dataset or blockers are documented honestly.
- Report each target with observed value, baseline/method, dataset/environment, achieved status, likely reason for misses, and next experiment.
- Complete reproducible docs and security checklist; no fabricated measurements.

## Cross-phase migration and safety policy

- Keep PostgreSQL as the persistent source of truth; take backups before schema/data changes. Validate migrations on clean and representative copied databases, and document reversible steps or forward recovery.
- Migrate API and client at an explicit cutover point; maintain a documented behavior map for `/health`, `/query`, `/ingest`, and job status before replacing them. Do not ship two active business backends.
- Migrate data in controlled stages: establish schemas, validate read compatibility, then backfill/reindex; preserve model identity and never compare vectors across dimensions/models.
- All service credentials are placeholders in `.env.example`, injected at runtime and redacted. Private GitHub tokens require documented encryption/key handling before use.
- Every phase adds focused tests and a short changelog entry. Run phase-appropriate lint/type/test/build and only claim checks actually run.
- Quality targets are measurement objectives, never acceptance shortcuts: preserve baseline data, report sample sizes and failure modes, and do not tune evaluation data to satisfy thresholds.

## Phase 0 approval boundary

The audit documents the current state and this proposed target plan. No implementation is authorized until the user reviews and explicitly approves by saying `continue`. After approval, implement Phase 0 only, then stop for its acceptance report and the next approval.
