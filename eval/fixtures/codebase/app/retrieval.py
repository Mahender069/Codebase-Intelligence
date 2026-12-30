from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchHit:
    chunk_id: str
    path: str
    start_line: int
    end_line: int
    score: float


def dense_search(query_vector: list[float], repository: object, limit: int = 10) -> list[SearchHit]:
    if not query_vector:
        return []
    return repository.search_by_vector(query_vector, limit=limit)


def retrieve_for_repository(
    query_vector: list[float],
    repository: object,
    repository_id: str,
) -> list[SearchHit]:
    return repository.search_by_vector(query_vector, repository_id=repository_id, limit=10)
