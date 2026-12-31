import logging
import re
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app.agent.nvidia_runtime import build_agent_runtime
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.router import router as api_router
from app.api.v1.workspace import router as workspace_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.metrics import metrics
from app.core.rate_limit import auth_rate_limiter
from app.core.readiness import readiness_payload
from app.providers.mistral import build_embedding_provider

configure_logging()
logger = logging.getLogger(__name__)
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    runtime = build_agent_runtime(settings)
    embedding_provider = build_embedding_provider(settings)
    app.state.agent_runtime = runtime
    app.state.embedding_provider = embedding_provider
    logger.info(
        "agent_provider=%s model=%s embedding_provider=%s embedding_model=%s",
        runtime.provider_name if runtime is not None else "none",
        runtime.model_name if runtime is not None else "none",
        getattr(embedding_provider, "provider_name", "none")
        if embedding_provider is not None
        else "none",
        embedding_provider.embedding_model if embedding_provider is not None else "none",
    )
    try:
        yield
    finally:
        await auth_rate_limiter.aclose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Production-oriented codebase Q&A API",
    lifespan=lifespan,
)
app.state.agent_runtime = None
app.state.embedding_provider = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    expose_headers=["Retry-After", "X-Request-ID"],
)


@app.middleware("http")
async def request_context(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    supplied = request.headers.get("X-Request-ID", "")
    request_id = supplied if _REQUEST_ID.match(supplied) else uuid.uuid4().hex
    request.state.request_id = request_id
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - started
        route = request.scope.get("route")
        route_path = getattr(route, "path", None)
        if not isinstance(route_path, str):
            route_path = "unmatched"
        metrics.increment(
            "http_requests_total",
            labels={
                "method": request.method,
                "route": route_path,
                "status": str(status_code),
            },
        )
        metrics.observe(
            "http_request_duration_seconds",
            elapsed,
            labels={"method": request.method, "route": route_path},
        )
        logger.info(
            "request_id=%s method=%s route=%s status=%s duration_ms=%.1f",
            request_id,
            request.method,
            route_path,
            status_code,
            elapsed * 1000,
        )


@app.get("/health")
async def root_health() -> dict[str, str]:
    return {"status": "ok", "service": "api"}


@app.get("/ready")
async def root_ready() -> JSONResponse:
    payload = await readiness_payload()
    return JSONResponse(
        payload,
        status_code=200 if payload["status"] == "ready" else 503,
    )


@app.get("/metrics", include_in_schema=False)
async def metrics_endpoint() -> PlainTextResponse:
    return PlainTextResponse(
        metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


app.include_router(api_router, prefix=settings.api_v1_str)
app.include_router(chat_router, prefix=settings.api_v1_str)
app.include_router(auth_router, prefix=settings.api_v1_str)
app.include_router(workspace_router, prefix=settings.api_v1_str)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
