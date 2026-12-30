from __future__ import annotations

import io
import zipfile
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.ingestion.pipeline import ingest_zip
from app.models import ChunkRecord, IngestionJobRecord, RepositoryRecord
from app.repositories.ingestion import known_file_hashes, persist_ingestion_result


def _archive(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_repository_persistence_skips_unchanged_files_and_removes_deleted_files() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with session_factory() as session:
            repository = RepositoryRecord(
                id=str(uuid4()),
                tenant_id="test-tenant",
                source_url="https://github.com/example/project",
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

            initial_archive = _archive(
                {
                    "src/a.py": b"def value():\n    return 1\n",
                    "src/b.py": b"def other():\n    return 2\n",
                }
            )
            initial_result = ingest_zip(initial_archive)
            await persist_ingestion_result(session, repository, job, initial_result, revision=None)
            initial_ids = set((await session.scalars(select(ChunkRecord.id))).all())
            assert len(initial_ids) == 2

            hashes = await known_file_hashes(session, repository.id)
            unchanged_result = ingest_zip(initial_archive, known_file_hashes=hashes)
            assert unchanged_result.chunks == ()
            assert unchanged_result.files_unchanged == 2
            await persist_ingestion_result(
                session,
                repository,
                job,
                unchanged_result,
                revision=None,
            )
            unchanged_ids = set((await session.scalars(select(ChunkRecord.id))).all())
            assert unchanged_ids == initial_ids

            original_hash = await session.scalar(
                select(ChunkRecord.content_hash).where(
                    ChunkRecord.repository_id == repository.id,
                    ChunkRecord.file_path == "src/a.py",
                )
            )
            old_b_id = await session.scalar(
                select(ChunkRecord.id).where(
                    ChunkRecord.repository_id == repository.id,
                    ChunkRecord.file_path == "src/b.py",
                )
            )
            changed_archive = _archive(
                {
                    "src/a.py": b"def value():\n    return 3\n",
                    "src/b.py": b"def other():\n    return 2\n",
                }
            )
            changed_result = ingest_zip(changed_archive, known_file_hashes=hashes)
            assert changed_result.files_indexed == 1
            assert changed_result.files_unchanged == 1
            await persist_ingestion_result(
                session,
                repository,
                job,
                changed_result,
                revision="commit-2",
            )
            remaining = (
                await session.scalars(
                    select(ChunkRecord).where(ChunkRecord.repository_id == repository.id)
                )
            ).all()
            assert len(remaining) == 2
            changed_row = next(row for row in remaining if row.file_path == "src/a.py")
            unchanged_row = next(row for row in remaining if row.file_path == "src/b.py")
            assert changed_row.content_hash != original_hash
            assert unchanged_row.id == old_b_id

            deleted_result = ingest_zip(
                _archive({"src/a.py": b"def value():\n    return 3\n"}),
                known_file_hashes=await known_file_hashes(session, repository.id),
            )
            await persist_ingestion_result(
                session,
                repository,
                job,
                deleted_result,
                revision="commit-3",
            )
            count = await session.scalar(
                select(func.count())
                .select_from(ChunkRecord)
                .where(ChunkRecord.repository_id == repository.id)
            )
            assert count == 1
    finally:
        await engine.dispose()
