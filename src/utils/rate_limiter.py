"""Redis-backed sliding-window rate limiter."""

from __future__ import annotations

import time
import uuid
from typing import Optional

import redis.asyncio as redis

from src.config import settings
from src.utils.async_close import close_maybe_async


class RateLimiter:
    def __init__(self, redis_client: Optional[redis.Redis] = None):
        self._redis = redis_client

    async def _get_redis(self) -> redis.Redis:
        if self._redis is None:
            self._redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
        return self._redis

    async def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        r = await self._get_redis()
        now = time.time()
        window_start = now - window_seconds
        member = f"{now:.9f}:{uuid.uuid4().hex}"

        pipe = r.pipeline()
        pipe.zremrangebyscore(key, 0, window_start)
        pipe.zcard(key)
        pipe.zadd(key, {member: now})
        pipe.expire(key, window_seconds + 60)
        results = await pipe.execute()

        current_count = int(results[1])
        if current_count >= max_requests:
            await r.zrem(key, member)
            return False
        return True

    async def get_remaining(self, key: str, max_requests: int, window_seconds: int) -> int:
        r = await self._get_redis()
        now = time.time()
        window_start = now - window_seconds
        await r.zremrangebyscore(key, 0, window_start)
        current_count = int(await r.zcard(key))
        return max(0, max_requests - current_count)

    async def close(self) -> None:
        if self._redis is not None:
            await close_maybe_async(self._redis, "aclose", "close")
            self._redis = None
