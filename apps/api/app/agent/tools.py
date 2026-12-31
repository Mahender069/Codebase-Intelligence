from __future__ import annotations

import hashlib
import json
import logging
from typing import Protocol

from sqlalchemy import select

from app.agent.types import (
    AgentEvidence,
    AgentToolCall,
    CallGraphCall,
    CodeSearchCall,
    ExpandGraphCall,
    FileCitation,
    FindSymbolCall,
    HistorySearchCall,
)
from app.db.session import AsyncSessionLocal
from app.graph.service import expand_graph, find_symbol, get_callees, get_callers
from app.models import RepositoryRecord
from app.providers.local import LocalHashEmbeddingProvider
from app.providers.mistral import MistralEmbeddingProvider, MistralProviderError
from app.repositories.history import search_repository_history
from app.retrieval.types import RetrievalFilters
from app.services.retrieval import retrieve_repository

MAX_TOOL_EVIDENCE = 8
MAX_EVIDENCE_CHARS = 8_000
logger = logging.getLogger(__name__)


class AgentToolGateway(Protocol):
    async def execute(
        self,
        call: AgentToolCall,
        *,
        tenant_id: str,
        repository_id: str,
    ) -> list[AgentEvidence]: ...


def _evidence_id(source_type: str, identity: str) -> str:
    digest = hashlib.sha256(f"{source_type}:{identity}".encode()).hexdigest()
    return digest[:32]


def _repo_citation_url(repository: RepositoryRecord) -> str | None:
    if repository.source_url.startswith("https://github.com/"):
        return repository.source_url
    return None


class DatabaseAgentToolGateway:
    def __init__(
        self,
        embedding_provider: MistralEmbeddingProvider | LocalHashEmbeddingProvider | None = None,
    ) -> None:
        self._embedding_provider = embedding_provider

    async def execute(
        self,
        call: AgentToolCall,
        *,
        tenant_id: str,
        repository_id: str,
    ) -> list[AgentEvidence]:
        async with AsyncSessionLocal() as session:
            repository = await session.scalar(
                select(RepositoryRecord).where(
                    RepositoryRecord.id == repository_id,
                    RepositoryRecord.tenant_id == tenant_id,
                )
            )
            if repository is None:
                return []
            if isinstance(call, CodeSearchCall):
                mode = "sparse"
                query_vector = None
                embedding_model = None
                if self._embedding_provider is not None:
                    try:
                        vectors, _tokens = await self._embedding_provider.embed_texts([call.query])
                    except MistralProviderError:
                        logger.warning(
                            "Mistral query embedding failed; falling back to sparse search"
                        )
                    else:
                        if vectors:
                            mode = "hybrid"
                            query_vector = vectors[0]
                            embedding_model = self._embedding_provider.embedding_model
                hits = await retrieve_repository(
                    session,
                    query=call.query,
                    tenant_id=tenant_id,
                    repository_id=repository_id,
                    filters=RetrievalFilters(path_prefix=call.path_prefix),
                    query_vector=query_vector,
                    embedding_model=embedding_model,
                    limit=call.limit,
                    mode=mode,
                )
                return [
                    AgentEvidence(
                        evidence_id=_evidence_id(
                            "code",
                            f"{hit.id}:{hit.start_line}:{hit.end_line}",
                        ),
                        source_type="code",
                        title=hit.symbol or hit.path,
                        content=hit.content[:MAX_EVIDENCE_CHARS],
                        source_url=_repo_citation_url(repository),
                        path=hit.path,
                        start_line=hit.start_line,
                        end_line=hit.end_line,
                        score=hit.score,
                    )
                    for hit in hits[:MAX_TOOL_EVIDENCE]
                ]
            if isinstance(call, HistorySearchCall):
                history_hits = await search_repository_history(
                    session,
                    repository_id=repository_id,
                    tenant_id=tenant_id,
                    query=call.query,
                    limit=call.limit,
                )
                return [
                    AgentEvidence(
                        evidence_id=_evidence_id(
                            "history",
                            f"{hit['source_type']}:{hit['source_id']}",
                        ),
                        source_type=str(hit["source_type"]),
                        title=str(hit["title"]),
                        content=str(hit["content"])[:MAX_EVIDENCE_CHARS],
                        source_url=str(hit["source_url"]),
                        score=float(hit["score"]),
                        files=[FileCitation.model_validate(item) for item in hit["files"]],
                    )
                    for hit in history_hits[:MAX_TOOL_EVIDENCE]
                ]
            if isinstance(call, FindSymbolCall):
                symbols = await find_symbol(
                    session,
                    repository_id=repository_id,
                    tenant_id=tenant_id,
                    name=call.name,
                    limit=MAX_TOOL_EVIDENCE,
                )
                return [
                    AgentEvidence(
                        evidence_id=_evidence_id("symbol", symbol.id),
                        source_type="symbol",
                        title=symbol.qualified_name,
                        content=(
                            f"{symbol.kind} {symbol.qualified_name} is declared in "
                            f"{symbol.path}:{symbol.start_line}-{symbol.end_line}."
                        ),
                        source_url=_repo_citation_url(repository),
                        path=symbol.path,
                        start_line=symbol.start_line,
                        end_line=symbol.end_line,
                        score=1,
                    )
                    for symbol in symbols
                ]
            if isinstance(call, CallGraphCall):
                edges = (
                    await get_callers(
                        session,
                        repository_id=repository_id,
                        tenant_id=tenant_id,
                        symbol=call.symbol,
                        limit=MAX_TOOL_EVIDENCE,
                    )
                    if call.tool == "get_callers"
                    else await get_callees(
                        session,
                        repository_id=repository_id,
                        tenant_id=tenant_id,
                        symbol=call.symbol,
                        limit=MAX_TOOL_EVIDENCE,
                    )
                )
                return [
                    AgentEvidence(
                        evidence_id=_evidence_id("graph", edge.id),
                        source_type="graph",
                        title=f"{edge.source_symbol} calls {edge.target_symbol}",
                        content=(
                            f"{edge.source_symbol} calls {edge.target_symbol} in "
                            f"{edge.path}:{edge.line_number}."
                        ),
                        source_url=_repo_citation_url(repository),
                        path=edge.path,
                        start_line=edge.line_number,
                        end_line=edge.line_number,
                        score=1,
                    )
                    for edge in edges
                ]
            if isinstance(call, ExpandGraphCall):
                expansion = await expand_graph(
                    session,
                    repository_id=repository_id,
                    tenant_id=tenant_id,
                    start_symbols=call.symbols,
                    max_depth=call.max_depth,
                    max_nodes=MAX_TOOL_EVIDENCE,
                )
                expanded_edges = expansion.edges
                return [
                    AgentEvidence(
                        evidence_id=_evidence_id("graph", edge.id),
                        source_type="graph",
                        title=f"{edge.source_symbol} {edge.edge_type} {edge.target_symbol}",
                        content=(
                            f"{edge.source_symbol} {edge.edge_type} "
                            f"{edge.target_symbol} in {edge.path}:{edge.line_number}."
                        ),
                        source_url=_repo_citation_url(repository),
                        path=edge.path,
                        start_line=edge.line_number,
                        end_line=edge.line_number,
                        score=1,
                    )
                    for edge in expanded_edges
                ]
        raise ValueError(f"Unsupported agent tool: {call.tool}")


def tool_call_fingerprint(call: AgentToolCall) -> str:
    return json.dumps(call.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
