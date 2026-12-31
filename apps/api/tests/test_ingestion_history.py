from __future__ import annotations

import io
import zipfile
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.ingestion.history import (
    GitHubHistoryUnavailableError,
    HistoryDocument,
    HistoryFile,
    HistorySyncResult,
    fetch_public_github_history,
)
from app.ingestion.sources import parse_public_github_url
from app.models import (
    ChunkRecord,
    IngestionJobRecord,
    RepositoryDocumentFileRecord,
    RepositoryDocumentRecord,
    RepositoryRecord,
)
from app.repositories.history import (
    delete_repository_history,
    persist_history_sync,
)
from app.services import ingestion as ingestion_service

BASE = "https://api.github.com/repos/example/project"


def _issue(number: int, *, is_pull_request: bool = False, body: str = "ordinary history") -> dict:
    issue = {
        "number": number,
        "title": f"History item {number}",
        "body": body,
        "html_url": f"https://github.com/example/project/issues/{number}",
        "user": {"login": "contributor"},
        "created_at": "2024-01-02T03:04:05Z",
        "updated_at": "2024-01-03T03:04:05Z",
        "comments": 1 if number == 1 and not is_pull_request else 0,
    }
    if is_pull_request:
        issue["pull_request"] = {"url": f"{BASE}/pulls/{number}"}
    return issue


def _handler_for(responses: dict[str, object], requests: list[httpx.Request]):
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert "Authorization" not in request.headers
        payload = responses.get(str(request.url).split("?", maxsplit=1)[0])
        if isinstance(payload, Exception):
            raise payload
        if payload is None:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json=payload, request=request)

    return handle


def _source_archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("source.py", "def useful():\n    return True\n")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_history_fetch_collects_issues_pull_requests_comments_commits_and_files() -> None:
    responses: dict[str, object] = {
        f"{BASE}/issues": [_issue(1), _issue(2, is_pull_request=True)],
        f"{BASE}/issues/1/comments": [
            {
                "id": 11,
                "body": "The original report includes a useful reproduction.",
                "html_url": "https://github.com/example/project/issues/1#issuecomment-11",
                "user": {"login": "reviewer"},
                "created_at": "2024-01-04T03:04:05Z",
                "updated_at": "2024-01-04T03:04:05Z",
            }
        ],
        f"{BASE}/pulls/2/files": [
            {
                "filename": "src/fix.py",
                "status": "modified",
                "additions": 4,
                "deletions": 2,
                "changes": 6,
            }
        ],
        f"{BASE}/pulls/2/comments": [
            {
                "id": 22,
                "body": "This branch needs a boundary check.",
                "path": "src/fix.py",
                "html_url": "https://github.com/example/project/pull/2#discussion_r22",
                "user": {"login": "reviewer"},
                "created_at": "2024-01-05T03:04:05Z",
                "updated_at": "2024-01-05T03:04:05Z",
            }
        ],
        f"{BASE}/commits": [
            {"sha": "abc123", "html_url": "https://github.com/example/project/commit/abc123"}
        ],
        f"{BASE}/commits/abc123": {
            "commit": {
                "message": "Fix the boundary check\n\nInclude the maximum value.",
                "author": {"name": "Commit Author", "date": "2024-01-06T03:04:05Z"},
            },
            "author": {"login": "contributor"},
            "html_url": "https://github.com/example/project/commit/abc123",
            "files": [
                {
                    "filename": "src/fix.py",
                    "status": "modified",
                    "additions": 2,
                    "deletions": 1,
                    "changes": 3,
                }
            ],
        },
    }
    requests: list[httpx.Request] = []
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler_for(responses, requests)))

    try:
        result = await fetch_public_github_history(
            parse_public_github_url("https://github.com/example/project"),
            client=client,
        )
    finally:
        await client.aclose()

    types = {document.source_type for document in result.documents}
    assert types == {
        "issue",
        "pull_request",
        "issue_comment",
        "pull_request_comment",
        "commit",
    }
    pull_request = next(doc for doc in result.documents if doc.source_type == "pull_request")
    assert pull_request.files[0].path == "src/fix.py"
    assert pull_request.files[0].changes == 6
    review_comment = next(
        doc for doc in result.documents if doc.source_type == "pull_request_comment"
    )
    assert review_comment.files[0].path == "src/fix.py"
    assert result.complete_source_types == (
        "commit",
        "issue",
        "issue_comment",
        "pull_request",
        "pull_request_comment",
    )
    assert len(requests) == 6


@pytest.mark.asyncio
async def test_history_fetch_skips_secret_bearing_documents_and_disables_pruning() -> None:
    responses: dict[str, object] = {
        f"{BASE}/issues": [
            {
                **_issue(1, body='api_key = "0123456789abcdef"'),
                "comments": 0,
            }
        ],
        f"{BASE}/commits": [],
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler_for(responses, [])))
    try:
        result = await fetch_public_github_history(
            parse_public_github_url("https://github.com/example/project"),
            client=client,
        )
    finally:
        await client.aclose()

    assert not result.documents
    assert "issue" not in result.complete_source_types
    assert result.truncated is True


@pytest.mark.asyncio
async def test_history_fetch_rejects_malformed_payload_and_reports_not_found() -> None:
    source = parse_public_github_url("https://github.com/example/project")
    bad_client = httpx.AsyncClient(
        transport=httpx.MockTransport(_handler_for({f"{BASE}/issues": {"items": []}}, []))
    )
    try:
        with pytest.raises(ValueError, match="invalid issue list"):
            await fetch_public_github_history(source, client=bad_client)
    finally:
        await bad_client.aclose()

    missing_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(404, request=request))
    )
    try:
        with pytest.raises(GitHubHistoryUnavailableError):
            await fetch_public_github_history(source, client=missing_client)
    finally:
        await missing_client.aclose()


@pytest.mark.asyncio
async def test_missing_comment_resource_does_not_mark_repository_unavailable() -> None:
    source = parse_public_github_url("https://github.com/example/project")
    responses: dict[str, object] = {
        f"{BASE}/issues": [_issue(1)],
        f"{BASE}/commits": [],
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler_for(responses, [])))
    try:
        result = await fetch_public_github_history(source, client=client)
    finally:
        await client.aclose()

    assert [document.source_type for document in result.documents] == ["issue"]
    assert "issue" in result.complete_source_types
    assert "issue_comment" not in result.complete_source_types
    assert result.truncated is True


@pytest.mark.asyncio
async def test_history_fetch_marks_capped_issue_snapshot_incomplete() -> None:
    responses: dict[str, object] = {
        f"{BASE}/issues": [{**_issue(number), "comments": 0} for number in range(1, 51)],
        f"{BASE}/commits": [],
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler_for(responses, [])))
    try:
        result = await fetch_public_github_history(
            parse_public_github_url("https://github.com/example/project"),
            client=client,
        )
    finally:
        await client.aclose()

    assert result.truncated is True
    assert "issue" not in result.complete_source_types
    assert "issue_comment" not in result.complete_source_types
    assert len(result.documents) == 50


@pytest.mark.asyncio
async def test_history_persistence_is_idempotent_and_prunes_only_complete_types() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with session_factory() as session:
            repository = RepositoryRecord(
                id=repository_id,
                tenant_id="test-tenant",
                source_url="https://github.com/example/project",
                source_type="github_public",
                history_enabled=True,
            )
            session.add(repository)
            await session.commit()

            first = HistoryDocument(
                source_type="issue",
                source_id="1",
                parent_source_id=None,
                source_url="https://github.com/example/project/issues/1",
                title="Original report",
                content="Reproduction details",
                author="reporter",
                created_at=None,
                updated_at=None,
            )
            obsolete = HistoryDocument(
                source_type="issue",
                source_id="2",
                parent_source_id=None,
                source_url="https://github.com/example/project/issues/2",
                title="Obsolete report",
                content="Old details",
                author=None,
                created_at=None,
                updated_at=None,
            )
            commit = HistoryDocument(
                source_type="commit",
                source_id="abc123",
                parent_source_id=None,
                source_url="https://github.com/example/project/commit/abc123",
                title="Fix boundary",
                content="Correct the boundary check",
                author="developer",
                created_at=None,
                updated_at=None,
                files=(HistoryFile("src/fix.py", "modified", 2, 1, 3),),
            )
            await persist_history_sync(
                session,
                repository,
                HistorySyncResult(
                    (first, obsolete, commit),
                    ("issue", "commit"),
                    False,
                ),
            )
            await session.commit()

            initial_ids = set(
                (
                    await session.scalars(
                        select(RepositoryDocumentRecord.id).where(
                            RepositoryDocumentRecord.repository_id == repository_id
                        )
                    )
                ).all()
            )
            assert len(initial_ids) == 3
            assert (
                await session.scalar(
                    select(RepositoryDocumentFileRecord.file_path).where(
                        RepositoryDocumentFileRecord.repository_id == repository_id
                    )
                )
                == "src/fix.py"
            )
            original_file_id = await session.scalar(
                select(RepositoryDocumentFileRecord.id).where(
                    RepositoryDocumentFileRecord.repository_id == repository_id
                )
            )
            await persist_history_sync(
                session,
                repository,
                HistorySyncResult((first, obsolete, commit), ("issue", "commit"), False),
            )
            await session.commit()
            assert (
                await session.scalar(
                    select(RepositoryDocumentFileRecord.id).where(
                        RepositoryDocumentFileRecord.repository_id == repository_id
                    )
                )
                == original_file_id
            )

            updated = HistoryDocument(
                source_type="issue",
                source_id="1",
                parent_source_id=None,
                source_url="https://github.com/example/project/issues/1",
                title="Updated report",
                content="Updated reproduction details",
                author="reporter",
                created_at=None,
                updated_at=None,
            )
            await persist_history_sync(
                session,
                repository,
                HistorySyncResult((updated,), ("issue",), False),
            )
            await session.commit()

            records = (
                await session.scalars(
                    select(RepositoryDocumentRecord).where(
                        RepositoryDocumentRecord.repository_id == repository_id
                    )
                )
            ).all()
            assert {(record.source_type, record.source_id) for record in records} == {
                ("issue", "1"),
                ("commit", "abc123"),
            }
            issue = next(record for record in records if record.source_type == "issue")
            assert issue.title == "Updated report"
            assert len({record.id for record in records}) == 2

            await delete_repository_history(session, repository)
            await session.commit()
            assert repository.history_accessible is False
            assert not (
                await session.scalars(
                    select(RepositoryDocumentRecord).where(
                        RepositoryDocumentRecord.repository_id == repository_id
                    )
                )
            ).all()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_history_sync_and_code_index_commit_together(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    job_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all(
                [
                    RepositoryRecord(
                        id=repository_id,
                        tenant_id="test-tenant",
                        source_url="https://github.com/example/project",
                        source_type="github_public",
                        history_enabled=True,
                    ),
                    IngestionJobRecord(
                        id=job_id,
                        repository_id=repository_id,
                        status="queued",
                        retry_count=0,
                        counts={},
                    ),
                ]
            )
            await session.commit()

        async def fake_fetch_archive(_source):
            return _source_archive()

        async def fake_fetch_history(_source):
            document = HistoryDocument(
                source_type="issue",
                source_id="1",
                parent_source_id=None,
                source_url="https://github.com/example/project/issues/1",
                title="Historical regression",
                content="This issue documents the failing boundary.",
                author="reporter",
                created_at=None,
                updated_at=None,
            )
            return HistorySyncResult((document,), ("issue",), False)

        monkeypatch.setattr(ingestion_service, "AsyncSessionLocal", session_factory)
        monkeypatch.setattr(ingestion_service, "fetch_public_github_zip", fake_fetch_archive)
        monkeypatch.setattr(ingestion_service, "fetch_public_github_history", fake_fetch_history)
        monkeypatch.setattr(
            ingestion_service,
            "build_embedding_provider",
            lambda *_args, **_kwargs: None,
        )
        await ingestion_service.process_ingestion_job(job_id)

        async with session_factory() as session:
            job = await session.get(IngestionJobRecord, job_id)
            chunk_count = await session.scalar(
                select(func.count())
                .select_from(ChunkRecord)
                .where(ChunkRecord.repository_id == repository_id)
            )
            history_count = await session.scalar(
                select(func.count())
                .select_from(RepositoryDocumentRecord)
                .where(RepositoryDocumentRecord.repository_id == repository_id)
            )
            assert job is not None
            assert job.status == "completed"
            assert job.counts["history_documents_stored"] == 1
            assert chunk_count == 1
            assert history_count == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_history_fetch_failure_does_not_commit_code_index(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    job_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all(
                [
                    RepositoryRecord(
                        id=repository_id,
                        tenant_id="test-tenant",
                        source_url="https://github.com/example/project",
                        source_type="github_public",
                        history_enabled=True,
                    ),
                    IngestionJobRecord(
                        id=job_id,
                        repository_id=repository_id,
                        status="queued",
                        retry_count=0,
                        counts={},
                    ),
                ]
            )
            await session.commit()

        async def fake_fetch_archive(_source):
            return _source_archive()

        async def failed_history_fetch(_source):
            raise RuntimeError("temporary public API error")

        monkeypatch.setattr(ingestion_service, "AsyncSessionLocal", session_factory)
        monkeypatch.setattr(ingestion_service, "fetch_public_github_zip", fake_fetch_archive)
        monkeypatch.setattr(
            ingestion_service,
            "fetch_public_github_history",
            failed_history_fetch,
        )
        with pytest.raises(RuntimeError, match="temporary public API error"):
            await ingestion_service.process_ingestion_job(job_id)

        async with session_factory() as session:
            job = await session.get(IngestionJobRecord, job_id)
            chunk_count = await session.scalar(
                select(func.count())
                .select_from(ChunkRecord)
                .where(ChunkRecord.repository_id == repository_id)
            )
            assert job is not None
            assert job.status == "running"
            assert chunk_count == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_unavailable_public_repository_removes_all_stored_content(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    job_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            repository = RepositoryRecord(
                id=repository_id,
                tenant_id="test-tenant",
                source_url="https://github.com/example/project",
                source_type="github_public",
                history_enabled=True,
            )
            session.add_all(
                [
                    repository,
                    IngestionJobRecord(
                        id=job_id,
                        repository_id=repository_id,
                        status="queued",
                        retry_count=0,
                        counts={},
                    ),
                    ChunkRecord(
                        id=str(uuid4()),
                        repository_id=repository_id,
                        tenant_id="test-tenant",
                        content="private code",
                        source_type="github_public",
                        file_path="source.py",
                    ),
                ]
            )
            await persist_history_sync(
                session,
                repository,
                HistorySyncResult(
                    (
                        HistoryDocument(
                            source_type="issue",
                            source_id="1",
                            parent_source_id=None,
                            source_url="https://github.com/example/project/issues/1",
                            title="History",
                            content="Public details",
                            author=None,
                            created_at=None,
                            updated_at=None,
                        ),
                    ),
                    ("issue",),
                    False,
                ),
            )
            await session.commit()

        async def unavailable_archive(_source):
            raise ingestion_service.PublicGitHubRepositoryUnavailableError()

        monkeypatch.setattr(ingestion_service, "AsyncSessionLocal", session_factory)
        monkeypatch.setattr(
            ingestion_service,
            "fetch_public_github_zip",
            unavailable_archive,
        )
        await ingestion_service.process_ingestion_job(job_id)

        async with session_factory() as session:
            repository = await session.get(RepositoryRecord, repository_id)
            job = await session.get(IngestionJobRecord, job_id)
            chunk_count = await session.scalar(
                select(func.count())
                .select_from(ChunkRecord)
                .where(ChunkRecord.repository_id == repository_id)
            )
            history_count = await session.scalar(
                select(func.count())
                .select_from(RepositoryDocumentRecord)
                .where(RepositoryDocumentRecord.repository_id == repository_id)
            )
            assert repository is not None
            assert repository.history_accessible is False
            assert repository.graph_version is None
            assert job is not None
            assert job.status == "failed"
            assert job.error_code == "source_unavailable"
            assert chunk_count == 0
            assert history_count == 0
    finally:
        await engine.dispose()
