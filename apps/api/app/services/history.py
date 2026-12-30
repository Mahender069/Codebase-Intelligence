from __future__ import annotations

from app.db.session import AsyncSessionLocal
from app.repositories.history import HistorySearchHit, search_repository_history


async def search_history(
    *,
    repository_id: str,
    query: str,
    limit: int,
    tenant_id: str = "default",
) -> list[HistorySearchHit]:
    normalized_query = query.strip()
    if not normalized_query:
        raise ValueError("query must not be empty")
    async with AsyncSessionLocal() as session:
        return await search_repository_history(
            session,
            repository_id=repository_id,
            tenant_id=tenant_id,
            query=normalized_query,
            limit=limit,
        )
