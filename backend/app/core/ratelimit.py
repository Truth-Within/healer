"""Fixed-window rate limiting backed by Redis, with an in-process fallback for single-instance dev/test."""

from __future__ import annotations

import threading
import time

from app.core.config import get_settings
from app.core.errors import RateLimited


class _MemoryBackend:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, tuple[int, float]] = {}

    def hit(self, key: str, window: int) -> int:
        now = time.time()
        with self._lock:
            count, reset = self._counts.get(key, (0, now + window))
            if now >= reset:
                count, reset = 0, now + window
            count += 1
            self._counts[key] = (count, reset)
            return count

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


class _RedisBackend:
    def __init__(self, url: str) -> None:
        import redis

        self._r = redis.Redis.from_url(url)

    def hit(self, key: str, window: int) -> int:
        bucket = f"rl:{key}:{int(time.time() // window)}"
        pipe = self._r.pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, window + 1)
        count, _ = pipe.execute()
        return int(count)

    def reset(self) -> None:  # pragma: no cover - only used in tests with the memory backend
        pass


_backend: _MemoryBackend | _RedisBackend | None = None


def backend() -> _MemoryBackend | _RedisBackend:
    global _backend
    if _backend is None:
        url = get_settings().redis_url
        _backend = _RedisBackend(url) if url else _MemoryBackend()
    return _backend


def enforce(key: str, limit: int, window_seconds: int) -> None:
    if backend().hit(key, window_seconds) > limit:
        raise RateLimited("Too many requests. Please wait and try again.", details={"retry_after": window_seconds})
