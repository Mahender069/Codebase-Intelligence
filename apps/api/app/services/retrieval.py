from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import metrics
from app.models import RepositoryRecord
from app.repositories.retrieval import search_dense, search_sparse
from app.retrieval.ranking import Reranker, reciprocal_rank_fusion
from app.retrieval.types import RetrievalFilters, RetrievalHit

MAX_QUERY_LENGTH = 2_000
MAX_QUERY_VECTOR_DIMENSIONS = 2_000
MAX_RESULT_LIMIT = 100


class ResultCache(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def setex(self, name: str, time: int, value: str) -> bool: ...


def _cache_key(
    *,
    query: str,
    tenant_id: str,
    repository_id: str,
    version: str,
    filters: RetrievalFilters,
    limit: int,
    mode: str,
    embedding_model: str | None,
    query_vector: Sequence[float] | None,
) -> str:
    payload = {
        "query": query,
        "tenant_id": tenant_id,
        "repository_id": repository_id,
        "version": version,
        "filters": {
            "language": filters.language,
            "path_prefix": filters.path_prefix,
            "source_type": filters.source_type,
        },
        "limit": limit,
        "mode": mode,
        "embedding_model": embedding_model,
        "query_vector": query_vector,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    return f"retrieval:v1:{tenant_id}:{repository_id}:{digest}"


def _encode_hits(hits: Sequence[RetrievalHit]) -> str:
    return json.dumps(
        [
            {
                "id": hit.id,
                "path": hit.path,
                "content": hit.content,
                "source_type": hit.source_type,
                "language": hit.language,
                "start_line": hit.start_line,
                "end_line": hit.end_line,
                "symbol": hit.symbol,
                "score": hit.score,
                "channels": hit.channels,
            }
            for hit in hits
        ],
        allow_nan=False,
        separators=(",", ":"),
    )


def _decode_hits(value: str) -> list[RetrievalHit]:
    raw: object = json.loads(value)
    if not isinstance(raw, list):
        raise ValueError("Cached retrieval result must be a list")
    hits: list[RetrievalHit] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("Cached retrieval entry must be an object")
        hits.append(
            RetrievalHit(
                id=str(entry["id"]),
                path=str(entry["path"]),
                content=str(entry["content"]),
                source_type=str(entry["source_type"]),
                language=entry["language"],
                start_line=entry["start_line"],
                end_line=entry["end_line"],
                symbol=entry["symbol"],
                score=float(entry["score"]),
                channels=tuple(entry["channels"]),
            )
        )
    return hits


def _validate_query_vector(
    query_vector: Sequence[float] | None,
    embedding_model: str | None,
) -> list[float] | None:
    if query_vector is None:
        if embedding_model is not None:
            raise ValueError("embedding_model requires a query vector")
        return None
    if not embedding_model or not embedding_model.strip():
        raise ValueError("embedding_model is required with a query vector")
    if not 0 < len(query_vector) <= MAX_QUERY_VECTOR_DIMENSIONS:
        raise ValueError("query vector dimensions are outside the supported range")
    values = [float(value) for value in query_vector]
    if not all(math.isfinite(value) for value in values):
        raise ValueError("query vector values must be finite")
    return values


async def retrieve_repository(
    session: AsyncSession,
    *,
    query: str,
    tenant_id: str,
    repository_id: str,
    filters: RetrievalFilters | None = None,
    query_vector: Sequence[float] | None = None,
    embedding_model: str | None = None,
    limit: int = 10,
    mode: str = "hybrid",
    reranker: Reranker | None = None,
    cache: ResultCache | None = None,
    cache_ttl_seconds: int = 60,
) -> list[RetrievalHit]:
    normalized_query = query.strip()
    if not normalized_query or len(normalized_query) > MAX_QUERY_LENGTH:
        raise ValueError("query must contain between 1 and 2000 characters")
    if limit <= 0 or limit > MAX_RESULT_LIMIT:
        raise ValueError("limit must be between 1 and 100")
    if cache_ttl_seconds <= 0:
        raise ValueError("cache_ttl_seconds must be positive")
    if mode not in {"sparse", "dense", "hybrid"}:
        raise ValueError("mode must be sparse, dense, or hybrid")
    if mode == "dense" and query_vector is None:
        raise ValueError("dense retrieval requires a query vector")
    vector = _validate_query_vector(query_vector, embedding_model)
    if filters is None:
        filters = RetrievalFilters()
    if filters.path_prefix is not None:
        path_prefix = filters.path_prefix.strip("/")
        filters = RetrievalFilters(
            language=filters.language,
            path_prefix=path_prefix or None,
            source_type=filters.source_type,
        )

    repository = await session.scalar(
        select(RepositoryRecord).where(
            RepositoryRecord.id == repository_id,
            RepositoryRecord.tenant_id == tenant_id,
        )
    )
    if repository is None:
        return []
    indexed_at = repository.last_indexed_at
    indexed_version = indexed_at.isoformat() if isinstance(indexed_at, datetime) else "unindexed"
    version = f"{repository.current_revision or 'unknown'}:{indexed_version}"
    cache_key = _cache_key(
        query=normalized_query,
        tenant_id=tenant_id,
        repository_id=repository_id,
        version=version,
        filters=filters,
        limit=limit,
        mode=mode,
        embedding_model=embedding_model,
        query_vector=vector,
    )
    if cache is not None:
        cached = await cache.get(cache_key)
        metrics.increment(
            "retrieval_cache_events_total",
            labels={"result": "hit" if cached is not None else "miss"},
        )
        if cached is not None:
            return _decode_hits(cached)

    candidate_limit = min(limit * 4, MAX_RESULT_LIMIT)
    result_lists: list[list[RetrievalHit]] = []
    if mode in {"sparse", "hybrid"}:
        result_lists.append(
            await search_sparse(
                session,
                query=normalized_query,
                repository_id=repository_id,
                tenant_id=tenant_id,
                filters=filters,
                limit=candidate_limit,
            )
        )
    if mode in {"dense", "hybrid"} and vector is not None:
        result_lists.append(
            await search_dense(
                session,
                query_vector=vector,
                embedding_model=embedding_model or "",
                repository_id=repository_id,
                tenant_id=tenant_id,
                filters=filters,
                limit=candidate_limit,
            )
        )

    hits = reciprocal_rank_fusion(result_lists, limit=candidate_limit)
    if reranker is not None:
        hits = reranker.rerank(normalized_query, hits, limit=limit)
    else:
        hits = hits[:limit]
    if cache is not None:
        await cache.setex(cache_key, cache_ttl_seconds, _encode_hits(hits))
    metrics.increment(
        "retrieval_requests_total",
        labels={"mode": mode, "outcome": "success"},
    )
    return hits
