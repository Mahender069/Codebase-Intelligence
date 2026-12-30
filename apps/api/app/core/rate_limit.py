import hashlib

from redis.asyncio import Redis

from app.core.config import settings

_INCREMENT_WITH_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


class RateLimitExceededError(Exception):
    pass


class RedisRateLimiter:
    def __init__(self) -> None:
        self._client = Redis.from_url(settings.redis_url, decode_responses=True)

    async def check(self, *, bucket: str, identity: str, limit: int, window: int = 60) -> None:
        identity_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        key = f"auth:rate-limit:{bucket}:{identity_hash}"
        count = await self._client.eval(_INCREMENT_WITH_WINDOW, 1, key, window)
        if int(count) > limit:
            raise RateLimitExceededError("Too many authentication attempts")

    async def aclose(self) -> None:
        await self._client.aclose()


auth_rate_limiter = RedisRateLimiter()
