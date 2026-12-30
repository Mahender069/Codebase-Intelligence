from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import TypedDict
from uuid import uuid4

from sqlalchemy import delete, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.history import HistoryDocument, HistorySyncResult
from app.models import (
    ChunkRecord,
    GraphEdgeRecord,
    GraphSymbolRecord,
    RepositoryDocumentFileRecord,
    RepositoryDocumentRecord,
    RepositoryRecord,
)


class HistorySearchHit(TypedDict):
    source_type: str
    source_id: str
    source_url: str
    title: str
    content: str
    author: str | None
    created_at: datetime | None
    score: float
    files: list[dict[str, str]]


def _content_hash(document: HistoryDocument) -> str:
    payload = {
        "source_type": document.source_type,
        "source_id": document.source_id,
        "parent_source_id": document.parent_source_id,
        "source_url": document.source_url,
        "title": document.title,
        "content": document.content,
        "author": document.author,
        "created_at": document.created_at.isoformat() if document.created_at else None,
        "updated_at": document.updated_at.isoformat() if document.updated_at else None,
        "metadata": document.metadata or {},
        "files": [
            {
                "path": file.path,
                "status": file.status,
                "additions": file.additions,
                "deletions": file.deletions,
                "changes": file.changes,
            }
            for file in document.files
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


async def persist_history_sync(
    session: AsyncSession,
    repository: RepositoryRecord,
    result: HistorySyncResult,
) -> None:
    document_ids_by_type: dict[str, set[str]] = {}
    for document in result.documents:
        content_hash = _content_hash(document)
        record = await session.scalar(
            select(RepositoryDocumentRecord).where(
                RepositoryDocumentRecord.repository_id == repository.id,
                RepositoryDocumentRecord.source_type == document.source_type,
                RepositoryDocumentRecord.source_id == document.source_id,
            )
        )
        if record is None:
            record = RepositoryDocumentRecord(
                id=str(uuid4()),
                repository_id=repository.id,
                tenant_id=repository.tenant_id,
                source_type=document.source_type,
                source_id=document.source_id,
                source_url=document.source_url,
                title=document.title,
                content=document.content,
                content_hash=content_hash,
                source_metadata=dict(document.metadata or {}),
                visibility="public",
            )
            session.add(record)
            await session.flush()
            content_changed = True
        else:
            content_changed = record.content_hash != content_hash
            record.tenant_id = repository.tenant_id

        if content_changed:
            record.parent_source_id = document.parent_source_id
            record.source_url = document.source_url
            record.title = document.title
            record.content = document.content
            record.author = document.author
            record.source_created_at = document.created_at
            record.source_updated_at = document.updated_at
            record.content_hash = content_hash
            record.source_metadata = dict(document.metadata or {})
            await session.execute(
                delete(RepositoryDocumentFileRecord).where(
                    RepositoryDocumentFileRecord.document_id == record.id
                )
            )
            for file in document.files:
                session.add(
                    RepositoryDocumentFileRecord(
                        id=str(uuid4()),
                        document_id=record.id,
                        repository_id=repository.id,
                        tenant_id=repository.tenant_id,
                        file_path=file.path,
                        status=file.status,
                        additions=file.additions,
                        deletions=file.deletions,
                        changes=file.changes,
                    )
                )
        record.visibility = "public"
        document_ids_by_type.setdefault(document.source_type, set()).add(record.id)

    for source_type in result.complete_source_types:
        kept_ids = document_ids_by_type.get(source_type, set())
        statement = delete(RepositoryDocumentRecord).where(
            RepositoryDocumentRecord.repository_id == repository.id,
            RepositoryDocumentRecord.source_type == source_type,
        )
        if kept_ids:
            statement = statement.where(RepositoryDocumentRecord.id.not_in(kept_ids))
        await session.execute(statement)

    repository.history_accessible = True


async def delete_repository_history(
    session: AsyncSession,
    repository: RepositoryRecord,
) -> None:
    await session.execute(
        delete(RepositoryDocumentRecord).where(
            RepositoryDocumentRecord.repository_id == repository.id
        )
    )
    repository.history_accessible = False


async def delete_repository_content(
    session: AsyncSession,
    repository: RepositoryRecord,
) -> None:
    await session.execute(
        delete(RepositoryDocumentRecord).where(
            RepositoryDocumentRecord.repository_id == repository.id
        )
    )
    await session.execute(
        delete(GraphEdgeRecord).where(GraphEdgeRecord.repository_id == repository.id)
    )
    await session.execute(
        delete(GraphSymbolRecord).where(GraphSymbolRecord.repository_id == repository.id)
    )
    await session.execute(delete(ChunkRecord).where(ChunkRecord.repository_id == repository.id))
    repository.history_accessible = False
    repository.current_revision = None
    repository.graph_version = None
    repository.last_indexed_at = None


async def search_repository_history(
    session: AsyncSession,
    *,
    repository_id: str,
    tenant_id: str,
    query: str,
    limit: int,
) -> list[HistorySearchHit]:
    search_query = func.plainto_tsquery("simple", query)
    document_vector = func.to_tsvector(
        literal_column("'simple'"),
        func.coalesce(RepositoryDocumentRecord.title, literal_column("''"))
        .op("||")(literal_column("' '"))
        .op("||")(RepositoryDocumentRecord.content),
    )
    rank = func.ts_rank(document_vector, search_query).label("score")
    statement = (
        select(RepositoryDocumentRecord, rank)
        .join(
            RepositoryRecord,
            RepositoryRecord.id == RepositoryDocumentRecord.repository_id,
        )
        .where(
            RepositoryRecord.id == repository_id,
            RepositoryRecord.tenant_id == tenant_id,
            RepositoryRecord.history_enabled.is_(True),
            RepositoryRecord.history_accessible.is_(True),
            RepositoryDocumentRecord.tenant_id == tenant_id,
            RepositoryDocumentRecord.visibility == "public",
            document_vector.op("@@")(search_query),
        )
        .order_by(rank.desc(), RepositoryDocumentRecord.source_created_at.desc().nullslast())
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()
    if not rows:
        return []

    document_ids = [record.id for record, _ in rows]
    file_rows = (
        await session.execute(
            select(RepositoryDocumentFileRecord).where(
                RepositoryDocumentFileRecord.repository_id == repository_id,
                RepositoryDocumentFileRecord.tenant_id == tenant_id,
                RepositoryDocumentFileRecord.document_id.in_(document_ids),
            )
        )
    ).scalars()
    files_by_document: dict[str, list[dict[str, str]]] = {}
    for file in file_rows:
        files_by_document.setdefault(file.document_id, []).append(
            {"path": file.file_path, "status": file.status}
        )

    return [
        {
            "source_type": record.source_type,
            "source_id": record.source_id,
            "source_url": record.source_url,
            "title": record.title,
            "content": record.content,
            "author": record.author,
            "created_at": record.source_created_at,
            "score": float(score),
            "files": files_by_document.get(record.id, []),
        }
        for record, score in rows
    ]
