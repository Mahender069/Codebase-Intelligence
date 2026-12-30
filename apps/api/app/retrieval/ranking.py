from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from app.retrieval.types import RetrievalHit

RRF_K = 60
_TOKEN = re.compile(r"[A-Za-z0-9_$]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _tokens(value: str) -> set[str]:
    tokens: set[str] = set()
    for token in _TOKEN.findall(value):
        pieces = token.replace("$", "_").split("_")
        for piece in pieces:
            tokens.update(
                part.casefold() for part in _CAMEL_BOUNDARY.sub("_", piece).split("_") if part
            )
    return tokens


class Reranker(Protocol):
    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievalHit],
        *,
        limit: int,
    ) -> list[RetrievalHit]: ...


def reciprocal_rank_fusion(
    result_lists: Sequence[Sequence[RetrievalHit]],
    *,
    limit: int,
    rank_constant: int = RRF_K,
) -> list[RetrievalHit]:
    if limit <= 0 or rank_constant <= 0:
        raise ValueError("limit and rank_constant must be positive")

    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    hits: dict[str, RetrievalHit] = {}
    sequence = 0
    for results in result_lists:
        seen_in_list: set[str] = set()
        for rank, hit in enumerate(results, start=1):
            if hit.id in seen_in_list:
                continue
            seen_in_list.add(hit.id)
            scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (rank_constant + rank)
            first_seen.setdefault(hit.id, sequence)
            sequence += 1
            previous = hits.get(hit.id)
            if previous is None:
                hits[hit.id] = replace(hit, channels=tuple(dict.fromkeys(hit.channels)))
            else:
                hits[hit.id] = replace(
                    previous,
                    channels=tuple(dict.fromkeys((*previous.channels, *hit.channels))),
                )

    ordered = sorted(
        hits,
        key=lambda hit_id: (-scores[hit_id], first_seen[hit_id], hit_id),
    )
    return [replace(hits[hit_id], score=scores[hit_id]) for hit_id in ordered[:limit]]


class TokenOverlapReranker:
    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievalHit],
        *,
        limit: int,
    ) -> list[RetrievalHit]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        query_tokens = _tokens(query)
        indexed = list(enumerate(candidates))

        def rank(candidate: tuple[int, RetrievalHit]) -> tuple[int, float, int, str]:
            position, hit = candidate
            candidate_tokens = _tokens(hit.content)
            overlap = len(query_tokens & candidate_tokens)
            return (-overlap, -hit.score, position, hit.id)

        return [hit for _position, hit in sorted(indexed, key=rank)[:limit]]
