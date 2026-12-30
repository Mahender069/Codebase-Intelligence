import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile

from app.api.dependencies import Principal, require_principal
from app.core.config import settings
from app.providers.gemini import GeminiProviderError
from app.services.evaluation_rag import (
    FixtureNotIndexedError,
    answer_fixture_question,
    index_fixture,
)
from app.services.history import search_history
from app.services.ingestion import (
    IngestionQueueUnavailableError,
    enqueue_public_repository,
    enqueue_zip_archive,
    get_ingestion_status,
)

router = APIRouter(prefix="", tags=["core"])
logger = logging.getLogger(__name__)


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1)
    repo_url: str | None = None


class QueryResponse(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    retrievedChunks: list[dict[str, Any]] = Field(default_factory=list)
    intent: str = "FACTUAL"
    retries: int = 0
    first_token_ms: float | None = None
    usage: dict[str, int | float | None] = Field(default_factory=dict)
    models: dict[str, str | int] = Field(default_factory=dict)


@router.post("/evaluation/index-fixture")
async def index_evaluation_fixture() -> dict[str, Any]:
    if settings.environment.casefold() == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        return await index_fixture()
    except GeminiProviderError as error:
        logger.warning("Evaluation fixture embedding provider failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except (FileNotFoundError, ValueError) as error:
        logger.error("Evaluation fixture indexing failed: %s", error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Evaluation fixture indexing failed",
        ) from error


class IngestRequest(BaseModel):
    repo_url: str = Field(..., min_length=1)
    include_history: bool = False
    model_config = ConfigDict(extra="forbid")


class IngestResponse(BaseModel):
    job_id: str
    status: str = "queued"
    queued: int = 0


class HistorySearchRequest(BaseModel):
    repository_id: str = Field(..., min_length=1, max_length=36)
    query: str = Field(..., min_length=1, max_length=500)
    limit: int = Field(default=8, ge=1, le=20)
    model_config = ConfigDict(extra="forbid")


class HistoryCitation(BaseModel):
    source_type: str
    source_id: str
    source_url: str
    title: str
    content: str
    author: str | None
    created_at: datetime | None
    score: float
    files: list[dict[str, str]]


class HistorySearchResponse(BaseModel):
    results: list[HistoryCitation]


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "api"}


@router.get("/ready")
async def ready() -> dict[str, str]:
    return {"status": "ready", "service": "api"}


@router.post("/query", response_model=QueryResponse)
async def query_repository(payload: QueryRequest) -> QueryResponse:
    if settings.environment.casefold() == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="query is required")
    if payload.repo_url != "fixture-codebase":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Phase 1 supports only the fixture-codebase evaluation repository",
        )
    try:
        result = await answer_fixture_question(query)
    except FixtureNotIndexedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Index the evaluation fixture before querying it",
        ) from error
    except GeminiProviderError as error:
        logger.warning("Evaluation query provider failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The fixture index is incompatible with the configured embedding model",
        ) from error

    retrieved_chunks = list(result.retrieved_chunks)
    return QueryResponse(
        answer=result.answer,
        sources=list(dict.fromkeys(chunk["path"] for chunk in retrieved_chunks)),
        citations=list(result.citations),
        retrievedChunks=retrieved_chunks,
        intent="FACTUAL",
        retries=0,
        first_token_ms=result.first_token_ms,
        usage={
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "embedding_tokens": result.embedding_tokens,
            "cost_usd": result.estimated_cost_usd,
        },
        models={
            "embedding": result.embedding_model,
            "embedding_dimensions": result.embedding_dimensions,
            "generation": result.generation_model,
        },
    )


@router.post("/ingest", response_model=IngestResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_repository(payload: IngestRequest) -> IngestResponse:
    if settings.environment.casefold() == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    repo_url = payload.repo_url.strip()
    if not repo_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="repo_url is required")
    try:
        result = await enqueue_public_repository(
            repo_url,
            include_history=payload.include_history,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except IngestionQueueUnavailableError as error:
        logger.error("Ingestion request could not be queued")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue is unavailable",
        ) from error
    return IngestResponse(**result)


@router.post("/history/search", response_model=HistorySearchResponse)
async def query_repository_history(
    payload: HistorySearchRequest,
    principal: Principal = Depends(require_principal),
) -> HistorySearchResponse:
    try:
        result_items = await search_history(
            repository_id=payload.repository_id,
            query=payload.query,
            limit=payload.limit,
            tenant_id=principal.tenant_id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return HistorySearchResponse(
        results=[HistoryCitation.model_validate(item) for item in result_items]
    )


async def _upload_chunks(upload: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await upload.read(1024 * 1024):
        yield chunk


@router.post("/ingest/archive", response_model=IngestResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_archive(request: Request) -> IngestResponse:
    if settings.environment.casefold() == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    form = await request.form(max_files=1, max_fields=0)
    file = form.get("file")
    if not isinstance(file, UploadFile):
        await form.close()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A ZIP archive file is required",
        )
    try:
        result = await enqueue_zip_archive(_upload_chunks(file))
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except IngestionQueueUnavailableError as error:
        logger.error("ZIP ingestion request could not be queued")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue is unavailable",
        ) from error
    finally:
        await form.close()
    return IngestResponse(**result)


@router.get("/ingest/{job_id}")
async def get_ingestion(job_id: str) -> dict[str, Any]:
    if settings.environment.casefold() == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    result = await get_ingestion_status(job_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ingestion job not found")
    return result
