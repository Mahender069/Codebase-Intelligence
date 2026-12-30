from __future__ import annotations

import math

import pytest

from app.core.result_cache import RedisResultCache
from app.repositories.retrieval import _fallback_terms, _search_sparse_substrings
from app.retrieval.ranking import TokenOverlapReranker, reciprocal_rank_fusion
from app.retrieval.types import RetrievalFilters, RetrievalHit
from app.services.retrieval import (
    _cache_key,
    _decode_hits,
    _encode_hits,
    _validate_query_vector,
)


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def setex(self, name: str, time: int, value: str) -> bool:
        self.values[name] = value
        self.ttls[name] = time
        return True

    async def aclose(self) -> None:
        return None


def _hit(
    chunk_id: str,
    content: str,
    *,
    score: float = 1.0,
    channels: tuple[str, ...] = ("sparse",),
) -> RetrievalHit:
    return RetrievalHit(
        id=chunk_id,
        path=f"src/{chunk_id}.py",
        content=content,
        source_type="github",
        language="python",
        start_line=1,
        end_line=2,
        symbol=None,
        score=score,
        channels=channels,
    )


def test_rrf_combines_channels_and_uses_stable_tie_breaks() -> None:
    dense = [_hit("b", "B", channels=("dense",)), _hit("a", "A", channels=("dense",))]
    sparse = [_hit("a", "A", channels=("sparse",)), _hit("c", "C", channels=("sparse",))]

    results = reciprocal_rank_fusion([dense, sparse], limit=3)

    assert [hit.id for hit in results] == ["a", "b", "c"]
    assert results[0].channels == ("dense", "sparse")
    assert results[0].score > results[1].score
    assert reciprocal_rank_fusion([dense, sparse], limit=3) == results


def test_rrf_rejects_nonpositive_limits() -> None:
    with pytest.raises(ValueError, match="positive"):
        reciprocal_rank_fusion([[_hit("a", "A")]], limit=0)


def test_token_overlap_reranker_is_deterministic_and_preserves_metadata() -> None:
    candidates = [
        _hit("weak", "value = 1", score=0.9),
        _hit("strong", "def find_user_profile(): pass", score=0.2),
    ]

    results = TokenOverlapReranker().rerank(
        "find user profile",
        candidates,
        limit=1,
    )

    assert [hit.id for hit in results] == ["strong"]
    assert results[0].score == 0.2
    assert results[0].channels == ("sparse",)


def test_fallback_terms_extracts_bounded_distinct_identifiers() -> None:
    assert _fallback_terms("Where does connectToDb use MONGODB_URI?") == [
        "connecttodb",
        "mongodb_uri",
    ]
    assert _fallback_terms("how do I do this") == []
    long_query = " ".join(f"identifier{index}" for index in range(12))
    assert _fallback_terms(long_query) == [f"identifier{index}" for index in range(8)]


class RecordingSession:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def execute(self, statement: object, parameters: dict[str, object]) -> list[object]:
        self.calls.append(parameters)
        return []


@pytest.mark.asyncio
async def test_sparse_substring_fallback_scopes_terms_and_skips_non_identifiers() -> None:
    session = RecordingSession()
    filters = RetrievalFilters(language="javascript", path_prefix="server/")

    hits = await _search_sparse_substrings(
        session,
        query="how does MONGODB_URI reach connectToDb",
        repository_id="repo-a",
        tenant_id="tenant-a",
        filters=filters,
        limit=4,
    )

    assert hits == []
    assert session.calls == [
        {
            "repository_id": "repo-a",
            "tenant_id": "tenant-a",
            "language": "javascript",
            "path_prefix": "server/",
            "source_type": None,
            "limit": 4,
            "term_0": "%mongodb_uri%",
            "term_1": "%connecttodb%",
        }
    ]

    assert (
        await _search_sparse_substrings(
            session,
            query="how do I do this",
            repository_id="repo-a",
            tenant_id="tenant-a",
            filters=filters,
            limit=4,
        )
        == []
    )
    assert len(session.calls) == 1


def test_embedding_vectors_require_model_identity_and_finite_values() -> None:
    assert _validate_query_vector([0.0, 1.0], "model-v1") == [0.0, 1.0]
    with pytest.raises(ValueError, match="required"):
        _validate_query_vector([1.0], None)
    with pytest.raises(ValueError, match="requires a query vector"):
        _validate_query_vector(None, "model-v1")
    with pytest.raises(ValueError, match="finite"):
        _validate_query_vector([math.nan], "model-v1")
    with pytest.raises(ValueError, match="finite"):
        _validate_query_vector([math.inf], "model-v1")


def test_result_cache_roundtrip_and_scope_isolation() -> None:
    hit = _hit("chunk-1", "protected source")
    encoded = _encode_hits([hit])
    assert _decode_hits(encoded) == [hit]

    base = {
        "query": "find",
        "tenant_id": "tenant-a",
        "repository_id": "repo-a",
        "version": "rev-1",
        "filters": RetrievalFilters(),
        "limit": 5,
        "mode": "hybrid",
        "embedding_model": "model-a",
        "query_vector": [1.0, 0.0],
    }
    key = _cache_key(**base)
    assert key != _cache_key(**{**base, "tenant_id": "tenant-b"})
    assert key != _cache_key(**{**base, "repository_id": "repo-b"})
    assert key != _cache_key(**{**base, "version": "rev-2"})
    assert key != _cache_key(**{**base, "embedding_model": "model-b"})


@pytest.mark.asyncio
async def test_redis_result_cache_uses_explicit_ttl_and_roundtrips() -> None:
    redis = FakeRedis()
    cache = RedisResultCache(redis)

    assert await cache.get("key") is None
    assert await cache.setex("key", 30, "cached") is True
    assert await cache.get("key") == "cached"
    assert redis.ttls["key"] == 30
    with pytest.raises(ValueError, match="TTL"):
        await cache.setex("key", 0, "cached")
