from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievalFilters:
    language: str | None = None
    path_prefix: str | None = None
    source_type: str | None = None


@dataclass(frozen=True)
class RetrievalHit:
    id: str
    path: str
    content: str
    source_type: str
    language: str | None
    start_line: int | None
    end_line: int | None
    symbol: str | None
    score: float
    channels: tuple[str, ...]
