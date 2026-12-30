from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GraphSymbol:
    id: str
    path: str
    name: str
    qualified_name: str
    kind: str
    extractor_version: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class GraphEdge:
    id: str
    path: str
    source_symbol: str
    target_symbol: str
    edge_type: str
    extractor_version: str
    line_number: int


@dataclass(frozen=True)
class GraphExpansion:
    symbols: tuple[str, ...]
    edges: tuple[GraphEdge, ...]
    truncated: bool
