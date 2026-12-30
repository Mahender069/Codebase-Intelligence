from __future__ import annotations

import io
import zipfile
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.graph.service import expand_graph, find_symbol, get_callees, get_callers
from app.ingestion.graph import GRAPH_EXTRACTOR_VERSION
from app.ingestion.pipeline import ingest_zip
from app.models import IngestionJobRecord, RepositoryRecord
from app.repositories.ingestion import known_file_hashes, persist_ingestion_result


def _archive(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_graph_persistence_queries_and_incremental_replacement() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    tenant_id = "graph-tenant"
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with session_factory() as session:
            repository = RepositoryRecord(
                id=repository_id,
                tenant_id=tenant_id,
                source_url="https://github.com/example/graph",
                source_type="github_public",
            )
            job = IngestionJobRecord(
                id=str(uuid4()),
                repository_id=repository.id,
                status="queued",
                retry_count=0,
                counts={},
            )
            session.add_all([repository, job])
            await session.commit()

            initial = _archive(
                {
                    "src/a.py": (
                        b"from pkg.helpers import helper\n" b"def value():\n    return helper()\n"
                    ),
                    "src/b.py": b"def helper():\n    return 1\n",
                }
            )
            await persist_ingestion_result(
                session,
                repository,
                job,
                ingest_zip(initial),
                revision="graph-1",
            )
            assert repository.graph_version == GRAPH_EXTRACTOR_VERSION

            assert [
                symbol.name
                for symbol in await find_symbol(
                    session,
                    repository_id=repository.id,
                    tenant_id=tenant_id,
                    name="helper",
                )
            ] == ["helper"]
            callers = await get_callers(
                session,
                repository_id=repository.id,
                tenant_id=tenant_id,
                symbol="helper",
            )
            assert [(edge.source_symbol, edge.path) for edge in callers] == [("value", "src/a.py")]
            callees = await get_callees(
                session,
                repository_id=repository.id,
                tenant_id=tenant_id,
                symbol="value",
            )
            assert [edge.target_symbol for edge in callees] == ["helper"]
            expanded = await expand_graph(
                session,
                repository_id=repository.id,
                tenant_id=tenant_id,
                start_symbols=["value"],
                max_depth=2,
            )
            assert expanded.symbols == ("helper", "value")
            assert len(expanded.edges) == 1
            assert (
                await find_symbol(
                    session,
                    repository_id=repository.id,
                    tenant_id="other-tenant",
                    name="helper",
                )
                == []
            )

            hashes = await known_file_hashes(session, repository.id)
            repository.graph_version = "stale"
            assert await known_file_hashes(session, repository.id) == {}
            repository.graph_version = GRAPH_EXTRACTOR_VERSION
            changed = _archive(
                {
                    "src/a.py": (
                        b"from pkg.helpers import new_helper\n"
                        b"def value():\n    return new_helper()\n"
                    ),
                    "src/b.py": b"def helper():\n    return 1\n",
                }
            )
            await persist_ingestion_result(
                session,
                repository,
                job,
                ingest_zip(changed, known_file_hashes=hashes),
                revision="graph-2",
            )
            callees = await get_callees(
                session,
                repository_id=repository.id,
                tenant_id=tenant_id,
                symbol="value",
            )
            assert [edge.target_symbol for edge in callees] == ["new_helper"]

            deleted = _archive(
                {
                    "src/a.py": (
                        b"from pkg.helpers import new_helper\n"
                        b"def value():\n    return new_helper()\n"
                    )
                }
            )
            await persist_ingestion_result(
                session,
                repository,
                job,
                ingest_zip(
                    deleted, known_file_hashes=await known_file_hashes(session, repository.id)
                ),
                revision="graph-3",
            )
            assert (
                await find_symbol(
                    session,
                    repository_id=repository.id,
                    tenant_id=tenant_id,
                    name="helper",
                )
                == []
            )
    finally:
        await engine.dispose()
