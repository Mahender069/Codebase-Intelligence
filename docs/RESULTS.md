# Evaluation results

## Phase 1 baseline status

**Configuration A is blocked; no `baseline.json` or results table was written.**
The fixture-backed Gemini embedding and dense retrieval flow is implemented and
has been exercised against the live provider, but the complete 40-question run
could not finish because Gemini returned HTTP 429 for the independent judge
generation request. The runner stopped and did not report partial scores.

The API/provider smoke checks were separate from the evaluation dataset and are
not baseline measurements:

| Smoke check | Observed result |
|---|---|
| Fixture indexing | 7 chunks; `gemini-embedding-001`, 768 dimensions; 2,809.6 ms |
| Index embedding tokens / cost | Unavailable from provider usage metadata / unconfigured prices |
| Query | 7 ranked chunks; generated answer cited `app/retrieval.py:1-26` |
| First generated text | 4,763.5 ms |
| Query usage | Output 115 tokens; input and embedding-token counts unavailable |
| Query estimated cost | Unavailable; no price rates configured |
| Complete A evaluation | Blocked at independent judge with Gemini HTTP 429; no 40-case metrics |

These smoke values are not representative benchmark results. In particular, they
do not measure dataset recall, correctness, refusal accuracy, or latency across
the 40 questions.

| Configuration | Retrieval / chunking | Status | Results |
|---|---|---|---|
| A | Gemini dense + size-based chunks | **Blocked** | Live indexing and query smoke checks succeeded; full run stopped on judge HTTP 429 |
| B | Dense + AST-aware chunks | Not in Phase 1 scope | — |
| C | Hybrid retrieval | Not in Phase 1 scope | — |
| D | Hybrid + reranking | Not in Phase 1 scope | — |
| E | D + dependency graph | Not in Phase 1 scope | — |
| F | Full agentic pipeline | Not in Phase 1 scope | — |

## Phase 1 implementation

The evaluation route reads only the owned Python fixture. It embeds fixture
chunks using Gemini, keeps the vectors in process memory, embeds each question,
and ranks chunks using exact cosine similarity. Generation is a separate Gemini
streaming request; citations are resolved only against the five evidence chunks
sent to generation. The evaluator sends only the question and fixture repository
identifier to retrieval. A separate Gemini judge receives the reference answer
and answerability label only after query generation completes.

This is a Phase 1 baseline adapter, not production indexing: it does not persist
vectors in PostgreSQL/pgvector and is lost when the API process restarts. AST
chunking, hybrid retrieval, Mistral routing, LangGraph orchestration, and the
other later phases have not started.

## Validation and limitations

- Python 3.11.9; API and evaluation tests: 24 passed.
- Ruff formatting and lint checks passed.
- Mypy passed for the provider, fixture retrieval, API route, and evaluation scope.
- Live fixture indexing and a live query completed successfully.
- Full A was attempted; the judge request received Gemini HTTP 429. No partial
  run was treated as a baseline, and neither `eval/results/baseline.json` nor
  `eval/results/results.md` exists.
- Query embedding token counts and generation input-token counts were absent in
  the live smoke response. Cost remains unavailable because actual token usage
  and all applicable configured price rates are required.

The next step for Phase 1 is to rerun Configuration A after Gemini quota/rate
availability is restored. The runner will then record a baseline only if all
40 queries and independent judgments complete.

## Phase 2 ingestion measurement

The user-provided public repository
[`Mahender069/BlogApplication`](https://github.com/Mahender069/BlogApplication)
was fetched through the production public GitHub archive adapter and first
measured in memory with the Phase 2 ingestion pipeline. A separate live
end-to-end run enqueued the GitHub source, consumed it with the RabbitMQ worker,
and persisted chunks in the project's Docker PostgreSQL database. The test
repository/job/chunk records were deleted afterward; the original legacy chunk
count was verified unchanged.

| Measurement | Result |
|---|---:|
| Archive size | 252,659 bytes |
| Eligible source lines before secret filtering | 4,741 |
| Eligible source files | 110 |
| Files indexed | 110 |
| Files skipped | 22 (unsupported/generated/non-source) |
| Chunks produced | 127 |
| Archive fetch time | 2.177 s |
| Ingestion time | 0.115 s |
| Total fetch + ingestion | 2.292 s |
| Host | Local development environment; hardware/storage not controlled |

This repository is below the planned 50k-line target, which the user explicitly
waived for now. The result is a measurement of this specific public archive, not
evidence that the size criterion would pass if reinstated or that timing
generalizes.

The separate live GitHub ingestion completed with status `completed`: 132
archive entries were evaluated, 110 files indexed, 22 skipped, and 127 chunks
persisted. The repository's database rows were cleaned up after validation.

A separate synthetic TypeScript workload containing 50,000 generated function
lines across 10 files produced 420 chunks in 2.5 seconds (about 20,001 lines/s),
with no skipped files. Memory was not measured, and the synthetic result does
not substitute for the representative-repository check if the user reinstates
that target.

Live integration checks against the project's Docker services passed: the
existing PostgreSQL database migrated to `20261029_ingestion` while retaining
all 152 legacy chunks, embedding vectors, and full-text values; incremental
persistence preserved unchanged files, replaced changed files, and removed
deleted files; and a ZIP upload completed through queue, worker, and PostgreSQL,
including staged archive cleanup. Test rows, temporary roles, and temporary
broker users were removed. The database remained at 152 chunks after cleanup.

The user explicitly waived provider-backed Configuration B for Phase 2 and
continues to defer provider integration. Phase 2 is accepted with this limitation;
no provider-based score or embedding result is claimed.

## Phase 3 retrieval implementation and live checks

Implemented tenant- and repository-scoped PostgreSQL sparse/full-text and dense
retrieval, language/path/source filters, identifier substring matching, model and
dimension separation, reciprocal-rank fusion, deterministic tie-breaking, a
reranker interface with a token-overlap implementation, and versioned Redis result
caching. Cache keys scope results by tenant, repository, repository revision/index
time, query, filters, mode, model, vector, and limit. Cache failures are surfaced
rather than silently converted into retrieval misses.

The `20261029_retrieval` migration was applied to the project's Docker PostgreSQL
database. It converted the existing fixed-dimension vector column to dimension-
agnostic pgvector storage without dropping legacy embeddings, added a GIN
full-text index and trigram index, and created dimension-scoped HNSW expression
indexes for 768- and 1024-dimensional vectors. Other dimensions remain supported
through exact vector scans. The legacy 152 chunk rows and their vector values were
preserved.

Focused live checks against Docker PostgreSQL and Redis verified identifier/FTS
sparse retrieval, dense results isolated by model at both 768 and 1024 dimensions,
tenant/repository/path/language filtering, hybrid fusion, result-cache roundtrip,
and a second-request cache hit. Temporary database rows were removed. The full
backend suite passed (51 tests); Ruff lint/format, mypy, and offline Alembic SQL
generation passed.

The C/D comparative evaluation is **deferred**, not passed: it was not run, so
comparable measured Recall@k, MRR, nDCG, latency, and cost are unavailable.
Gemini has since been selected for chat, but embedding-cache behavior also
remains unvalidated. No quality, performance, or cost improvement is claimed;
run these evaluations before making comparative claims.

## Phase 4 symbol and dependency graph

Tree-sitter now extracts function/class/interface/type/enum definitions, imports,
and call references from the already parsed Python, JavaScript, and TypeScript
syntax tree. Source paths and line numbers are retained. The graph parser stops
and reports a truncated file above 500 top-level AST nodes or 100,000 visited
nodes; chunk indexing remains available for those files. Dynamic calls, aliases,
reflection, and complete cross-module resolution are not claimed.

Added tenant/repository-scoped `graph_symbols` and `graph_edges` tables with
lookup indexes, plus `find_symbol`, `get_callers`, `get_callees`, and bounded
multi-hop call expansion. Graph rows carry an extractor version; repositories
with stale graph versions force a full file reprocess on their next ingestion.
Live Docker PostgreSQL ingestion and graph queries passed (2 definitions, 2
edges); the existing database still has all 152 legacy chunks and vectors.
Fourteen focused graph/ingestion tests passed, including large-AST truncation,
source-line metadata, incremental replacement/deletion, tenant scoping, and
query bounds. Ruff and mypy passed.

Config E's comparative evaluation against D is **deferred**, not passed: D's
provider-dependent evaluation is still pending. No graph retrieval quality or
impact-analysis improvement is claimed.

The follow-up candidate
[`microsoft/vscode`](https://github.com/microsoft/vscode) was fetched through the
same bounded public GitHub adapter. Its archive was 81,608,896 bytes, contained
25,850 entries, and expanded to 324,244,907 bytes. A metadata/content scan counted
an estimated 4,771,565 eligible lines across 14,222 source files under the
current per-file and language/path filters, before secret filtering. Production
ingestion rejected the archive at its 10,000-entry limit; its expanded size would
also exceed the 100 MB cap. It was not indexed, and is not reported as a successful
50k-line ingestion result. A qualifying benchmark must fit existing limits unless
the resource bounds are explicitly revised and revalidated.

## Phase 5 public GitHub history

Added opt-in, public-only collection of issues, pull requests, issue comments,
pull-request review comments, commit messages, and changed-file paths/statistics.
The connector makes no authenticated or private-source requests, does not ingest
patch contents, validates relative file paths, and applies the source-chunk
secret-pattern filter. Requests and per-response sizes are bounded; capped or
secret-filtered source types are marked incomplete so stale documents are not
mistakenly pruned.

History documents and file relationships are normalized, tenant/repository
scoped, uniquely identified by source type and source ID, and updated by content
hash. Only complete source-type snapshots prune old records. The API supports
opt-in history indexing and PostgreSQL full-text search with source URLs and
changed-file citations. Ingestion commits code and history together; transient
history API errors are retried. Confirmed unavailable archive repositories have
their stored code, graph, and history removed; history-only unavailability
removes those documents from search.

The `20261029_history` migration was applied to the project's Docker PostgreSQL
database. A live insert/search/cleanup check returned the expected history
citation and file link and confirmed all existing chunk rows and embedding
vectors were unchanged. Mocked connector tests and SQLite persistence/worker
tests cover source parsing, malformed responses, 404s, bounds, unsafe paths,
secret filtering, idempotent replacement, incomplete-snapshot retention,
atomic persistence, and inaccessible-source cleanup. The complete backend
suite passed (65 tests); Ruff, mypy, and Pylance diagnostics passed. Alembic
reports `20261029_history` as the Docker database head.

Private repository support, authenticated tenant context, and production route
enablement remain deferred to Phase 7. Agent-driven historical reasoning is
implemented in the provider-neutral workflow, but live generation and
provider-dependent retrieval quality evaluation remain deferred to the final
provider decision. No quality, latency, or cost improvement is claimed.

## Phase 6 LangGraph workflow

Added a provider-neutral LangGraph workflow with conversation-memory loading,
one-tool-at-a-time planning, read-only code/history/symbol/call-graph tools,
evidence grading, synthesis, citation verification, and a single bounded repair.
The workflow stops after four tool steps, caps retained evidence at 20 items,
limits each tool and graph expansion, deduplicates citations, and returns an
explicit insufficient-evidence answer when needed. Repository text and previous
conversation content are passed as untrusted data; no code execution tool exists.

Added ordered SSE metadata/progress/answer/complete events with cancellation
propagated through the LangGraph stream. Conversation messages, traces, citation
metadata, evidence excerpt hashes, and usage/latency records are persisted.
Conversations have a 30-day expiry and expired rows are purged at the start of a
new chat. Evidence excerpts themselves are not copied into trace tables.

The `20261029_agent` migration was applied to Docker PostgreSQL. A live test
inserted and expired a conversation with trace/evidence/usage rows and verified
that all original chunk rows and embedding vectors remained unchanged. The full
backend suite passed (74 tests); Ruff and mypy passed.

Phase 6 initially shipped without a concrete `AgentRuntime`, so `/chat/stream`
returned an explicit 503 rather than silently choosing a provider. The later
Gemini integration documented below now supplies that runtime, while the 503
behavior remains for deployments without `GEMINI_API_KEY`. Configuration F
comparative quality remains unmeasured.

## Phase 7 authentication and tenant isolation

Implemented JWT access tokens (15-minute default), rotating opaque refresh
tokens (30-day default) stored only as SHA-256 digests, refresh-token family
reuse revocation, Argon2id password hashing, user/tenant/owner-membership
records, allow-listed credentialed CORS, CSRF/Origin checks, Redis-backed auth
rate limits, logout/logout-all, and tenant-scoped repository, ingestion, source,
history, conversation, feedback, and chat routes. The Next.js client keeps the
access token in memory only; the refresh credential remains in an HttpOnly
cookie.

The `20261030_auth` migration was applied to the project Docker PostgreSQL
database after a pre-migration dump. The database head is `20261030_auth`.
Registration, login, refresh rotation, logout, tenant isolation, source access,
and feedback were exercised through the API and backend tests. The existing
152 legacy chunk rows and embedding vectors remain present under the unowned
`default` tenant and are not assigned to new accounts implicitly.

A live demo attempt initially failed registration with a PostgreSQL foreign-key
violation because the tenant, user, and membership inserts were flushed as one
unit without an ORM relationship establishing dependency order (SQLite tests did
not enforce the foreign key). Account creation now flushes the tenant, then the
user, then the membership explicitly. A regression test enables SQLite foreign
keys and fails without that ordering. The same live registration path then
completed successfully.

Backend validation: 87 tests passed; Ruff lint/format and mypy passed. Client
validation: ESLint, TypeScript, and the production build passed.

## Phase 8 Next.js workspace

Implemented the authenticated workspace layout, responsive sidebar with
repository/conversation/job navigation, dashboard onboarding, repository detail
pages, ZIP/GitHub repository creation, SSE chat with partial-stream handling,
citation chips, a cited-line source viewer, trace details, feedback controls,
theme toggle, loading/empty/error states, and source URL restoration for
conversations.

Playwright covers login, registration, form validation, repository creation and
job polling, streamed answers, citation/source navigation, feedback, conversation
resume, the explicit provider-unavailable 503 state, axe accessibility checks on
the dashboard and repository pages, and mobile sidebar behavior. The suite uses
mocked API routes and a production `next build`/`next start`. All 9 tests passed
in 1.1-2.0 minutes across runs on the local Windows environment. Accessibility fixes found during
this work included light-theme accent contrast and a theme-toggle accessible name
that contains its visible text.

## Phase 9 hardening, demo, and final validation

Added queue/ingestion metrics, request IDs and structured request logging,
DB/Redis readiness at `/ready`, a bounded ingestion-duration histogram, the
missing `infra/scripts/demo.py` runner, Compose health checks, a non-root
multi-stage client image, Makefile commands, and a CI workflow for Python
lint/type/test/eval tests, frontend lint/type/build/Playwright, and Compose
configuration validation.

Live demo measurement on 2026-10-29 using the local API and worker processes
against the project Docker PostgreSQL, Redis, and RabbitMQ, with the existing
public `Mahender069/BlogApplication` repository and history disabled:

| Measurement | Result |
|---|---:|
| Repository entries evaluated | 132 |
| Files indexed | 110 |
| Chunks produced | 127 |
| Account registration through terminal ingestion status | 10.61 s |
| Under-three-minute onboarding target | Met for this environment |

The timer covers registration, repository creation, queueing, worker ingestion,
and polling to `completed`; it does not cover chat generation. This is a single
local measurement and is not a production-capacity or generalized performance
claim.

Final local validation: 102 backend tests and 10 evaluation-harness tests passed;
Ruff check/format and mypy passed; client ESLint, TypeScript, and production build
passed; 9 Playwright tests
passed; `docker compose config -q` passed; Alembic reports `20261030_auth` at
head. The API, worker, and client images built from runtime-only dependencies.
The API and worker containers reached `/ready` against the existing Docker
PostgreSQL, Redis, and RabbitMQ services, and the non-root client container
served `/login` with HTTP 200. The full Compose stack was not started, so
Compose-wide networking and dependency ordering are not claimed. The production
dependency audit still reports a critical Next.js advisory set plus high-severity
PostCSS/Zod advisories whose npm fixes require breaking major upgrades; this is
recorded as an open security blocker, not a passed check. Configurations A-F
comparative quality remains unmeasured; no comparative quality, latency, token,
or cost claim is made.

## Phase 10 Gemini agent integration and live end-to-end check

Gemini is now the configured chat provider. `GeminiAgentRuntime` implements the
provider-neutral `AgentRuntime` contract with structured plan, grade, answer, and
verification prompts; bounded memory/evidence/tool-history context; JSON
extraction; one structured-output repair; and aggregated provider/model/token/cost
usage. `build_agent_runtime` runs in the API lifespan and sets
`app.state.agent_runtime` only when `GEMINI_API_KEY` is present. Chat usage is now
persisted into `agent_usage` and emitted in the SSE `answer` event.

Gemini generation uses `thinkingBudget: 0`, a 2,048-token answer budget, and
provider `retryDelay` handling for 429/5xx responses (capped at 65 s). This was
required because free-tier Gemini limits and thinking-token consumption otherwise
produced truncated structured output. Sparse retrieval gained a bounded
substring fallback so natural-language planner queries still find code identifiers
such as `MONGODB_URI` and `connectToDb`.

Live end-to-end run on 2026-10-29 using the local API and worker, Docker
PostgreSQL/Redis/RabbitMQ, Gemini `gemini-2.5-flash`, and the real public
[`Mahender069/BlogApplication`](https://github.com/Mahender069/BlogApplication)
repository:

| Measurement | Result |
|---|---:|
| Ingestion status | `completed` |
| Repository entries / files / chunks | 132 / 110 / 127 |
| Onboarding elapsed | 8.39 s |
| Chat status | `completed` |
| Grounded answer latency | 11.64 s |
| Citations | 2 |
| First citation | `server/auth-service/src/server.js:1-33` |
| Input / output tokens | 5,399 / 288 |
| Estimated cost | Unavailable; price rates not configured |
| Source endpoint fragments | 1 |
| Persisted conversation roles | `user`, `assistant` |
| Feedback | Persisted |
| Cleanup | Repository removed after verification |

The answer correctly explained that the auth service uses Mongoose and
`mongoose.connect(process.env.MONGODB_URI)`. The run used
`infra/scripts/e2e_gemini.py`, which fails on missing citations, insufficient
evidence, a non-completed stream, or invalid persisted/source data. This is one
local run, not a generalized quality or capacity benchmark. Configuration A-F
comparative evaluation remains separate and unmeasured.

## Phase 10 provider update and current live E2E

The runtime now uses Mistral `mistral-embed` at 1,024 dimensions for chunk and
query embeddings, with Gemini reserved for structured generation and judging.
The 768-dimensional Gemini embedding results earlier in this document are
historical Phase 1 fixture measurements and do not describe the current runtime.

`gemini-2.5-flash` returned HTTP 404 for the current API key and is retired for
new users. The provider-recommended `gemini-3.8-flash` returned HTTP 503
high-demand responses and request timeouts during validation;
`gemini-3.5-flash` also timed out under the exact JSON/thinking request shape.
`gemini-3.1-flash-lite` returned HTTP 200 for direct non-streaming and streaming
JSON requests: 28 input / 37 output tokens, 4.23 s for the non-streaming request,
and a 2.66 s first streaming token.

Live end-to-end run on 2026-10-29 using the local API and worker, Docker
PostgreSQL/Redis/RabbitMQ, Mistral embeddings, and Gemini
`gemini-3.1-flash-lite` against the public
[`Mahender069/BlogApplication`](https://github.com/Mahender069/BlogApplication)
repository:

| Measurement | Result |
|---|---:|
| Ingestion status | `completed` |
| Repository entries / files / chunks | 132 / 110 / 127 |
| Chunk embedding model / dimensions | `mistral-embed` / 1,024 |
| Onboarding elapsed | 20.58 s |
| Chat status | `completed` |
| Grounded answer latency | 75.38 s |
| RAG tool steps | 2 `search_code` calls with Mistral query embeddings |
| Evidence collected | 6 code chunks |
| Citations | 2 |
| First citation | `server/auth-service/src/server.js:1-33` |
| Input / output tokens | 13,496 / 405 |
| Estimated cost | Unavailable; price rates not configured |
| Source endpoint fragments | 1 |
| Persisted conversation roles | `user`, `assistant` |
| Feedback | Persisted |
| Cleanup | Repository retained for inspection, then removed |

The answer correctly explained that the auth service uses Mongoose and
`mongoose.connect(process.env.MONGODB_URI)`. The run used
`infra/scripts/run_live_e2e.py`, which starts the API and worker, waits for both
readiness endpoints, invokes the existing citation/source/conversation checks,
and stops both services. An earlier run with the same configuration returned
insufficient evidence after four search steps, so `gemini-3.1-flash-lite`
remains a run-to-run reliability limitation rather than a quality benchmark.
