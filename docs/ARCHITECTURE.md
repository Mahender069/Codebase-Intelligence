# Architecture

This document describes the **currently implemented** architecture of Codebase
Intelligence. It is not the target plan from [`PLAN.md`](./PLAN.md); where the two
differ, this document reflects the code.

All diagrams are Mermaid and render directly in GitHub, VS Code, and most
Markdown viewers.

## Complete end-to-end architecture

```mermaid
flowchart TB
    subgraph B["Browser"]
        UI["Next.js 14 App Router<br/>React 18 + Tailwind<br/>login / register / dashboard / repository workspace"]
        CLIENT["lib/api.ts<br/>typed fetch + SSE parser<br/>access token in memory"]
        UI --> CLIENT
    end

    subgraph A["FastAPI API :8000"]
        MW["Middleware<br/>request ID, CORS, metrics"]
        ROUTES["API v1 routes<br/>auth, workspace, chat, core/eval"]
        DEPS["Auth dependency<br/>JWT, active user, tenant membership"]
        SERVICES["Services<br/>auth, chat, ingestion, retrieval, history, evaluation"]
        AGENT["LangGraph agent<br/>memory-&gt;planner-&gt;tools-&gt;grader-&gt;synthesizer-&gt;verifier"]
        TOOLS["Read-only tools<br/>code search, history, symbol, call graph"]
        OBS["/health, /ready, /metrics"]
    end

    subgraph I["Ingestion modules"]
        SRC["Source adapters<br/>public GitHub ZIP, ZIP upload"]
        FILTER["Safety filters<br/>paths, size, binary, secrets, ignore rules"]
        CHUNK["Tree-sitter AST chunking<br/>symbols, calls, imports"]
        HIST["History connector<br/>issues, PRs, comments, commits, changed files"]
        EMB["Mistral embedding batches<br/>64 texts per request"]
    end

    subgraph W["Worker :8001"]
        MQ[("RabbitMQ<br/>ingestion.jobs, ingestion.retry, ingestion.dead")]
        WORKER["Ingestion consumer<br/>job lifecycle, retry/DLQ, readiness"]
    end

    subgraph D["Storage"]
        PG[("PostgreSQL 16 + pgvector<br/>tenants, users, memberships, refresh tokens<br/>repositories, ingestion jobs, chunks<br/>symbols, edges, history documents<br/>conversations, messages, traces, evidence, usage, feedback")]
        REDIS[("Redis 7<br/>auth rate limits, retrieval result cache")]
        STAGE[("Shared volume<br/>staged ZIP archives")]
    end

    subgraph X["External services"]
        GH["GitHub<br/>codeload ZIP + REST API"]
        MIS["Mistral API<br/>mistral-embed, 1024 dimensions"]
        GEM["Gemini API<br/>plan, grade, answer, verify"]
    end

    subgraph E["Evaluation and CI"]
        EVAL["eval harness<br/>fixtures, 40-question dataset, metrics, independent judge"]
        CI["GitHub Actions<br/>Ruff, mypy, pytest, ESLint, typecheck, build, Playwright"]
    end

    CLIENT -->|"REST + Bearer JWT"| MW
    CLIENT <-->|"SSE /api/v1/chat/stream"| ROUTES
    MW --> ROUTES
    ROUTES --> DEPS
    ROUTES --> SERVICES
    SERVICES --> AGENT
    AGENT --> TOOLS
    TOOLS --> SERVICES
    AGENT --> GEM
    TOOLS -->|"query embedding"| MIS
    SERVICES --> PG
    SERVICES --> REDIS
    SERVICES -->|"enqueue job"| MQ
    SERVICES --> STAGE
    MQ --> WORKER
    WORKER --> SRC
    WORKER --> HIST
    WORKER --> CHUNK
    WORKER --> EMB
    WORKER --> PG
    WORKER --> STAGE
    SRC --> GH
    HIST --> GH
    SRC --> FILTER
    FILTER --> CHUNK
    CHUNK --> EMB
    EMB --> MIS
    OBS --> PG
    OBS --> REDIS
    OBS --> MQ
    EVAL -->|"fixture and query routes"| ROUTES
    EVAL -->|"independent judge"| GEM
    CI --> EVAL
```

## 1. System / container architecture

```mermaid
flowchart LR
    subgraph Browser["Browser"]
        UI["Next.js 14 App Router<br/>React 18 + Tailwind<br/>Login / Register / Dashboard / Repository workspace"]
        APICLIENT["lib/api.ts<br/>typed fetch + SSE parser<br/>access token kept in memory"]
        UI --> APICLIENT
    end

    subgraph Compose["Docker Compose / local runtime"]
        API["FastAPI API :8000<br/>REST + SSE + metrics"]
        WORKER["FastAPI worker :8001<br/>RabbitMQ consumer"]
        PG[("PostgreSQL 16<br/>pgvector + full-text search")]
        REDIS[("Redis 7<br/>auth rate limits + result cache")]
        MQ[("RabbitMQ 3<br/>ingestion jobs / retry / DLQ")]
    end

    subgraph External["External services"]
        GITHUB["GitHub<br/>codeload ZIP + REST history"]
        MISTRAL["Mistral API<br/>mistral-embed, 1024 dimensions"]
        GEMINI["Gemini API<br/>plan / grade / answer / verify"]
    end

    APICLIENT -->|"HTTPS REST + Bearer JWT"| API
    APICLIENT <-->|"SSE /api/v1/chat/stream"| API

    API --> PG
    API --> REDIS
    API -->|"publish ingestion job"| MQ
    MQ --> WORKER

    WORKER --> PG
    WORKER -->|"download repository + history"| GITHUB
    WORKER -->|"embed chunks"| MISTRAL

    API -->|"embed query"| MISTRAL
    API -->|"agent reasoning + answer"| GEMINI
```

### Runtime ports

| Service | Port |
|---|---:|
| Next.js client | `3000` |
| FastAPI API | `8000` |
| Worker health/API | `8001` |
| PostgreSQL | `55432` host to `5432` container |
| Redis | `6380` host to `6379` container |
| RabbitMQ AMQP | `5673` host to `5672` container |
| RabbitMQ management UI | `15673` |

## 2. Backend layering

```mermaid
flowchart TB
    subgraph App["apps/api/app"]
        MAIN["main.py<br/>CORS, request ID, metrics, lifespan"]
        ROUTES["api/v1<br/>auth, workspace, chat, core/eval"]
        DEPS["api/dependencies.py<br/>Bearer JWT, active user, tenant membership"]
        SERVICES["services<br/>auth, chat, ingestion, retrieval, history, evaluation"]
        AGENT["agent<br/>LangGraph workflow + typed tools"]
        RETRIEVAL["retrieval + repositories<br/>dense/sparse SQL, RRF, cache"]
        INGESTION["ingestion<br/>GitHub/ZIP adapters, Tree-sitter, graph, history"]
        PROVIDERS["providers<br/>Gemini, Mistral"]
        MODELS["models + migrations<br/>SQLAlchemy, Alembic"]
        CORE["core<br/>config, logging, metrics, readiness, rate limit"]
        WORKERS["workers<br/>RabbitMQ topology + consumer"]
    end

    MAIN --> ROUTES
    ROUTES --> DEPS
    ROUTES --> SERVICES
    SERVICES --> AGENT
    SERVICES --> RETRIEVAL
    SERVICES --> INGESTION
    AGENT --> RETRIEVAL
    AGENT --> PROVIDERS
    INGESTION --> PROVIDERS
    RETRIEVAL --> MODELS
    SERVICES --> MODELS
    WORKERS --> INGESTION
```

### Key module responsibilities

| Path | Responsibility |
|---|---|
| `apps/api/app/main.py` | FastAPI app, lifespan, CORS, request IDs, metrics, health/ready |
| `apps/api/app/api/v1/auth.py` | Register/login/refresh/logout/me, CSRF, auth rate limits |
| `apps/api/app/api/v1/workspace.py` | Tenant-scoped repositories, ingestion status, source viewer, conversations, feedback |
| `apps/api/app/api/v1/chat.py` | Authenticated SSE chat endpoint |
| `apps/api/app/agent/graph.py` | LangGraph state machine: memory, planner, tools, grader, synthesizer, verifier |
| `apps/api/app/agent/tools.py` | Read-only code search, history search, symbol lookup, caller/callee, graph expansion |
| `apps/api/app/services/retrieval.py` | Hybrid retrieval, RRF, reranker interface, Redis result-cache support |
| `apps/api/app/ingestion/pipeline.py` | ZIP safety, secret filtering, Tree-sitter AST chunking, graph extraction |
| `apps/api/app/ingestion/history.py` | Public GitHub issues/PRs/comments/commits/changed-file ingestion |
| `apps/api/app/workers/queue.py` | Durable RabbitMQ queues, retries, dead-letter routing |
| `apps/api/app/workers/worker.py` | Worker process and readiness endpoint |
| `apps/api/app/providers/mistral.py` | Embedding provider, batching, retries |
| `apps/api/app/providers/gemini.py` | JSON/stream generation provider |
| `apps/api/app/models/` | SQLAlchemy models for tenants, repositories, chunks, graph, conversations, traces |
| `apps/api/migrations/versions/` | Alembic history through `20261030_auth` |

## 3. Repository ingestion flow

```mermaid
sequenceDiagram
    actor U as User
    participant C as Next.js client
    participant A as FastAPI API
    participant DB as PostgreSQL
    participant Q as RabbitMQ
    participant W as Worker
    participant G as GitHub
    participant M as Mistral

    U->>C: Add public GitHub repo or ZIP
    C->>A: POST /api/v1/repositories or /repositories/archive
    A->>A: Verify JWT, tenant membership, URL/archive safety
    A->>DB: Create/reuse repository + queued ingestion job
    A->>Q: Publish to ingestion.jobs
    A-->>C: 202 repository_id + job_id

    Q->>W: Consume job
    W->>DB: Mark job running, load known file hashes
    W->>G: Download ZIP, optionally fetch public history
    W->>W: Path/binary/size/secret filters
    W->>W: Tree-sitter AST chunks + symbol/call/import edges
    W->>M: Embed chunks in batches of 64
    M-->>W: Vectors + token usage
    W->>DB: Persist chunks, embeddings, graph, history in one commit
    W->>Q: ACK, retry, or dead-letter
    C->>A: Poll GET /api/v1/repositories/{id}/ingestion/{job}
    A->>DB: Read job status/counts
    A-->>C: Status, counts, error code
```

Worker reliability:

- Queues: `ingestion.jobs`, `ingestion.retry`, `ingestion.dead`
- Retry delays: approximately 1s, 2s, 4s
- Max retries: 3, then dead-letter
- Persistent messages, prefetch `1`
- Staged ZIP removed on success or terminal failure

## 4. Chat / agentic RAG flow

```mermaid
sequenceDiagram
    actor U as User
    participant C as Next.js client
    participant A as FastAPI API
    participant DB as PostgreSQL
    participant L as LangGraph
    participant T as Agent tools
    participant M as Mistral
    participant G as Gemini

    U->>C: Ask a repository question
    C->>A: POST /api/v1/chat/stream + Bearer JWT
    A->>A: Validate JWT, user status, tenant membership
    A->>DB: Create/load conversation, persist question, start trace, load memory
    A-->>C: SSE event: meta

    A->>L: stream_agent(question, memory)
    loop Bounded loop: max 4 tool steps
        L->>G: Plan next read-only tool call
        L->>T: Execute tool
        T->>M: Embed query for code search
        T->>DB: Hybrid retrieval / history search / symbol / graph
        T-->>L: Evidence items
        L->>G: Grade evidence sufficiency
    end

    L->>G: Synthesize grounded answer with citation IDs
    L->>G: Verify claims and citation validity
    alt Invalid citations
        L->>G: One repair attempt
    end
    L-->>A: Final state, or explicit insufficient answer
    A->>DB: Persist answer, trace, evidence hashes, usage
    A-->>C: SSE progress / answer / complete
    C->>A: GET repository source range for clicked citation
```

Agent bounds:

- `MAX_TOOL_STEPS = 4`
- `MAX_EVIDENCE_ITEMS = 20`
- One citation repair attempt
- Max 8 evidence items per tool call
- Max 8,000 characters per evidence item
- No repository code execution
- Citation IDs must exist in tool evidence or the answer is rejected/repaired

Tools available:

- `code_search` - hybrid retrieval; falls back to sparse if Mistral fails
- `history_search` - issues/PRs/comments/commits
- `find_symbol`
- `get_callers`
- `get_callees`
- `expand_graph`

## 5. RAG pipeline and self-correction loops

The project implements a full retrieval-augmented generation pipeline with two
levels of self-correction: evidence sufficiency repair and answer/citation repair.

### RAG stages

1. **Ingestion**: repository files are filtered, chunked with Tree-sitter, and
   embedded with Mistral into PostgreSQL/pgvector.
2. **Query analysis**: the LangGraph planner chooses a read-only tool call based
   on the question, conversation memory, collected evidence, and prior tool calls.
3. **Retrieval**: `search_code` embeds the query with Mistral and runs hybrid
   sparse + dense retrieval with reciprocal-rank fusion. If embedding fails, it
   falls back to sparse retrieval. Other tools search history or the symbol graph.
4. **Evidence packaging**: results become bounded `AgentEvidence` records with
   stable IDs, source paths, line ranges, and optional source URLs.
5. **Grounded generation**: Gemini synthesizes an answer using only supplied
   evidence and returns citation IDs.
6. **Verification**: Gemini checks every claim against the evidence, and the
   graph deterministically requires every citation ID to exist in collected
   evidence.
7. **Persistence**: the answer, trace, evidence hashes, and token/cost usage are
   stored in PostgreSQL; the answer and citations stream to the client over SSE.

### Self-correction loops

```mermaid
flowchart TD
    Q["Question"] --> P["Planner<br/>choose at most one read-only tool"]
    P -->|"tool call"| T["Tool executor<br/>retrieval / history / symbol / graph"]
    T --> G["Grader<br/>is evidence sufficient?"]
    P -->|"no call"| G
    G -->|"sufficient"| S["Synthesizer<br/>answer only from evidence"]
    G -->|"insufficient and budget remains"| P
    G -->|"no budget or planner finished"| I["Explicit insufficient answer"]
    S --> V["Verifier<br/>claims + citation IDs valid?"]
    V -->|"valid"| D["Persist and stream answer"]
    V -->|"invalid and repair available"| S
    V -->|"invalid and no repairs left"| I
```

- **Evidence sufficiency loop**: planner, tool execution, and grader repeat until
  evidence is sufficient or the budget is exhausted. Budget: 4 tool steps and 20
  evidence items. Repeated identical tool calls are discouraged through tool
  history.
- **Answer repair loop**: the verifier can reject an answer and send repair
  feedback back to the synthesizer. Budget: one repair attempt.
- **Deterministic citation check**: even if the model verifier approves, the
  graph rejects any answer whose citation IDs are missing from collected evidence.
- **Explicit refusal**: if the budget is exhausted, the graph returns
  "I don't have enough evidence in this repository to answer that." instead of
  guessing.
- **Structured-output retry**: invalid Gemini JSON is retried once with a stricter
  prompt (`STRUCTURED_OUTPUT_ATTEMPTS = 2`) before the request fails.
- **Provider fallback**: Mistral query-embedding failure downgrades code search to
  sparse retrieval rather than failing the chat request.

## 6. Data model overview

```mermaid
erDiagram
    TENANTS ||--o{ TENANT_MEMBERSHIPS : has
    USERS ||--o{ TENANT_MEMBERSHIPS : joins
    USERS ||--o{ REFRESH_TOKENS : owns

    TENANTS ||--o{ REPOSITORIES : owns
    REPOSITORIES ||--o{ INGESTION_JOBS : runs
    REPOSITORIES ||--o{ CHUNKS : contains
    REPOSITORIES ||--o{ GRAPH_SYMBOLS : defines
    REPOSITORIES ||--o{ GRAPH_EDGES : relates
    REPOSITORIES ||--o{ REPOSITORY_DOCUMENTS : history
    REPOSITORY_DOCUMENTS ||--o{ REPOSITORY_DOCUMENT_FILES : links

    REPOSITORIES ||--o{ CONVERSATIONS : scopes
    CONVERSATIONS ||--o{ CONVERSATION_MESSAGES : contains
    CONVERSATIONS ||--o{ AGENT_TRACES : traces
    AGENT_TRACES ||--o{ AGENT_EVIDENCE : stores
    AGENT_TRACES ||--|| AGENT_USAGE : usage
    CONVERSATION_MESSAGES ||--o{ CONVERSATION_FEEDBACK : receives
```

Primary storage:

- **PostgreSQL**: authoritative store
  - `chunks` with pgvector embeddings, full-text, trigram, and HNSW indexes
  - 768- and 1024-dimensional HNSW expression indexes
  - Other dimensions supported by exact vector scan
- **Redis**: ephemeral
  - auth rate limiting
  - versioned retrieval result cache
- **RabbitMQ**: asynchronous ingestion jobs
- **Named Docker volume**: shared ZIP staging between API and worker

## 7. Important project context

### Purpose

A multi-tenant, agentic RAG system for asking questions about software
repositories. It ingests public GitHub repositories or ZIP archives, indexes code
plus optional GitHub history, retrieves evidence using hybrid search and a
symbol/call graph, and streams grounded answers with citations.

### Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2 |
| Agent | LangGraph |
| Frontend | Next.js 14.2 App Router, React 18, TypeScript, Tailwind, Zod |
| Database | PostgreSQL 16 + pgvector |
| Queue | RabbitMQ 3 via `aio-pika` |
| Cache | Redis 7 |
| Embeddings | Mistral `mistral-embed`, 1024 dimensions |
| Generation | Gemini |
| Parsing | Tree-sitter for Python, JavaScript, TypeScript, JSX, TSX |
| Tests | pytest, Ruff, mypy, ESLint, `tsc`, Playwright, axe |

### Authentication and tenant security

- JWT access token: HS256, 15-minute default
- Refresh token: opaque, 30-day default, rotating, family-based reuse detection
- Refresh token stored only as a SHA-256 hash in PostgreSQL
- Refresh token in HttpOnly cookie; CSRF token required for refresh/logout
- Passwords: Argon2id
- Every protected request verifies:
  - user exists and is active
  - `auth_version` matches
  - tenant membership exists
- Production requires `JWT_SECRET_KEY` of at least 32 UTF-8 bytes
- `ALLOWED_ORIGINS` must be explicit; wildcard is rejected
- Tenant filtering is enforced in repository queries, not only route guards
- Legacy `default` tenant data remains unassigned to new accounts

### API surface

Authenticated workspace routes:

```text
POST   /api/v1/auth/register
POST   /api/v1/auth/login
GET    /api/v1/auth/csrf
POST   /api/v1/auth/refresh
POST   /api/v1/auth/logout
POST   /api/v1/auth/logout-all
GET    /api/v1/auth/me

GET    /api/v1/repositories
POST   /api/v1/repositories
POST   /api/v1/repositories/archive
POST   /api/v1/repositories/{id}/reindex
GET    /api/v1/repositories/{id}/ingestion/{job_id}
GET    /api/v1/repositories/{id}/source
DELETE /api/v1/repositories/{id}

GET    /api/v1/conversations
GET    /api/v1/conversations/{id}
DELETE /api/v1/conversations/{id}

POST   /api/v1/feedback
POST   /api/v1/chat/stream
POST   /api/v1/history/search
```

Development/evaluation-only routes:

```text
POST /api/v1/query
POST /api/v1/ingest
POST /api/v1/ingest/archive
GET  /api/v1/ingest/{job_id}
POST /api/v1/evaluation/index-fixture
```

These return `404` in production.

### Ingestion limits and filters

- Public GitHub repositories only; private repositories unsupported
- ZIP upload supported
- Max archive: 100 MB compressed and expanded
- Max archive entries: 10,000
- Max source file: 1 MB
- Ignored directories include `.git`, `node_modules`, `dist`, `build`, `.venv`, `__pycache__`
- Lock files, minified files, generated files, and binary files are skipped
- Heuristic secret detection skips suspicious files
- AST chunk limit: 120 lines with 20-line sliding-window fallback
- Graph extraction truncates very large ASTs
- History caps: 50 issues/PRs, 5 PR file/review-comment sets, 10 comment threads, 10 commits

### Evaluation status

- The Phase 1 40-question baseline is **blocked** by Gemini HTTP 429 during
  independent judging; no fabricated baseline exists
- Configurations A-F comparative retrieval quality is **not measured**
- No Recall@k, MRR, nDCG, cost, or quality improvement is claimed
- Live BlogApplication E2E reported:
  - ingestion: 20.58 s
  - chat: 75.38 s
  - 2 citations
  - `13,496` input / `405` output tokens
- These are single local measurements, not production benchmarks

### Validation status

- 107 backend tests
- Ruff lint and format pass
- mypy passes
- Client ESLint, typecheck, and production build pass
- 9 Playwright tests pass
- Compose config validates
- Alembic head: `20261030_auth`
- API, worker, and client images built
- The full Compose stack was not run as one final end-to-end validation
- `npm audit` still reports Next.js, PostCSS, and Zod advisories requiring
  breaking upgrades

### Known discrepancies

1. **Provider model defaults differ from README**
   - README says Gemini `gemini-3.1-flash-lite`
   - `core/config.py` and `docker-compose.yml` default to `gemini-3-flash-preview`
   - The actual model is environment-controlled through `GEMINI_GENERATION_MODEL`

2. **Target plan vs implemented provider roles**
   - `docs/PLAN.md` target diagram says "Gemini primary / Mistral fallback"
   - Actual implementation uses **Mistral exclusively for embeddings** and
     **Gemini exclusively for generation/judging**

3. **No `packages/shared` directory**
   - Client types are generated from `apps/client/openapi.json` using
     `npm run generate:api`
   - There is no separately maintained shared TypeScript package

4. **Redis retrieval cache is implemented but not injected into the chat tool path**
   - `retrieve_repository` supports a cache and reranker
   - `DatabaseAgentToolGateway` calls retrieval without passing cache/reranker
   - Redis is actively used for auth rate limiting and repository cache
     invalidation on delete

5. **Legacy data**
   - 152 legacy chunks/vectors remain under the unowned `default` tenant
   - They are intentionally not assigned to newly registered accounts

## 8. Main commands

```powershell
# Backend validation
cd apps/api
..\..\.venv\Scripts\python.exe -m ruff check app tests
..\..\.venv\Scripts\python.exe -m ruff format --check app tests
..\..\.venv\Scripts\python.exe -m mypy app
..\..\.venv\Scripts\python.exe -m pytest -q

# Client validation
cd apps/client
npm run lint
npm run typecheck
npm run build
npm run test:e2e

# Full stack
docker compose up --build

# Demo / live E2E
.\.venv\Scripts\python.exe infra\scripts\demo.py --api-url http://localhost:8000
.\.venv\Scripts\python.exe infra\scripts\run_live_e2e.py
```
