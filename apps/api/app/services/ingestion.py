from __future__ import annotations

import logging
import os
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import settings
from app.core.metrics import metrics
from app.db.session import AsyncSessionLocal
from app.ingestion.history import (
    GitHubHistoryUnavailableError,
    HistorySyncResult,
    fetch_public_github_history,
)
from app.ingestion.pipeline import MAX_ARCHIVE_BYTES, Chunk, ingest_zip
from app.ingestion.sources import (
    PublicGitHubRepositoryUnavailableError,
    fetch_public_github_zip,
    parse_public_github_url,
)
from app.models import IngestionJobRecord, RepositoryRecord
from app.providers.mistral import build_embedding_provider
from app.repositories.history import (
    delete_repository_content,
    delete_repository_history,
    persist_history_sync,
)
from app.repositories.ingestion import (
    create_ingestion_job,
    get_job,
    get_or_create_repository,
    known_file_hashes,
    persist_ingestion_result,
)
from app.workers.queue import publish_ingestion_job

logger = logging.getLogger(__name__)


class IngestionQueueUnavailableError(RuntimeError):
    """Raised when an ingestion job cannot be durably queued."""


async def enqueue_public_repository(
    repo_url: str,
    *,
    include_history: bool = False,
    tenant_id: str = "default",
) -> dict[str, Any]:
    source = parse_public_github_url(repo_url)
    return await _enqueue_source(
        source.canonical_url,
        "github_public",
        include_history=include_history,
        tenant_id=tenant_id,
    )


async def enqueue_zip_archive(
    chunks: AsyncIterator[bytes],
    *,
    tenant_id: str = "default",
) -> dict[str, Any]:
    archive_id = str(uuid.uuid4())
    staging_dir = Path(settings.ingestion_staging_dir).resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    archive_path = staging_dir / f"{archive_id}.zip"
    partial_path = staging_dir / f"{archive_id}.part"
    total_bytes = 0
    try:
        descriptor = os.open(partial_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as staged:
            async for chunk in chunks:
                total_bytes += len(chunk)
                if total_bytes > MAX_ARCHIVE_BYTES:
                    raise ValueError("ZIP archive exceeds the upload size limit")
                staged.write(chunk)
        if total_bytes == 0 or not zipfile.is_zipfile(partial_path):
            raise ValueError("Uploaded file is not a valid ZIP archive")
        os.replace(partial_path, archive_path)
        try:
            return await _enqueue_source(
                f"zip://{archive_id}",
                "zip_upload",
                archive_path,
                tenant_id=tenant_id,
            )
        except Exception:
            archive_path.unlink(missing_ok=True)
            raise
    except Exception:
        partial_path.unlink(missing_ok=True)
        raise


async def _enqueue_source(
    source_url: str,
    source_type: str,
    staged_archive: Path | None = None,
    *,
    include_history: bool = False,
    tenant_id: str = "default",
) -> dict[str, Any]:
    async with AsyncSessionLocal() as session:
        repository = await get_or_create_repository(
            session,
            tenant_id=tenant_id,
            source_url=source_url,
            source_type=source_type,
        )
        repository.history_enabled = include_history
        job, created = await create_ingestion_job(session, repository)
        job_id = job.id
        job_status = job.status
        await session.commit()

    if job_status == "queued":
        try:
            await publish_ingestion_job(job_id)
        except Exception as error:
            async with AsyncSessionLocal() as session:
                stored_job = await get_job(session, job_id)
                if stored_job is not None and (created or stored_job.status == "queued"):
                    stored_job.status = "failed"
                    stored_job.error_code = "queue_unavailable"
                    stored_job.completed_at = datetime.now(timezone.utc)
                    await session.commit()
            if staged_archive is not None:
                staged_archive.unlink(missing_ok=True)
            raise IngestionQueueUnavailableError(
                "Ingestion queue is unavailable; the job was marked failed"
            ) from error

    return {
        "job_id": job_id,
        "repository_id": repository.id,
        "status": job_status,
        "queued": int(job_status == "queued"),
    }


async def reindex_repository(
    repository_id: str,
    *,
    tenant_id: str,
) -> dict[str, Any] | None:
    async with AsyncSessionLocal() as session:
        repository = await session.scalar(
            select(RepositoryRecord).where(
                RepositoryRecord.id == repository_id,
                RepositoryRecord.tenant_id == tenant_id,
            )
        )
        if repository is None:
            return None
        job, created = await create_ingestion_job(session, repository)
        job_id = job.id
        job_status = job.status
        await session.commit()

    if job_status == "queued":
        try:
            await publish_ingestion_job(job_id)
        except Exception as error:
            async with AsyncSessionLocal() as session:
                stored_job = await get_job(session, job_id)
                if stored_job is not None and (created or stored_job.status == "queued"):
                    stored_job.status = "failed"
                    stored_job.error_code = "queue_unavailable"
                    stored_job.completed_at = datetime.now(timezone.utc)
                    await session.commit()
            raise IngestionQueueUnavailableError(
                "Ingestion queue is unavailable; the job was marked failed"
            ) from error

    return {
        "job_id": job_id,
        "repository_id": repository_id,
        "status": job_status,
        "queued": int(job_status == "queued"),
    }


async def get_ingestion_status(
    job_id: str,
    *,
    tenant_id: str | None = None,
) -> dict[str, Any] | None:
    async with AsyncSessionLocal() as session:
        if tenant_id is None:
            job = await get_job(session, job_id)
        else:
            job = await session.scalar(
                select(IngestionJobRecord)
                .join(RepositoryRecord, RepositoryRecord.id == IngestionJobRecord.repository_id)
                .where(
                    IngestionJobRecord.id == job_id,
                    RepositoryRecord.tenant_id == tenant_id,
                )
            )
        if job is None:
            return None
        return {
            "job_id": job.id,
            "repository_id": job.repository_id,
            "status": job.status,
            "chunks": job.counts.get("chunks_stored", 0),
            "stored": job.counts.get("chunks_stored", 0),
            "crawled": job.counts.get("files_seen", 0),
            "stage": job.status,
            "error_code": job.error_code,
            "counts": job.counts,
        }


def _embedding_text(chunk: Chunk) -> str:
    return (
        f"File: {chunk.path}\n" f"Lines: {chunk.start_line}-{chunk.end_line}\n" f"{chunk.content}"
    )


async def process_ingestion_job(job_id: str) -> None:
    async with AsyncSessionLocal() as session:
        job = await get_job(session, job_id)
        if job is None or job.status in {"completed", "failed"}:
            return
        repository = await session.get(RepositoryRecord, job.repository_id)
        if repository is None:
            raise ValueError("Ingestion job references a missing repository")
        source_type = repository.source_type
        source_url = repository.source_url
        history_enabled = repository.history_enabled
        if source_type == "github_public":
            source = parse_public_github_url(source_url)
            archive_path = None
        elif source_type == "zip_upload" and source_url.startswith("zip://"):
            archive_id = str(uuid.UUID(source_url.removeprefix("zip://")))
            archive_path = Path(settings.ingestion_staging_dir).resolve() / f"{archive_id}.zip"
            source = None
        else:
            raise ValueError("Ingestion source type is unsupported")
        hashes = await known_file_hashes(session, repository.id)
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        await session.commit()
        repository_id = repository.id

    if source is not None:
        try:
            archive = await fetch_public_github_zip(source)
        except PublicGitHubRepositoryUnavailableError:
            async with AsyncSessionLocal() as session:
                job = await get_job(session, job_id)
                repository = await session.get(RepositoryRecord, repository_id)
                if job is None or repository is None:
                    raise ValueError("Ingestion job disappeared while marking source unavailable")
                await delete_repository_content(session, repository)
                job.status = "failed"
                job.error_code = "source_unavailable"
                job.completed_at = datetime.now(timezone.utc)
                await session.commit()
            metrics.increment(
                "ingestion_jobs_total",
                labels={"status": "failed_source_unavailable"},
            )
            return
        history_result: HistorySyncResult | None = None
        history_unavailable = False
        if history_enabled:
            try:
                history_result = await fetch_public_github_history(source)
            except GitHubHistoryUnavailableError:
                history_unavailable = True
    elif archive_path is not None:
        if not archive_path.is_file() or archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Staged ZIP archive is unavailable or exceeds the size limit")
        archive = archive_path.read_bytes()
        history_result = None
        history_unavailable = False
    else:
        raise ValueError("Ingestion archive source is unavailable")
    result = ingest_zip(archive, known_file_hashes=hashes)
    embedding_provider = build_embedding_provider(settings)
    embedding_vectors = None
    embedding_tokens: int | None = None
    if result.chunks and embedding_provider is not None:
        embedding_vectors, embedding_tokens = await embedding_provider.embed_texts(
            [_embedding_text(chunk) for chunk in result.chunks]
        )
    async with AsyncSessionLocal() as session:
        job = await get_job(session, job_id)
        repository = await session.get(RepositoryRecord, repository_id)
        if job is None or repository is None:
            raise ValueError("Ingestion job disappeared before persistence")
        if repository.source_type != source_type or repository.source_url != source_url:
            raise ValueError("Ingestion repository changed while the job was running")
        await persist_ingestion_result(
            session,
            repository,
            job,
            result,
            revision=None,
            embedding_vectors=embedding_vectors,
            embedding_model=embedding_provider.embedding_model
            if embedding_provider is not None
            else None,
            embedding_dimensions=embedding_provider.embedding_dimensions
            if embedding_provider is not None
            else None,
            commit=False,
        )
        if embedding_provider is not None and embedding_vectors is not None:
            job.counts = {
                **job.counts,
                "embedding_tokens": embedding_tokens,
            }
        elif result.chunks:
            logger.warning(
                "Ingestion job %s stored chunks without embeddings because "
                "MISTRAL_API_KEY is not configured",
                job_id,
            )
            job.counts = {
                **job.counts,
                "embedding_skipped": len(result.chunks),
            }
        if history_result is not None and repository.history_enabled:
            await persist_history_sync(session, repository, history_result)
            job.counts = {
                **job.counts,
                "history_documents_stored": len(history_result.documents),
                "history_truncated": int(history_result.truncated),
            }
        elif history_unavailable or history_result is not None:
            await delete_repository_history(session, repository)
            if history_unavailable:
                job.counts = {**job.counts, "history_unavailable": 1}
        await session.commit()
    metrics.increment("ingestion_jobs_total", labels={"status": "completed"})
    if archive_path is not None:
        archive_path.unlink(missing_ok=True)


async def record_ingestion_failure(
    job_id: str,
    error_code: str,
    terminal: bool,
) -> None:
    async with AsyncSessionLocal() as session:
        job = await get_job(session, job_id)
        if job is None:
            return
        job.error_code = error_code
        if terminal:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
        else:
            job.status = "retrying"
            job.retry_count += 1
        await session.commit()
        metrics.increment(
            "ingestion_jobs_total",
            labels={"status": "failed" if terminal else "retrying"},
        )
        if terminal:
            repository = await session.get(RepositoryRecord, job.repository_id)
            if repository is not None and repository.source_url.startswith("zip://"):
                archive_id = str(uuid.UUID(repository.source_url.removeprefix("zip://")))
                archive_path = Path(settings.ingestion_staging_dir).resolve() / f"{archive_id}.zip"
                archive_path.unlink(missing_ok=True)
