from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.graph import GRAPH_EXTRACTOR_VERSION, ExtractedEdge, ExtractedSymbol
from app.ingestion.pipeline import IngestionResult
from app.models import (
    ChunkRecord,
    GraphEdgeRecord,
    GraphSymbolRecord,
    IngestionJobRecord,
    RepositoryRecord,
)


async def get_or_create_repository(
    session: AsyncSession,
    *,
    tenant_id: str,
    source_url: str,
    source_type: str,
) -> RepositoryRecord:
    statement = select(RepositoryRecord).where(
        RepositoryRecord.tenant_id == tenant_id,
        RepositoryRecord.source_url == source_url,
    )
    repository = await session.scalar(statement)
    if repository is not None:
        return repository
    repository = RepositoryRecord(
        id=str(uuid4()),
        tenant_id=tenant_id,
        source_url=source_url,
        source_type=source_type,
    )
    session.add(repository)
    await session.flush()
    return repository


async def create_ingestion_job(
    session: AsyncSession,
    repository: RepositoryRecord,
) -> tuple[IngestionJobRecord, bool]:
    active_job = await session.scalar(
        select(IngestionJobRecord)
        .where(
            IngestionJobRecord.repository_id == repository.id,
            IngestionJobRecord.status.in_(("queued", "running", "retrying")),
        )
        .order_by(IngestionJobRecord.created_at.desc())
        .limit(1)
    )
    if active_job is not None:
        return active_job, False
    job = IngestionJobRecord(
        id=str(uuid4()),
        repository_id=repository.id,
        status="queued",
        retry_count=0,
        counts={},
    )
    session.add(job)
    await session.flush()
    return job, True


async def get_job(
    session: AsyncSession,
    job_id: str,
) -> IngestionJobRecord | None:
    return await session.get(IngestionJobRecord, job_id)


async def known_file_hashes(session: AsyncSession, repository_id: str) -> dict[str, str]:
    repository = await session.get(RepositoryRecord, repository_id)
    if repository is None or repository.graph_version != GRAPH_EXTRACTOR_VERSION:
        return {}
    statement = (
        select(ChunkRecord.file_path, ChunkRecord.source_hash)
        .where(
            ChunkRecord.repository_id == repository_id,
            ChunkRecord.source_hash.is_not(None),
        )
        .distinct()
    )
    rows = (await session.execute(statement)).all()
    return {path: digest for path, digest in rows if digest is not None}


async def persist_ingestion_result(
    session: AsyncSession,
    repository: RepositoryRecord,
    job: IngestionJobRecord,
    result: IngestionResult,
    *,
    revision: str | None,
    embedding_vectors: Sequence[Sequence[float]] | None = None,
    embedding_model: str | None = None,
    embedding_dimensions: int | None = None,
    commit: bool = True,
) -> None:
    if embedding_vectors is not None:
        if len(embedding_vectors) != len(result.chunks):
            raise ValueError("Embedding vector count must match the ingested chunks")
        if not embedding_model or embedding_dimensions is None:
            raise ValueError("Embedding model and dimensions are required with vectors")
        if any(len(vector) != embedding_dimensions for vector in embedding_vectors):
            raise ValueError("Embedding vector dimensions do not match the configured model")
    vectors_by_chunk = (
        {chunk: vector for chunk, vector in zip(result.chunks, embedding_vectors, strict=True)}
        if embedding_vectors is not None
        else {}
    )
    created_chunks: list[tuple[str, Sequence[float]]] = []
    existing_paths = set(
        (
            await session.scalars(
                select(ChunkRecord.file_path).where(ChunkRecord.repository_id == repository.id)
            )
        ).all()
    )
    file_records = {file.path: file for file in result.files}
    existing_graph_paths = set(
        (
            await session.scalars(
                select(GraphSymbolRecord.file_path).where(
                    GraphSymbolRecord.repository_id == repository.id
                )
            )
        ).all()
    )
    existing_graph_paths.update(
        (
            await session.scalars(
                select(GraphEdgeRecord.file_path).where(
                    GraphEdgeRecord.repository_id == repository.id
                )
            )
        ).all()
    )
    graph_symbols_by_path: dict[str, list[ExtractedSymbol]] = {}
    graph_edges_by_path: dict[str, list[ExtractedEdge]] = {}
    for symbol in result.graph_symbols:
        graph_symbols_by_path.setdefault(symbol.path, []).append(symbol)
    for edge in result.graph_edges:
        graph_edges_by_path.setdefault(edge.path, []).append(edge)

    for path in existing_paths - file_records.keys():
        await session.execute(
            delete(ChunkRecord).where(
                ChunkRecord.repository_id == repository.id,
                ChunkRecord.file_path == path,
            )
        )
    for path in existing_graph_paths - file_records.keys():
        await session.execute(
            delete(GraphEdgeRecord).where(
                GraphEdgeRecord.repository_id == repository.id,
                GraphEdgeRecord.file_path == path,
            )
        )
        await session.execute(
            delete(GraphSymbolRecord).where(
                GraphSymbolRecord.repository_id == repository.id,
                GraphSymbolRecord.file_path == path,
            )
        )

    chunks_by_path: dict[str, list] = {}
    for chunk in result.chunks:
        chunks_by_path.setdefault(chunk.path, []).append(chunk)

    for file in result.files:
        if file.status == "unchanged":
            continue
        await session.execute(
            delete(GraphEdgeRecord).where(
                GraphEdgeRecord.repository_id == repository.id,
                GraphEdgeRecord.file_path == file.path,
            )
        )
        await session.execute(
            delete(GraphSymbolRecord).where(
                GraphSymbolRecord.repository_id == repository.id,
                GraphSymbolRecord.file_path == file.path,
            )
        )
        await session.execute(
            delete(ChunkRecord).where(
                ChunkRecord.repository_id == repository.id,
                ChunkRecord.file_path == file.path,
            )
        )
        if file.status != "indexed":
            continue
        for symbol in graph_symbols_by_path.get(file.path, []):
            session.add(
                GraphSymbolRecord(
                    id=str(uuid4()),
                    repository_id=repository.id,
                    tenant_id=repository.tenant_id,
                    file_path=symbol.path,
                    name=symbol.name,
                    qualified_name=symbol.qualified_name,
                    kind=symbol.kind,
                    extractor_version=GRAPH_EXTRACTOR_VERSION,
                    start_line=symbol.start_line,
                    end_line=symbol.end_line,
                )
            )
        for edge in graph_edges_by_path.get(file.path, []):
            session.add(
                GraphEdgeRecord(
                    id=str(uuid4()),
                    repository_id=repository.id,
                    tenant_id=repository.tenant_id,
                    file_path=edge.path,
                    source_symbol=edge.source_symbol,
                    target_symbol=edge.target_symbol,
                    edge_type=edge.edge_type,
                    extractor_version=GRAPH_EXTRACTOR_VERSION,
                    line_number=edge.line_number,
                )
            )
        for chunk in chunks_by_path.get(file.path, []):
            vector = vectors_by_chunk.get(chunk)
            chunk_id = str(uuid4())
            session.add(
                ChunkRecord(
                    id=chunk_id,
                    repository_id=repository.id,
                    tenant_id=repository.tenant_id,
                    content=chunk.content,
                    source_type=repository.source_type,
                    file_path=chunk.path,
                    language=chunk.language,
                    chunk_metadata={
                        "symbol": chunk.symbol,
                        "parser": chunk.parser,
                        "chunker": chunk.chunker,
                        "source_hash": chunk.source_hash,
                    },
                    repo_url=repository.source_url,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    content_hash=chunk.content_hash,
                    source_hash=chunk.source_hash,
                    symbol=chunk.symbol,
                    parser=chunk.parser,
                    chunker=chunk.chunker,
                    embedding_model=embedding_model if vector is not None else None,
                    embedding_dimensions=embedding_dimensions if vector is not None else None,
                )
            )
            if vector is not None:
                created_chunks.append((chunk_id, vector))

    if created_chunks:
        await session.flush()
        for chunk_id, vector in created_chunks:
            await session.execute(
                text(
                    "UPDATE chunks SET embedding = CAST(:embedding AS vector) "
                    "WHERE id = :chunk_id"
                ),
                {
                    "embedding": "[" + ",".join(repr(float(value)) for value in vector) + "]",
                    "chunk_id": chunk_id,
                },
            )

    repository.current_revision = revision
    repository.graph_version = GRAPH_EXTRACTOR_VERSION
    repository.last_indexed_at = datetime.now(timezone.utc)
    job.status = "completed"
    job.error_code = None
    job.revision = revision
    job.completed_at = datetime.now(timezone.utc)
    job.counts = {
        "files_seen": result.files_seen,
        "files_indexed": result.files_indexed,
        "files_unchanged": result.files_unchanged,
        "files_skipped": result.files_skipped,
        "chunks_stored": len(result.chunks),
        "graph_symbols_stored": len(result.graph_symbols),
        "graph_edges_stored": len(result.graph_edges),
        "graph_truncated_files": result.graph_truncated_files,
        "skip_reasons": dict(result.skip_reasons),
    }
    if embedding_vectors is not None:
        job.counts = {
            **job.counts,
            "embedding_model": embedding_model,
            "embedding_dimensions": embedding_dimensions,
            "chunks_embedded": len(embedding_vectors),
        }
    if commit:
        await session.commit()
