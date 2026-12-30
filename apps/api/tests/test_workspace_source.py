from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.dependencies import Principal, get_db, require_principal
from app.db.base import Base
from app.main import app
from app.models import ChunkRecord, RepositoryRecord


def test_repository_source_view_is_tenant_scoped_and_bounded(tmp_path) -> None:
    database_path = tmp_path / "source.sqlite"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    other_repository_id = str(uuid4())

    async def initialize() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all(
                [
                    RepositoryRecord(
                        id=repository_id,
                        tenant_id="tenant-a",
                        source_url="https://github.com/example/source",
                        source_type="github_public",
                    ),
                    RepositoryRecord(
                        id=other_repository_id,
                        tenant_id="tenant-b",
                        source_url="https://github.com/example/other",
                        source_type="github_public",
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ChunkRecord(
                        id=str(uuid4()),
                        repository_id=repository_id,
                        tenant_id="tenant-a",
                        content="def handler():\n    return 1\n",
                        source_type="github_public",
                        file_path="src/handler.py",
                        language="python",
                        chunk_metadata={},
                        start_line=10,
                        end_line=11,
                        symbol="handler",
                    ),
                    ChunkRecord(
                        id=str(uuid4()),
                        repository_id=other_repository_id,
                        tenant_id="tenant-b",
                        content="def private_handler():\n    return 2\n",
                        source_type="github_public",
                        file_path="src/handler.py",
                        language="python",
                        chunk_metadata={},
                        start_line=10,
                        end_line=11,
                        symbol="private_handler",
                    ),
                ]
            )
            await session.commit()

    asyncio.run(initialize())

    async def override_db():
        async with session_factory() as session:
            yield session

    async def principal_a() -> Principal:
        return Principal(
            user_id="user-a",
            email="a@example.com",
            tenant_id="tenant-a",
            auth_version=0,
            role="owner",
        )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_principal] = principal_a
    try:
        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/repositories/{repository_id}/source",
                params={"path": "src/handler.py", "start_line": 10, "end_line": 11},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["path"] == "src/handler.py"
            assert body["fragments"][0]["symbol"] == "handler"
            assert "def handler" in body["fragments"][0]["content"]

            hidden = client.get(
                f"/api/v1/repositories/{other_repository_id}/source",
                params={"path": "src/handler.py"},
            )
            assert hidden.status_code == 404

            traversal = client.get(
                f"/api/v1/repositories/{repository_id}/source",
                params={"path": "../secret.py"},
            )
            assert traversal.status_code == 422

            oversized = client.get(
                f"/api/v1/repositories/{repository_id}/source",
                params={"path": "src/handler.py", "start_line": 1, "end_line": 500},
            )
            assert oversized.status_code == 422
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())
