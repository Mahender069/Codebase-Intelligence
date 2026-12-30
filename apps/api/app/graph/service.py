from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.graph.types import GraphEdge, GraphExpansion, GraphSymbol
from app.models import GraphEdgeRecord, GraphSymbolRecord

MAX_GRAPH_QUERY_LENGTH = 512
MAX_GRAPH_RESULTS = 200
MAX_GRAPH_DEPTH = 5


def _validate_symbol_name(name: str) -> str:
    normalized = name.strip()
    if not normalized or len(normalized) > MAX_GRAPH_QUERY_LENGTH:
        raise ValueError("symbol name must contain between 1 and 512 characters")
    return normalized


def _symbol(record: GraphSymbolRecord) -> GraphSymbol:
    return GraphSymbol(
        id=record.id,
        path=record.file_path,
        name=record.name,
        qualified_name=record.qualified_name,
        kind=record.kind,
        extractor_version=record.extractor_version,
        start_line=record.start_line,
        end_line=record.end_line,
    )


def _edge(record: GraphEdgeRecord) -> GraphEdge:
    return GraphEdge(
        id=record.id,
        path=record.file_path,
        source_symbol=record.source_symbol,
        target_symbol=record.target_symbol,
        edge_type=record.edge_type,
        extractor_version=record.extractor_version,
        line_number=record.line_number,
    )


async def find_symbol(
    session: AsyncSession,
    *,
    repository_id: str,
    tenant_id: str,
    name: str,
    limit: int = 20,
) -> list[GraphSymbol]:
    normalized = _validate_symbol_name(name)
    if limit <= 0 or limit > MAX_GRAPH_RESULTS:
        raise ValueError("limit must be between 1 and 200")
    records = await session.scalars(
        select(GraphSymbolRecord)
        .where(
            GraphSymbolRecord.repository_id == repository_id,
            GraphSymbolRecord.tenant_id == tenant_id,
            or_(
                GraphSymbolRecord.name == normalized,
                GraphSymbolRecord.qualified_name == normalized,
            ),
        )
        .order_by(
            GraphSymbolRecord.file_path,
            GraphSymbolRecord.start_line,
            GraphSymbolRecord.id,
        )
        .limit(limit)
    )
    return [_symbol(record) for record in records]


async def get_callers(
    session: AsyncSession,
    *,
    repository_id: str,
    tenant_id: str,
    symbol: str,
    limit: int = 20,
) -> list[GraphEdge]:
    normalized = _validate_symbol_name(symbol)
    if limit <= 0 or limit > MAX_GRAPH_RESULTS:
        raise ValueError("limit must be between 1 and 200")
    suffix = f".{normalized}"
    records = await session.scalars(
        select(GraphEdgeRecord)
        .where(
            GraphEdgeRecord.repository_id == repository_id,
            GraphEdgeRecord.tenant_id == tenant_id,
            GraphEdgeRecord.edge_type == "call",
            or_(
                GraphEdgeRecord.target_symbol == normalized,
                func.substr(GraphEdgeRecord.target_symbol, -len(suffix)) == suffix,
            ),
        )
        .order_by(GraphEdgeRecord.file_path, GraphEdgeRecord.line_number, GraphEdgeRecord.id)
        .limit(limit)
    )
    return [_edge(record) for record in records]


async def get_callees(
    session: AsyncSession,
    *,
    repository_id: str,
    tenant_id: str,
    symbol: str,
    limit: int = 20,
) -> list[GraphEdge]:
    normalized = _validate_symbol_name(symbol)
    if limit <= 0 or limit > MAX_GRAPH_RESULTS:
        raise ValueError("limit must be between 1 and 200")
    suffix = f".{normalized}"
    records = await session.scalars(
        select(GraphEdgeRecord)
        .where(
            GraphEdgeRecord.repository_id == repository_id,
            GraphEdgeRecord.tenant_id == tenant_id,
            GraphEdgeRecord.edge_type == "call",
            or_(
                GraphEdgeRecord.source_symbol == normalized,
                func.substr(GraphEdgeRecord.source_symbol, -len(suffix)) == suffix,
            ),
        )
        .order_by(GraphEdgeRecord.file_path, GraphEdgeRecord.line_number, GraphEdgeRecord.id)
        .limit(limit)
    )
    return [_edge(record) for record in records]


def _source_conditions(frontier: set[str]) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    for symbol in sorted(frontier):
        suffix = f".{symbol}"
        conditions.extend(
            (
                GraphEdgeRecord.source_symbol == symbol,
                func.substr(GraphEdgeRecord.source_symbol, -len(suffix)) == suffix,
            )
        )
    return conditions


async def expand_graph(
    session: AsyncSession,
    *,
    repository_id: str,
    tenant_id: str,
    start_symbols: Sequence[str],
    max_depth: int = 2,
    max_nodes: int = 50,
    edge_types: Sequence[str] = ("call",),
) -> GraphExpansion:
    starts = {_validate_symbol_name(symbol) for symbol in start_symbols}
    if not starts or len(starts) > 20:
        raise ValueError("provide between 1 and 20 starting symbols")
    if max_depth <= 0 or max_depth > MAX_GRAPH_DEPTH:
        raise ValueError("max_depth must be between 1 and 5")
    if max_nodes <= 0 or max_nodes > MAX_GRAPH_RESULTS:
        raise ValueError("max_nodes must be between 1 and 200")
    selected_types = set(edge_types)
    if not selected_types or not selected_types.issubset({"call", "import"}):
        raise ValueError("edge_types may contain only call and import")

    visited = set(starts)
    frontier = set(starts)
    edges: dict[str, GraphEdge] = {}
    truncated = False
    for _depth in range(max_depth):
        if not frontier or len(edges) >= max_nodes:
            break
        statement = (
            select(GraphEdgeRecord)
            .where(
                GraphEdgeRecord.repository_id == repository_id,
                GraphEdgeRecord.tenant_id == tenant_id,
                GraphEdgeRecord.edge_type.in_(selected_types),
                or_(*_source_conditions(frontier)),
            )
            .order_by(
                GraphEdgeRecord.file_path,
                GraphEdgeRecord.line_number,
                GraphEdgeRecord.id,
            )
            .limit(max_nodes - len(edges) + 1)
        )
        records = list(await session.scalars(statement))
        if len(records) > max_nodes - len(edges):
            records = records[: max_nodes - len(edges)]
            truncated = True
        next_frontier: set[str] = set()
        for record in records:
            edges.setdefault(record.id, _edge(record))
            if record.target_symbol not in visited:
                visited.add(record.target_symbol)
                next_frontier.add(record.target_symbol)
        frontier = next_frontier
        if truncated:
            break

    return GraphExpansion(
        symbols=tuple(sorted(visited)),
        edges=tuple(edges.values()),
        truncated=truncated,
    )
