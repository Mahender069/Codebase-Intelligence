# API and ingestion security boundaries

## Phase 7 authentication and tenant boundaries

- Accounts use Argon2id password hashes (19 MiB memory, two iterations,
  single-threaded). Email addresses are normalized to lowercase. Login errors do
  not distinguish unknown accounts from invalid passwords.
- API access tokens are signed with HS256, include issuer, audience, user,
  tenant, authentication-version, issue/expiry, and token-ID claims, and expire
  after 15 minutes by default. The API checks that the user is active, the
  token version is current, and the token tenant is an active membership on
  every protected request.
- Refresh credentials are opaque random tokens. Only SHA-256 digests are stored.
  Tokens rotate on use, expire after 30 days by default, and are grouped into
  families; reuse of a revoked token revokes every still-active refresh token
  in that family. Access tokens can remain valid until their 15-minute expiry
  unless `/auth/logout-all` increments the user's authentication version.
- Refresh tokens are sent only in an HttpOnly cookie. Refresh and logout require
  a matching CSRF cookie/header and an allow-listed `Origin`. The CSRF value is
  also returned by login/refresh and can be retrieved from `/auth/csrf`.
  Production cookies use `Secure` and `SameSite=None`; development cookies use
  `SameSite=Lax`. The frontend must send credentials and the `X-CSRF-Token`
  header on refresh/logout.
- CORS allows only the comma-separated `ALLOWED_ORIGINS` list. Wildcard origins
  are rejected. Login, registration, refresh, and logout are rate-limited per
  client IP through Redis; Redis failure returns 503 rather than disabling the
  limit silently.
- A new account receives a separate workspace and owner membership. Existing
  rows retain their prior tenant IDs, including the unowned `default` legacy
  tenant. No existing repository or conversation is assigned to a new account
  implicitly. Repository, ingestion-job, history, chat, conversation, and
  feedback access uses the authenticated tenant.
- Production startup requires `JWT_SECRET_KEY` with at least 32 UTF-8 bytes.
  Supply a random value from a secret manager; do not use or commit a sample
  key. Rotating this single signing key invalidates outstanding access tokens.
  Refresh-token revocation remains database-backed.
- Self-registration is enabled. Email verification, password reset, MFA,
  workspace invitations/tenant switching, and private GitHub credentials are
  not implemented. Deployments requiring verified identities must gate
  registration externally until those features are added.

## Current Phase 2 behavior

- The authenticated repository API accepts only canonical HTTPS public GitHub
  repository URLs. It rejects private tokens. The prior unauthenticated
  `/ingest`, `/ingest/archive`, and `/ingest/{job_id}` routes remain development-
  only and return 404 in production. The Phase 1 fixture routes
  `/evaluation/index-fixture` and `/query` are likewise development-only and
  return 404 in production.
- ZIP uploads stream to a random, non-user-named staging file with restrictive
  permissions. API and worker share a named volume in Compose; the staged archive
  is deleted after success or terminal failure. Authenticated upload is available
  through `/repositories/archive`; protect the staging volume and host storage.
- The worker downloads GitHub ZIP archives only from `api.github.com` and the
  allow-listed `codeload.github.com` redirect host. Redirects are bounded and
  archive download size is capped at 100 MB.
- ZIP entries are parsed without extraction. Absolute paths, traversal paths,
  symbolic links, encrypted entries, excessive file counts, and excessive
  expanded size are rejected.
- Only Python, JavaScript, TypeScript, JSX, and TSX source files are parsed. Lock
  files, generated/build/vendor directories, unsupported files, binary content,
  oversized files, and files matching the current secret patterns are skipped.
  Detection is heuristic and is not a guarantee that all credentials are found.
- Source text is never included in queue messages or worker log messages. The
  current worker records generic error codes rather than exception text.
- RabbitMQ ingestion jobs use durable queues, exponential 1/2/4-second retry
  delays (capped at 30 seconds), a bounded retry count, and a dead-letter queue.
  Persistence is idempotent by source hash for unchanged files; changed and
  removed files are replaced or removed.

## Phase 5 public history behavior

- History indexing is opt-in (`include_history: true`) on the authenticated
  public GitHub repository route. No token, private repository, or authenticated
  GitHub API access is supported. The legacy development-only ingestion route
  also supports opt-in history.
- The connector requests public GitHub issues, pull requests, issue comments,
  pull-request review comments, commit messages, and changed-file paths/
  statistics. It does not retrieve diffs or patches. Each sync is bounded to 50
  issues/PRs, five pull-request file/review-comment sets, ten issue-comment
  threads, ten commits, and 100 records per returned collection. Results at a
  cap are marked incomplete; stale records for incomplete source types are kept.
- Document text is subject to the same heuristic secret-pattern check as source
  chunks. Secret-bearing documents are skipped and their source type is marked
  incomplete, preventing the sync from deleting older indexed evidence by
  mistake. Changed-file paths must be relative, traversal-free, and at most
  512 characters. Content and paths are treated as untrusted plain text.
- History writes are idempotent by repository/source type/source ID and content
  hash. Code and history persistence commit together; transient history API
  errors retry the job rather than marking it complete. A confirmed unavailable
  history endpoint removes historical documents from retrieval. If the public
  archive endpoint confirms the repository is unavailable, code chunks, graph
  records, and history documents are deleted so a repository that became private
  or was removed is no longer retrievable.
- Search uses authenticated tenant/repository filters, public visibility,
  PostgreSQL full-text ranking, and source URLs/file links as citations.

## Phase 6 agent boundaries

- The LangGraph runtime accepts only typed, read-only calls to code search,
  public-history search, symbol lookup, caller/callee lookup, and bounded graph
  expansion. Repository code is never executed. Tool arguments are validated
  with allow-listed discriminators and fixed per-tool limits.
- Retrieved code, history, and prior conversation messages are explicitly
  untrusted context. The agent has a four-tool-step ceiling, a 20-evidence cap,
  one citation-repair attempt, and a deterministic final check that rejects
  citation IDs not present in the tool results. The model verifier is an
  additional check, not an authorization or sandbox boundary.
- The chat SSE endpoint requires a valid bearer access token and tenant
  membership. Chat uses the Gemini runtime when `GEMINI_API_KEY` is configured
  and returns an explicit 503 when it is absent. Legacy routes that still use the
  `default` tenant are development-only and must not be exposed as production
  APIs.
- Conversation messages are retained for 30 days and expired records are
  physically removed on the next chat request. Traces store tool names,
  citations, scores, and hashes of evidence excerpts, not the excerpts
  themselves. Conversation text contains user prompts and generated answers;
  operators must protect the PostgreSQL database accordingly.
- Gemini is the selected generation provider and `GEMINI_API_KEY` stays in
  environment configuration. Mistral is the embedding provider and
  `MISTRAL_API_KEY` is protected the same way. Neither key is returned by
  readiness, logs, or API responses. Provider failures are sanitized, and the
  chat API never converts them into a success-shaped fallback. If the Gemini key
  is absent, chat returns 503; if Mistral is unavailable, code search falls back
  to sparse retrieval.
- Structured Gemini output is bounded by per-call token limits and one JSON
  repair attempt. Thinking is disabled for these calls to avoid hidden
  reasoning-token exhaustion. 429/5xx responses honor provider retry delays with
  a bounded cap; no provider error payload is returned to clients.

## Phase 8 client boundaries

- The Next.js client stores the short-lived access token in memory only. The
  refresh token stays in the server-issued HttpOnly cookie; the client obtains a
  CSRF token from `/auth/csrf` and sends it in `X-CSRF-Token` for refresh/logout.
  Authentication material is not written to localStorage or sessionStorage.
  Local storage is used only for the non-sensitive light/dark theme preference.
- The browser calls FastAPI directly; there is no client-side proxy holding
  credentials. `NEXT_PUBLIC_API_URL` is therefore public configuration, not a
  secret.
- Chat answers are rendered by an escaping Markdown subset that does not accept
  raw HTML or links, and source fragments are rendered as text with line
  numbers. Repository and model text remain untrusted presentation data.
- Playwright validates authentication, authorization-dependent UI behavior,
  provider-unavailable errors, and accessibility checks, but it uses mocked API
  routes; it does not replace backend tenant-isolation tests.

## Phase 9 validation limitations

- The authentication migration was applied to the project Docker database after
  a pre-migration dump, and the 152 legacy chunks/vectors were verified retained.
- `docker compose config -q` passed. API, worker, and client images built from
  runtime-only dependencies. API and worker `/ready` checks passed in standalone
  containers against the Docker PostgreSQL, Redis, and RabbitMQ services, and the
  client container served `/login` with HTTP 200. The full Compose stack was not
  started, so Compose-wide networking, dependency ordering, and end-to-end
  auth/ingestion flows through Compose are not claimed.
- `npm audit --omit=dev` reports three known advisories: a critical set against
  Next.js 14.2.35, a high-severity PostCSS advisory nested under Next.js, and a
  high-severity Zod advisory. npm's available fix is a breaking upgrade to
  Next.js 16/Zod 4, which has not been applied or validated. The client does not
  currently use `next/image`, Server Actions, middleware, rewrites, or redirects,
  which reduces exposure to some advisories, but this does not clear the
  dependency risk. Treat it as an open hardening blocker before production
  deployment.
- The API and worker images still run as root. The client image runs as the
  non-root `node` user. Add an unprivileged API/worker user and volume ownership
  handling before production deployment.
- Gemini chat is configured and a live end-to-end run passed. Configuration A-F
  comparative quality, production capacity, and cost rates remain unmeasured.
  A 503 fallback still applies when no Gemini key is configured.
- The live E2E run exercised real Gemini generation and the public GitHub
  repository; it is not a comparative benchmark. Provider rate limits and daily
  quotas remain operational constraints.

## Deferred controls and limitations

- Private repository ingestion, GitHub token storage/encryption, email
  verification, password reset, MFA, and Mistral/fallback provider routing are
  not implemented.
- The current scan patterns cannot prove a repository is secret-free. Operators
  should use independent secret scanning and review before indexing sensitive
  source.
- Repository content is untrusted. It is parsed as text only; no build scripts,
  package lifecycle hooks, or source files are executed.
- PostgreSQL/pgvector persistence is covered by SQLite tests and live tests on
  the project's Docker database. The legacy schema was adopted without dropping
  its 152 existing chunks, embeddings, or full-text values; migration,
  incremental persistence, and full ZIP-upload-to-worker tests passed. Live
  RabbitMQ checks verified durable publish, delayed retry, and dead-letter
  routing.
- The user-provided BlogApplication repository was measured at 4,741 eligible
  source lines, below the planned 50k-line target, which the user waived for now.
  The repository was run through the live public GitHub queue, worker, and
  PostgreSQL persistence path (110 files, 127 chunks); test repository data was
  deleted afterward. A separate 50,000-line synthetic TypeScript workload was
  indexed as a local stress check. Neither timing should be treated as a
  production-capacity guarantee.
- The Microsoft VS Code archive exceeded the configured 10,000-entry and
  100 MB expanded-archive bounds and was rejected before indexing. These bounds
  intentionally constrain untrusted archive resource consumption.
- Staged ZIP files are not encrypted by the application; protect the mounted
  volume and host storage. Configure suitable encrypted storage before handling
  sensitive repository archives.
