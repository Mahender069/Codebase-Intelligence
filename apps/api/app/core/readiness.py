from __future__ import annotations

import asyncio
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import settings
from app.db.session import AsyncSessionLocal


@dataclass(frozen=True)
class DependencyStatus:
    ready: bool
    database: bool
    redis: bool


async def _check_database() -> bool:
    try:
        async with AsyncSessionLocal() as session:
            await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=2.0)
        return True
    except Exception:
        return False


async def _check_redis() -> bool:
    client = Redis.from_url(settings.redis_url)
    try:
        await asyncio.wait_for(client.ping(), timeout=2.0)
        return True
    except Exception:
        return False
    finally:
        await client.aclose()


async def check_dependencies() -> DependencyStatus:
    database, redis = await asyncio.gather(_check_database(), _check_redis())
    return DependencyStatus(ready=database and redis, database=database, redis=redis)


async def readiness_payload() -> dict[str, object]:
    status = await check_dependencies()
    return {
        "status": "ready" if status.ready else "unavailable",
        "service": "api",
        "dependencies": {
            "database": status.database,
            "redis": status.redis,
        },
    }
