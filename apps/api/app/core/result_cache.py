from collections.abc import AsyncIterator
from typing import Protocol

from redis.asyncio import Redis


class RedisClient(Protocol):
    async def get(self, name: str) -> str | None: ...

    async def setex(self, name: str, time: int, value: str) -> bool: ...

    async def aclose(self) -> None: ...

    def scan_iter(self, match: str, count: int) -> AsyncIterator[str]: ...

    async def delete(self, *names: str) -> int: ...


class RedisResultCache:
    def __init__(self, client: RedisClient) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisResultCache":
        return cls(Redis.from_url(url, decode_responses=True))

    async def get(self, key: str) -> str | None:
        return await self._client.get(key)

    async def setex(self, name: str, time: int, value: str) -> bool:
        if time <= 0:
            raise ValueError("cache TTL must be positive")
        return bool(await self._client.setex(name, time, value))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def delete_repository(self, *, tenant_id: str, repository_id: str) -> None:
        keys = [
            key
            async for key in self._client.scan_iter(
                match=f"retrieval:v1:{tenant_id}:{repository_id}:*",
                count=100,
            )
        ]
        if keys:
            await self._client.delete(*keys)
