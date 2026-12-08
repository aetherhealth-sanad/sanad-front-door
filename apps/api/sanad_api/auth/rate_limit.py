"""Per-IP rate limits for the public write endpoints. IPs stay in memory and are never logged."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from fastapi import Request

from sanad_api.errors import ApiError, ErrorCode

WINDOW_SECONDS = 60.0
logger = logging.getLogger("sanad.rate_limit")


class RateLimiter:
    def __init__(self, limit_per_minute: int) -> None:
        self.limit = limit_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


class SharedRateLimiter(RateLimiter):
    """AC-34.5: Redis-backed fixed-window limiter when SANAD_RATE_LIMIT_URL is configured."""

    def __init__(self, limit_per_minute: int, bucket: str, redis_client: Any) -> None:
        super().__init__(limit_per_minute)
        self._bucket = bucket
        self._redis = redis_client

    def allow(self, key: str) -> bool:
        key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        window = int(time.time() // WINDOW_SECONDS)
        redis_key = f"sanad:rl:{self._bucket}:{key_hash}:{window}"
        try:
            count = int(self._redis.incr(redis_key))
            if count == 1:
                self._redis.expire(redis_key, int(WINDOW_SECONDS) + 5)
            return count <= self.limit
        except Exception:
            logger.warning("Shared rate-limit backend unavailable; using local fallback")
            return super().allow(key)


def build_rate_limiter(
    limit_per_minute: int, bucket: str, rate_limit_url: str | None = None
) -> RateLimiter:
    if rate_limit_url:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.from_url(rate_limit_url, socket_connect_timeout=1, socket_timeout=1)
            return SharedRateLimiter(limit_per_minute, bucket, client)
        except Exception:
            logger.warning("Could not initialize shared rate limiter; using in-memory limiter")
    return RateLimiter(limit_per_minute)


def rate_limited(bucket: str) -> Callable[[Request], None]:
    def dependency(request: Request) -> None:
        limiter: RateLimiter = request.app.state.rate_limiters[bucket]
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(client):
            raise ApiError(429, ErrorCode.RATE_LIMITED)

    return dependency
