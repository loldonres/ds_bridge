from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass

from app.config import get_settings

MINUTE = 60.0
HOUR = 3600.0
DAY = 86400.0


@dataclass
class RateLimitResult:
    allowed: bool
    retry_after: int = 0
    reason: str | None = None  # "rpm" | "rph" | "rpd"


class RateLimiter:
    """Sliding-window rate limiter. In-memory by default, optional Redis backend.

    Any limit passed as ``None`` or ``<= 0`` disables that window.
    """

    def __init__(self, redis_url: str | None = None) -> None:
        self._redis_url = redis_url if redis_url is not None else get_settings().redis_url
        self._windows: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()
        self._redis = None
        self._redis_checked = False

    async def _get_redis(self):
        if self._redis_checked:
            return self._redis
        self._redis_checked = True
        if not self._redis_url:
            return None
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]

            self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
            await self._redis.ping()
        except Exception:
            self._redis = None
        return self._redis

    async def check(
        self,
        key: str,
        rpm_limit: int | None = None,
        rpd_limit: int | None = None,
        rph_limit: int | None = None,
    ) -> RateLimitResult:
        redis_client = await self._get_redis()
        if redis_client is not None:
            try:
                return await self._check_redis(redis_client, key, rpm_limit, rph_limit, rpd_limit)
            except Exception:
                self._redis = None
                self._redis_checked = True
        return await self._check_memory(key, rpm_limit, rph_limit, rpd_limit)

    @staticmethod
    def _window_count(window: deque[float], now: float, span: float) -> int:
        return sum(1 for ts in window if now - ts <= span)

    @staticmethod
    def _retry_after(window: deque[float], now: float, span: float) -> int:
        oldest = next((ts for ts in window if now - ts <= span), None)
        if oldest is None:
            return 1
        return max(1, int(span - (now - oldest)) + 1)

    async def _check_memory(
        self,
        key: str,
        rpm_limit: int | None,
        rph_limit: int | None,
        rpd_limit: int | None,
    ) -> RateLimitResult:
        now = time.time()
        async with self._lock:
            window = self._windows.setdefault(key, deque())
            while window and now - window[0] > DAY:
                window.popleft()

            checks = (
                ("rpd", rpd_limit, DAY),
                ("rph", rph_limit, HOUR),
                ("rpm", rpm_limit, MINUTE),
            )
            for reason, limit, span in checks:
                if not limit or limit <= 0:
                    continue
                if self._window_count(window, now, span) >= limit:
                    return RateLimitResult(False, self._retry_after(window, now, span), reason)

            window.append(now)
            return RateLimitResult(True)

    async def _check_redis(
        self,
        redis_client,
        key: str,
        rpm_limit: int | None,
        rph_limit: int | None,
        rpd_limit: int | None,
    ) -> RateLimitResult:
        now = time.time()
        minute_key = f"rl:{key}:m"
        hour_key = f"rl:{key}:h"
        day_key = f"rl:{key}:d"
        pipe = redis_client.pipeline()
        pipe.zremrangebyscore(minute_key, 0, now - MINUTE)
        pipe.zremrangebyscore(hour_key, 0, now - HOUR)
        pipe.zremrangebyscore(day_key, 0, now - DAY)
        pipe.zcard(minute_key)
        pipe.zcard(hour_key)
        pipe.zcard(day_key)
        _, _, _, minute_count, hour_count, day_count = await pipe.execute()

        checks = (
            ("rpd", rpd_limit, day_key, day_count, DAY),
            ("rph", rph_limit, hour_key, hour_count, HOUR),
            ("rpm", rpm_limit, minute_key, minute_count, MINUTE),
        )
        for reason, limit, zkey, count, span in checks:
            if not limit or limit <= 0:
                continue
            if int(count) >= limit:
                oldest = await redis_client.zrange(zkey, 0, 0, withscores=True)
                retry_after = max(1, int(span - (now - float(oldest[0][1])))) if oldest else 60
                return RateLimitResult(False, retry_after, reason)

        member = f"{now}:{time.perf_counter_ns()}"
        pipe = redis_client.pipeline()
        pipe.zadd(minute_key, {member: now})
        pipe.zadd(hour_key, {member: now})
        pipe.zadd(day_key, {member: now})
        pipe.expire(minute_key, int(MINUTE) + 5)
        pipe.expire(hour_key, int(HOUR) + 5)
        pipe.expire(day_key, int(DAY) + 5)
        await pipe.execute()
        return RateLimitResult(True)

    def reset(self) -> None:
        self._windows.clear()
