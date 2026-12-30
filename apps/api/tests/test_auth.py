from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import dependencies
from app.api.dependencies import Principal, get_db, require_principal
from app.api.v1 import auth as auth_routes
from app.api.v1 import workspace as workspace_routes
from app.core.config import settings
from app.core.rate_limit import RateLimitExceededError, RedisRateLimiter
from app.db.base import Base
from app.main import app
from app.models import (
    ConversationMessageRecord,
    ConversationRecord,
    IngestionJobRecord,
    RefreshTokenRecord,
    RepositoryRecord,
    TenantMembershipRecord,
    TenantRecord,
    UserRecord,
)
from app.repositories.auth import create_account
from app.services import auth as auth_service
from app.services.auth import AuthenticationError


@pytest.mark.asyncio
async def test_create_account_flushes_tenant_before_membership() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")

    @event.listens_for(engine.sync_engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            tenant_id = str(uuid4())
            user = await create_account(
                session,
                user_id=str(uuid4()),
                email="ordered@example.com",
                password_hash="not-a-real-hash",
                tenant_id=tenant_id,
                tenant_name="Ordered workspace",
            )
            await session.commit()
            membership = await session.scalar(
                select(TenantMembershipRecord).where(TenantMembershipRecord.user_id == user.id)
            )
            assert membership is not None
            assert membership.tenant_id == tenant_id
            assert await session.get(TenantRecord, tenant_id) is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_register_hashes_password_and_rotates_refresh_tokens(monkeypatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-bytes")
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            first = await auth_service.register(
                session,
                email="Developer@example.com",
                password="a-long-password-value",
            )
            user = await session.get(UserRecord, first.user.id)
            assert user is not None
            assert user.email == "developer@example.com"
            assert user.password_hash != "a-long-password-value"
            assert auth_service._PASSWORD_HASHER.verify(user.password_hash, "a-long-password-value")
            claims = auth_service.decode_access_token(first.access_token)
            assert claims["sub"] == first.user.id
            assert claims["tenant_id"] == first.tenant_id

            old_refresh_token = first.refresh_token
            rotated = await auth_service.rotate_refresh_token(session, old_refresh_token)
            assert rotated.refresh_token != old_refresh_token
            assert rotated.tenant_id == first.tenant_id
            old_hash = hashlib.sha256(old_refresh_token.encode()).hexdigest()
            stored_old = await session.scalar(
                select(RefreshTokenRecord).where(RefreshTokenRecord.token_hash == old_hash)
            )
            assert stored_old is not None and stored_old.revoked_at is not None
            assert stored_old.replaced_by_hash is not None

            with pytest.raises(AuthenticationError, match="reuse"):
                await auth_service.rotate_refresh_token(session, old_refresh_token)
            family_records = list(
                (
                    await session.scalars(
                        select(RefreshTokenRecord).where(
                            RefreshTokenRecord.family_id == stored_old.family_id
                        )
                    )
                ).all()
            )
            assert len(family_records) == 2
            assert all(record.revoked_at is not None for record in family_records)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_login_rejects_bad_password_and_logout_all_revokes_access(monkeypatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-bytes")
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            registered = await auth_service.register(
                session,
                email="person@example.com",
                password="correct-horse-battery",
            )
            with pytest.raises(AuthenticationError, match="Invalid"):
                await auth_service.login(
                    session,
                    email="person@example.com",
                    password="incorrect-password",
                )
            logged_in = await auth_service.login(
                session,
                email="PERSON@example.com",
                password="correct-horse-battery",
            )
            assert logged_in.user.id == registered.user.id
            user = await session.get(UserRecord, logged_in.user.id)
            assert user is not None
            original_version = user.auth_version
            await auth_service.logout_all(session, user)
            assert user.auth_version == original_version + 1
            assert auth_service.decode_access_token(registered.access_token)["ver"] == 0
    finally:
        await engine.dispose()


def test_access_token_expiry_is_enforced(monkeypatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-bytes")
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "tenant_id": str(uuid4()),
            "ver": 0,
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": datetime.now(timezone.utc) - timedelta(minutes=5),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
            "jti": str(uuid4()),
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        auth_service.decode_access_token(expired)


@pytest.mark.asyncio
async def test_redis_rate_limiter_uses_atomic_window_and_enforces_limit() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.count = 0
            self.arguments: tuple[object, ...] = ()

        async def eval(self, script: str, keys: int, key: str, window: int) -> int:
            assert "INCR" in script and "EXPIRE" in script
            assert keys == 1
            assert key.startswith("auth:rate-limit:login:")
            self.arguments = (window,)
            self.count += 1
            return self.count

    limiter = RedisRateLimiter.__new__(RedisRateLimiter)
    fake = FakeRedis()
    limiter._client = fake  # type: ignore[attr-defined]
    await limiter.check(bucket="login", identity="192.0.2.1", limit=1)
    assert fake.arguments == (60,)
    with pytest.raises(RateLimitExceededError):
        await limiter.check(bucket="login", identity="192.0.2.1", limit=1)


def test_auth_endpoints_require_origin_csrf_and_authentication() -> None:
    client = TestClient(app)
    response = client.get("/api/v1/repositories")
    assert response.status_code == 401

    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 403

    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": "https://not-allowed.example"},
        json={"email": "person@example.com", "password": "a-long-password"},
    )
    assert response.status_code == 403


def test_auth_http_lifecycle_registers_rotates_and_revokes(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "auth.sqlite"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def initialize() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(initialize())

    async def override_db():
        async with session_factory() as session:
            yield session

    async def skip_rate_limit(**_: object) -> None:
        return None

    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-bytes")
    monkeypatch.setattr(auth_routes.auth_rate_limiter, "check", skip_rate_limit)
    monkeypatch.setattr(dependencies, "AsyncSessionLocal", session_factory)
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/auth/register",
                headers={"Origin": "http://localhost:3000"},
                json={
                    "email": "web@example.com",
                    "password": "a-secure-password-123",
                },
            )
            assert response.status_code == 201
            tokens = response.json()
            assert "rag_refresh" in response.headers["set-cookie"]
            assert "HttpOnly" in response.headers["set-cookie"]
            first_refresh = client.cookies.get("rag_refresh")
            assert first_refresh

            access_token = tokens["access_token"]
            current_user = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert current_user.status_code == 200
            assert current_user.json()["email"] == "web@example.com"

            response = client.post(
                "/api/v1/auth/refresh",
                headers={
                    "Origin": "http://localhost:3000",
                    "X-CSRF-Token": tokens["csrf_token"],
                },
            )
            assert response.status_code == 200
            rotated = response.json()
            assert client.cookies.get("rag_refresh") != first_refresh

            response = client.post(
                "/api/v1/auth/logout-all",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            )
            assert response.status_code == 204
            invalidated = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            )
            assert invalidated.status_code == 401

            response = client.post(
                "/api/v1/auth/login",
                headers={"Origin": "http://localhost:3000"},
                json={"email": "web@example.com", "password": "wrong-password"},
            )
            assert response.status_code == 401
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def test_repository_and_conversation_reads_and_delete_are_tenant_scoped(
    tmp_path, monkeypatch
) -> None:
    database_path = tmp_path / "tenant.sqlite"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_a = str(uuid4())
    repository_b = str(uuid4())
    conversation_a = str(uuid4())
    conversation_b = str(uuid4())

    @event.listens_for(engine.sync_engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async def initialize_and_seed() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all(
                [
                    TenantRecord(id="tenant-a", name="Tenant A"),
                    TenantRecord(id="tenant-b", name="Tenant B"),
                    RepositoryRecord(
                        id=repository_a,
                        tenant_id="tenant-a",
                        source_url="https://github.com/example/a",
                        source_type="github_public",
                    ),
                    RepositoryRecord(
                        id=repository_b,
                        tenant_id="tenant-b",
                        source_url="https://github.com/example/b",
                        source_type="github_public",
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ConversationRecord(
                        id=conversation_a,
                        tenant_id="tenant-a",
                        repository_id=repository_a,
                        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                    ),
                    ConversationRecord(
                        id=conversation_b,
                        tenant_id="tenant-b",
                        repository_id=repository_b,
                        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                    ),
                    IngestionJobRecord(
                        id=str(uuid4()),
                        repository_id=repository_a,
                        status="queued",
                        retry_count=0,
                        counts={},
                    ),
                ]
            )
            await session.flush()
            session.add(
                ConversationMessageRecord(
                    id=str(uuid4()),
                    conversation_id=conversation_b,
                    role="assistant",
                    content="Private tenant answer",
                )
            )
            await session.commit()

    asyncio.run(initialize_and_seed())

    async def override_db():
        async with session_factory() as session:
            yield session

    async def tenant_a_principal() -> Principal:
        return Principal(
            user_id="user-a",
            email="a@example.com",
            tenant_id="tenant-a",
            auth_version=0,
            role="owner",
        )

    class FakeCache:
        @classmethod
        def from_url(cls, _url: str) -> "FakeCache":
            return cls()

        async def delete_repository(self, *, tenant_id: str, repository_id: str) -> None:
            assert tenant_id == "tenant-a"
            assert repository_id == repository_a

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(workspace_routes, "RedisResultCache", FakeCache)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_principal] = tenant_a_principal
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/repositories")
            assert response.status_code == 200
            assert [item["id"] for item in response.json()] == [repository_a]
            response = client.get(f"/api/v1/conversations/{conversation_b}")
            assert response.status_code == 404
            response = client.delete(f"/api/v1/repositories/{repository_a}")
            assert response.status_code == 204

        async def verify_cascade_delete() -> None:
            async with session_factory() as session:
                assert await session.get(RepositoryRecord, repository_a) is None
                assert await session.get(ConversationRecord, conversation_a) is None

        asyncio.run(verify_cascade_delete())
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())
